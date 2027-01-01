"""Likes on helpful comments (Max, 1 Jan 2027: "can you automatically like helpful comments as well?").

The relay keeps every comment it is shown and the drafter's choice for each, once; hands comments.yml a few likes a run, at most
twenty a day; drops a like that waited too long; waits a day, quietly, while Instagram refuses likes; and shows on the review page
what was liked. Runs worker/worker.js under Node with a stand-in database.

Run: python -m unittest tests.test_relay_likes -v
"""
import json, pathlib, shutil, subprocess, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which('node')

HARNESS = r"""
const worker = (await import(process.argv[2])).default;
const likes = new Map(), settings = new Map(), images = new Map();
const NOW = Date.now(), H = 3600000, D = 86400000;
const meta = (id, o) => images.set(`c${id}-meta`, { data: new TextEncoder().encode(JSON.stringify(o)), created: NOW });
const statement = (sql, a) => ({
  run: async () => {
    if (/^CREATE TABLE IF NOT EXISTS (comment_likes|settings)/.test(sql)) return {};
    if (/^INSERT OR IGNORE INTO comment_likes/.test(sql)) { if (!likes.has(a[0])) likes.set(a[0], { id: a[0], at: a[1], state: 'new', data: a[2] }); return {}; }
    if (/^INSERT OR REPLACE INTO comment_likes/.test(sql)) { likes.set(a[0], { id: a[0], at: a[1], state: a[2], data: a[3] }); return {}; }
    if (/^UPDATE comment_likes SET state = 'late' WHERE state = 'like' AND at < \?1$/.test(sql)) { for (const r of likes.values()) if (r.state === 'like' && r.at < a[0]) r.state = 'late'; return {}; }
    if (/^UPDATE comment_likes SET state = \?2, at = \?3, data = \?4 WHERE id = \?1$/.test(sql)) { const r = likes.get(a[0]); if (r) Object.assign(r, { state: a[1], at: a[2], data: a[3] }); return {}; }
    if (/^INSERT OR REPLACE INTO settings/.test(sql)) { settings.set(a[0], a[1]); return {}; }
    if (/^DELETE FROM settings WHERE key = \?1$/.test(sql)) { settings.delete(a[0]); return {}; }
    throw new Error('unexpected run: ' + sql);
  },
  first: async () => {
    if (/^SELECT (state, )?data FROM comment_likes WHERE id = \?1$/.test(sql)) return likes.get(a[0]) || null;
    if (/^SELECT data FROM social_images WHERE id = \?1$/.test(sql)) return images.get(a[0]) || null;
    if (/^SELECT value FROM settings WHERE key = \?1$/.test(sql)) return settings.has(a[0]) ? { value: settings.get(a[0]) } : null;
    if (/^SELECT COUNT\(\*\) AS n FROM comment_likes WHERE state = 'liked' AND at >= \?1$/.test(sql)) return { n: [...likes.values()].filter((r) => r.state === 'liked' && r.at >= a[0]).length };
    throw new Error('unexpected first: ' + sql);
  },
  all: async () => {
    if (/^SELECT id FROM comment_likes WHERE id IN \(SELECT value FROM json_each\(\?1\)\)$/.test(sql)) return { results: JSON.parse(a[0]).filter((id) => likes.has(id)).map((id) => ({ id })) };
    if (/WHERE state = 'new' AND at >= \?1 ORDER BY at DESC LIMIT 300$/.test(sql)) return { results: [...likes.values()].filter((r) => r.state === 'new' && r.at >= a[0]).sort((x, y) => y.at - x.at) };
    if (/WHERE state = 'like' ORDER BY at LIMIT \?1$/.test(sql)) return { results: [...likes.values()].filter((r) => r.state === 'like').sort((x, y) => x.at - y.at).slice(0, a[0]) };
    if (/WHERE state = 'liked' AND at >= \?1 ORDER BY at DESC LIMIT 60$/.test(sql)) return { results: [...likes.values()].filter((r) => r.state === 'liked' && r.at >= a[0]).sort((x, y) => y.at - x.at) };
    if (/LIKE 'c%-meta' AND created >= \?1$/.test(sql)) return { results: [...images].filter(([k, v]) => /^c\d+-meta$/.test(k) && v.created >= a[0]).map(([id, v]) => ({ id, data: v.data })) };
    if (/LIKE 'c%-done'$/.test(sql)) return { results: [...images.keys()].filter((k) => /^c\d+-done$/.test(k)).map((id) => ({ id })) };
    throw new Error('unexpected all: ' + sql);
  },
});
const DB = { prepare: (sql) => ({ ...statement(sql, []), bind: (...a) => statement(sql, a) }) };
globalThis.fetch = async (url) => { throw new Error('no network in tests: ' + url); };
const env = { DB, SOCIAL_KEY: 'k', TELEGRAM_TOKEN: 't', TELEGRAM_CHAT: 'c' };
const op = async (body) => { const r = await worker.fetch(new Request('https://relay.test/social', { method: 'POST', headers: { 'X-Key': 'k' }, body: JSON.stringify(body) }), env, { waitUntil() {} }); return JSON.parse((await r.text()) || 'null'); };
const sha = async (t) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(t)))].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 32);
const key = (await sha('review|k')).slice(0, 24);
const page = async () => (await worker.fetch(new Request(`https://relay.test/social/review?k=${key}`), env, { waitUntil() {} })).text();
const out = {};

// a comment waiting for a reply, one that says we're wrong, and other people's replies
meta('100001', { user: 'amy', comment: 'Why still gas?', kind: 'queued', made: NOW, link: 'https://www.instagram.com/p/A/' });
meta('100002', { user: 'bo', comment: 'Wrong, it was 40%', kind: 'waiting', reply: 'It was 66% that day.', verdict: 'right', check: 'x', made: NOW });
const item = (id, user, text) => ({ id, user, text, post: 'Gas made 17%', link: 'https://www.instagram.com/p/A/', when: '2027-01-01T20:00:00', thread: [{ by: 'amy', text: 'Why still gas?' }] });
out.seen = await op({ op: 'like_seen', items: [item('100001', 'amy', 'Why still gas?'), item('300001', 'cy', 'Because the wind drops some days.'), item('300002', 'di', 'Great page'), item('x1', 'ed', 'no id')] });
out.seenAgain = await op({ op: 'like_seen', items: [item('300001', 'cy', 'Changed since')] });
out.kept = JSON.parse(likes.get('300001').data);
out.queue = await op({ op: 'like_queue' });
out.decide1 = await op({ op: 'like_decide', id: '300001', like: true });
out.decide1Again = await op({ op: 'like_decide', id: '300001', like: false });
out.decide2 = await op({ op: 'like_decide', id: '300002', like: false });
out.decideReply = await op({ op: 'like_decide', id: '100001', like: true });
out.decideDispute = await op({ op: 'like_decide', id: '100002', like: true });
out.decideUnknown = await op({ op: 'like_decide', id: '999999', like: true });
out.queueAfter = await op({ op: 'like_queue' });
out.todo = await op({ op: 'like_todo' });

likes.set('400001', { id: '400001', at: NOW - 4 * D, state: 'like', data: '{}' });  // chosen four days ago and never sent
await op({ op: 'like_todo' });
out.late = likes.get('400001').state;

await op({ op: 'like_done', id: '300001', blocked: true, error: '(#10) Application does not have permission for this action' });
out.paused = await op({ op: 'like_todo' });
out.pageHeld = await page();

settings.set('likes_paused', JSON.stringify({ until: NOW - 1 }));  // a day later
out.afterPause = await op({ op: 'like_todo' });
await op({ op: 'like_done', id: '300001', ok: true });
await op({ op: 'like_done', id: '100001', ok: false, error: '400 private account' });
out.states = Object.fromEntries([...likes].map(([k, v]) => [k, v.state]));
out.failedWhy = JSON.parse(likes.get('100001').data).error;
out.pauseLeft = settings.has('likes_paused');
out.page = await page();

for (let i = 0; i < 19; i++) likes.set(String(500000 + i), { id: String(500000 + i), at: NOW - H, state: 'liked', data: '{}' });
likes.set('600001', { id: '600001', at: NOW, state: 'like', data: '{}' });
out.full = await op({ op: 'like_todo' });
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'needs Node')
class RelayLikes(unittest.TestCase):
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

    def test_each_comment_is_kept_once(self):
        self.assertEqual(self.out['seen'], {'added': 3})  # the one with no proper id is left out
        self.assertEqual(self.out['seenAgain'], {'added': 0})
        self.assertEqual(self.out['kept']['text'], 'Because the wind drops some days.')
        self.assertEqual(self.out['kept']['thread'], [{'by': 'amy', 'text': 'Why still gas?'}])

    def test_the_drafter_gets_the_ones_that_arent_waiting_for_a_reply(self):
        self.assertEqual(sorted(x['id'] for x in self.out['queue']['likes']), ['300001', '300002'])  # 100001 is decided with its draft
        self.assertEqual(self.out['queueAfter'], {'likes': []})

    def test_each_choice_counts_once_and_never_a_like_for_a_comment_that_says_we_are_wrong(self):
        self.assertEqual(self.out['decide1'], {'saved': True, 'state': 'like'})
        self.assertEqual(self.out['decide1Again'], {'saved': False, 'state': 'like'})
        self.assertEqual(self.out['decide2'], {'saved': True, 'state': 'no'})
        self.assertEqual(self.out['decideReply'], {'saved': True, 'state': 'like'})
        self.assertEqual(self.out['decideDispute'], {'saved': True, 'state': 'no'})
        self.assertEqual(self.out['decideUnknown'], {'saved': False})

    def test_likes_go_out_oldest_choice_first_and_never_late(self):
        self.assertEqual(self.out['todo'], {'ids': ['300001', '100001']})
        self.assertEqual(self.out['late'], 'late')

    def test_a_refusal_waits_a_day_quietly_and_the_page_says_so(self):
        self.assertEqual(self.out['paused'], {'ids': [], 'paused': True})
        self.assertIn("likes wait for Instagram's OK", self.out['pageHeld'])
        self.assertEqual(self.out['afterPause'], {'ids': ['300001', '100001']})
        self.assertFalse(self.out['pauseLeft'])  # a like worked, so the note goes
        self.assertNotIn('likes wait for', self.out['page'])

    def test_the_page_shows_what_was_liked(self):
        self.assertEqual((self.out['states']['300001'], self.out['states']['100001']), ('liked', 'failed'))
        self.assertEqual(self.out['failedWhy'], '400 private account')
        self.assertIn('Claude liked 1', self.out['page'])
        self.assertIn('Comments Claude liked (1)', self.out['page'])
        self.assertIn('Because the wind drops some days.', self.out['page'])

    def test_at_most_twenty_a_day(self):
        self.assertEqual(self.out['full'], {'ids': []})


if __name__ == '__main__':
    unittest.main()
