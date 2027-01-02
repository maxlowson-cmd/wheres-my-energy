"""Story Reel tests (Max, 22 Dec: "the reels are just quite shallow"; tell yesterday's real grid story). Offline: the day's
facts are made up here, so nothing is fetched from the grid.

Run: python -m unittest discover -s tests -v
"""
import datetime as dt, json, os, pathlib, sys, tempfile, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'social'))
os.environ.setdefault('SOCIAL_KEY', 'test-key')
for k in ('REEL_FORMAT', 'REEL_TOPIC', 'PEXELS_API_KEY', 'PIXABAY_API_KEY'):
    os.environ.pop(k, None)

import agent, footage, story
import imageio_ffmpeg

WINDY = {  # 21 Dec 2026, rounded: Scottish wind and Peterhead turned down, gas in England and Wales turned up
    'day': dt.date(2026, 12, 21), 'wind_cut': 10884, 'wind_day': 251000,
    'wind_scot': [(('Moray West Offshore Wind Farm', 58.10, -3.18), 3829), (('Moray East Offshore Wind Farm', 58.188, -2.72), 3021),
                  (('Seagreen Phase 1', 56.60, -1.75), 971)],
    'gas_scot': [(('Peterhead Power Station', 57.477, -1.789), 12261)],
    'gas_south': [(('Seabank Power Station', 51.481, -2.615), 6789), (('Damhead Creek', 51.461, 0.549), 4537), (('Connahs Quay', 53.232, -3.081), 3355)],
    'scot_cut': 3829 + 3021 + 971 + 12261, 'south_up': 6789 + 4537 + 3355}

MW, ME, SG = (p for p, _ in WINDY['wind_scot'])
PAID = {'bid': {MW: -480000, ME: -425000, SG: 30000},  # pounds: Moray West and East paid the grid to be turned down (22 Dec 2026 did)
        'offer': {('Seabank Power Station', 51.481, -2.615): 6.0e6, ('Damhead Creek', 51.461, 0.549): 3.0e6, ('Connahs Quay', 53.232, -3.081): 2.1e6}}


def posted(days_ago, kind):
    return {'type': kind, 'posted': int((dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago)).timestamp() * 1000)}


DANGLING = {'a', 'an', 'the', 'of', 'to', 'in', 'on', 'at', 'by', 'for', 'from', 'with', 'and', 'or', 'but', 'than', 'as', 'into', 'its', 'their',
            'your', 'our', 'is', 'was', 'were', 'did', 'came', "hadn't", 'it', 'that', 'this', 'which', 'who'}  # words no title can stop on

class Script(unittest.TestCase):
    def test_says_what_where_why_and_the_fix(self):
        t = story.topic(WINDY, 'Yesterday')
        self.assertEqual((t['format'], t['story']), ('story', 'switchoff'))
        said = ' '.join(s['line'] for s in t['scenes'])
        for place in ('Moray West', 'Seagreen', 'Peterhead', 'Seabank', "Connah's Quay"):
            self.assertIn(place, said)
        self.assertIn('The cables south were already full', [s['big'] for s in t['scenes']])
        self.assertEqual(t['scenes'][-1]['line'], story.FIX['line'])
        self.assertEqual(t['scenes'][-1]['map']['cables'], ['egl1'])

    def test_maps_show_the_real_places_in_their_colours(self):  # Max, 23 Dec, frame by frame: blue gas pins, a cable over land
        t = story.topic(WINDY, 'Yesterday')
        by = {s['big']: s for s in t['scenes']}
        self.assertEqual({p['fuel'] for p in by["Scotland's wind farms took the biggest cuts"]['map']['pins']}, {'wind'})
        up = by['The grid turned up gas plants further south']
        self.assertEqual({p['fuel'] for p in up['map']['pins']}, {'gas'})
        self.assertEqual(footage.scene_tone(up, footage.cover.FUEL['wind']), footage.cover.FUEL['gas'])
        full = by['The cables south were already full']['map']
        self.assertEqual((full['lines'], full['cables']), (['west', 'east'], ['western']))  # the real links south, not two pins in a field
        self.assertNotIn('pins', full)
        self.assertIn('pylons', by['The cables south were already full']['line'])
        fix = t['scenes'][-1]['map']
        cable = footage.routes()['cables'][fix['cables'][0]]['points']
        self.assertEqual([[p['lat'], p['lon']] for p in fix['pins']], [cable[0], cable[-1]], 'the new cable starts and ends at its pins')
        self.assertEqual({p['fuel'] for p in fix['pins']}, {'none'}, "a cable's ends make no power")
        for s in t['scenes']:
            self.assertNotIn('link', s.get('map', {}), 'no straight lines for cables')

    def test_every_scene_is_ours_and_on_the_map(self):  # real places on our map or their own photo; the stock clips stay for footage Reels
        for s in story.topic(WINDY, 'Yesterday')['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertNotIn('clips', s)
            self.assertTrue(s.get('map') or s.get('place') or s.get('photo'))
            for p in (s.get('map') or {}).get('pins', []):
                self.assertTrue(49.5 < p['lat'] < 61 and -8.7 < p['lon'] < 2.6 and p['name'], p)

    def test_neighbours_share_a_pin(self):  # 22 Dec render: Moray West's and Moray East's names sat on each other
        self.assertEqual([p['name'] for p in story.pins(WINDY['wind_scot'])], ['Moray West & East', 'Seagreen'])

    def test_names_read_properly(self):
        self.assertEqual(story.short_name('Connahs Quay Power Station'), "Connah's Quay")
        self.assertEqual(story.short_name('Moray East Offshore Wind Farm'), 'Moray East')

    def free(self, facts=WINDY, paid=PAID):
        with mock.patch.object(story, 'switch_off', return_value=dict(facts, pay=paid)):
            return story.free_power(facts['day'], 'Yesterday')

    def test_free_power_answers_from_the_days_records(self):  # Max, 23 Dec: "a reel ... explaining why Scotland can't give free energy for free"
        t = self.free()
        self.assertEqual((t['format'], t['story'], t['kicker_full']), ('story', 'freepower', 'You asked'))
        self.assertIs(t['trial'], False, 'an answer is for the people who asked: followers first, not a trial of strangers')
        self.assertTrue(story.topic(WINDY, 'Yesterday').get('trial', True), 'a new story still starts as a trial')
        said = [s['line'] for s in t['scenes']]
        order = ('about twice the electricity it uses. So why isn\'t it free for Scots, or at least cheaper?', 'so the rest has to travel south',
                 'When the cables south are full, wind farms have to be turned down, as the power has nowhere to go. Yesterday, that was 3 farms in Scotland.',
                 'That power was never made', 'priced the same across Britain', 'gas plants further south to fill the gap',
                 'The good news: the grid is catching up. In Moray, a 200 megawatt battery at Blackhillock', 'Torness and Peterhead, are being built now. Both are due in 2029')
        self.assertEqual([next(i for i, l in enumerate(said) if bit in l) for bit in order], list(range(len(order))), 'one thread, in the order the question asks it')
        self.assertNotRegex(' '.join(said) + t['caption'], r'NESO|Elexon|Carbon Intensity|Octopus|data|homes|million|Moray West|Moray East')  # no sources, no homes estimate, no money figure, no side story
        self.assertNotIn('free either', ' '.join(said), '"free" keeps one meaning: free for Scots')
        kinds = ['map' if s.get('map') else 'photo' for s in t['scenes']]
        self.assertFalse(any(kinds[i:i + 3] == ['map'] * 3 for i in range(len(kinds))), kinds)  # photos and maps take turns

    def test_free_power_maps(self):  # the farms in wind's colour, the gas plants in gas's, a real battery photo, and the two new cables between their real ends
        t = self.free()
        by = {s['big']: s for s in t['scenes']}
        self.assertEqual({d['fuel'] for d in by['The grid turned down 3 Scottish wind farms']['map']['dots']}, {'wind'})
        self.assertEqual(by['Scotland sends its spare wind south']['map']['lines'], ['west', 'east'])
        gas = by['Gas plants further south fill the gap']['map']['pins']
        self.assertEqual([p['name'] for p in gas], ['Seabank', 'Damhead Creek', "Connah's Quay"])
        self.assertEqual({p['fuel'] for p in gas}, {'gas'})
        self.assertEqual(by['The grid is catching up']['photo'], 'battery')
        path, label = footage.photo_for('battery', 0, by['The grid is catching up']['near'])
        self.assertTrue(path and label.startswith('Typical scene'), 'a stand-in battery, labelled as one')
        fix = by['Two new cables under the sea are due in 2029']['map']
        R = footage.routes()['cables']
        ends = [q for k in fix['cables'] for q in (R[k]['points'][0], R[k]['points'][-1])]
        self.assertEqual(sorted([p['lat'], p['lon']] for p in fix['pins']), sorted(ends))
        self.assertEqual(fix['cables'], ['egl1', 'egl2'])
        self.assertEqual(R['egl2']['name'], 'Eastern Green Link 2')

    def test_free_power_only_when_the_day_shows_it(self):
        self.assertIsNone(self.free(dict(WINDY, wind_cut=500)), 'a calm day')
        self.assertIsNone(self.free(dict(WINDY, gas_south=[])), 'nothing turned up further south: no "makes up for it" line')
        self.assertIsNotNone(self.free(paid=None), 'no payment figures are used, so none are needed')
        with mock.patch.object(story, 'switch_off', return_value=dict(WINDY, pay=PAID)):
            self.assertEqual(story.pick([])['story'], 'switchoff', 'the answer Reel is only made when asked for')
        with mock.patch.dict(os.environ, {'REEL_TOPIC': 'freepower'}), mock.patch.object(story, 'switch_off', return_value=dict(WINDY, pay=PAID)):
            self.assertEqual(story.pick([])['story'], 'freepower')

    def test_bills_said_calmly(self):  # 22 Dec 2026: Moray West and East paid the grid to be turned down, so "both" only when wind was paid
        line = lambda pay: next(s['line'] for s in story.topic(dict(WINDY, pay=pay), 'Yesterday')['scenes'] if s['big'].startswith("Everyone's bills pay for"))
        self.assertIn('Switching wind off, and the gas that replaces it, both', line({'bid': {SG: 50000}, 'offer': {}}))
        self.assertEqual(line(PAID), "The gas that replaces it lands on everyone's bills.")
        self.assertEqual(line(None), "The gas that replaces it lands on everyone's bills.", "unknown: say only what's always true")

    def test_stories_leave_people_with_hope(self):  # Max, 23 Dec: "I want to give people hope and not be pissed off about the government"
        for t in (story.topic(dict(WINDY, pay=PAID), 'Yesterday'), self.free()):
            said = ' '.join(s['big'] + ' ' + s['line'] for s in t['scenes']) + ' ' + t['caption'] + ' ' + t['ask']
            self.assertNotRegex(said, r'(?i)government|pay twice|faster|rip-?off|scandal', 'no blame, no outrage')
            self.assertTrue(any('The good news: the grid is catching up.' in s['line'] for s in t['scenes'][-2:]), 'it ends on what is being built')
            self.assertIn('The good news', t['caption'])

    def test_why_comes_before_the_switch_off(self):  # Max, 23 Dec: "When the cables are at max capacity, wind turbines have to be turned down as there's nowhere to go"
        import re
        for t in (story.topic(dict(WINDY, pay=PAID), 'Yesterday'), story.topic(dict(WINDY, gas_south=[], south_up=0), 'Yesterday'), self.free()):
            lines = [s['line'] for s in t['scenes']]
            first = next(i for i, l in enumerate(lines) if re.search(r'turned down|switch(ed)? off', l))
            self.assertRegex(' '.join(lines[:first + 1]), r'full|could carry|nowhere to go', lines[first])
        self.assertIn("cables carrying Scotland's wind power south were full, so the grid had to switch off", story.topic(WINDY, 'Yesterday')['scenes'][0]['line'])
        self.assertIn('more Scottish wind than the grid could carry', story.topic(dict(WINDY, gas_south=[], south_up=0), 'Yesterday')['scenes'][0]['line'])

    def test_a_calm_day_is_no_story(self):
        self.assertIsNone(story.topic(dict(WINDY, wind_cut=900), 'Yesterday'))

    def test_no_full_cables_claim_without_the_pattern(self):  # gas further south has to have filled the gap
        t = story.topic(dict(WINDY, gas_south=[], south_up=0), 'Yesterday')
        self.assertNotIn('The cables south were already full', [s['big'] for s in t['scenes']])

    def test_homes_for_a_day(self):
        self.assertEqual(story.homes(11000), '1.5 million')
        self.assertEqual(story.homes(3000), '406,000')


    def test_every_title_reads_whole(self):
        """Max, 27 Dec 2026: "the foundation is readability and story telling", then at 15:00: "It doesn't necessarily need to be
        a full sentence, it just need to make sense." So a title names its subject ("A cable from Scotland to Yorkshire is due in
        2029", not "Due in 2029"), stops where a thought ends (never mid-phrase, like the covers cut to "Guess how much of Britain's
        power came"), reads as a headline with no full stop, and fits whole: the overlay used to cut a title to two lines."""
        from PIL import Image, ImageDraw
        d = ImageDraw.Draw(Image.new('RGB', (footage.W, footage.H)))
        stories = [story.topic(dict(WINDY, pay=PAID), 'Yesterday'), story.topic(dict(WINDY, pay={'bid': {SG: 50000}, 'offer': {}}), 'Yesterday'), self.free()]
        stories += [make() for make in {**story.DIGS, **story.ANSWERS, **story.ANSWER_DRAFTS}.values()]
        for t in stories:
            for s in t['scenes']:
                big = s['big']
                self.assertRegex(big, r"^[A-Z0-9]", f"{t['story']}: {big!r}")
                self.assertFalse(big.endswith('.'), f"{t['story']}: {big!r} is a headline, no full stop")
                self.assertNotIn(big.split()[-1].lower().strip('?!,'), DANGLING, f"{t['story']}: {big!r} stops mid-phrase")
                self.assertGreaterEqual(len(big.split()), 4, f"{t['story']}: {big!r} is a bare label")
                f, lines = footage.title_lines(d, big)
                self.assertEqual(' '.join(lines), ' '.join(big.split()), f'{big!r} lost words')
                self.assertLessEqual(len(lines) * f.size, 300, f'{big!r} stands too tall over the map')


class DeepDive(unittest.TestCase):
    def test_coal_to_data_centres_comes_from_our_list(self):  # the same list as the /data-centres/ page, so the numbers stay current
        P = json.loads((ROOT / 'data' / 'data_centres.json').read_text(encoding='utf8'))['projects']
        t = story.coal_to_ai()
        said = ' '.join(s['line'] for s in t['scenes'])
        self.assertEqual((t['format'], t['story'], t['kicker_full']), ('story', 'coal-to-ai', 'Deep dive'))
        self.assertIn(f'track {len(P)} planned data centres', said)
        self.assertIn(f"Only {sum(p['stage'] == 'building' for p in P)} are being built", said)
        for name in ('Ratcliffe-on-Soar', 'Blyth', 'Didcot A', 'Eggborough', 'Cottam'):
            self.assertIn(name, said)
        for s in t['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertNotIn('clips', s)
            for p in (s.get('map') or {}).get('pins', []) + (s.get('map') or {}).get('dots', []):
                self.assertTrue(49.5 < p['lat'] < 61 and -8.7 < p['lon'] < 2.6, p)

    def test_data_centres_in_the_sites_stage_colours(self):  # as on the /data-centres/ map, with a key for the dots
        sys.path.insert(0, str(ROOT))
        import datacentres
        self.assertEqual(story.STAGE_COLOUR, datacentres.COLOURS)
        t = story.coal_to_ai()
        every = next(s for s in t['scenes'] if s['big'].endswith('planned data centres'))['map']
        self.assertTrue(all(d['colour'] in story.STAGE_COLOUR.values() for d in every['dots']))
        self.assertEqual([c for _, c in every['key']], list(story.STAGE_COLOUR.values()))
        pins = [p for s in t['scenes'] for p in s.get('map', {}).get('pins', ())]
        self.assertTrue(pins and all(p['colour'] in story.STAGE_COLOUR.values() for p in pins))

    def test_photos_and_maps_take_turns(self):  # Max, 13 Dec: a hybrid of footage or photos and maps, not one kind all the way through
        kinds = ['map' if s.get('map') else 'photo' for s in story.coal_to_ai()['scenes']]
        self.assertFalse(any(kinds[i:i + 3] == ['map'] * 3 for i in range(len(kinds))), kinds)

    def test_one_dive_a_week_each_told_once(self):
        with mock.patch.dict(story.DIGS, {'gas-backup': lambda: {'story': 'gas-backup'}}):  # no grid unit list fetched in a test
            self.assertEqual(story.dig([])['story'], 'coal-to-ai')
            self.assertIsNone(story.dig([posted(3, 'reel|story|story:coal-to-ai')]), 'one a week')
            self.assertEqual(story.dig([posted(30, 'reel|story|story:coal-to-ai')])['story'], 'gas-backup', 'the next one, never the same twice')
            two = [posted(30, 'reel|story|story:coal-to-ai'), posted(20, 'reel|story|story:gas-backup')]
            self.assertEqual(story.dig(two)['story'], 'south-west')
            told = two + [posted(10, 'reel|story|story:south-west')]
            for nxt in ('south-wales', 'suffolk', 'anglesey'):  # Max's card, 27 Dec: South Wales next, then Suffolk, then Anglesey, one a week
                self.assertEqual(story.dig(told)['story'], nxt)
                told = [dict(p, posted=p['posted'] - 7 * 86400000) for p in told] + [posted(0, f'reel|story|story:{nxt}')]
                self.assertIsNone(story.dig(told), 'one a week')
                told = [dict(p, posted=p['posted'] - 7 * 86400000) for p in told]
            self.assertIsNone(story.dig(told), 'all told')

    def test_south_west_comes_from_our_lists(self):  # Max, 27 Dec: new cables and substations, where they aren't, and why
        G = json.loads((ROOT / 'data' / 'future_grid.json').read_text(encoding='utf8'))
        t = story.south_west()
        said = ' '.join(s['line'] for s in t['scenes'])
        self.assertEqual((t['format'], t['story'], t['kicker_full']), ('story', 'south-west', 'Deep dive'))
        self.assertIn(f"We track {len(G['lines'])} new lines and undersea cables, and {len(G['substations'])} new substations", said)
        self.assertIn(f"{sum(l['stage'] == 'building' for l in G['lines'])} of the lines are being built right now", said, 'the progress, not only the plans')
        self.assertIn('Why this order?', said, 'and why it is done this way round')
        self.assertIn(f"none of the {len(G['lines'])} reach Devon or Cornwall", said)
        self.assertIn('stop at Indian Queens, halfway into Cornwall', said)
        self.assertTrue(t['scenes'][-1]['line'].endswith('The grid is catching up, one region at a time.'), 'it ends on what is being built')
        for word in ('government', 'minister', 'blame', 'failed', 'scandal'):
            self.assertNotIn(word, said.lower() + t['caption'].lower())
        for s in t['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertNotIn('clips', s)
            m = s.get('map') or {}
            for p in m.get('pins', []) + m.get('dots', []):
                self.assertTrue(49.5 < p['lat'] < 61 and -8.7 < p['lon'] < 2.6, p)
            for p in m.get('paths', []):
                self.assertTrue(len(p['pts']) > 1 and all(49.5 < a < 61 and -8.7 < b < 2.6 for a, b in p['pts']), 'drawn along real routes, never two points')
        kinds = ['map' if s.get('map') else 'photo' for s in t['scenes']]
        self.assertFalse(any(kinds[i:i + 3] == ['map'] * 3 for i in range(len(kinds))), kinds)

    def test_south_west_maps_in_their_colours(self):  # gas in gas's colour, wind in wind's, the new lines in /future/'s magenta
        t = story.south_west()
        hook = t['scenes'][0]['map']['pins']
        self.assertEqual([p['fuel'] for p in hook], ['wind', 'gas'])
        built = next(s['map'] for s in t['scenes'] if s['big'].endswith('new power lines and cables'))
        self.assertEqual({p['colour'] for p in built['paths']} | {d['colour'] for d in built['dots']}, {story.FUTURE, story.FUTURE_PLANNED})
        self.assertEqual([c for _, c in built['key']], [story.FUTURE, story.FUTURE_PLANNED])
        stop = next(s['map'] for s in t['scenes'] if s['big'].startswith("Britain's biggest power lines stop in"))
        self.assertEqual(round(min(q[1] for p in stop['paths'] for q in p['pts']), 1), -4.9, 'the real 400 kV network ends at Indian Queens')
        self.assertTrue(stop['osm'] and footage.map_credit(stop), "OpenStreetMap's lines carry its credit")
        hinkley = next(s['map'] for s in t['scenes'] if s['big'].startswith('Hinkley Point C is due in') and 'still' in s.get('map', {}))
        self.assertTrue(any(p.get('colour') == story.FUTURE for p in hinkley['paths']), 'the new line through Somerset stands out')
        self.assertEqual(hinkley['pins'][0]['fuel'], 'nuclear')

    def test_south_wales_tells_one_story(self):  # Max, 27 Dec: "more areas like that"; why it runs on gas, what's coming, and why in that order
        t = story.south_wales()
        said = ' '.join(s['line'] for s in t['scenes'])
        self.assertEqual((t['format'], t['story'], t['kicker_full'], t['colour']), ('story', 'south-wales', 'Deep dive', 'gas'))
        self.assertEqual(t['scenes'][0]['big'], 'South Wales got two thirds of its power from gas')
        self.assertEqual(max(story.REGION_GAS, key=story.REGION_GAS.get), 'South Wales', 'the highest of the regions, so "more than anywhere else" holds')
        self.assertIn('more than anywhere else in Britain, even the South West', said)
        self.assertIn('Why? Gas arrives here by sea.', said, 'the why comes straight after the number')
        self.assertIn('Why only seven?', said, 'and why it is done in this order (Max, 27 Dec)')
        self.assertTrue(t['scenes'][-1]['line'].endswith('the grid is making room for what comes next.'), 'it ends on what is being built')
        self.assertFalse(t['scenes'][-1]['line'].endswith('one region at a time.'), "not the South West's ending again")
        for word in ('government', 'minister', 'blame', 'failed', 'scandal', 'neso', 'elexon', 'national grid'):
            self.assertNotIn(word, (said.replace('a government contract', '') + t['caption']).lower())
        for s in t['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertNotIn('clips', s)
            self.assertTrue(s.get('map') or s.get('photo'), 'a typical photo to fall back on when the place has none')
            for p in (s.get('map') or {}).get('pins', []):
                self.assertTrue(49.5 < p['lat'] < 61 and -8.7 < p['lon'] < 2.6, p)
        kinds = ['map' if s.get('map') else 'photo' for s in t['scenes']]
        self.assertFalse(any(kinds[i:i + 3] == ['map'] * 3 for i in range(len(kinds))), kinds)

    def test_south_wales_maps(self):  # pins in their fuel's colour, the cable to Ireland on its real route between its own ends
        t = story.south_wales()
        maps = [s['map'] for s in t['scenes'] if s.get('map')]
        self.assertEqual([p['fuel'] for p in maps[0]['pins']], ['gas', 'gas'])
        self.assertEqual(next(m for m in maps if 'Erebus' in [p['name'] for p in m['pins']])['pins'][0]['fuel'], 'wind')
        link = next(m for m in maps if m.get('cables'))
        self.assertEqual(link['cables'], ['greenlink'])
        R = footage.routes()['cables']['greenlink']
        self.assertEqual([[p['lat'], p['lon']] for p in link['pins']], [R['points'][0], R['points'][-1]])
        self.assertEqual({p['fuel'] for p in link['pins']}, {'none'}, 'cable ends make no power')
        self.assertNotIn('link', link, 'no straight lines for cables')

    def test_suffolk_answers_the_hinkley_question(self):  # Max, 27 Dec: "they don't need undersea cables if they have hinkley point C"
        t = story.suffolk()
        said = ' '.join(s['line'] for s in t['scenes'])
        self.assertEqual((t['format'], t['story'], t['kicker_full']), ('story', 'suffolk', 'Deep dive'))
        self.assertIn('Why under the sea?', said, 'why it is done this way')
        self.assertIn('Why build it now, years before Sizewell C? Because the wind is arriving first.', said, 'and why in this order (Max, 27 Dec)')
        self.assertIn('the same cable will help carry its power too', said, 'a big new power station needs cables too')
        self.assertTrue(t['scenes'][-1]['line'].endswith('a cable to carry both.'), 'it ends on what is being built')
        for word in ('government', 'minister', 'blame', 'failed', 'scandal', 'neso', 'elexon', 'national grid', 'friston'):
            self.assertNotIn(word, (said + t['caption']).lower())
        for s in t['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertNotIn('clips', s)
            self.assertTrue(s.get('map') or footage.scene_photo(s)[0], f"{s['q']}: a real photo of the place")
            for p in (s.get('map') or {}).get('pins', []):
                self.assertTrue(49.5 < p['lat'] < 61 and -8.7 < p['lon'] < 2.9, p)
        kinds = ['map' if s.get('map') else 'photo' for s in t['scenes']]
        self.assertFalse(any(kinds[i:i + 3] == ['map'] * 3 for i in range(len(kinds))), kinds)

    def test_suffolk_maps(self):  # Sea Link on its real route between its converter stations; Sizewell in nuclear's colour
        t = story.suffolk()
        link = next(s['map'] for s in t['scenes'] if s.get('map', {}).get('named') == ['sealink'])
        R = footage.routes()['cables']['sealink']
        self.assertEqual([[p['lat'], p['lon']] for p in link['pins']], [R['points'][0], R['points'][-1]])
        self.assertEqual({p['fuel'] for p in link['pins']}, {'none'}, 'cable ends make no power')
        fuels = {p['name']: p['fuel'] for s in t['scenes'] for p in s.get('map', {}).get('pins', ())}
        self.assertEqual((fuels['Sizewell'], fuels['East Anglia Three'], fuels['East Anglia Two']), ('nuclear', 'wind', 'wind'))

    def test_anglesey_tells_what_comes_after_wylfa(self):  # the old plant, the wind now, the line still there, and why small reactors
        t = story.anglesey()
        said = ' '.join(s['line'] for s in t['scenes'])
        self.assertEqual((t['format'], t['story'], t['kicker_full'], t['colour']), ('story', 'anglesey', 'Deep dive', 'nuclear'))
        self.assertIn('Why small?', said, 'why it is done this way (Max, 27 Dec)')
        self.assertIn('more than half of their electricity from wind', said)
        self.assertTrue(t['scenes'][-1]['line'].endswith("Anglesey's nuclear story is starting again."), 'it ends on what is being built')
        for word in ('government', 'minister', 'blame', 'failed', 'scandal', 'hitachi', 'neso', 'elexon', 'national grid'):
            self.assertNotIn(word, (said + t['caption']).lower())
        line = next(s['map'] for s in t['scenes'] if s.get('map', {}).get('paths'))
        self.assertTrue(line['osm'] and footage.map_credit(line), "OpenStreetMap's line carries its credit")
        self.assertEqual([(p['name'], p['fuel']) for p in line['pins']], [('Wylfa', 'none'), ('Pentir', 'none')], 'a closed plant and a substation make no power')
        pts = [q for p in line['paths'] for q in p['pts']]
        self.assertTrue(pts and all(53.1 < a < 53.5 and -4.6 < b < -4.0 for a, b in pts), 'the real Wylfa to Pentir line')
        for s in t['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertTrue(s.get('map') or s.get('bars') or s.get('photo'), 'our own map or figures, or a typical photo to fall back on')
        kinds = ['map' if s.get('map') else 'chart' if s.get('bars') else 'photo' for s in t['scenes']]
        self.assertFalse(any(kinds[i:i + 3] == ['map'] * 3 for i in range(len(kinds))), kinds)

    def test_anglesey_shows_how_small_a_small_reactor_is(self):  # 27 Dec: no free photo shows a working one, and a big reactor won't do
        s = next(s for s in story.anglesey()['scenes'] if s.get('bars'))
        self.assertEqual(s['bars']['items'], [['Hinkley Point C', 3260], ['One small reactor at Wylfa', 470]])
        self.assertEqual((s['bars']['unit'], s['tone']), ('MW', 'nuclear'))
        self.assertNotIn('place', s, 'no stand-in photo of a big reactor under the small reactors title')
        self.assertIn('Why small?', s['line'])

    def test_a_typical_photo_says_so(self):  # a floating wind farm off Scotland must never pass for one off Wales
        real, label = footage.scene_photo({'place': 'Wylfa'})
        self.assertTrue(real and not label.startswith('Typical scene.'))
        real, label = footage.scene_photo({'place': 'Wylfa', 'typical': True})
        self.assertTrue(real and label.startswith('Typical scene. Photo:'), label)
        self.assertEqual(footage.scene_photo({'place': None, 'typical': True}), (None, ''))

    def test_the_dives_show_the_real_places_we_have(self):  # photos fetched 27 Dec, each checked by eye
        wylfa = next(s for s in story.anglesey()['scenes'] if s.get('place') == 'Wylfa')
        self.assertEqual(footage.scene_photo(wylfa)[0].name, 'pl-wylfa.jpg')
        floating = next(s for s in story.south_wales()['scenes'] if s.get('typical'))
        real, label = footage.scene_photo(floating)
        self.assertEqual(real.name, 'kind-floating-wind-windfloat.jpg')
        self.assertTrue(label.startswith('Typical scene.'), 'WindFloat is off Portugal, not Wales')
        lib = json.loads((footage.HERE / 'photos' / 'reel' / 'reel.json').read_text(encoding='utf-8'))
        for place in ('Pembroke', 'Aberthaw'):  # not Pembroke's 2011 cranes photo, nor Aberthaw's cement works (both blocked)
            scene = next(s for s in story.south_wales()['scenes'] if s.get('place') == place)
            real, label = footage.scene_photo(scene)
            self.assertEqual(real.name, f'pl-{place.lower()}.jpg')
            self.assertIn('Power Station', lib[f'pl:{place}']['title'])
            self.assertFalse(label.startswith('Typical'), 'the real place')

    def test_yesterdays_story_comes_first(self):
        with mock.patch.object(story, 'switch_off', return_value=WINDY):
            self.assertEqual(story.pick([])['story'], 'switchoff')
            self.assertEqual(story.pick([posted(2, 'reel|story|story:switchoff')])['story'], 'coal-to-ai')
        with mock.patch.object(story, 'switch_off', return_value=dict(WINDY, wind_cut=500)):
            self.assertEqual(story.pick([])['story'], 'coal-to-ai', 'a calm day: the deep dive instead')

    def test_a_test_can_name_the_story(self):
        told = [posted(1, 'reel|story|story:switchoff'), posted(1, 'reel|story|story:coal-to-ai')]
        with mock.patch.dict(os.environ, {'REEL_TOPIC': 'coal-to-ai'}):
            self.assertEqual(story.pick(told)['story'], 'coal-to-ai')
        with mock.patch.dict(os.environ, {'REEL_TOPIC': 'switchoff'}), mock.patch.object(story, 'switch_off', return_value=WINDY):
            self.assertEqual(story.pick(told)['story'], 'switchoff')

    def test_gas_backup_comes_from_our_weekly_history(self):
        weeks = [str(dt.date(2025, 12, 15) + dt.timedelta(weeks=i)) for i in range(52)]
        gas = [6000.0] * 52
        wind = [8000.0] * 52
        gas[46], wind[46] = 14000.0, 3000.0  # week of 2 Nov 2026: still, so gas carried the load
        gas[16], wind[16] = 3000.0, 14000.0  # week of 6 Apr 2026: windy
        hist = {'weeks': weeks, 'gb': [30000.0] * 52,
                'units': {'T_PEMB-21': gas, 'T_MEDP-1': [0.0] * 50 + [300.0, 300.0], 'T_MOWEO-1': wind}}
        ref = [{'elexonBmUnit': 'T_PEMB-21', 'fuelType': 'CCGT', 'generationCapacity': '20000'},
               {'elexonBmUnit': 'T_MEDP-1', 'fuelType': 'CCGT', 'generationCapacity': '750'},
               {'elexonBmUnit': 'T_MOWEO-1', 'fuelType': 'WIND', 'generationCapacity': '950'}]
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / 'unit_history.json').write_text(json.dumps(hist), encoding='utf8')
            with mock.patch.object(story, 'DATA', pathlib.Path(d)), mock.patch.object(story, 'get', return_value=ref), \
                    mock.patch.object(story, 'place', side_effect=lambda u, name='': {'T_PEMB-21': ('Pembroke', 51.68, -4.99), 'T_MEDP-1': ('Medway', 51.38, 0.89)}.get(u)):
                t = story.gas_backup()
        said = ' '.join(s['line'] for s in t['scenes'])
        self.assertIn('Britain has 21 gigawatts of gas power stations', said)
        self.assertIn('Medway ran at just 2% of its full power all year', said)
        self.assertIn('week of 2 November, when the wind dropped. Gas made 47%', said)
        self.assertIn('week of 6 April, with plenty of wind, it made just 10%', said)
        charts = [s['chart'] for s in t['scenes'] if s.get('chart')]
        self.assertEqual([c['mark'][0][0] for c in charts], [46, 46])
        self.assertTrue(charts[1]['drawn'], 'the second look at the chart starts already drawn')
        for s in t['scenes']:
            self.assertTrue(s['q'] and s['line'] and s['big'])
            self.assertNotIn('clips', s)

    def test_chart_scene_draws(self):
        with tempfile.TemporaryDirectory() as d:
            spec = {'values': [.3, .5, .2, .4], 'weeks': ['2026-01-05', '2026-04-06', '2026-07-06', '2026-10-05'], 'mark': [[1, '50%']]}
            self.assertEqual(footage.chart_frames(spec, .5, pathlib.Path(d), 0, (224, 115, 92)), 15)

    def test_station_photos_count_as_real_places(self):
        path, credit = footage.place_photo('Cottam')
        self.assertIn('stations', str(path))
        self.assertTrue(credit.startswith('Photo:'))

    def test_a_map_can_carry_on_from_the_one_before(self):  # full routes in their own colours, already drawn, starting in close
        with tempfile.TemporaryDirectory() as d:
            spot = {'paths': [{'pts': [[50.4, -4.9], [50.7, -3.5]], 'drawn': True}, {'pts': [[51.2, -3.1], [51.5, -2.7]], 'colour': '#c2257a'}],
                    'still': True, 'osm': True, 'pins': [{'lat': 51.2, 'lon': -3.13, 'name': 'Hinkley Point C', 'fuel': 'nuclear'}], 'name': ''}
            self.assertEqual(footage.locator_frames(spot, .5, pathlib.Path(d), 0, (224, 115, 92)), 15)
            first = footage.Image.open(pathlib.Path(d) / 'f0000.jpg')
            self.assertGreater(max(first.convert('L').getdata()), 200, 'the drawn route and the pin are there from the first frame')

    def test_dots_alone_keep_britain_in_shot(self):
        with tempfile.TemporaryDirectory() as d:
            spot = {'dots': [{'lat': 52.86, 'lon': -1.26}, {'lat': 55.15, 'lon': -1.53}], 'name': ''}
            self.assertEqual(footage.locator_frames(spot, .5, pathlib.Path(d), 0, (224, 115, 92)), 15)


class Turns(unittest.TestCase):
    def test_not_told_twice_in_a_fortnight(self):
        told = [posted(3, 'reel|story|topic:story-switchoff|story:switchoff'), posted(1, 'reel|story|story:coal-to-ai')]
        with mock.patch.object(story, 'switch_off', side_effect=AssertionError('fetched')):
            self.assertIsNone(story.pick(told))
        with mock.patch.object(story, 'switch_off', return_value=WINDY):
            self.assertEqual(story.pick([posted(20, 'reel|story|story:switchoff')])['story'], 'switchoff')

    def test_evenings_try_the_story_first(self):
        self.assertTrue(agent.story_turn('pm'))
        self.assertFalse(agent.story_turn('am'))
        self.assertFalse(agent.story_turn('noon'))
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'story'}):
            self.assertTrue(agent.story_turn('am'))
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'footage'}):
            self.assertFalse(agent.story_turn('pm'))

    def test_no_story_means_the_usual_reel(self):
        work = pathlib.Path(tempfile.mkdtemp())
        with mock.patch.object(story, 'pick', return_value=None):
            self.assertIsNone(agent.story_reel(work, 'ffmpeg', []))
        with mock.patch.object(story, 'pick', side_effect=TimeoutError('grid data slow')):
            self.assertIsNone(agent.story_reel(work, 'ffmpeg', []))


class Answers(unittest.TestCase):  # Max, 1 Jan 2027, on the comment review: "we may need to include some of those in future reels"
    def test_answers_are_plain_moving_explainers(self):
        for name, make in {**story.ANSWERS, **story.ANSWER_DRAFTS}.items():
            t = make()
            self.assertEqual((t['story'], t['kicker_full'], t['trial']), (name, 'Explained', False), 'our followers asked, so they see it first')
            self.assertTrue(t['cover'].endswith('?'))
            self.assertLess(sum(len(s['line'].split()) for s in t['scenes']), 115, 'about 40 seconds: Max found the 110-word-plus first drafts boring')
            said = ' '.join(s['line'] + s['big'] for s in t['scenes']) + t['caption']
            self.assertNotRegex(said.lower(), r'comment|you asked|called (us )?out|someone', 'no comments shown or mentioned (Max, 2 Jan 2027)')
            moving = [s for s in t['scenes'] if any(s.get(k) for k in footage.DRAWN)]
            self.assertIn(t['scenes'][0], moving, 'opens on something that moves, not a still photo')

    def test_answers_blame_no_one(self):  # Max, 23 Dec: hope, not anger
        for make in {**story.ANSWERS, **story.ANSWER_DRAFTS}.values():
            t = make()
            said = ' '.join(s['line'] for s in t['scenes']) + t['caption'] + t['ask']
            self.assertNotRegex(said.lower(), r'\b(government|ministers?|ofgem|ember|scam|rip.?off)\b')

    def test_still_days_figures(self):
        a, b = story.STILL['days']
        self.assertEqual(b - a + 1, 5)
        self.assertEqual(str(dt.date.fromisoformat(story.STILL['from']) + dt.timedelta(days=a)), '2026-11-06')
        self.assertTrue(all(len(v) == 5 for v in story.STILL['spell'].values()))
        t = story.still_days()
        self.assertIn('wind made just 6%', t['caption'])
        self.assertIn('Gas made 59%', t['caption'])
        self.assertNotRegex(' '.join(s['line'] + s['big'] for s in t['scenes'][3:]) + t['ask'], r'\bhours?\b|storage|stores', 'the answer lasts days, like the problem')
        self.assertIn('gas and nuclear are making 83%', t['scenes'][1]['line'])
        w = t['scenes'][1]['windows']
        line = t['scenes'][1]['line']
        self.assertLessEqual(w['done'], line.index('2%') / len(line), 'the lowest wind is on screen before the voice says it (Max, 29 Dec)')
        self.assertEqual((w['at'][-1], round(w['wind'][-1])), ('2026-11-09T03:30Z', 2))
        self.assertEqual({len(w[k]) for k in ('at', 'wind', 'gas', 'nuclear')}, {len(w['at'])})

    def test_moving_scenes_draw(self):
        with tempfile.TemporaryDirectory() as d:
            drawn = set()
            for make in {**story.ANSWERS, **story.ANSWER_DRAFTS}.values():
                for s in make()['scenes']:
                    for kind in footage.DRAWN:
                        if s.get(kind):
                            drawn.add(kind)
                            self.assertEqual(footage.DRAWN[kind](s[kind], .2, pathlib.Path(d), 0, (224, 115, 92)), 6)
            self.assertEqual(drawn, set(footage.DRAWN))

    def test_cables_figures(self):
        t = story.cables()
        self.assertEqual(t['scenes'][3]['turbines'], {'of': 8, 'stop': 1})
        self.assertIn('eight', story.YEAR_SHARE)
        self.assertIn('fill up, so some turbines', t['scenes'][1]['line'], 'full cables come before any turbine stops (Max, 23 Dec)')

    def test_france_figures(self):
        f, t = story.FRANCE, story.france()
        self.assertEqual(round(13 * f[2026][0] / sum(f[2026])), 12)
        swap = t['scenes'][2]['swap']
        self.assertEqual((swap['come'], swap['go']), (12, 1))
        self.assertIn('from 3% in 2025 to 8% in 2026', t['scenes'][3]['line'])
        self.assertAlmostEqual(1 - f['windy'] / f['calm'], 1 / 3, delta=.02)
        self.assertAlmostEqual(f['nuclear'][0] / f['nuclear'][1], 2 / 3, delta=.03)

    def test_two_answers_a_week_clear_of_the_dives(self):
        self.assertEqual(story.answer([])['story'], 'bills')
        self.assertIsNone(story.answer([posted(1, 'reel|story|story:suffolk')]), 'not the day after a deep dive')
        self.assertIsNone(story.answer([posted(2, 'reel|story|story:bills')]), 'two a week at most')
        self.assertEqual(story.answer([posted(4, 'reel|story|story:bills')])['story'], 'still-days')
        self.assertEqual(story.answer([posted(8, 'reel|story|story:bills')])['story'], 'still-days')
        told = [posted(8 * n + 8, f'reel|story|story:{k}') for n, k in enumerate(story.ANSWERS)]
        self.assertIsNone(story.answer(told), 'all told, and a draft never posts itself')

    def test_bars_take_each_fuels_colour(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            bars = {'items': [['Gas', 59, 'gas'], ['Nuclear', 14, 'nuclear']], 'unit': '%', 'drawn': True}
            footage.bars_frames(bars, .1, pathlib.Path(d), 0, (1, 2, 3))
            img = Image.open(pathlib.Path(d) / 'f0000.jpg')
            for y, fuel in ((740, 'gas'), (990, 'nuclear')):
                self.assertTrue(all(abs(p - q) < 12 for p, q in zip(img.getpixel((125, y + 40)), footage.cover.FUEL[fuel])))


class Draw(unittest.TestCase):
    def test_story_reel_renders_with_its_own_kicker(self):
        t = story.topic(WINDY, 'Yesterday')
        t['scenes'] = t['scenes'][1:3]  # a map and a real place: enough to check the drawing, quicker than all eight
        work = pathlib.Path(tempfile.mkdtemp())
        info = footage.make(work, imageio_ffmpeg.get_ffmpeg_exe(), [], None, t)
        self.assertEqual((info['format'], info['story'], info['kicker']), ('story', 'switchoff', 'Yesterday on the grid'))
        self.assertEqual(info['frames'], len(list(work.glob('f*.jpg'))))
        self.assertEqual(info['clips'], [])

    def test_map_names_keep_clear(self):
        view = (0, 0, 10.8, 19.2)  # 62 pixels a unit, centred on (5.4, 9.6)
        two = [{'name': 'Moray West'}, {'name': 'Moray East'}]
        self.assertEqual(footage.label_sides(two, [(5.0, 9.6), (5.6, 9.6)], view, footage.cover.font(54, 800)), ['below', 'above'], 'side by side: one above, one below')
        one = [{'name': 'Seagreen'}]
        self.assertEqual(footage.label_sides(one, [(5.4, 9.6)], view, footage.cover.font(54, 800)), ['below'], 'room below')
        self.assertEqual(footage.label_sides(one, [(5.4, 12.05)], view, footage.cover.font(54, 800)), ['above'], 'below would sit on the caption')
        cable = [[(3.4, 10.6), (7.4, 10.6)]]  # 23 Dec render: Hawthorn Pit's name covered the cable it named the end of
        self.assertNotEqual(footage.label_sides(one, [(5.4, 9.6)], view, footage.cover.font(54, 800), cable), ['below'], 'not on a route')
        edge = [{'name': 'Bicker Fen'}]
        self.assertEqual(footage.label_sides(edge, [(0.8, 9.6)], view, footage.cover.font(54, 800)), ['below'], 'kept on screen, not pushed aside')


if __name__ == '__main__':
    unittest.main()
