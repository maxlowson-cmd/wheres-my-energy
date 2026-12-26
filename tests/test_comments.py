"""social/comments.py with a made-up Instagram and relay: which comments get drafts, and what a draft may not say."""
import json, os, pathlib, sys, time, types, unittest
from unittest import mock

os.environ.setdefault('SOCIAL_KEY', 'test')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import comments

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
        if op == 'comment_waiting':
            return {'ids': [k for k, m in self.store.items() if m.get('reply')]}
        if op == 'spend_today':
            return {'usd': getattr(self, 'usd', 0)}
        if op == 'comment_done':
            self.sent.append((op, b))
            return {'hidden': self.store.get(b['id'], {}).get('tg', False)}
        self.sent.append((op, b))
        return {}
    relay_soft = relay
    short = staticmethod(lambda t, n: t[:n])
    spent = staticmethod(lambda kind, response: response)


def ask(text):
    return text, []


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

    def run_main(self, a, draft):
        old = comments._agent, comments.draft
        comments._agent, comments.draft = (lambda: a), draft
        try:
            return comments.main()
        finally:
            comments._agent, comments.draft = old

    def test_draft_goes_for_approval_then_posts_on_tap(self):
        a = FakeAgent(instagram())
        self.run_main(a, lambda c: ask('Fair point, Daniel.'))
        self.assertEqual(a.store['100001']['reply'], 'Fair point, Daniel.')
        self.assertEqual(a.posted, [])
        self.run_main(a, lambda c: self.fail('drafted twice'))  # seen: no second draft
        os.environ['REPLY_TO'] = '100001'
        try:
            self.run_main(a, None)
        finally:
            del os.environ['REPLY_TO']
        self.assertEqual(a.posted, [('/100001/replies', 'Fair point, Daniel.')])
        self.assertIn(('comment_done', {'id': '100001', 'kind': 'approved'}), a.sent)  # its draft leaves Telegram
        self.assertEqual([x for op, x in a.sent if op == 'telegram'], [])  # a reply that posts sends no message

    def test_hidden_draft_needs_no_replied_message(self):
        a = FakeAgent(instagram())
        a.store['100001'] = {'user': 'daniel', 'reply': 'Fair point.', 'tg': 42}
        os.environ['REPLY_TO'] = '100001'
        try:
            self.run_main(a, None)
        finally:
            del os.environ['REPLY_TO']
        self.assertEqual([op for op, _ in a.sent], ['comment_done'])

    def test_only_a_failed_reply_sends_a_message(self):
        a = FakeAgent(instagram())
        a.graph = lambda path, method='GET', **p: (400, {'error': 'no'}) if method == 'POST' else (200, {})
        a.store['100001'] = {'user': 'daniel', 'reply': 'Fair point.'}
        os.environ['REPLY_TO'] = '100001'
        try:
            self.run_main(a, None)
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
        self.run_main(a, lambda c: ask('Nice.'))
        os.environ['REPLY_TO'] = '200002'
        try:
            self.run_main(a, None)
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

    def test_redraft(self):
        a = FakeAgent(instagram())
        self.run_main(a, lambda c: ask('Long old draft.'))
        os.environ['REDRAFT'] = '100001'
        try:
            self.run_main(a, lambda c: ask('Short new one?'))
        finally:
            del os.environ['REDRAFT']
        self.assertEqual(a.store['100001']['reply'], 'Short new one?')
        self.assertEqual([c['id'] for c in comments.recent_comments(FakeAgent(instagram()), NOW, {'100002'})], ['100001', '100002'])  # an old one on request

    def test_failed_draft_telegrams_once(self):
        a = FakeAgent(instagram())
        def broken(c):
            raise RuntimeError('key rejected')
        self.run_main(a, broken)
        self.run_main(a, broken)  # within the hour: not retried
        a.store['100001']['made'] = (NOW - 7200) * 1000
        self.run_main(a, broken)  # retried, but no second Telegram
        self.assertEqual(sum(op == 'telegram' for op, _ in a.sent), 1)


    def test_no_credit_sends_one_telegram_and_keeps_the_comments(self):  # 25 Dec: out of credit, a dozen comments sent a dozen Telegrams
        data = instagram()
        data['/m1/comments']['data'].append({'id': '100005', 'text': 'Give Scotland free electricity?', 'username': 'toiler', 'timestamp': STAMP(7200), 'like_count': 9})
        a = FakeAgent(data)
        tried = []
        def broke(c):
            tried.append(c['id'])
            raise RuntimeError('400 Your credit balance is too low to access the Anthropic API.')
        self.run_main(a, broke)
        tg = [b for op, b in a.sent if op == 'telegram']
        self.assertEqual(len(tg), 1)
        self.assertEqual(tg[0].get('once'), 'claude-down')  # the relay sends it at most every 6 hours
        self.assertIn('credit', tg[0]['text'])
        self.assertEqual(tried, ['100005'])  # the rest aren't tried while Claude is down
        a.store['100005']['made'] = (NOW - 7200) * 1000
        self.run_main(a, lambda c: ask('Fair point?'))  # credit back: both drafted, none dropped
        self.assertEqual((a.store['100005']['reply'], a.store['100001']['reply']), ('Fair point?', 'Fair point?'))


    def test_most_liked_drafted_first(self):  # 23 Dec: the top comment, with 9 likes, waited behind 25 newer ones
        data = instagram()
        data['/m1/comments']['data'].append({'id': '100005', 'text': 'Give Scotland free electricity?', 'username': 'toiler', 'timestamp': STAMP(7200), 'like_count': 9})
        order = []
        self.run_main(FakeAgent(data), lambda c: order.append(c['id']) or ask('Fair point?'))
        self.assertEqual(order, ['100005', '100001'])

    def test_drafts_share_one_claude_sign_in(self):  # 23 Dec: each draft made its own client and signed in again, and Claude refused 5 of 6
        data = instagram()
        data['/m1/comments']['data'].append({'id': '100005', 'text': 'Why so long?', 'username': 'alex', 'timestamp': STAMP(120)})
        a = FakeAgent(data)
        answer = types.SimpleNamespace(stop_reason='end_turn', content=[types.SimpleNamespace(type='text', text=json.dumps({'skip': False, 'reply': 'Cables take years to approve?', 'sources': []}))])
        client = types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **k: answer)))
        a.claude = lambda: client
        old = comments._agent
        comments._agent = lambda: a
        try:
            with mock.patch.dict(sys.modules, {'anthropic': None}):  # a client of the draft's own would fail here
                comments.main()
        finally:
            comments._agent = old
        self.assertEqual([b['reply'] for op, b in a.sent if op == 'comment_ready'], ['Cables take years to approve?'] * 2)


    def test_dry_run_sends_nothing(self):  # 23 Dec: a test run that couldn't sign in Telegrammed "Couldn't draft a reply" for six real comments
        a = FakeAgent(instagram())
        def broken(c):
            raise RuntimeError('sign-in refused')
        os.environ['DRY_RUN'] = '1'
        try:
            self.run_main(a, broken)
            self.run_main(a, lambda c: None)  # skipped
            self.run_main(a, lambda c: ask('Fine?'))
        finally:
            del os.environ['DRY_RUN']
        self.assertEqual((a.sent, a.store), ([], {}))


    def test_one_review_telegram_per_batch_with_the_thread(self):
        data = instagram()
        data['/m1/comments']['data'].append({'id': '100005', 'text': 'Immigration is the real problem', 'username': 'alex', 'timestamp': STAMP(120), 'like_count': 3})
        a = FakeAgent(data)
        self.run_main(a, lambda c: ask('Fair point.'))
        self.assertEqual(a.posted, [])  # nothing posts without a tick
        self.assertEqual([op for op, _ in a.sent].count('comment_digest'), 1)
        self.assertEqual(a.store['100005']['likes'], 3)
        self.assertEqual(a.store['100005']['post'], 'Gas made 17%')
        self.run_main(a, lambda c: self.fail('drafted twice'))
        self.assertEqual([op for op, _ in a.sent].count('comment_digest'), 1)  # no new drafts, no new Telegram

    def test_redraft_follows_the_owners_note(self):
        a = FakeAgent(instagram())
        self.run_main(a, lambda c: ask('Too long a first go.'))
        a.store['100001']['note'] = 'shorter, and mention batteries'
        seen = []
        os.environ['REDRAFT'] = '100001'
        try:
            self.run_main(a, lambda c: seen.append((c['owner_note'], c['last_draft'])) or ask('Batteries help.'))
        finally:
            del os.environ['REDRAFT']
        self.assertEqual(seen, [('shorter, and mention batteries', 'Too long a first go.')])
        self.assertEqual(a.store['100001']['reply'], 'Batteries help.')
        self.assertEqual([op for op, _ in a.sent].count('comment_digest'), 1)  # the page asked for it: no second Telegram

    def test_look_back_drafts_old_waiting_and_greys_answered(self):
        data = instagram()
        data['/m1/comments']['data'][2]['replies'] = {'data': [{'username': 'wheresmyenergyfrom', 'text': 'Thanks Bob.', 'timestamp': STAMP(30)}]}
        a = FakeAgent(data)
        drafted = []
        os.environ['BACKFILL'] = '1'
        try:
            self.run_main(a, lambda c: drafted.append(c['id']) or ask('Late but true.'))
        finally:
            del os.environ['BACKFILL']
        self.assertEqual(sorted(drafted), ['100001', '100002'])  # the 5-day-old one too
        self.assertEqual(a.store['100003']['kind'], 'answered')
        self.assertEqual([t['by'] for t in a.store['100003']['thread']], ['bob', 'wheresmyenergyfrom'])
        self.assertEqual(a.posted, [])

    def test_daily_limit_leaves_comments_for_tomorrow(self):  # 26 Dec: replies emptied the account in two days
        a = FakeAgent(instagram())
        a.usd = comments.DAILY_LIMIT
        self.run_main(a, lambda c: self.fail('drafted past the limit'))
        self.assertEqual(a.store, {})  # unseen, so it is drafted tomorrow
        os.environ['REDRAFT'] = '100001'
        try:  # the owner asked for this one on the review page
            self.run_main(a, lambda c: ask('Asked for.'))
        finally:
            del os.environ['REDRAFT']
        self.assertEqual(a.store['100001']['reply'], 'Asked for.')

    def test_a_long_draft_is_fixed_without_searching_again(self):
        said = lambda **k: types.SimpleNamespace(stop_reason='end_turn', content=[types.SimpleNamespace(type='text', text=json.dumps(k))])
        calls = []
        def create(**k):
            calls.append(k)
            return said(skip=False, reply='x' * 400, sources=[]) if len(calls) == 1 else said(reply='Short now.')
        client = types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=create)))
        old, a = comments._agent, FakeAgent({})
        comments._agent = lambda: a
        try:
            self.assertEqual(comments.draft({'media': {}, 'username': 'amy', 'text': 'Why?'}, client), ('Short now.', []))
        finally:
            comments._agent = old
        self.assertEqual(['tools' in k for k in calls], [True, False])

    def test_morning_redrafts_waiting_with_the_newest_rules_and_always_sends_the_link(self):
        a = FakeAgent(instagram())
        a.store['100001'] = {'id': '100001', 'reply': 'Old wording.', 'note': 'mention batteries', 'made': 0}
        seen = []
        os.environ['MORNING'] = '1'
        try:
            self.run_main(a, lambda c: seen.append((c['id'], c.get('owner_note'), c.get('last_draft'))) or ask('New wording.'))
        finally:
            del os.environ['MORNING']
        self.assertIn(('100001', 'mention batteries', 'Old wording.'), seen)  # drafted again although seen, keeping the note
        self.assertEqual(a.store['100001']['reply'], 'New wording.')
        self.assertIn(('comment_digest', {'morning': True}), a.sent)
        os.environ['MORNING'] = '1'
        try:  # nothing waiting and nothing new: the morning link still goes
            b = FakeAgent({'/1/media': {'data': []}})
            self.run_main(b, lambda c: ask('x'))
        finally:
            del os.environ['MORNING']
        self.assertIn(('comment_digest', {'morning': True}), b.sent)

if __name__ == '__main__':
    unittest.main()
