"""Visits from our own links (share buttons, alert emails, calendar reminders, the home screen icon) are counted under their
own names instead of "direct" (Max, 28 Dec 2026).

Run: python -m unittest tests.test_visit_sources -v
"""
import json, pathlib, re, shutil, subprocess, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NODE = shutil.which('node')
HOME = 'https://www.wheresmyenergyfrom.co.uk/'

HARNESS = r"""
const code = require('fs').readFileSync(process.argv[1], 'utf8'), out = [];
for (const c of JSON.parse(process.argv[2])) {
  let sent = null;
  const at = new URL(c.now || c.url);
  new Function('location', 'navigator', 'performance', 'document', 'localStorage', 'matchMedia', 'fetch', code)(
    { hostname: at.hostname, search: at.search, pathname: at.pathname }, { userAgent: c.ua || 'Safari' },
    { getEntriesByType: () => [{ type: 'navigate', name: c.url }] }, { referrer: c.referrer || '', currentScript: { dataset: { page: 'home' } } },
    { getItem: () => null, setItem() {}, removeItem() {} }, () => ({ matches: !!c.standalone }), (u, o) => { sent = process.argv[3] ? JSON.parse(o.body).a || '' : JSON.parse(o.body).s; return Promise.resolve(); });
  out.push(sent);
}
console.log(JSON.stringify(out));
"""

CASES = [
    ({'url': HOME}, 'direct'),
    ({'url': HOME + '?pc=M1&ref=email', 'now': HOME + '?pc=M1'}, 'email'),  # the page has tidied its address bar by now
    ({'url': HOME + 'area/manchester/?ref=share'}, 'share'),
    ({'url': HOME + '?ref=whatsapp'}, 'whatsapp'),
    ({'url': HOME + '?pc=M1&ref=calendar'}, 'calendar'),
    ({'url': HOME + '?from=home'}, 'app'),
    ({'url': HOME, 'standalone': True}, 'app'),
    ({'url': HOME + '?ref=nonsense'}, 'direct'),
    ({'url': HOME + '?ref=share', 'referrer': 'https://www.google.com/'}, 'google'),  # a real referrer wins over the label
    ({'url': HOME + '?ref=share', 'ua': 'Mozilla Instagram 300'}, 'instagram'),
    ({'url': HOME + 'area/x/?ref=share', 'referrer': HOME}, ''),  # moving around the site isn't a new visit
]


class VisitSources(unittest.TestCase):
    @unittest.skipUnless(NODE, 'needs Node')
    def test_where_a_visit_is_counted(self):
        done = subprocess.run([NODE, '-e', HARNESS, str(ROOT / 'pages' / 'hit.js'), json.dumps([c for c, _ in CASES])], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        for (case, want), got in zip(CASES, json.loads(done.stdout)):
            self.assertEqual(got, want, case)

    @unittest.skipUnless(NODE, 'needs Node')
    def test_visits_that_begin_on_a_station_page(self):
        cases = [({'url': HOME + 'station/drax-power-station/', 'referrer': 'https://www.google.com/'}, 'station'),
                 ({'url': HOME + 'station/drax-power-station/', 'referrer': HOME}, ''),  # already on the site
                 ({'url': HOME + 'station/', 'referrer': 'https://www.google.com/'}, ''),  # the list, not one station
                 ({'url': HOME, 'referrer': 'https://www.google.com/'}, '')]
        done = subprocess.run([NODE, '-e', HARNESS, str(ROOT / 'pages' / 'hit.js'), json.dumps([c for c, _ in cases]), 'began'], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertEqual(json.loads(done.stdout), [want for _, want in cases])

    def test_the_relay_knows_every_label(self):
        worker = (ROOT / 'worker' / 'worker.js').read_text(encoding='utf8')
        known = re.search(r'HIT_SOURCES = new Set\(\[(.*?)\]', worker).group(1)
        for label in ('share', 'whatsapp', 'email', 'calendar', 'app'):
            self.assertIn(f"'{label}'", known)


if __name__ == '__main__':
    unittest.main()
