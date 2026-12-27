"""The relay sends a Reel's video a stored piece at a time, and only the pieces a range asks for.

27 Dec 2026: reading a whole 18 MB deep dive in one go ran the relay out of memory (error 1101 on most fetches), so
Instagram could have failed to fetch the long dives. Runs worker/worker.js under Node with a stand-in database.

Run: python -m unittest tests.test_relay_video -v
"""
import json, pathlib, shutil, subprocess, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which('node')

HARNESS = r"""
globalThis.FixedLengthStream = class extends TransformStream { constructor() { super(); } };  // Cloudflare's: a pipe that sends its length first
const worker = (await import(process.argv[2])).default;
const SIZES = [1000, 1000, 500], ID = 'test-reel-1';
const rows = SIZES.map((n, i) => ({ id: `${ID}-v${String(i).padStart(2, '0')}`, data: Array.from({ length: n }, (_, k) => (i * 7 + k) % 251) }));
const whole = rows.flatMap((r) => r.data);
let reads = 0, wholeReads = 0;
const DB = { prepare: (sql) => ({ bind: (...a) => ({
  all: async () => {
    if (!/length\(data\)/.test(sql)) { wholeReads++; return { results: rows.filter((r) => r.id >= a[0] && r.id < a[1]) }; }
    return { results: rows.filter((r) => r.id >= a[0] && r.id < a[1]).map((r) => ({ id: r.id, n: r.data.length })) };
  },
  first: async () => { reads++; const r = rows.find((x) => x.id === a[0]); return r ? { data: r.data } : null; },
}) }) };
const out = {};
for (const [name, method, path, range] of [
  ['full', 'GET', ID, ''], ['across', 'GET', ID, 'bytes=990-1009'], ['tail', 'GET', ID, 'bytes=-100'],
  ['open', 'GET', ID, 'bytes=2400-'], ['head', 'HEAD', ID, ''], ['missing', 'GET', 'no-such-reel', ''], ['past', 'GET', ID, 'bytes=9000-'],
]) {
  reads = 0;
  const waits = [], ctx = { waitUntil: (p) => waits.push(p) };
  const res = await worker.fetch(new Request(`https://relay.test/social/vid/${path}.mp4`, { method, headers: range ? { Range: range } : {} }), { DB }, ctx);
  const body = method === 'HEAD' || res.status >= 400 ? null : [...new Uint8Array(await res.arrayBuffer())];
  await Promise.all(waits);
  out[name] = { status: res.status, reads, body, length: res.headers.get('Content-Length'), range: res.headers.get('Content-Range'), type: res.headers.get('Content-Type') };
}
out.whole = whole;
out.wholeReads = wholeReads;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, 'needs Node')
class RelayVideo(unittest.TestCase):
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
        cls.whole = cls.out['whole']

    def test_never_reads_the_whole_video_at_once(self):
        self.assertEqual(self.out['wholeReads'], 0)

    def test_the_whole_video_comes_a_piece_at_a_time(self):
        full = self.out['full']
        self.assertEqual((full['status'], full['type'], full['reads']), (200, 'video/mp4', 3))
        self.assertEqual(full['body'], self.whole)

    def test_a_range_reads_only_the_pieces_it_needs(self):
        across, tail, opened = self.out['across'], self.out['tail'], self.out['open']
        self.assertEqual((across['status'], across['range'], across['reads']), (206, 'bytes 990-1009/2500', 2))
        self.assertEqual(across['body'], self.whole[990:1010])
        self.assertEqual((tail['range'], tail['reads'], tail['body']), ('bytes 2400-2499/2500', 1, self.whole[-100:]))
        self.assertEqual((opened['range'], opened['body']), ('bytes 2400-2499/2500', self.whole[2400:]))

    def test_a_head_reads_no_video(self):
        head = self.out['head']
        self.assertEqual((head['status'], head['length'], head['reads']), (200, '2500', 0))

    def test_missing_and_past_the_end(self):
        self.assertEqual(self.out['missing']['status'], 404)
        self.assertEqual((self.out['past']['status'], self.out['past']['range']), (416, 'bytes */2500'))


if __name__ == '__main__':
    unittest.main()
