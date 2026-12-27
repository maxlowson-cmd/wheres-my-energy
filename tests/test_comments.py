"""social/comments.py with a made-up Instagram and relay: which comments are queued, and what a draft may not say."""
import contextlib, io, json, os, pathlib, sys, time, unittest
from unittest import mock

os.environ.setdefault('SOCIAL_KEY', 'test')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import comments
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'tools'))
import comment_drafts

NOW = time.time()
STAMP = lambda ago: time.strftime('%Y-%m-%dT%H:%M:%S+0000', time.gmtime(NOW - ago))


class FakeAgent:
    IG = '1'
    def __init__(self, data):
        self.data, self.sent, self.posted, self.store = data, [], [], {}
    def graph(self, path, method='GET', **p):
        if method == 'POST':
            self.posted.append((path, p['message']))
            return 200, {'id': '99'}
        return 200, self.data.get(path, {})
    def relay(self, op, **b):
        if op == 'comment_seen':
            m = self.store.get(b['id'])
            return {'seen': bool(m), 'failed': bool(m and m.get('failed')), 'made': (m or {}).get('made', 0)}
        if op == 'comment_ready':
            self.store[b['id']] = {**b, 'made': NOW * 1000}
        if op == 'comment_get':
            return self.store.get(b['id'])
        if op == 'comment_done':
            self.sent.append((op, b))
            return {'hidden': self.store.get(b['id'], {}).get('tg', False)}
        self.sent.append((op, b))
        return {}
    relay_soft = relay
    short = staticmethod(lambda t, n: t[:n])


def instagram():
    return {'/1/media': {'data': [{'id': 'm1', 'caption': 'Gas made 17%', 'timestamp': STAMP(3600), 'comments_count': 4}]},
            '/m1/comments': {'data': [
                {'id': '100001', 'text': 'Why still gas?', 'username': 'daniel', 'timestamp': STAMP(60)},
                {'id': '100002', 'text': 'Old one', 'username': 'amy', 'timestamp': STAMP(5 * 86400)},
                {'id': '100003', 'text': 'Answered', 'username': 'bob', 'timestamp': STAMP(60), 'replies': {'data': [{'username': 'wheresmyenergyfrom'}]}},
                {'id': '100004', 'text': 'Thanks!', 'username': 'wheresmyenergyfrom', 'timestamp': STAMP(60)}]}}


class Comments(unittest.TestCase):
    def test_only_new_unanswered_comments(self):
        self.assertEqual([c['id'] for c in comments.recent_comments(FakeAgent(instagram()), NOW)], ['100001'])

    def test_draft_rules(self):
        self.assertEqual(comments.check_reply('Wind made 40% on Tuesday.'), [])
        for bad in ('Per NESO figures, 40%.', 'Thanks! #energy', 'Thanks @bob', 'See https://x.y', 'x' * 700):
            self.assertTrue(comments.check_reply(bad), bad)

    def run_main(self, a, **env):
        old = comments._agent
        comments._agent = lambda: a
        try:
            with mock.patch.dict(os.environ, env):
                return comments.main()
        finally:
            comments._agent = old

    def test_new_comment_is_queued_then_its_draft_posts_on_tap(self):
        a = FakeAgent(instagram())
        self.run_main(a)
        got = a.store['100001']
        self.assertEqual((got['kind'], got['reply'], got['caption'], got['post']), ('queued', '', 'Gas made 17%', 'Gas made 17%'))
        self.assertEqual((a.posted, [op for op, _ in a.sent]), ([], ['comment_ready']))  # nothing posts, and no Telegram until there is a draft
        got['made'] = 1
        self.run_main(a)
        self.assertEqual(a.store['100001']['made'], 1)  # not queued twice
        got['reply'] = 'Fair point, Daniel.'
        self.run_main(a, REPLY_TO='100001')
        self.assertEqual(a.posted, [('/100001/replies', 'Fair point, Daniel.')])
        self.assertEqual([op for op, _ in a.sent], ['comment_ready', 'comment_done'])

    def test_a_comment_whose_draft_failed_is_queued_again(self):  # 25 Dec: the credits ran out
        a = FakeAgent(instagram())
        a.store['100001'] = {'id': '100001', 'reply': '', 'failed': True}
        self.run_main(a)
        self.assertEqual(a.store['100001']['kind'], 'queued')

    def test_dry_run_sends_nothing(self):
        a = FakeAgent(instagram())
        self.run_main(a, DRY_RUN='1', MORNING='1')
        self.assertEqual((a.sent, a.store), ([], {}))

    def test_look_back_queues_old_waiting_and_greys_answered(self):
        data = instagram()
        data['/m1/comments']['data'][2]['replies'] = {'data': [{'username': 'wheresmyenergyfrom', 'text': 'Thanks Bob.', 'timestamp': STAMP(30)}]}
        a = FakeAgent(data)
        self.run_main(a, BACKFILL='1')
        self.assertEqual({k: m['kind'] for k, m in a.store.items()}, {'100001': 'queued', '100002': 'queued', '100003': 'answered'})

    def test_morning_always_sends_the_link(self):
        a = FakeAgent({'/1/media': {'data': []}})
        self.run_main(a, MORNING='1')
        self.assertEqual(a.sent, [('comment_digest', {'morning': True})])

    def test_hidden_draft_needs_no_replied_message(self):
        a = FakeAgent(instagram())
        a.store['100001'] = {'user': 'daniel', 'reply': 'Fair point.', 'tg': 42}
        os.environ['REPLY_TO'] = '100001'
        try:
            self.run_main(a)
        finally:
            del os.environ['REPLY_TO']
        self.assertEqual([op for op, _ in a.sent], ['comment_done'])

    def test_only_a_failed_reply_sends_a_message(self):
        a = FakeAgent(instagram())
        a.graph = lambda path, method='GET', **p: (400, {'error': 'no'}) if method == 'POST' else (200, {})
        a.store['100001'] = {'user': 'daniel', 'reply': 'Fair point.'}
        os.environ['REPLY_TO'] = '100001'
        try:
            self.run_main(a)
        finally:
            del os.environ['REPLY_TO']
        self.assertEqual([op for op, _ in a.sent], ['comment_retry', 'telegram'])
        self.assertIn('daniel', a.sent[1][1]['text'])

    def test_follow_up_after_our_reply(self):
        ig = instagram()
        ig['/m1/comments']['data'][2]['username'] = 'bob'
        ig['/m1/comments']['data'][2]['replies'] = {'data': [
            {'id': '200001', 'username': 'wheresmyenergyfrom', 'text': 'Wind, mostly. What do you see where you are?', 'timestamp': STAMP(50)},
            {'id': '200002', 'username': 'bob', 'text': 'Lots of solar here', 'timestamp': STAMP(40)}]}
        ig['/200002'] = {'parent_id': '100003'}
        found = {c['id']: c for c in comments.recent_comments(FakeAgent(ig), NOW)}
        self.assertEqual(sorted(found), ['100001', '200002'])
        self.assertEqual(found['200002']['parent'], '100003')
        self.assertEqual([t['by'] for t in found['200002']['thread']], ['bob', 'wheresmyenergyfrom'])
        a = FakeAgent(ig)
        self.run_main(a)
        self.assertEqual(a.store['200002']['thread'][-1]['by'], 'wheresmyenergyfrom')
        a.store['200002']['reply'] = 'Nice.'  # drafted since
        os.environ['REPLY_TO'] = '200002'
        try:
            self.run_main(a)
        finally:
            del os.environ['REPLY_TO']
        self.assertEqual(a.posted, [('/100003/replies', 'Nice.')])  # answered on the top comment

    def test_thread_rests_when_ours_is_last_or_someone_else_joins(self):
        ig = instagram()
        c = ig['/m1/comments']['data'][2]
        self.assertIsNone(comments.latest_turn({**c, 'media': {}}))
        c['replies']['data'].append({'id': '3', 'username': 'stranger', 'text': 'hi', 'timestamp': STAMP(1)})
        c['replies']['data'][0]['timestamp'] = STAMP(5)
        self.assertIsNone(comments.latest_turn({**c, 'media': {}}))


class Drafts(unittest.TestCase):
    """tools/comment_drafts.py: the way out to the scheduled Claude task and back."""
    def relay(self, answers):
        self.calls = []
        def fake(op, **b):
            self.calls.append((op, b))
            return answers.get(op, {})
        return mock.patch.object(comment_drafts, 'relay', fake)

    def test_export_prints_the_rules_and_each_comment_on_one_line(self):
        out = io.StringIO()
        item = {'id': '100001', 'user': 'amy', 'comment': 'Why?\n::error::x', 'thread': [], 'note': 'shorter', 'reply': 'Old.'}
        with self.relay({'comment_queue': {'items': [item]}}), contextlib.redirect_stdout(out):
            comment_drafts.export()
        lines = out.getvalue().splitlines()
        self.assertEqual([x.split(' ')[0] for x in lines], ['COUNT', 'RULES', 'ITEM'])
        got = json.loads(lines[2][5:])
        self.assertEqual((got['owner_note'], got['your_last_draft']), ('shorter', 'Old.'))
        self.assertEqual(self.calls, [('comment_queue', {'rules': comments.RULES}), ('comment_lessons', {})])
        self.assertEqual(json.loads(lines[1][6:]), comments.VOICE)  # no choices by the owner yet: the rules alone

    def test_the_owners_choices_go_with_the_rules_as_examples(self):
        out = io.StringIO()
        item = {'id': '100001', 'user': 'amy', 'comment': 'Why?', 'thread': [], 'said': ['Cables first meant empty lines.']}
        lessons = {'untouched': [{'user': 'bo', 'comment': 'Storage?', 'drafted': 'Some, yes.', 'posted': 'Some, yes.'}],
                   'edited': [{'user': 'cy', 'comment': 'Scam', 'drafted': 'Is there one near you?', 'posted': 'See the new lines at the link in bio.'}],
                   'noreply': [{'user': 'di', 'comment': '😂😂😂', 'drafted': 'It is odd.'}],
                   'left': [{'user': 'ed', 'comment': 'Insanity', 'drafted': "It's a stage in the build."}]}
        with self.relay({'comment_queue': {'items': [item]}, 'comment_lessons': lessons}), contextlib.redirect_stdout(out):
            comment_drafts.export()
        lines = out.getvalue().splitlines()
        rules = json.loads(lines[1][6:])
        self.assertTrue(rules.startswith(comments.VOICE))
        for bit in ('Some, yes.', 'See the new lines at the link in bio.', 'Is there one near you?', '😂😂😂', 'set skip true', "It's a stage in the build."):
            self.assertIn(bit, rules)
        self.assertEqual(json.loads(lines[2][5:])['already_said_on_this_post'], ['Cables first meant empty lines.'])

    def test_drafting_carries_on_without_lessons_from_an_older_relay(self):
        def fake(op, **b):
            if op == 'comment_lessons':
                raise OSError('HTTP Error 400: unknown op')
            return {'items': [{'id': '1', 'user': 'amy', 'comment': 'Why?'}]}
        out = io.StringIO()
        with mock.patch.object(comment_drafts, 'relay', fake), contextlib.redirect_stdout(out):
            comment_drafts.export()
        self.assertEqual(json.loads([x for x in out.getvalue().splitlines() if x.startswith('RULES')][0][6:]), comments.VOICE)

    def test_import_saves_good_drafts_and_leaves_bad_ones_queued(self):
        drafts = [{'id': '1', 'reply': 'Fair point.'}, {'id': '2', 'reply': 'See https://x.y'}, {'id': '3', 'skip': True}, {'id': '4', 'reply': ''}]
        with self.relay({'comment_draft': {'saved': True, 'fresh': True}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take(drafts)
        self.assertEqual([(op, b.get('id')) for op, b in self.calls], [('comment_draft', '1'), ('comment_draft', '3'), ('comment_digest', None)])

    def test_redone_drafts_send_no_telegram(self):
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take([{'id': '1', 'reply': 'Fair point.'}])
        self.assertEqual([op for op, _ in self.calls], ['comment_draft'])


    def test_every_page_of_comments_is_read(self):
        a = FakeAgent({})
        pages = {None: {'data': [{'id': '1'}, {'id': '2'}], 'paging': {'cursors': {'after': 'X'}, 'next': 'https://next'}},
                 'X': {'data': [{'id': '3'}], 'paging': {'cursors': {'after': 'Y'}}}}
        asked = []
        a.graph = lambda path, method='GET', **p: asked.append(p.get('after')) or (200, pages[p.get('after')])
        self.assertEqual([c['id'] for c in comments.post_comments(a, 'm1')], ['1', '2', '3'])
        self.assertEqual(asked, [None, 'X'])  # the last page has no next link, so it stops there

if __name__ == '__main__':
    unittest.main()
