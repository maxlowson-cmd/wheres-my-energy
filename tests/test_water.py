import json, pathlib, re, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import water

D = json.loads((ROOT / 'data' / 'water.json').read_text(encoding='utf8'))


class Water(unittest.TestCase):
    def test_every_district_has_a_supplier(self):
        ours = json.loads((ROOT / 'data' / 'outcodes.json').read_text(encoding='utf8'))
        self.assertEqual(set(D['districts']), {k for k in ours if not k.startswith('BT')})
        for k, (lat, lon, area, co, others) in D['districts'].items():
            self.assertIn(co, D['companies'], k)
            self.assertNotIn(co, others, k)
            self.assertEqual(area == -1, co == 'SCO', k)
            if area >= 0:
                self.assertEqual(D['areas'][area][0], co, k)

    def test_known_places(self):
        for k, co in {'M1': 'UUX', 'L1': 'UUX', 'B1': 'SVT', 'LS1': 'YWS', 'SW1A': 'TWS', 'CB1': 'CAM', 'CF10': 'DCW', 'LL57': 'DCW', 'EH1': 'SCO', 'G1': 'SCO', 'TD15': 'NWL', 'NE1': 'NWL',
                      'CM1': 'ESW', 'NR1': 'AWS', 'TR1': 'SWW', 'BS1': 'BWX', 'BA1': 'WXW', 'PO1': 'PWS', 'BN1': 'SWS', 'WS1': 'SSW', 'LL13': 'HDD', 'WD17': 'AFW', 'SM1': 'SES', 'TN1': 'SEW'}.items():
            self.assertEqual(D['districts'][k][3], co, k)

    def test_splits_add_up(self):
        for k, c in D['companies'].items():
            if c['split']:
                self.assertAlmostEqual(sum(c['split'][x] for x in water.NAMES), 1, delta=.01, msg=k)
        self.assertEqual({k for k, c in D['companies'].items() if not c['split']}, {'SCO', 'VWP'})  # shown as Unknown

    def test_reservoirs_and_pipes(self):
        names = {r[2]: r for r in D['reservoirs']}
        for n, cos in {'Thirlmere': ['UUX'], 'Lake Vyrnwy': ['UUX'], 'Elan Valley reservoirs': ['SVT', 'DCW'], 'Queen Mary Reservoir': ['TWS'], 'Bewl Water': ['SWS', 'SEW'], 'Loch Katrine': ['SCO']}.items():
            self.assertEqual(names[n][4], cos, n)
        for lat, lon, n, ml, cos in D['reservoirs']:
            self.assertTrue(49.8 < lat < 61 and -8 < lon < 2, n)
            self.assertTrue(cos and all(c in D['companies'] for c in cos), n)
        self.assertEqual(len({(r[2], r[0], r[1]) for r in D['reservoirs']}), len(D['reservoirs']))
        self.assertTrue({'Thirlmere Aqueduct', 'Elan Aqueduct', 'Vyrnwy Aqueduct', 'Thames Water Ring Main'} <= {p[0] for p in D['pipes']})

    def test_page_builds(self):
        with tempfile.TemporaryDirectory() as t:
            paths = water.build(pathlib.Path(t), '', '2026-12-27T12:00:00Z')
            self.assertEqual(paths[0], 'water/')
            self.assertEqual(len(paths), len(set(paths)))
            self.assertEqual(len(paths), 1 + len(D['reservoirs']) + sum(bool(p[0]) for p in D['pipes']))  # one page each
            every = {p: (pathlib.Path(t) / p / 'index.html').read_text(encoding='utf8') for p in paths}
            for p, text in every.items():
                for to in re.findall(r'href="/(water/[^"#]*)"', text):
                    self.assertTrue(to in every or to == 'water/water.json', f'{p} links to {to}')
                self.assertTrue(p == 'water/' or 'Where these figures come from' in text, p)
            sent = json.loads((pathlib.Path(t) / 'water' / 'water.json').read_text(encoding='utf8'))
            self.assertTrue(all(f'water/{r[5]}/' in every and len(r) == 6 for r in sent['reservoirs']))
            html = (pathlib.Path(t) / 'water' / 'index.html').read_text(encoding='utf8')
            self.assertTrue((pathlib.Path(t) / 'water' / 'water.json').exists())
        self.assertIn('data-page="water"', html)
        self.assertIn("'water'", (ROOT / 'worker' / 'worker.js').read_text(encoding='utf8'))  # the relay only counts names it knows
        for credit in ('Environment Agency information', 'CC BY 4.0', 'Centre for Ecology', 'Open Database Licence', 'Open Government Licence'):
            self.assertIn(credit, html)
        self.assertNotRegex(html, r'__[A-Z]+__')
        self.assertIn('Split between reservoirs, rivers and underground water: Unknown', html)
        self.assertLessEqual(len(re.search(r'<title>(.*?)</title>', html).group(1)), 60)


if __name__ == '__main__':
    unittest.main()
