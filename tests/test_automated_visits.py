"""Automated visits are counted on their own, and the steps from Instagram to the site are kept by day (Max, 1 Jan 2027, after a
program opened hundreds of station pages and looked like a record day).

Runs worker/worker.js under Node with a real in-memory database and a stand-in for Instagram.
Run: python -m unittest tests.test_automated_visits -v
"""
import json, pathlib, shutil, subprocess, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which('node')
SQLITE = bool(NODE) and subprocess.run([NODE, '-e', "require('node:sqlite')"], capture_output=True).returncode == 0

HARNESS = r"""
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
const worker = (await import(process.argv[2])).default;
const db = new DatabaseSync(':memory:');
db.exec(readFileSync(process.argv[3], 'utf8'));
db.exec('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)');
const bound = (sql, a) => { const q = db.prepare(sql), p = Object.fromEntries(a.map((v, i) => [`?${i + 1}`, v])), go = (m) => (a.length ? q[m](p) : q[m]()); return { run: async () => go('run'), first: async () => go('get') || null, all: async () => ({ results: go('all') }) }; };
const DB = { prepare: (sql) => ({ ...bound(sql, []), bind: (...a) => bound(sql, a) }), batch: async (list) => { for (const s of list) await s.run(); } };
let asked = 0;
globalThis.fetch = async (url) => {
  const u = new URL(url);
  if (u.pathname.endsWith('/insights')) { asked++; return Response.json({ data: [['reach', 900], ['profile_views', 40], ['website_clicks', 6]].map(([name, value]) => ({ name, total_value: { value } })) }); }
  if (u.pathname.endsWith('/media')) return Response.json({ data: [] });
  return Response.json({ followers_count: 600, follows_count: 199, media_count: 190 });
};
const env = { DB, STATS_KEY: 'k', INSTAGRAM_TOKEN: 't', ALLOWED_ORIGINS: 'https://www.wheresmyenergyfrom.co.uk' };
const send = (path, ip, org, body) => worker.fetch(Object.assign(new Request('https://relay.example' + path, { method: 'POST', headers: { Origin: env.ALLOWED_ORIGINS, 'CF-Connecting-IP': ip, 'User-Agent': 'Safari' }, body: JSON.stringify(body) }), { cf: { asOrganization: org } }), env, {});
const view = (s, p = '') => ({ e: 'view', d: 'station', s, at: 'station', p, pg: '/station/drax-power-station/', dp: 1 });
const BT = 'British Telecommunications PLC', out = {};
await send('/hit', '1.1.1.1', BT, view('instagram'));
await send('/hit', '1.1.1.1', BT, { e: 'touch', d: 'instagram' });
await send('/hit', '2.2.2.2', 'Cloudflare, Inc.', view('direct'));  // Apple's Private Relay: a person
for (const org of ['Amazon.com, Inc.', 'Google LLC', 'Hetzner Online GmbH']) { await send('/hit', '3.3.3.3', org, view('direct')); await send('/hit', '3.3.3.3', org, { e: 'depth', d: 'station', a: 0, b: 2 }); }
await send('/count', '3.3.3.3', 'Amazon.com, Inc.', { d: 'LS1' });
for (let i = 0; i < 20; i++) { await send('/hit', '4.4.4.4', BT, view('direct')); await send('/hit', '4.4.4.4', BT, { e: 'depth', d: 'station', a: 0, b: 2 }); }
await send('/count', '4.4.4.4', BT, { d: 'LS2' });
await send('/hit', '4.4.4.4', BT, view('google'));  // a real source still counts, whoever shares the address
await send('/count', '1.1.1.1', BT, { d: 'LS3' });
const read = async () => (await worker.fetch(new Request('https://relay.example/dashboard?key=k'), env, {})).json();
const rows = await read(); out.first = asked; await read(); out.second = asked - out.first;
const pick = (t) => rows.filter((r) => r.table === t);
out.sources = Object.fromEntries(pick('source').map((r) => [r.source, r.visits]));
out.auto = Object.fromEntries(pick('auto').map((r) => [r.sign, r.visits]));
out.opened = pick('depth').find((r) => r.percent === 0).n; out.half = pick('depth').find((r) => r.percent === 50).n;
out.touch = pick('touch').map((r) => [r.source, r.visits]); out.areas = pick('area').map((r) => r.district);
out.hours = pick('hour').reduce((a, r) => a + r.visits, 0); out.daily = pick('daily').at(-1).visits;
out.ig = [pick('instagram').length, pick('instagram').at(-2)];
db.exec("INSERT INTO limits VALUES ('hit:old', 5, 1), ('direct:old', 5, 1), ('trial-1', 0, 1)");
await worker.scheduled({ cron: '30 6,7 * * *' }, { ...env, INSTAGRAM_TOKEN: '' }, { waitUntil: (p) => Promise.resolve(p).catch(() => {}) });
await new Promise((r) => setTimeout(r, 50));
out.kept = db.prepare("SELECT key FROM limits WHERE slot <= 5").all().map((r) => r.key);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(SQLITE, 'needs Node with its own SQLite')
class AutomatedVisits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            shutil.copy(ROOT / 'worker' / 'worker.js', tmp / 'worker.mjs')
            (tmp / 'run.mjs').write_text(HARNESS, encoding='utf8')
            done = subprocess.run([NODE, str(tmp / 'run.mjs'), (tmp / 'worker.mjs').as_uri(), str(ROOT / 'worker' / 'schema.sql')], capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr[-2000:])
        cls.out = json.loads(done.stdout.strip().splitlines()[-1])

    def test_automated_visits_are_counted_apart(self):
        self.assertEqual(self.out['auto'], {'amazon': 1, 'google': 1, 'hosting': 1, 'repeat': 12})
        self.assertEqual(self.out['sources'], {'instagram': 1, 'direct': 9, 'google': 1})  # 1 through Private Relay, 8 before the repeat limit
        self.assertEqual((self.out['opened'], self.out['half']), (11, 8))

    def test_their_area_searches_are_left_out(self):
        self.assertEqual(self.out['areas'], ['LS3'])

    def test_hours_add_up_to_the_day(self):
        self.assertEqual(self.out['hours'], self.out['daily'])
        self.assertEqual(self.out['touch'], [['instagram', 1]])

    def test_instagram_steps_are_kept_by_day(self):
        self.assertEqual((self.out['first'], self.out['second']), (30, 2))  # later reads only ask for the last two days
        days, row = self.out['ig']
        self.assertEqual(days, 30)
        self.assertEqual((row['reach'], row['profile'], row['link']), (900, 40, 6))

    def test_scrambled_addresses_are_forgotten(self):
        self.assertEqual(self.out['kept'], ['trial-1'])


if __name__ == '__main__':
    unittest.main()
