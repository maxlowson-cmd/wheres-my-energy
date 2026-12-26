"""Claude spend: the cost of one answer, that counting never stops a job, and the morning Telegram's breakdown."""
import os, pathlib, sys, types, unittest
from unittest import mock

os.environ.setdefault('SOCIAL_KEY', 'test')
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'social'), str(ROOT / 'tools')]
import agent, numbers_ping


def answer(model='claude-opus-5-5', searches=0, **tokens):
    return types.SimpleNamespace(model=model, usage=types.SimpleNamespace(**tokens, server_tool_use=types.SimpleNamespace(web_search_requests=searches)))


class Spend(unittest.TestCase):
    def test_cost_of_an_answer(self):
        self.assertAlmostEqual(agent.claude_cost(answer(input_tokens=10000, output_tokens=1000, searches=2)), 0.04 + 0.02 + 0.02)
        self.assertIsNone(agent.claude_cost(types.SimpleNamespace()))

    def test_counting_never_stops_the_job(self):
        a = answer(input_tokens=1000, output_tokens=100)
        with mock.patch.object(agent, 'relay', side_effect=RuntimeError('down')):
            self.assertIs(agent.spent('posts', a), a)
        with mock.patch.object(agent, 'relay') as relay:
            agent.spent('posts', a)
            relay.assert_called_once_with('spend', kind='posts', micros=6000)
            agent.spent('posts', types.SimpleNamespace())  # no counts: nothing to save
            relay.assert_called_once()

    def test_telegram_breakdown(self):
        rows = [{'table': 'summary', 'followers': 442}] + [{'table': 'daily', 'day': f'2026-12-{d}', 'followers': 430, 'visits': 1, 'searches': 2} for d in range(18, 27)]
        self.assertNotIn('Claude', numbers_ping.numbers_line(rows))
        rows += [{'table': 'spend', 'day': '2026-12-25', 'kind': 'posts', 'usd': 0.2}, {'table': 'spend', 'day': '2026-12-25', 'kind': 'replies', 'usd': 1.04}, {'table': 'spend', 'day': '2026-12-26', 'kind': 'replies', 'usd': 9}]
        self.assertTrue(numbers_ping.numbers_line(rows).endswith('last 7 days · Claude $1.24 yesterday (comment replies $1.04, posts $0.20)'))


if __name__ == '__main__':
    unittest.main()
