"""Picture posts about one site: Britain's biggest of a kind, and new sites on the grid. Max, 29 Dec 2026, on a Story that
said "Up to 443 MW of power can come from Viking Wind Farm in Shetland": "I also don't think this makes loads of sense, in how
long?". The same Story called Viking Britain's biggest wind farm (Whitelee is bigger once its extensions are counted, and the
biggest of all are at sea) and showed a photo of Crook Hill in the Pennines. Then, on the drafts: "Keep it in MW people may
relate that to farms they know", "Not units", and "I prefer the image to the map for this story". Nothing here touches the network.
"""
import datetime as dt, os, pathlib, random, sys, unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'social'))
os.environ.setdefault('SOCIAL_KEY', 'test-key')
os.environ.pop('DRY_RUN', None)

import agent
import extras

TECHS = ['Wind Offshore', 'Wind Onshore', 'Solar Photovoltaics', 'Battery']


def biggest_of(tech):
    """The biggest-site post on the first day it is about this kind of site."""
    day = dt.datetime(2026, 12, 29, 8, 15)
    for k in range(366):
        now = day + dt.timedelta(days=k)
        if random.Random(f'{now.date()}big').choice(TECHS) == tech:
            return extras.biggest(now)[0]
    raise AssertionError(tech)


class Extensions(unittest.TestCase):
    def test_phases_and_extensions_count_as_one_farm(self):
        for name in ('Whitelee', 'Whitelee Windfarm Extension Phase 1', 'Whitelee Windfarm Extension phase 2'):
            self.assertEqual(extras.farm_key(name), 'whitelee')
        self.assertEqual(extras.farm_key('Clyde Wind Farm Extension (Clyde 2)'), extras.farm_key('Clyde Wind Farm'))
        self.assertEqual(extras.farm_key('Crystal Rig Extension II'), extras.farm_key('Crystal Rig Wind Farm Phase 2a'))

    def test_numbered_farms_stay_apart(self):  # Hornsea 1 and Hornsea 2 are two wind farms
        self.assertNotEqual(extras.farm_key('Hornsea 1'), extras.farm_key('Hornsea 2'))

    def test_the_same_name_in_another_county_is_another_site(self):
        rows = [(50, {'Site Name': 'Hill Farm Solar Farm', 'County': 'Kent'}), (60, {'Site Name': 'Hill Farm Solar Farm', 'County': 'Devon'})]
        self.assertEqual(sorted(mw for mw, _ in extras.whole_sites(rows)), [50, 60])


class Biggest(unittest.TestCase):
    def test_whitelee_with_its_extensions_beats_viking(self):
        x = biggest_of('Wind Onshore')
        self.assertIn('Whitelee', x['caption'])
        self.assertIn('539 MW', x['caption'])
        self.assertEqual(x['spec']['eyebrow'], "BRITAIN'S BIGGEST ONSHORE WIND FARM")

    def test_it_keeps_the_mw_then_says_what_that_makes_in_a_year_and_what_that_means(self):
        # Max, 29 Dec: "it can make x over a year", then "which is equivalent to xyz"; "Keep it in MW"; "Not units"
        for tech in TECHS:
            spec = biggest_of(tech)['spec']
            with self.subTest(tech=tech, sub=spec['sub']):
                self.assertNotIn('big', spec, 'one sentence, no figure above it to lean on')
                self.assertNotIn('units', spec['sub'])
                if tech == 'Battery':
                    self.assertRegex(spec['sub'], r' can send up to [\d,]+ MW back when Britain needs it\.$')
                else:
                    self.assertRegex(spec['sub'], r', a [\d,]+ MW [a-z ]+, can make about [\d.,]+ [MG]Wh of electricity a year, as much as [\d.,]+( million)? homes use\.$')
        self.assertEqual(biggest_of('Wind Onshore')['spec']['sub'], 'Whitelee in Strathclyde, a 539 MW wind farm, can make about 1,100 GWh of electricity a year, as much as 455,000 homes use.')

    def test_a_years_total_is_in_gwh_and_matches_the_homes(self):  # MW is how fast, like mph: a year's total is GWh
        self.assertEqual(extras.yearly_total(539, 'Wind Onshore'), '1,100 GWh')
        self.assertEqual(extras.homes(539, 'Wind Onshore'), '455,000')  # 455,000 homes x 2,500 kWh = 1,140 GWh
        self.assertEqual(extras.yearly_total(373, 'Solar Photovoltaics'), '330 GWh')
        self.assertEqual(extras.yearly_total(5, 'Wind Onshore'), '11 GWh')
        self.assertEqual(extras.yearly_total(0.5, 'Solar Photovoltaics'), '450 MWh')
        self.assertIsNone(extras.yearly_total(500, 'Battery'), 'a battery stores power; it makes none')

    def test_the_caption_gives_the_size_then_the_year(self):
        for tech in TECHS:
            caption = biggest_of(tech)['caption']
            with self.subTest(tech=tech):
                self.assertNotIn('units', caption)
                self.assertNotRegex(caption, r'MW (a|each|per) year')
                self.assertRegex(caption, r'(, at [\d,]+ MW\. Over a year it can make about [\d.,]+ [MG]Wh of electricity, as much as [\d.,]+( million)? homes use\.|up to [\d,]+ MW at a time\.)$')

    def test_new_sites_say_it_the_same_way(self):
        for x in extras.new_sites(extras.repd_rows(), []):
            self.assertNotIn('big', x['spec'])
            self.assertRegex(x['spec']['sub'], r', a new [\d,]+ MW ')
            self.assertNotIn('units', x['spec']['sub'] + x['caption'])


class SitePhotos(unittest.TestCase):
    def setUp(self):
        self.whitelee = next(p for p in agent.PHOTOS if 'Whitelee' in p['place'])
        self.crook = next(p for p in agent.PHOTOS if 'Crook Hill' in p['place'])

    def test_a_photo_of_the_site_itself_is_credited_plainly(self):
        self.assertTrue(agent.of_site(self.whitelee, 'Whitelee'))
        self.assertEqual(agent.photo_credit(self.whitelee, 'Whitelee'), f"Photo: {self.whitelee['place']}. {self.whitelee['artist']}, {self.whitelee['license']}")

    def test_a_stand_in_is_labelled(self):
        self.assertFalse(agent.of_site(self.crook, 'Viking Wind Farm'))
        self.assertTrue(agent.photo_credit(self.crook, 'Viking Wind Farm').startswith('Typical scene. Photo: Crook Hill'))
        self.assertFalse(agent.photo_credit(self.crook).startswith('Typical'), 'a post that is not about one site needs no label')

    def test_the_story_uses_the_sites_own_photo(self):
        x = biggest_of('Wind Onshore')
        pick = {'id': 'biggest', 'subjects': x['subjects'], 'cat': 'new'}
        history = [{'type': 'picture|single|x|story:poster:mint', 'posted': 1}]  # the last Story had no photo, so this one does
        _, over, label = agent.choose_story(pick, x['spec'], {'look': 'poster'}, 'poster:mint', ('biggest', None), 'words', '', history, 'new', 'seed')
        self.assertEqual(label, f"photo:{self.whitelee['file']}")
        self.assertTrue(over['cover']['credit'].startswith('Photo: Whitelee'))

    def test_a_site_story_is_a_photo_even_after_a_photo_story(self):  # Max, 29 Dec: "I prefer the image to the map for this story"
        for tech in TECHS:
            x = biggest_of(tech)
            pick = {'id': 'biggest', 'subjects': x['subjects'], 'cat': 'new'}
            history = [{'type': 'picture|single|x|story:photo:x.jpg', 'posted': 1}]  # any other post would take a map or a poster now
            for seed in ('a', 'b', 'c'):
                with self.subTest(tech=tech, seed=seed):
                    _, over, label = agent.choose_story(pick, x['spec'], {'look': 'poster'}, 'poster:mint', ('biggest', None), 'words', '', history, 'new', seed)
                    self.assertTrue(label.startswith('photo:'), label)
        other = {'id': 'growth-battery', 'subjects': [], 'cat': 'history'}
        labels = {agent.choose_story(other, {}, {'look': 'poster'}, 'poster:mint', ('growth-battery', None), 'words', '', [{'type': 'x|story:photo:x.jpg', 'posted': 1}], 'history', s)[2] for s in 'abcdef'}
        self.assertFalse(any(x.startswith('photo:') for x in labels), 'other posts still take turns')

    def test_an_onshore_site_never_gets_a_photo_at_sea(self):
        self.assertEqual(agent.cover_subject({'id': 'biggest'}, biggest_of('Wind Onshore')['spec'])[1], ['onshore'])


class FactStories(unittest.TestCase):
    """Max, 2 Jan 2027, on a Story about Britain's last coal power station that showed a solar park: "What's happened here with the
    photo?". A fact with no photo of its subject took any photo at all."""
    FACTS = {x['t'].split(',')[0]: x['t'] for x in __import__('json').loads((ROOT / 'facts.json').read_text(encoding='utf8'))}
    PHOTO_DAY = [{'type': 'picture|single|x|story:poster:mint', 'posted': 1}]  # the last Story had no photo, so this one wants one

    def story(self, text, seed='seed'):
        return agent.choose_story({'id': 'fact', 'cat': 'history'}, {'text': text}, {'look': 'fact'}, 'fact', ('fact', None), text, 'DID YOU KNOW?', self.PHOTO_DAY, 'history', seed)

    def test_a_fact_with_no_photo_of_its_subject_gets_no_photo(self):
        coal = next(t for t in self.FACTS.values() if 'Ratcliffe' in t)
        for seed in 'abcdef':
            _, over, label = self.story(coal, seed)
            self.assertFalse(label.startswith('photo:'), label)
            self.assertNotIn('photo', over['cover'])

    def test_a_fact_gets_the_photo_of_the_place_it_names(self):
        for name in ('Dinorwig', 'Scotland has a power station inside a mountain. Cruachan'):
            text = next(t for k, t in self.FACTS.items() if t.startswith(name))
            for seed in 'abc':
                _, over, label = self.story(text, seed)
                self.assertIn(name.split()[-1].lower(), label, 'the place itself, never another hydro station')
                self.assertTrue(over['cover']['credit'].startswith('Photo: '), over['cover']['credit'])

    def test_a_stand_in_on_a_fact_is_labelled(self):
        text = next(t for t in self.FACTS.values() if 'Isle of Grain' in t)
        _, over, label = self.story(text)
        self.assertTrue(label.startswith('photo:'), label)
        self.assertTrue(over['cover']['credit'].startswith('Typical scene. Photo: '), over['cover']['credit'])

    def test_album_pages_never_take_a_photo_of_something_else(self):
        tag = 'interconnector'  # one photo in the library, asked for by three pages
        pages, _, _ = agent.photo_pages([{'photo_tag': tag, 'text': f'Page {n}'} for n in range(3)], [], 'seed')
        shown = [p for p in pages if p['look'] == 'photo']
        self.assertEqual(len(shown), sum(1 for p in agent.PHOTOS if p['tag'] == tag))
        self.assertTrue(all(p['credit'].startswith('Photo: Sellindge') for p in shown), [p['credit'] for p in shown])
        self.assertTrue(all(p['look'] == 'poster' and p['colour'] in agent.POSTER_ALL for p in pages if p['look'] != 'photo'))

    def test_an_offshore_fact_never_gets_a_photo_on_land(self):
        text = next(t for t in self.FACTS.values() if t.startswith('Hornsea 2'))
        self.assertEqual(agent.cover_subject({'id': 'fact'}, {'text': text})[1], ['offshore'])


if __name__ == '__main__':
    unittest.main()
