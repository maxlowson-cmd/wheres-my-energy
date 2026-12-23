import html as htmllib, json, pathlib, re, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import futuregrid
from places import miles


def on_land(lat, lon, rings):
    inside = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                inside = not inside
    return inside


class FutureGrid(unittest.TestCase):
    d = futuregrid.load()

    def test_list_is_complete(self):
        names = [g['name'] for g in self.d['lines']]
        self.assertEqual(len(names), len({futuregrid.slug(n) for n in names}))  # each has its own page address
        for g in self.d['lines'] + self.d['substations']:
            self.assertIn(g['stage'], futuregrid.STAGES, g['name'])
            self.assertTrue(g['source'].startswith('https://'), g['name'])
        for g in self.d['lines']:
            self.assertIn(g['kind'], futuregrid.KIND, g['name'])
            for lat, lon in futuregrid.points(g):
                self.assertTrue(49.8 < lat < 61 and -8 < lon < 3, g['name'])
        for t in self.d['substations']:
            self.assertTrue(t['line'] is None or t['line'] in names, t['name'])
            if t['line']:  # it sits on its line
                g = next(g for g in self.d['lines'] if g['name'] == t['line'])
                self.assertLess(min(miles(t['lat'], t['lon'], *p) for p in futuregrid.points(g)), 3, t['name'])

    def test_routes_are_about_as_long_as_published(self):
        for g in self.d['lines']:
            if g['km']:
                pts = futuregrid.points(g)
                drawn = sum(miles(*a, *b) for a, b in zip(pts, pts[1:])) * 1.609344
                self.assertTrue(.75 < drawn / g['km'] < 1.1, (g['name'], round(drawn), g['km']))

    def test_undersea_cables_stay_in_the_sea(self):  # Max, 23 Dec: "you showed one under land, not the actual location"
        rings = []
        for f in json.loads((ROOT / 'data' / 'land.json').read_text(encoding='utf8'))['features']:
            c = f['geometry']['coordinates']
            rings += [r for poly in (c if f['geometry']['type'] == 'MultiPolygon' else [c]) for r in poly]
        for g in self.d['lines']:
            self.assertEqual(g['kind'] == 'undersea', any(k == 'sea' for k, _ in g['parts']), g['name'])
            for kind, pts in g['parts']:
                if kind == 'sea':
                    for a, b in zip(pts, pts[1:]):
                        for i in range(1, 20):
                            lat, lon = a[0] + (b[0] - a[0]) * i / 20, a[1] + (b[1] - a[1]) * i / 20
                            self.assertFalse(on_land(lat, lon, rings), (g['name'], round(lat, 3), round(lon, 3)))

    def test_pages_build(self):
        near = {'type': 'project', 'name': 'Test wind farm', 'slug': 'test-wind-farm', 'lat': 57.5, 'lon': -3.0, 'mw': 50, 'tech': 'onshore wind farm', 'stage': 'approved'}
        far = {**near, 'name': 'Far away', 'slug': 'far-away', 'lat': 51, 'lon': -4}
        with tempfile.TemporaryDirectory() as t:
            paths = futuregrid.build_pages(self.d, pathlib.Path(t), [near, far], '2026-12-23T12:00:00Z', '')
            pages = {p: (pathlib.Path(t) / p / 'index.html').read_text(encoding='utf8') for p in paths}
        self.assertEqual(len(paths), len(self.d['lines']))
        one = pages['future/grid/beauly-to-peterhead/']
        self.assertIn('data-page="future"', one)  # the relay only counts known page names
        self.assertIn('Fanellan substation', one)
        self.assertIn('/station/test-wind-farm/', one)
        self.assertNotIn('far-away', one)
        for p, html in pages.items():
            data = json.loads(htmllib.unescape(re.search(r'data-grid="([^"]*)"', html).group(1)))
            self.assertEqual(data['lines'][0][2], '/' + p)
            self.assertNotIn('None', re.sub(r'<script.*?</script>', '', html, flags=re.S), p)
            self.assertLessEqual(len(htmllib.unescape(re.search(r'<title>(.*?)</title>', html).group(1))), 60, p)

    def test_list_names_everything(self):
        html = futuregrid.section(self.d)
        for g in self.d['lines']:
            self.assertIn(f'<a href="/{futuregrid.path(g)}">', html)
        self.assertEqual(html.count('data-f="grid"'), len(self.d['lines']) + len(self.d['substations']))


if __name__ == '__main__':
    unittest.main()
