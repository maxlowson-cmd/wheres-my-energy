"""Catch-up after a fix (Max, 15 Dec 2026): post the one failed post again, never two, never near the next post."""
import datetime as dt, os, pathlib, sys, unittest
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'social'))
os.environ.setdefault('SOCIAL_KEY', 'test-key')
import agent, catchup

UK = ZoneInfo('Europe/London')


def run(h, m, ok=False):
    t = dt.datetime(2026, 12, 15, h, m, tzinfo=UK).astimezone(dt.timezone.utc)
    return {'event': 'workflow_dispatch', 'conclusion': 'success' if ok else 'failure', 'created_at': t.strftime('%Y-%m-%dT%H:%M:%SZ')}


def at(h, m):
    return dt.datetime(2026, 12, 15, h, m, tzinfo=UK)


class Decide(unittest.TestCase):
    def test_one_failure_is_posted_again(self):
        self.assertEqual(catchup.decide([run(12, 15), run(8, 15, ok=True)], [], at(14, 0))[0], 'noon')

    def test_two_failures_are_left_alone(self):
        self.assertIsNone(catchup.decide([run(12, 15), run(8, 15)], [], at(14, 0))[0])

    def test_not_within_an_hour_of_the_next_post(self):
        self.assertIsNone(catchup.decide([run(12, 15)], [], at(19, 30))[0])

    def test_not_when_the_slot_already_has_a_post(self):
        post = {'day': '2026-12-15', 'type': 'reel|news|slot:noon', 'posted': int(at(13, 0).timestamp() * 1000)}
        self.assertIsNone(catchup.decide([run(12, 15)], [post], at(14, 0))[0])

    def test_late_catch_up_keeps_its_slot(self):  # a noon Reel posted at 18:30 doesn't use up the evening slot
        post = {'type': 'reel|news|slot:noon', 'posted': int(at(18, 30).timestamp() * 1000)}
        self.assertEqual(agent.posted_slot(post), 'noon')
        self.assertEqual(agent.posted_slot({'type': 'reel|news', 'posted': post['posted']}), 'pm')

    def test_yesterdays_failure_is_ignored(self):
        old = run(20, 15)
        old['created_at'] = '2026-12-14T20:15:00Z'
        self.assertIsNone(catchup.decide([old], [], at(9, 30))[0])


if __name__ == '__main__':
    unittest.main()
