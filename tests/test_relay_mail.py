"""Email from the site's own address (Max, 27 Dec 2026: not from their personal email, and only "after a check").

The relay sends one approved email at a time from the site's address, never the same one twice, and keeps the replies that
Resend's receiving reports, fetching each from Resend itself so a made-up webhook can't plant one. Runs worker/worker.js
under Node with a stand-in database and stand-ins for Resend and Telegram; the Mail workflow's own script is tested too.

Run: python -m unittest tests.test_relay_mail -v
"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which('node')
sys.path.insert(0, str(ROOT / 'tools'))

HARNESS = r"""
const worker = (await import(process.argv[2])).default;
const rows = [], limits = new Map(), calls = [], telegrams = [];
const one = (r) => r || null;
const DB = { prepare: (sql) => ({ run: async () => ({}), bind: (...a) => ({
  run: async () => {
    if (/^INSERT OR REPLACE INTO mail/.test(sql)) { const i = rows.findIndex((r) => r.id === a[0]); const row = { id: a[0], at: a[1], dir: a[2], peer: a[3], subject: a[4], body: a[5], data: a[6] }; if (i >= 0) rows[i] = row; else rows.push(row); }
    return {};
  },
  first: async () => {
    if (/json_extract\(data, '\$\.key'\)/.test(sql)) return one(rows.find((r) => r.dir === 'out' && JSON.parse(r.data).key === a[0]));
    if (/COUNT\(\*\) AS n FROM mail/.test(sql)) return { n: rows.filter((r) => r.dir === 'out' && r.at >= a[0]).length };
    if (/^SELECT id FROM mail WHERE id = \?1/.test(sql)) return one(rows.find((r) => r.id === a[0]));
    if (/^INSERT OR IGNORE INTO mail/.test(sql)) { if (rows.some((r) => r.id === a[0])) return null; rows.push({ id: a[0], at: a[1], dir: a[2], peer: a[3], subject: a[4], body: a[5], data: a[6] }); return { id: a[0] }; }
    if (/^INSERT INTO limits/.test(sql)) { const k = `${a[0]}|${a[1] ?? 0}`; limits.set(k, (limits.get(k) || 0) + 1); return { n: limits.get(k) }; }
    throw new Error('unexpected first: ' + sql);
  },
  all: async () => {
    if (/FROM mail WHERE at >= \?1 ORDER BY at DESC/.test(sql)) return { results: rows.filter((r) => r.at >= a[0]).sort((x, y) => y.at - x.at) };
    throw new Error('unexpected all: ' + sql);
  },
}) }) };
const RECEIVED = {
  '11111111-1111-4111-8111-111111111111': { status: 200, body: { from: 'Press Office <press@example.com>', to: ['hello@wheresmyenergyfrom.co.uk'], subject: 'Re: Hinkley photos', text: 'Yes, go ahead.', message_id: '<abc@example.com>', attachments: [{ filename: 'hpc.jpg' }] } },
  '22222222-2222-4222-8222-222222222222': { status: 200, body: { from: 'x@example.org', subject: 'Html only', text: null, html: '<p>Hello &amp; thanks</p><script>bad()</script><p>Second</p>' } },
  '33333333-3333-4333-8333-333333333333': { status: 403, body: { message: 'restricted' } },
};
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.startsWith('https://api.telegram.org/')) { telegrams.push(JSON.parse(init.body).text); return new Response('{}'); }
  calls.push({ url, method: init.method || 'GET', headers: init.headers || {}, body: init.body ? JSON.parse(init.body) : null });
  if (url === 'https://api.resend.com/emails') return new Response(JSON.stringify({ id: `sent-${calls.length}` }), { status: 200 });
  if (url === 'https://api.resend.com/domains') return init.headers.Authorization === 'Bearer re_send_only'
    ? new Response('{"name":"restricted_api_key"}', { status: 401 })
    : new Response(JSON.stringify({ data: [{ name: 'mail.wheresmyenergyfrom.co.uk', status: 'verified', capabilities: { sending: 'enabled', receiving: 'enabled' } }, { name: 'wheresmyenergyfrom.co.uk', status: 'verified', capabilities: { sending: 'enabled', receiving: 'disabled' } }] }));
  const got = RECEIVED[url.split('/').pop()];
  return got ? new Response(JSON.stringify(got.body), { status: got.status }) : new Response('{"message":"not found"}', { status: 404 });
};
const env = { DB, SOCIAL_KEY: 'k', RESEND_KEY: 're_test', TELEGRAM_TOKEN: 't', TELEGRAM_CHAT: 'c' };
const op = async (body, key = 'k') => { const r = await worker.fetch(new Request('https://relay.test/social', { method: 'POST', headers: key ? { 'X-Key': key } : {}, body: JSON.stringify(body) }), env, { waitUntil() {} }); return { status: r.status, body: await r.text() }; };
const hook = async (body) => { const r = await worker.fetch(new Request('https://relay.test/mail/in', { method: 'POST', body: JSON.stringify(body) }), env, { waitUntil() {} }); return { status: r.status, body: await r.text() }; };
const out = {}, at = () => calls.length;
const good = { op: 'mail_send', to: 'press@example.com', subject: 'Permission to use Hinkley Point C photos', text: 'Hello,\nCould we use...', key: 'edf-1' };
out.first = await op(good); out.firstCall = calls[0];
let n = at(); out.again = await op(good); out.againCalls = at() - n;
n = at(); out.two = await op({ ...good, key: 'x', to: 'a@example.com, b@example.com' }); out.twoCalls = at() - n;
out.nokey = await op(good, '');
out.thread = await op({ ...good, key: 'edf-2', in_reply_to: '<abc@example.com>' }); out.threadCall = calls[at() - 1];
for (let i = 0; i < 20; i++) rows.push({ id: `old-${i}`, at: Date.now() - 1000, dir: 'out', peer: 'p@example.com', subject: 's', body: 'b', data: '{}' });
out.limit = await op({ ...good, key: 'edf-3' });
n = at(); out.ignored = await hook({ type: 'email.sent', data: { email_id: '11111111-1111-4111-8111-111111111111' } }); out.ignoredCalls = at() - n;
out.received = await hook({ type: 'email.received', data: { email_id: '11111111-1111-4111-8111-111111111111' } });
n = at(); out.repeat = await hook({ type: 'email.received', data: { email_id: '11111111-1111-4111-8111-111111111111' } }); out.repeatCalls = at() - n;
out.html = await hook({ type: 'email.received', data: { email_id: '22222222-2222-4222-8222-222222222222' } });
out.fake = await hook({ type: 'email.received', data: { email_id: '44444444-4444-4444-8444-444444444444' } });
out.cannot1 = await hook({ type: 'email.received', data: { email_id: '33333333-3333-4333-8333-333333333333' } });
out.cannot2 = await hook({ type: 'email.received', data: { email_id: '33333333-3333-4333-8333-333333333333' } });
out.list = JSON.parse((await op({ op: 'mail_list' })).body).mail.filter((m) => !m.id.startsWith('old-'));
n = at(); for (let i = 0; i < 70; i++) out.flood = await hook({ type: 'email.received', data: { email_id: `55555555-5555-4555-8555-${String(i).padStart(12, '0')}` } }); out.floodCalls = at() - n;
out.ready = JSON.parse((await op({ op: 'mail_ready' })).body);
env.RESEND_KEY = 're_send_only'; out.readySendOnly = JSON.parse((await op({ op: 'mail_ready' })).body); env.RESEND_KEY = 're_test';
out.telegrams = telegrams;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'needs Node')
class RelayMail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / 'worker.mjs').write_bytes((ROOT / 'worker' / 'worker.js').read_bytes())
            (tmp / 'harness.mjs').write_text(HARNESS, encoding='utf-8')
            done = subprocess.run([NODE, str(tmp / 'harness.mjs'), (tmp / 'worker.mjs').as_uri()], capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr[-2000:])
        cls.out = json.loads(done.stdout.strip().splitlines()[-1])

    def test_an_approved_email_goes_from_the_sites_address(self):
        first, call = self.out['first'], self.out['firstCall']
        self.assertEqual(first['status'], 200)
        self.assertEqual(call['body']['from'], "Where's My Energy From? <hello@wheresmyenergyfrom.co.uk>", 'the bare domain (Max, 28 Dec)')
        self.assertEqual(call['body']['reply_to'], 'hello@wheresmyenergyfrom.co.uk', 'replies come back to the site, not to Max')
        self.assertEqual(call['body']['to'], ['press@example.com'])
        self.assertEqual(call['headers'].get('Idempotency-Key'), 'edf-1')

    def test_the_same_email_is_never_sent_twice(self):
        self.assertEqual(self.out['againCalls'], 0)
        self.assertTrue(json.loads(self.out['again']['body'])['again'])

    def test_one_address_at_a_time_and_only_with_the_key(self):
        self.assertEqual((self.out['two']['status'], self.out['twoCalls']), (400, 0))
        self.assertEqual(self.out['nokey']['status'], 404)

    def test_an_answer_stays_in_the_same_conversation(self):
        self.assertEqual(self.out['threadCall']['body']['headers'], {'In-Reply-To': '<abc@example.com>', 'References': '<abc@example.com>'})

    def test_at_most_twenty_a_day(self):
        self.assertEqual(self.out['limit']['status'], 429)

    def test_a_reply_is_kept_and_max_gets_one_telegram_line(self):
        self.assertEqual(self.out['ignoredCalls'], 0, 'only received emails are looked up')
        self.assertEqual(self.out['received']['status'], 200)
        reply = next(m for m in self.out['list'] if m['dir'] == 'in' and m['subject'] == 'Re: Hinkley photos')
        self.assertEqual((reply['peer'], reply['body']), ('Press Office <press@example.com>', 'Yes, go ahead.'))
        self.assertEqual(reply['data']['message_id'], '<abc@example.com>')
        self.assertEqual(reply['data']['attachments'], ['hpc.jpg'])
        self.assertIn('Email to the site from Press Office <press@example.com>: Re: Hinkley photos', self.out['telegrams'])
        self.assertEqual(self.out['repeatCalls'], 0, 'a webhook sent again is not fetched or told twice')
        self.assertEqual(sum('Re: Hinkley photos' in t for t in self.out['telegrams']), 1)

    def test_an_html_only_reply_is_kept_as_plain_text(self):
        reply = next(m for m in self.out['list'] if m['subject'] == 'Html only')
        self.assertEqual(reply['body'], 'Hello & thanks\nSecond')

    def test_a_made_up_webhook_plants_nothing(self):
        self.assertEqual(self.out['fake']['status'], 200)
        self.assertFalse(any(m['id'].startswith('4444') for m in self.out['list']))

    def test_a_key_that_cannot_read_replies_is_flagged_once_a_day(self):
        self.assertEqual((self.out['cannot1']['status'], self.out['cannot2']['status']), (502, 502))
        self.assertEqual(sum('needs full access' in t for t in self.out['telegrams']), 1)

    def test_a_flood_of_made_up_webhooks_cannot_use_up_the_resend_key(self):
        self.assertEqual(self.out['flood']['status'], 429, 'Resend tries a real one again later')
        self.assertLess(self.out['floodCalls'], 60)

    def test_the_list_is_newest_first_with_both_directions(self):
        dirs = {m['dir'] for m in self.out['list']}
        self.assertEqual(dirs, {'in', 'out'})
        self.assertEqual([m['at'] for m in self.out['list']], sorted((m['at'] for m in self.out['list']), reverse=True))


    def test_ready_says_whether_replies_can_come_in(self):
        # the bare domain itself, not the mail. part that the alerts use (where receiving may be on)
        self.assertEqual(self.out['ready'], {'key': 'full', 'domain': 'wheresmyenergyfrom.co.uk', 'found': True, 'status': 'verified',
                                             'sending': 'enabled', 'receiving': 'disabled'})
        self.assertEqual(self.out['readySendOnly'], {'key': 'sending only'})


class MailScript(unittest.TestCase):
    def setUp(self):
        import mail
        self.mail = mail

    def test_an_email_must_be_complete_and_to_one_address(self):
        good = {'to': 'press@example.com', 'subject': 'Hi', 'text': 'Hello', 'key': 'edf-1'}
        self.assertEqual(self.mail.problems(good), [])
        self.assertIn('one address only', self.mail.problems({**good, 'to': 'a@example.com, b@example.com'}))
        self.assertIn('no key', self.mail.problems({**good, 'key': ''}))
        self.assertIn('unknown field cc', self.mail.problems({**good, 'cc': 'x@example.com'}))
        self.assertEqual(self.mail.problems('not a dict'), ['not a JSON object'])

    def test_ready_only_when_receiving_is_on_and_the_key_can_read(self):
        on = {'key': 'full', 'domain': 'wheresmyenergyfrom.co.uk', 'found': True, 'status': 'verified', 'sending': 'enabled', 'receiving': 'enabled'}
        for answer, good in ((on, True), ({**on, 'receiving': 'disabled'}, False), ({'key': 'sending only'}, False)):
            with mock.patch.object(self.mail, 'relay', return_value=(200, answer)), mock.patch('builtins.print'):
                self.assertIs(self.mail.ready(), good)

    def test_send_passes_only_the_email_and_says_what_happened(self):
        good = {'to': 'press@example.com', 'subject': 'Hi', 'text': 'Hello', 'key': 'edf-1'}
        with mock.patch.object(self.mail, 'relay', return_value=(200, {'id': 'r1'})) as relay, mock.patch('builtins.print') as said:
            self.assertTrue(self.mail.send(json.dumps(good)))
        relay.assert_called_once_with('mail_send', **good)
        self.assertIn('sent:', said.call_args.args)
        with mock.patch.object(self.mail, 'relay') as relay, mock.patch('builtins.print'):
            self.assertFalse(self.mail.send('{"to": "a@example.com"}'))
            self.assertFalse(self.mail.send('not json'))
        relay.assert_not_called()


if __name__ == '__main__':
    unittest.main()
