"""social/trials.py with a made-up Instagram and relay: which Reels Max hears about when a trial passes 500 views."""
import contextlib, io, os, pathlib, sys, time, unittest

os.environ.setdefault('SOCIAL_KEY', 'test')
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import trials

NOW = time.time()


def reel(media_id, views, ago_days=1, type_='reel|story|subj:regions|slot:pm', posted=None):
    return {'media_id': media_id, 'type': type_, 'caption': f'Reel {media_id}\nmore words', 'posted': (posted or NOW - ago_days * 86400) * 1000, 'views': views}


class FakeAgent:
    def __init__(self, history, refuse=()):
        self.history, self.refuse, self.sent, self.asked = history, set(refuse), [], []

    def graph(self, path, method='GET', **p):
        media_id = path.strip('/').split('/')[0]
        self.asked.append(media_id)
        if media_id in self.refuse:
            return 400, {'error': {'message': 'no insights'}}
        if path.endswith('/insights'):
            views = next(r['views'] for r in self.history if r['media_id'] == media_id)
            return 200, {'data': [{'name': 'views', 'values': [{'value': views}]}]}
        return 200, {'permalink': f'https://www.instagram.com/reel/{media_id}/'}

    def relay(self, op, **b):
        if op == 'history':
            return {'posts': self.history}
        self.sent.append((op, b))
        return {'sent': len(b.get('reels', []))}

    short = staticmethod(lambda t, n: t[:n])


def run(a, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = trials.check(a, a.relay('history')['posts'], now=NOW, **kw)
    return got, out.getvalue()


class TrialReels(unittest.TestCase):
    def test_a_trial_past_500_views_goes_to_the_relay_with_its_link(self):
        a = FakeAgent([reel('1001', 1436), reel('1002', 499)])
        got, _ = run(a)
        self.assertEqual(a.sent, [('trial_views', {'reels': [{'id': '1001', 'link': 'https://www.instagram.com/reel/1001/', 'title': 'Reel 1001', 'views': 1436}], 'min': 500})])
        self.assertEqual([r['id'] for r in got], ['1001'])

    def test_only_this_weeks_trial_reels_are_checked(self):
        a = FakeAgent([
            reel('2001', 900, type_='reel|story|subj:regions|story:freepower|trial:0'),  # a follow-up went to everyone
            reel('2002', 900, type_='picture|album|subj:batteries'),  # not a Reel
            reel('2003', 900, ago_days=8),  # had its week
            reel('2004', 900, posted=trials.SINCE - 3600),  # before Instagram took trials: it went to everyone
            reel('2005', 900),
        ])
        run(a)
        self.assertEqual(set(a.asked), {'2005'})
        self.assertEqual([r['id'] for r in a.sent[0][1]['reels']], ['2005'])

    def test_nothing_to_tell_sends_nothing(self):
        a = FakeAgent([reel('3001', 120)])
        self.assertEqual(run(a)[0], [])
        self.assertEqual(a.sent, [])

    def test_a_reel_instagram_wont_count_is_skipped(self):
        a = FakeAgent([reel('4001', 800), reel('4002', 800)], refuse={'4001'})
        run(a)
        self.assertEqual([r['id'] for r in a.sent[0][1]['reels']], ['4002'])

    def test_a_dry_run_tells_nobody(self):
        a = FakeAgent([reel('5001', 2000)])
        got, _ = run(a, dry=True)
        self.assertEqual((len(got), a.sent), (1, []))

    def test_the_public_log_shows_no_view_counts(self):
        a = FakeAgent([reel('6001', 4321), reel('6002', 765)])
        _, log = run(a)
        self.assertNotIn('4321', log)
        self.assertNotIn('765', log)
        self.assertEqual(log.strip(), '2 trial reels checked')

    def test_a_dry_run_shows_what_might_change_on_a_share_without_counts(self):  # Max, 29 Dec: a Story when he shares one
        a = FakeAgent([reel('7001', 4321)])
        a.on_profile = lambda: {'7001'}
        _, log = run(a, dry=True)
        self.assertIn('| listed True |', log)
        self.assertNotIn('4321', log)


if __name__ == '__main__':
    unittest.main()
