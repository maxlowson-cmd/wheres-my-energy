"""Picture posts about one site: Britain's biggest of a kind, and new sites on the grid. Max, 29 Dec 2026, on a Story that
said "Up to 443 MW of power can come from Viking Wind Farm in Shetland": "I also don't think this makes loads of sense, in how
long?". The same Story called Viking Britain's biggest wind farm (Whitelee is bigger once its extensions are counted, and the
biggest of all are at sea) and showed a photo of Crook Hill in the Pennines. Nothing here touches the network.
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

    def test_the_big_figure_is_homes_for_a_year_never_bare_megawatts(self):
        for tech in TECHS:
            spec = biggest_of(tech)['spec']
            shown = f"{spec.get('big', '')} {spec['sub']}"
            with self.subTest(tech=tech, shown=shown):
                self.assertNotRegex(shown, r'\b[MG]W\b')
                if tech != 'Battery':
                    self.assertRegex(spec['big'], r'^[\d.,]+( million)? homes$')
                    self.assertTrue(spec['sub'].startswith('could be powered for a year by '))

    def test_the_caption_says_what_the_megawatts_are(self):
        for tech in TECHS:
            caption = biggest_of(tech)['caption']
            with self.subTest(tech=tech):
                self.assertRegex(caption, r'(At full power, it can make up to [\d,]+ MW|up to [\d,]+ MW at a time)')

    def test_new_sites_lead_with_homes_too(self):
        for x in extras.new_sites(extras.repd_rows(), []):
            self.assertNotRegex(f"{x['spec'].get('big', '')} {x['spec']['sub']}", r'\b[MG]W\b')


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

    def test_an_onshore_site_never_gets_a_photo_at_sea(self):
        self.assertEqual(agent.cover_subject({'id': 'biggest'}, biggest_of('Wind Onshore')['spec'])[1], ['onshore'])


if __name__ == '__main__':
    unittest.main()
