import json, pathlib, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import datacentres


class DataCentres(unittest.TestCase):
    def test_list_is_complete(self):
        d = json.loads((ROOT / 'data' / 'data_centres.json').read_text(encoding='utf8'))
        for p in d['projects']:
            self.assertIn(p['stage'], datacentres.STAGES, p['name'])
            self.assertTrue(49.8 < p['lat'] < 61 and -8.7 < p['lon'] < 2, p['name'])  # inside Great Britain
            self.assertTrue(p['source'].startswith('https://'), p['name'])

    def test_page_builds(self):
        facts = json.loads((ROOT / 'social' / 'facts.json').read_text(encoding='utf8'))
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(datacentres.build(pathlib.Path(t), '', facts, 30000, '2026-12-20T12:00:00Z'), ['data-centres/'])
            html = (pathlib.Path(t) / 'data-centres' / 'index.html').read_text(encoding='utf8')
        self.assertIn('id="allmap"', html)
        self.assertIn('Size not published', html)  # unknown sizes are shown openly
        self.assertIn('data-page="future"', html)  # the relay only counts known page names

    def test_homes(self):
        self.assertEqual(datacentres.homes(1000, 2500), '3.5 million')
        self.assertEqual(datacentres.homes(5.6, 2500), '20,000')


if __name__ == '__main__':
    unittest.main()
