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
        self.like_ops, self.like_answers, self.liked = [], {}, []  # likes are checked on their own (class Likes)
    def like_status(self, cid):
        return 200, {'success': True}
    def graph(self, path, method='GET', **p):
        if method == 'POST' and path.endswith('/likes'):
            self.liked.append(p['comment_id'])
            return self.like_status(p['comment_id'])
        if method == 'POST':
            self.posted.append((path, p['message']))
            return 200, {'id': '99'}
        return 200, self.data.get(path, {})
    def relay(self, op, **b):
        if op.startswith('like_'):
            self.like_ops.append((op, b))
            got = self.like_answers.get(op, {})
            if isinstance(got, Exception):
                raise got
            return got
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
        for bad in ('Per NESO figures, 40%.', 'Thanks! #energy', 'Thanks @bob', 'See https://x.y', 'x' * 700, 'x' * 251):
            self.assertTrue(comments.check_reply(bad), bad)
        self.assertEqual(comments.check_reply('x' * 250), [])
        self.assertIn('the shorter the better', comments.VOICE)  # Max, 1 Jan 2027
        self.assertIn("someone's arguing and has something wrong", comments.VOICE)
        self.assertIn('judge it by the post', comments.VOICE)  # Max, 2 Jan 2027: a bare "BS" on a figure post doubts the figure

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
        self.assertEqual(got['when'], STAMP(60)[:19])  # when they wrote, for checking what the site's live map showed then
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


def run_main(a, **env):
    old = comments._agent
    comments._agent = lambda: a
    try:
        with mock.patch.dict(os.environ, env):
            return comments.main()
    finally:
        comments._agent = old


class Likes(unittest.TestCase):
    """Max, 1 Jan 2027: "can you automatically like helpful comments as well?" Other people's replies in a thread count too."""
    def setUp(self):
        patch = mock.patch.object(comments, 'LIKE_GAP', 0)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_recent_comment_and_reply_that_isnt_ours_is_offered(self):
        ig = instagram()
        ig['/m1/comments']['data'][0]['replies'] = {'data': [
            {'id': '300001', 'username': 'cy', 'text': 'Because the wind drops some days.', 'timestamp': STAMP(30)},
            {'id': '300002', 'username': 'wheresmyenergyfrom', 'text': 'Thanks Cy.', 'timestamp': STAMP(20)}]}
        likes = []
        comments.recent_comments(FakeAgent(ig), NOW, likes=likes)
        self.assertEqual([x['id'] for x in likes], ['100001', '300001', '100003'])  # not the old one, and not ours
        self.assertEqual(likes[1]['thread'], [{'by': 'daniel', 'text': 'Why still gas?'}])  # what the reply answers
        self.assertEqual((likes[1]['user'], likes[1]['post'], likes[0]['thread']), ('cy', 'Gas made 17%', []))

    def test_the_chosen_ones_are_liked_and_reported_without_a_message(self):
        a = FakeAgent({})
        a.like_answers = {'like_todo': {'ids': ['300001', '300002']}}
        self.assertEqual(comments.like_round(a, [{'id': str(300000 + i)} for i in range(45)]), 2)
        self.assertEqual([op for op, _ in a.like_ops], ['like_seen', 'like_seen', 'like_todo', 'like_done', 'like_done'])  # 40 at a time
        self.assertEqual(a.liked, ['300001', '300002'])
        self.assertEqual([b for op, b in a.like_ops if op == 'like_done'], [{'id': '300001', 'ok': True}, {'id': '300002', 'ok': True}])
        self.assertEqual(a.sent, [])

    def test_a_key_without_the_like_permission_waits_quietly(self):
        a = FakeAgent({})
        a.like_answers = {'like_todo': {'ids': ['300001', '300002']}}
        a.like_status = lambda cid: (403, {'error': {'message': '(#10) Application does not have permission for this action', 'type': 'OAuthException', 'code': 10}})
        self.assertEqual(comments.like_round(a, []), 0)
        self.assertEqual(a.liked, ['300001'])  # stops at the first refusal
        done = [b for op, b in a.like_ops if op == 'like_done']
        self.assertEqual([(b['id'], b.get('blocked')) for b in done], [('300001', True)])
        self.assertEqual(a.sent, [])

    def test_a_comment_that_cant_be_liked_is_marked_and_the_rest_go_on(self):
        a = FakeAgent({})
        a.like_answers = {'like_todo': {'ids': ['300001', '300002']}}
        a.like_status = lambda cid: (400, {'error': {'message': 'Unsupported post request', 'code': 100}}) if cid == '300001' else (200, {'success': True})
        self.assertEqual(comments.like_round(a, []), 1)
        self.assertEqual([(b['id'], b['ok']) for op, b in a.like_ops if op == 'like_done'], [('300001', False), ('300002', True)])

    def test_two_failures_in_a_row_wait_a_day_instead_of_using_up_the_likes(self):
        a = FakeAgent({})
        a.like_answers = {'like_todo': {'ids': ['300001', '300002', '300003']}}
        a.like_status = lambda cid: (400, {'error': {'message': 'Invalid parameter', 'code': 100}})
        self.assertEqual(comments.like_round(a, []), 0)
        done = [b for op, b in a.like_ops if op == 'like_done']
        self.assertEqual([(b['id'], b.get('ok'), b.get('blocked')) for b in done], [('300001', False, None), ('300002', None, True)])
        self.assertEqual(a.liked, ['300001', '300002'])

    def test_each_run_offers_its_comments_but_not_a_dry_run_or_a_look_back(self):
        a = FakeAgent(instagram())
        run_main(a)
        self.assertEqual([op for op, _ in a.like_ops], ['like_seen', 'like_todo'])
        self.assertEqual([x['id'] for x in a.like_ops[0][1]['items']], ['100001', '100003'])
        for env in ({'DRY_RUN': '1'}, {'BACKFILL': '1'}):
            a = FakeAgent(instagram())
            run_main(a, **env)
            self.assertEqual(a.like_ops, [], env)

    def test_likes_never_stop_the_replies(self):
        a = FakeAgent(instagram())
        a.like_answers = {'like_seen': RuntimeError('relay like_seen: 400 unknown op')}
        self.assertTrue(run_main(a))
        self.assertEqual(a.store['100001']['kind'], 'queued')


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
        self.assertEqual(self.calls, [('comment_queue', {'rules': comments.RULES}), ('like_queue', {}), ('comment_lessons', {})])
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

    def test_what_we_told_the_same_person_on_other_posts_goes_with_their_comment(self):
        out = io.StringIO()
        told = [{'comment': "Wind isn't efficient", 'reply': 'Over its life a turbine makes back the energy used to build it in months.'}]
        items = [{'id': '100001', 'user': 'amy', 'comment': 'Wind never pays back', 'thread': [], 'told': told},
                 {'id': '100002', 'user': 'bo', 'comment': 'Why?', 'thread': []}]
        with self.relay({'comment_queue': {'items': items}}), contextlib.redirect_stdout(out):
            comment_drafts.export()
        got = [json.loads(x[5:]) for x in out.getvalue().splitlines() if x.startswith('ITEM ')]
        self.assertEqual(got[0]['said_to_them_before'], told)
        self.assertNotIn('said_to_them_before', got[1])
        self.assertIn('said_to_them_before', comments.VOICE)  # the rules say what to do with it

    def test_drafting_carries_on_without_lessons_from_an_older_relay(self):
        def fake(op, **b):
            if op == 'comment_lessons':
                raise OSError('HTTP Error 400: unknown op')
            return {'items': [{'id': '1', 'user': 'amy', 'comment': 'Why?'}]}
        out = io.StringIO()
        with mock.patch.object(comment_drafts, 'relay', fake), contextlib.redirect_stdout(out):
            comment_drafts.export()
        self.assertEqual(json.loads([x for x in out.getvalue().splitlines() if x.startswith('RULES')][0][6:]), comments.VOICE)

    def test_comments_we_wont_answer_go_out_to_be_liked_or_left(self):
        out = io.StringIO()
        likes = [{'id': '300001', 'user': 'cy', 'text': 'Because the wind drops some days.', 'post': 'Gas made 17%', 'thread': [{'by': 'amy', 'text': 'Why still gas?'}]}]
        with self.relay({'comment_queue': {'items': []}, 'like_queue': {'likes': likes}}), contextlib.redirect_stdout(out):
            comment_drafts.export()
        lines = out.getvalue().splitlines()
        self.assertEqual([x.split(' ')[0] for x in lines], ['COUNT', 'RULES', 'ITEM'])
        self.assertEqual(lines[0], 'COUNT 1')
        self.assertEqual(json.loads(lines[2][5:]), {'id': 'like:300001', 'like_only': True, 'comment_by': 'cy', 'comment': 'Because the wind drops some days.',
                                                    'post_caption': 'Gas made 17%', 'earlier_in_thread': [{'by': 'amy', 'text': 'Why still gas?'}]})
        for bit in ('like_only', '"like": true', "never treated as a comment that says we're wrong"):
            self.assertIn(bit, comments.VOICE)  # the rules say what to do with them

    def test_likes_go_to_the_relay_but_never_on_a_comment_that_says_we_are_wrong(self):
        drafts = [{'id': 'like:300001', 'reply': '', 'skip': True, 'priority': 3, 'like': True},
                  {'id': 'like:300002', 'skip': True, 'reply': 'A reply by mistake'},  # no like, and no reply goes anywhere
                  {'id': '1', 'reply': 'Fair point.', 'like': True},
                  {'id': '2', 'reply': 'We were right.', 'verdict': 'right', 'check': 'x https://e.org', 'like': True},
                  {'id': '3', 'reply': 'See https://x.y', 'like': True}]  # a problem: fixed and sent again, like and all
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}, 'like_decide': {'saved': True, 'state': 'like'}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take(drafts)
        self.assertEqual([(op, b.get('id'), b.get('like')) for op, b in self.calls],
                         [('like_decide', '300001', True), ('like_decide', '300002', False), ('comment_draft', '1', None), ('like_decide', '1', True), ('comment_draft', '2', None)])

    def test_an_older_relay_without_likes_still_takes_the_drafts(self):
        def fake(op, **b):
            if op.startswith('like_'):
                raise OSError('HTTP Error 400: unknown op')
            return {'items': [{'id': '1', 'user': 'amy', 'comment': 'Why?'}], 'saved': True}
        out = io.StringIO()
        with mock.patch.object(comment_drafts, 'relay', fake), contextlib.redirect_stdout(out):
            comment_drafts.export()
            comment_drafts.take([{'id': '1', 'reply': 'Fair point.', 'like': True}, {'id': 'like:2', 'like': True}])
        text = out.getvalue()
        for bit in ('COUNT 1', 'SAVED 1', 'NOTE like not saved 1', 'NOTE like not saved 2'):
            self.assertIn(bit, text)

    def test_most_replies_in_a_round_must_be_short(self):
        # Max, 1 Jan 2027: "the shorter the better, as that's what a human with lots to reply to would do"
        long, short = 'x' * 150, 'Yes, 7% on Thursday.'
        drafts = [{'id': '1', 'reply': long + 'a'}, {'id': '2', 'reply': long}, {'id': '3', 'reply': long + 'bb'}, {'id': '4', 'reply': short},
                  {'id': '5', 'skip': True}, {'id': 'like:6', 'like': True}]
        out = io.StringIO()
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}, 'like_decide': {'saved': True, 'state': 'like'}}), contextlib.redirect_stdout(out):
            comment_drafts.take(drafts)
        self.assertEqual(sorted(b['id'] for op, b in self.calls if op == 'comment_draft'), ['1', '2', '4', '5'])  # two of four may be long
        self.assertIn('PROBLEM 3 most replies in a round must be under 100 characters', out.getvalue())
        self.calls.clear()
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take([{'id': '3', 'reply': long}])  # a fix sent back on its own goes through
        self.assertEqual([b['id'] for op, b in self.calls], ['3'])

    def test_long_replies_for_genuine_questions_and_wrong_claims_are_kept_first(self):
        # Max, 1 Jan 2027: a longer reply is fine "if it's someone being genuine", "or if someone's arguing and has something wrong"
        long = 'x' * 150
        drafts = [{'id': '1', 'reply': 'x' * 120}, {'id': '2', 'reply': long, 'long': True}, {'id': '3', 'reply': long + 'a', 'long': True},
                  {'id': '4', 'reply': 'Yes.'}, {'id': '5', 'reply': 'Fair point.'}, {'id': '6', 'reply': long + 'aa', 'long': True}]
        out = io.StringIO()
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}}), contextlib.redirect_stdout(out):
            comment_drafts.take(drafts)
        self.assertEqual(sorted(b['id'] for op, b in self.calls if op == 'comment_draft'), ['2', '3', '4', '5', '6'])  # half of six may be long
        self.assertIn('PROBLEM 1 most replies in a round', out.getvalue())  # the unmarked one goes back, though it is the shortest of the long ones
        self.calls.clear()
        drafts = drafts[1:3] + drafts[5:] + [{'id': '7', 'reply': 'Yes, 7% on Thursday.'}]
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take(drafts)  # even marked long, three of four is too many: the longest goes back
        self.assertEqual(sorted(b['id'] for op, b in self.calls if op == 'comment_draft'), ['2', '3', '7'])

    def test_the_owners_long_replies_teach_tone_not_length(self):
        text = comment_drafts.lessons_text({'untouched': [{'user': 'bo', 'comment': 'Storage?', 'drafted': 'Some, yes.', 'posted': 'Some, yes.'}]})
        self.assertIn('not its length', text)

    def test_import_saves_good_drafts_and_leaves_bad_ones_queued(self):
        drafts = [{'id': '1', 'reply': 'Fair point.'}, {'id': '2', 'reply': 'See https://x.y'}, {'id': '3', 'skip': True}, {'id': '4', 'reply': ''}]
        with self.relay({'comment_draft': {'saved': True, 'fresh': True}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take(drafts)
        self.assertEqual([(op, b.get('id')) for op, b in self.calls], [('comment_draft', '1'), ('comment_draft', '3'), ('comment_digest', None)])

    def test_redone_drafts_send_no_telegram(self):
        with self.relay({'comment_draft': {'saved': True, 'fresh': False}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take([{'id': '1', 'reply': 'Fair point.'}])
        self.assertEqual([op for op, _ in self.calls], ['comment_draft'])

    def test_a_comment_that_says_we_are_wrong_comes_with_the_days_grid_figures(self):
        # Max, 27 Dec 2026: "double check everything then once you are certain of the answer give a response back"
        mixes = {'2026-12-24': {'Britain': {'renewable': 66.4}, 'East Midlands': {'renewable': 77.4}}}
        items = [{'id': '1', 'user': 'martin', 'comment': '@wheresmyenergyfrom 66% shows east mids on the map', 'posted': '2026-12-24', 'when': '2026-12-27T19:02:11'},
                 {'id': '2', 'user': 'amy', 'comment': 'Great news!', 'posted': '2026-12-24'}]
        out = io.StringIO()
        with self.relay({'comment_queue': {'items': items}}), mock.patch.object(comment_drafts, 'day_mix', mixes.get), contextlib.redirect_stdout(out):
            comment_drafts.export()
        lines = out.getvalue().splitlines()
        self.assertEqual([x.split(' ')[0] for x in lines], ['COUNT', 'RULES', 'GRID', 'ITEM', 'ITEM'])
        self.assertEqual(json.loads(lines[2][5:]), {'day': '2026-12-24', 'mix': mixes['2026-12-24']})
        flagged, plain = json.loads(lines[3][5:]), json.loads(lines[4][5:])
        self.assertEqual((flagged['may_say_we_are_wrong'], flagged['grid_days'], flagged['commented_at']), (True, ['2026-12-24'], '2026-12-27T19:02:11Z'))  # the 23rd's figures didn't come
        self.assertNotIn('may_say_we_are_wrong', plain)
        self.assertNotIn('grid_days', plain)

    def test_the_days_figures_are_worked_out_as_the_posts_do(self):
        def row(at, wind, gas):
            return {'from': at, 'regions': [{'regionid': 18, 'shortname': 'GB', 'generationmix': [{'fuel': 'wind', 'perc': wind}, {'fuel': 'gas', 'perc': gas}, {'fuel': 'biomass', 'perc': 100 - wind - gas}]},
                                            {'regionid': 8, 'shortname': 'West Midlands', 'generationmix': [{'fuel': 'wind', 'perc': 80}, {'fuel': 'nuclear', 'perc': 20}]}]}
        rows = [row('2026-12-23T23:30Z', 0, 100), row('2026-12-24T00:00Z', 60, 30), row('2026-12-24T23:30Z', 70, 20)]  # the first is the day before
        comment_drafts.day_mix.cache_clear()
        with mock.patch.object(comment_drafts.news, '_pull', lambda span: rows):
            got = comment_drafts.day_mix('2026-12-24')
        comment_drafts.day_mix.cache_clear()
        self.assertEqual(list(got), ['Britain', 'West Midlands'])
        self.assertEqual(got['Britain'], {'renewable': 75.0, 'wind': 65.0, 'gas': 25.0, 'biomass': 10.0})
        self.assertEqual(got['West Midlands']['renewable'], 80.0)

    def test_a_checked_reply_goes_to_the_page_with_what_was_checked(self):
        drafts = [{'id': '1', 'reply': 'The 66% is Britain as a whole. The East Midlands was 77% renewable that day.', 'priority': 2,
                   'verdict': 'right', 'check': 'Britain 66.4%, East Midlands 77.4% on 24 Dec:\n https://example.org/a'},
                  {'id': '2', 'reply': '', 'verdict': 'unsure', 'check': 'No source for the 0% claim found.'}]
        with self.relay({'comment_draft': {'saved': True, 'fresh': True}}), contextlib.redirect_stdout(io.StringIO()):
            comment_drafts.take(drafts)
        sent = [b for op, b in self.calls if op == 'comment_draft']
        self.assertEqual([(b['verdict'], b['priority'], b['reply'][:8]) for b in sent], [('right', 1, 'The 66% '), ('unsure', 1, '')])
        self.assertEqual(sent[0]['check'], 'Britain 66.4%, East Midlands 77.4% on 24 Dec: https://example.org/a')

    def test_no_reply_to_a_comment_that_says_we_are_wrong_without_a_check(self):
        bad = [{'id': '1', 'reply': 'We were right.', 'verdict': 'right'},  # no check
               {'id': '2', 'skip': True, 'verdict': 'wrong', 'check': 'x'},  # never skipped
               {'id': '3', 'reply': 'Probably right.', 'verdict': 'unsure', 'check': 'x'},  # unsure means no reply yet
               {'id': '4', 'reply': 'We were right.', 'verdict': 'correct', 'check': 'x'},
               {'id': '5', 'reply': '', 'verdict': 'right', 'check': 'x'}]
        out = io.StringIO()
        with self.relay({}), contextlib.redirect_stdout(out):
            comment_drafts.take(bad)
        self.assertEqual(self.calls, [])
        self.assertEqual([x.split(' ')[1] for x in out.getvalue().splitlines() if x.startswith('PROBLEM')], ['1', '2', '3', '4', '5'])

    def test_the_dispute_hint(self):
        for text in ('😂 every bit a lie', 'Lmao, tell the whole story', '66% shows east mids on the map', 'Pronounced Murray btw',
                     'If wind supplies 10% but you turn everything else off', "Correction: Britain didn't switch anything off",
                     'Utter bullcrap', 'Total and utter BS.', 'What a load of B.S.', 'Codswallop'):
            self.assertTrue(comments.DISPUTE.search(text), text)
        for text in ('Great news!', 'Insanity', 'Why do we need more cables?', 'Need battery storage!!', 'Mcintosh here, love it'):
            self.assertFalse(comments.DISPUTE.search(text), text)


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
