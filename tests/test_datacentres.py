import html as htmllib, json, pathlib, re, sys, tempfile, unittest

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
            self.assertNotEqual(p['source'], 'https://datacentrewatch.uk/', p['name'])  # the licence asks for a link to the record used
        names = [p['name'] for p in d['projects']]
        self.assertEqual(len(names), len(set(names)))
        pages = [datacentres.slug(n) for n in names]
        self.assertEqual(len(pages), len(set(pages)))  # each data centre has its own page address

    def test_page_builds(self):
        facts = json.loads((ROOT / 'social' / 'facts.json').read_text(encoding='utf8'))
        projects = json.loads((ROOT / 'data' / 'data_centres.json').read_text(encoding='utf8'))['projects']
        cambois = next(p for p in projects if p['name'].startswith('Cambois'))
        cat = [{'type': 'station', 'name': 'Lynemouth Power Station', 'slug': 'lynemouth', 'fuel': 'biomass', 'cap': 420, 'lat': 55.2, 'lon': -1.52},
               {'type': 'project', 'name': 'A wind farm', 'slug': 'a-wind-farm', 'lat': 55.15, 'lon': -1.53}]
        with tempfile.TemporaryDirectory() as t:
            paths = datacentres.build(pathlib.Path(t), '', facts, 30000, '2026-12-20T12:00:00Z', cat)
            html = (pathlib.Path(t) / 'data-centres' / 'index.html').read_text(encoding='utf8')
            self.assertEqual(paths[0], 'data-centres/')
            self.assertEqual(len(paths), 1 + len(projects))
            self.assertTrue(all((pathlib.Path(t) / x / 'index.html').exists() for x in paths))
            one = (pathlib.Path(t) / 'data-centres' / datacentres.slug(cambois['name']) / 'index.html').read_text(encoding='utf8')
        # every pin's pop-up says "Read more" and links to that data centre's own page
        pins = json.loads(htmllib.unescape(re.search(r'data-map="([^"]*)"', html).group(1)))
        self.assertEqual(len(pins), len(projects))
        for pin in pins:
            self.assertIn(f'<a href="/data-centres/{datacentres.slug(pin[2])}/">Read more', pin[8])
            self.assertEqual(pin[3], f'/data-centres/{datacentres.slug(pin[2])}/')
        self.assertIn(f'<a href="/data-centres/{datacentres.slug(cambois["name"])}/">', html)  # the list links to the pages too
        # the page itself: facts, the record to read more in, a map, what's nearby
        self.assertIn(f'<b>Read more:</b> <a href="{cambois["source"]}" rel="nofollow">Data Centre Watch&#x27;s record</a>', one)
        self.assertIn('class="tiles"', one)
        self.assertIn('class="maps osm"', one)
        self.assertIn('<a href="/station/lynemouth/">Lynemouth Power Station</a>', one)  # the nearest power stations, not new projects
        self.assertNotIn('a-wind-farm', one)
        self.assertIn('data-page="future"', one)
        self.assertIn('CC BY-SA 4.0', one)
        self.assertIn('id="allmap"', html)
        self.assertIn('Size not published', html)  # unknown sizes are shown openly
        self.assertIn('data-page="future"', html)  # the relay only counts known page names
        self.assertIn('Data Centre Watch</a>, <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0', html)  # credit the licence needs
        self.assertIn('in the queue to connect to the grid', html)  # says how much is still hidden

    def test_source_names(self):
        self.assertEqual(datacentres.source_name('https://datacentrewatch.uk/scheme/qts-cambois/'), "Data Centre Watch's record")
        self.assertEqual(datacentres.source_name('https://pa.sefton.gov.uk/online-applications/applicationDetails.do?keyVal=X'), "the council's planning application")
        self.assertEqual(datacentres.source_name('https://www.gov.uk/government/publications/x'), 'the government notice')
        self.assertEqual(datacentres.source_name('https://www.example.com/news'), 'example.com')

    def test_addresses_read_mid_sentence(self):
        at = lambda a: datacentres.at({'address': a})
        self.assertEqual(at('Land at Leckwith Road, Netherton L30 6UE'), 'at land at Leckwith Road, Netherton L30 6UE')
        self.assertEqual(at('Next to Carrington power station and substation, Trafford'), 'next to Carrington power station and substation, Trafford')
        self.assertEqual(at('North of Ffordd Bro Tathan business park, St Athan'), 'north of Ffordd Bro Tathan business park, St Athan')
        self.assertEqual(at('South corner of Wycombe Air Park, Clay Lane, Booker'), 'at the south corner of Wycombe Air Park, Clay Lane, Booker')
        self.assertEqual(at('North Hyde Gardens, Hayes UB3 4QQ'), 'at North Hyde Gardens, Hayes UB3 4QQ')

    def test_homes(self):
        self.assertEqual(datacentres.homes(1000, 2500), '3.5 million')
        self.assertEqual(datacentres.homes(5.6, 2500), '20,000')


if __name__ == '__main__':
    unittest.main()
