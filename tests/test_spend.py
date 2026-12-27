"""Claude spend: the cost of one answer, that counting never stops a job, the morning Telegram's breakdown, and answers written on
Max's own Claude plan instead of paid API credit."""
import json, os, pathlib, sys, types, unittest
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


def code_says(found, **out):
    """A stand-in for running Claude Code: keeps what it was asked, answers with out as its JSON result."""
    def run(cmd, **kw):
        found.update(cmd=cmd, **kw)
        return types.SimpleNamespace(returncode=0, stdout=json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '', **out}), stderr='')
    return run


class OnThePlan(unittest.TestCase):  # Max, 27 Dec 2026: "Can you not push them through GitHub so it comes from my prepaid for credits?"
    def test_claude_code_answers_with_no_tools_and_no_api(self):
        found = {}
        with mock.patch.object(agent, 'SUBSCRIPTION', True), mock.patch('subprocess.run', code_says(found, structured_output={'headline': 'Wind won the day'})), \
                mock.patch.object(agent, 'claude', side_effect=AssertionError('no paid API call on the plan')):
            r = agent.ask_claude('reels', 'system words', [{'role': 'user', 'content': 'the brief'}], {'type': 'object'}, 'low', 2000)
        self.assertEqual((r.stop_reason, json.loads(r.content[0].text)), ('end_turn', {'headline': 'Wind won the day'}))
        cmd = found['cmd']
        self.assertEqual(cmd[:2], ['claude', '-p'])
        self.assertNotIn('--bare', cmd, 'bare mode never reads the plan token')
        self.assertEqual(cmd[cmd.index('--tools') + 1], '', 'it only reads the brief')
        self.assertEqual(cmd[cmd.index('--system-prompt') + 1], 'system words')
        self.assertEqual(json.loads(cmd[cmd.index('--json-schema') + 1]), {'type': 'object'})
        self.assertEqual(found['input'], 'the brief')
        self.assertNotEqual(pathlib.Path(found['cwd']).resolve(), ROOT, "run outside the repo, so no CLAUDE.md is read")

    def test_a_rewrite_carries_the_earlier_answer(self):
        found = {}
        messages = [{'role': 'user', 'content': 'the brief'}, {'role': 'assistant', 'content': '{"hook": "x"}'}, {'role': 'user', 'content': 'Please fix the hook.'}]
        with mock.patch.object(agent, 'SUBSCRIPTION', True), mock.patch('subprocess.run', code_says(found, structured_output={'hook': 'y'})):
            agent.ask_claude('posts', 's', messages, {}, 'medium', 16000)
        self.assertEqual(found['input'], '[Request]\nthe brief\n\n[Your earlier answer]\n{"hook": "x"}\n\n[Request]\nPlease fix the hook.')

    def test_a_refusal_or_a_failed_sign_in(self):
        with mock.patch.object(agent, 'SUBSCRIPTION', True):
            with mock.patch('subprocess.run', code_says({}, result='No.')):
                self.assertEqual(agent.ask_claude('posts', 's', [{'role': 'user', 'content': 'b'}], {}, 'low', 10).stop_reason, 'refusal')
            with mock.patch('subprocess.run', code_says({}, is_error=True, result='Invalid bearer token')), self.assertRaises(RuntimeError):
                agent.ask_claude('posts', 's', [{'role': 'user', 'content': 'b'}], {}, 'low', 10)

    def test_without_the_token_it_is_the_api_as_before(self):
        with mock.patch.object(agent, 'SUBSCRIPTION', False), mock.patch('subprocess.run', side_effect=AssertionError('no Claude Code without the token')), \
                mock.patch.object(agent, 'claude', side_effect=RuntimeError('400 Your credit balance is too low')):
            self.assertEqual(agent.reel_headline({'caption': 'x.', 'voice': [(0, 'A year of power. Watch.')], 'title': "Britain's power, month by month"}), "Britain's power, month by month")


if __name__ == '__main__':
    unittest.main()
