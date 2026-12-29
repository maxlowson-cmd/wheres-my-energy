"""Footage Reel and headline cover tests. Offline: no Pexels key, so every scene uses our own photos.

Run: python -m unittest discover -s tests -v
"""
import datetime as dt, io, json, os, pathlib, re, sys, tempfile, time, types, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'social'))
os.environ.setdefault('SOCIAL_KEY', 'test-key')
os.environ.pop('PEXELS_API_KEY', None)
os.environ.pop('PIXABAY_API_KEY', None)
for k in ('REEL_FORMAT', 'REEL_TOPIC'):
    os.environ.pop(k, None)

import agent, cover, footage
import imageio_ffmpeg
from PIL import Image


def posted(hour, kind, day=1):
    return {'type': kind, 'posted': int(dt.datetime(2026, 12, day, hour, 15, tzinfo=dt.timezone.utc).timestamp() * 1000)}


class Cover(unittest.TestCase):
    def test_cover_is_a_full_size_jpeg_on_photo_and_colour(self):
        photo = next(ROOT.glob('social/photos/*.jpg'))
        for bg in (photo, None):
            img = Image.open(io.BytesIO(cover.make('A power station hidden inside a mountain', bg, 'hydro', 'Energy fact #1')))
            self.assertEqual(img.size, (1080, 1920))

    def test_a_photo_keeps_its_brightness_away_from_the_words(self):  # Max, 25 Dec: "Do you think the feed looks quite dark?"
        from PIL import ImageStat
        grey = Image.new('RGB', (1080, 1920), (170, 170, 170))
        img = Image.open(io.BytesIO(cover.make('Wind powered 57% of Britain', grey, 'green', 'Yesterday', seed=1))).convert('L')
        corner = ImageStat.Stat(img.crop((960, 1450, 1080, 1560))).mean[0]  # in the grid, below the words and right of the handle
        words = ImageStat.Stat(img.crop((40, 900, 80, 1020))).mean[0]  # the margin just left of the words, inside their shade
        self.assertGreater(corner, 160, 'the photo is no longer dimmed all over (it was about a quarter as bright)')
        self.assertLess(words, 140, 'the words still sit on a shade, so they read on a bright photo')

    def test_a_frame_too_dark_to_brighten_becomes_a_colour_card(self):  # a night shot or one of our dark maps
        night = Image.new('RGB', (1080, 1920), (12, 14, 20))
        img = Image.open(io.BytesIO(cover.make('One plant, 6 million homes', night, 'nuclear', 'Energy fact #11')))
        r, g, b = img.crop((900, 1400, 1080, 1600)).resize((1, 1)).getpixel((0, 0))
        self.assertLess(max(abs(r - 154), abs(g - 130), abs(b - 214)), 25, 'a purple nuclear card, not a black tile')
        self.assertFalse(cover.too_dark(Image.new('RGB', (1080, 1920), (90, 90, 90))))

    def test_long_headline_still_fits(self):
        d = Image.new('RGB', (10, 10))
        from PIL import ImageDraw
        f, lines = cover.fit(ImageDraw.Draw(d), 'Britain just ran on more wind than at any time since last March', 1080 - 192)
        self.assertLessEqual(len(lines), 4)


class Topics(unittest.TestCase):
    def test_every_topic_is_complete_and_has_a_source(self):
        ids = set()
        for t in footage.TOPICS:
            self.assertNotIn(t['id'], ids)
            ids.add(t['id'])
            for k in ('cover', 'scenes', 'ask', 'caption', 'source'):
                self.assertTrue(t.get(k), (t['id'], k))
            self.assertLessEqual(len(t['cover']), 40, t['id'])
            self.assertGreaterEqual(len(t['scenes']), 3)
            for s in t['scenes']:
                self.assertTrue(s['q'] and s['line'] and s['big'])
                self.assertTrue([p for p in footage.PHOTOS if p['tag'] == s['photo']], (t['id'], s['photo']))
            self.assertNotIn(t['source'].split(',')[0].lower(), t['caption'].lower())  # posts never name where facts come from

    def test_topics_take_turns(self):
        seen, history = [], []
        for n in range(len(footage.TOPICS)):
            t = footage.pick(history)
            seen.append(t['id'])
            history.append({'type': f"reel|footage|topic:{t['id']}", 'posted': n})
        self.assertEqual(len(set(seen)), len(footage.TOPICS))


class Make(unittest.TestCase):
    def test_footage_reel_from_photos_without_a_key(self):
        work = pathlib.Path(tempfile.mkdtemp())
        info = footage.make(work, imageio_ffmpeg.get_ffmpeg_exe(), [], None, 'pylons')
        self.assertEqual(info['format'], 'footage')
        self.assertEqual(info['frames'], len(list(work.glob('f*.jpg'))))
        self.assertTrue(10 < info['seconds'] < 30)
        self.assertIn('#1', info['kicker'])
        self.assertEqual(Image.open(work / 'f0000.jpg').size, (1080, 1920))


    def test_map_is_cut_in_after_two_scenes(self):
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        ins = pathlib.Path(tempfile.mkdtemp())
        for i in range(30):
            Image.new('RGB', (1080, 1920), (1, 2, 3)).save(ins / f'f{i:04d}.jpg')
        work = pathlib.Path(tempfile.mkdtemp())
        plain = footage.make(pathlib.Path(tempfile.mkdtemp()), ff, [], None, 'pylons')
        info = footage.make(work, ff, [], None, 'pylons', {'dir': ins, 'frames': 30, 'voices': []})
        self.assertEqual(info['frames'], plain['frames'] + 30)
        self.assertEqual(len(list(work.glob('f*.jpg'))), info['frames'])


class Turns(unittest.TestCase):
    def test_noon_tries_news_first(self):
        self.assertEqual(agent.footage_turn([], 'noon'), 'after_news')

    def test_evenings_alternate(self):  # once every format has had its fair go
        tried = [{'type': f'reel|{f}', 'posted': 1000 + n} for f in agent.REEL_FORMATS for n in range(agent.FAIR_GO)]
        self.assertTrue(agent.footage_turn(tried, 'pm'))
        self.assertFalse(agent.footage_turn(tried + [posted(20, 'reel|footage|topic:x')], 'pm'))
        self.assertTrue(agent.footage_turn(tried + [posted(20, 'reel|race', 2), posted(20, 'reel|footage|topic:x', 1)], 'pm'))

    def test_evenings_test_untried_formats_first(self):  # Max, 20 Dec: barely tested Reels get a few goes
        self.assertFalse(agent.footage_turn([], 'pm'))
        self.assertEqual(agent.footage_turn([], 'noon'), 'after_news', 'lunchtime keeps the proven Reels')

    def test_test_input_wins(self):
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'footage'}):
            self.assertTrue(agent.footage_turn([], 'am'))
        with mock.patch.dict(os.environ, {'REEL_FORMAT': 'race'}):
            self.assertFalse(agent.footage_turn([], 'pm'))

    def test_cover_url_replaces_the_frame(self):
        calls = []
        def graph(path, method='GET', **p):
            calls.append(p)
            return 200, {'id': '1'}
        with mock.patch.object(agent, 'graph', graph), mock.patch.object(agent, 'wait_ready'), mock.patch.object(agent, 'REEL_TRIAL', False):
            agent.publish_reel('https://x/v.mp4', 'cap', 1200, 'https://x/c.jpg')
        self.assertEqual(calls[0].get('cover_url'), 'https://x/c.jpg')
        self.assertNotIn('thumb_offset', calls[0])

    def test_headline_falls_back_without_claude(self):  # whole words or none: 25 to 27 Dec covers read "Guess how much of Britain's power came"
        with mock.patch.dict(sys.modules, {'anthropic': None}), mock.patch.object(agent, '_claude', None), mock.patch.object(agent, 'SUBSCRIPTION', False):
            self.assertEqual(agent.reel_headline({'voice': [[0, 'Was Britain windy yesterday?']], 'caption': 'x'}), 'Was Britain windy yesterday?')
            h = agent.reel_headline({'voice': [[0, 'Quick one: how windy was Britain yesterday, compared with the week before?']], 'caption': 'x'})
        self.assertEqual(h, "Where Britain's power came from")

    def test_one_claude_client_per_run(self):  # 23 Dec: every new client signs in to Claude again, and a second sign-in in one run is refused
        made = []
        fake = types.SimpleNamespace(Anthropic=lambda: made.append(1) or object())
        with mock.patch.dict(sys.modules, {'anthropic': fake}), mock.patch.object(agent, '_claude', None):
            self.assertIs(agent.claude(), agent.claude())
        self.assertEqual(len(made), 1)

class Places(unittest.TestCase):
    def test_a_blocked_photo_stays_out_of_a_scene(self):  # 27 Dec: Pembroke's 2011 photo shows cranes, a year before it opened
        path, _ = footage.place_photo('Pembroke')
        self.assertFalse(path and path.name == 'st-pembroke.jpg')

    def test_bars_grow_to_their_true_sizes(self):  # our own figures when no photo can show the thing (Anglesey, 27 Dec)
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            n = footage.bars_frames({'items': [['Big', 3260], ['Small', 470]], 'unit': 'MW'}, 2, d, 0, (154, 130, 214))
            self.assertEqual(n, round(2 * footage.FPS))
            last = Image.open(d / f'f{n - 1:04d}.jpg').convert('RGB')
            def width(y):  # how far the purple bar reaches along a row
                xs = [x for x in range(0, 1080, 2) if (lambda p: p[0] > 120 and p[2] > 180 and p[1] < 160)(last.getpixel((x, y)))]
                return max(xs) - min(xs) if xs else 0
            big, small = width(660 + 70 + 20), width(660 + 250 + 70 + 20)
            self.assertAlmostEqual(small / big, 470 / 3260, delta=.03)

    def test_a_wide_photo_crops_around_what_its_of(self):  # 27 Dec: the middle of the Hywind photo is empty sea
        from PIL import ImageDraw
        img = Image.new('RGB', (1500, 1000), 'white')
        ImageDraw.Draw(img).rectangle((280, 400, 320, 600), fill='black')  # a turbine a fifth of the way across
        self.assertEqual(cover.fill(img).getpixel((540, 960)), (255, 255, 255))
        self.assertLess(sum(cover.fill(img, .2).getpixel((540, 960))), 100)
        self.assertEqual(cover.fill(img, .5).tobytes(), cover.fill(img).tobytes())
        reel = footage.HERE / 'photos' / 'reel'
        self.assertLess(footage.focus_x(reel / 'kind-floating-wind-hywind.jpg'), .3)
        self.assertEqual(footage.focus_x(reel / 'pl-wylfa.jpg'), .5)

    def test_people_clips_are_off_topic(self):
        self.assertTrue(footage.people('sea, surfer, waves'))
        self.assertTrue(footage.people('beach, wind turbine'))
        self.assertFalse(footage.people('wind turbine, offshore, sea'))

    def test_clips_must_match_the_scene(self):  # Max, 15 Dec: a peacock for football fans, a bonfire for a power station
        fans = {'q': 'football fans watching tv', 'need': ['football', 'soccer', 'stadium', 'television']}  # from the retired kettles topic
        plant = {'q': 'power station night', 'need': ['power', 'plant', 'station', 'industrial', 'industry', 'chimney', 'factory', 'cooling']}
        self.assertFalse(footage.on_topic('peacock, bird, fan, feathers', fans['q'], fans.get('need')))
        self.assertTrue(footage.on_topic('football, stadium, crowd', fans['q'], fans.get('need')))
        self.assertFalse(footage.on_topic('fire, flames, bonfire, night', plant['q'], plant.get('need')))
        self.assertTrue(footage.on_topic('power plant, chimney, smoke', plant['q'], plant.get('need')))
        self.assertTrue(footage.on_topic('wind turbines, sea, energy', 'wind turbines sea aerial'))
        self.assertFalse(footage.on_topic('wind turbines, energy', 'wind turbines sea aerial'), 'without a must list, every subject word')
        self.assertFalse(footage.on_topic('sunset, sky, clouds', 'wind farm sunset'))
        for t in footage.TOPICS:  # every scene has a subject word to match on
            for s in t['scenes']:
                self.assertTrue(s.get('need') or [w for w in s['q'].split() if w.lower() not in footage.GENERIC], s['q'])

    def test_wrong_clips_the_audit_found_are_turned_down(self):  # 20 Dec: about half the posted stock clips were wrong
        scene = {(t['id'], n): s for t in footage.TOPICS for n, s in enumerate(t['scenes'])}
        fits = lambda tags, key, abroad=(): footage.on_topic(tags, scene[key]['q'], scene[key].get('need'), scene[key].get('must'), abroad)
        self.assertFalse(fits('coffee, hot-drink, coffee machine, espresso', ('wash30', 0)))
        self.assertTrue(fits('laundry, washing machine, front-loading washer', ('wash30', 0)))
        self.assertFalse(fits('crocodile, reptile, wildlife, water', ('wash30', 2)))
        self.assertFalse(fits('wind turbine, wind farm, renewable energy, clean', ('wash30', 3)))
        self.assertFalse(fits('storm, thunderstorm, ocean, sky, rain, waves, wind', ('hornsea', 3)))
        self.assertTrue(fits('wind farm, offshore, wind turbines, sea', ('hornsea', 3)))
        self.assertFalse(fits('storm, thunderstorm, ocean, sky, rain, waves, wind', ('cutout', 1)))
        self.assertFalse(fits('cathedral, gothic, architecture, tower', ('calderhall', 2)))
        self.assertFalse(fits('Seoul, South Korea, city, night, aerial view', ('calderhall', 3)))
        self.assertFalse(fits('chernobyl, nuclear, power plant, abandoned', ('hinkley', 1)))
        self.assertFalse(fits('river, ship, evening, ferry, sunset', ('lng', 0)))
        self.assertTrue(fits('geothermal, steam, iceland', ('iceland', 1), ['iceland']), 'a topic abroad can show its own country')
        self.assertFalse(fits('wind turbines, denmark, sea', ('hornsea', 3)), 'but not for a British place')

    def test_every_stock_scene_says_what_its_clip_must_show(self):
        for t in footage.TOPICS:
            for s in t['scenes']:
                if not (s.get('map') or footage.place_photo(s.get('place'))[0]):
                    self.assertTrue(s.get('must'), (t['id'], s['q']))

    def test_map_scene_draws_a_locator(self):
        with tempfile.TemporaryDirectory() as d:
            n = footage.locator_frames({'lat': 53.885, 'lon': 1.791, 'name': 'Hornsea 2', 'from': {'lat': 53.912, 'lon': -0.168}}, 1.0, pathlib.Path(d), 0, (88, 160, 220))
            self.assertEqual(n, 30)
            self.assertEqual(Image.open(pathlib.Path(d) / 'f0029.jpg').size, (1080, 1920))

    def test_map_spots_are_in_britain(self):
        for t in footage.TOPICS:
            for s in t['scenes']:
                for m in (s['map'].get('pins') or [s['map']]) if s.get('map') else ():
                    self.assertTrue(49.5 < m['lat'] < 61 and -8.7 < m['lon'] < (10 if s['map'].get('cables') else 2.6), t['id'])
                    self.assertTrue(m['name'])

    def test_no_kettles_and_no_tangent_maps(self):  # Max, 16 Dec review: no kettles; a household tip or history story gets no regional map
        ids = {t['id']: t for t in footage.TOPICS}
        self.assertNotIn('kettles', ids)
        for k in ('wash30', 'led', 'heatpump', 'iceland', 'blackout2019'):
            self.assertEqual(ids[k].get('mapfuel'), 'none', k)
        self.assertTrue(any(s.get('map') for s in ids['viking']['scenes']))

    def test_two_pins_and_map_after_story(self):  # Max, 16 Dec: show both plants that tripped; the area map is no tangent mid-story
        t = next(t for t in footage.TOPICS if t['id'] == 'blackout2019')
        self.assertEqual(len(t['scenes'][1]['map']['pins']), 2)
        import inspect
        self.assertIsNone(inspect.signature(footage.make).parameters['insert_after'].default)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(footage.locator_frames(t['scenes'][1]['map'], 1, pathlib.Path(d), 0, (90, 200, 150)), footage.FPS)

    def test_site_call_is_search_your_area(self):  # Max, 13 Dec: never ask for a postcode, it reads like we want to know where you live
        self.assertIn('Search your area', footage.CTA_LINE)
        self.assertNotIn('postcode', footage.CTA_LINE.lower())
        self.assertNotIn('postcode', agent.SITE_CTA.lower())

class Routes(unittest.TestCase):  # Max, 23 Dec: "when you talk about an undersea cable you showed one under land, not the actual location"
    @staticmethod
    def on_land(lat, lon, rings):
        hit = False
        for ring in rings:
            inside, j = False, len(ring) - 1
            for i in range(len(ring)):
                (xi, yi), (xj, yj) = ring[i], ring[j]
                if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                    inside = not inside
                j = i
            hit = hit or inside
        return hit

    def test_cables_run_under_the_sea(self):
        rings = []
        for f in json.loads((ROOT / 'data' / 'land.json').read_text(encoding='utf8'))['features']:
            g = f['geometry']
            rings += [poly[0] for poly in (g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']])]
        rings.append([(lo, la) for la, lo in footage.MANX])  # the Western Link goes round the Isle of Man
        for key, c in footage.routes()['cables'].items():
            a, b = c['sea']
            pts = c['points']
            self.assertTrue(0 < a < b < len(pts) - 1, key)  # a station on land at each end, then the beach
            for i in range(a, b):
                for f in (.1, .3, .5, .7, .9):
                    lat, lon = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f
                    self.assertFalse(self.on_land(lat, lon, rings), (key, i, round(lat, 3), round(lon, 3)))

    def test_cable_maps_follow_the_cable_from_pin_to_pin(self):
        R = footage.routes()
        cables = [s['map'] for t in footage.TOPICS for s in t['scenes'] if s.get('map', {}).get('cables')]
        self.assertEqual(len(cables), 2)  # Viking Link and North Sea Link
        for t in footage.TOPICS:
            for s in t['scenes']:
                self.assertNotIn('link', s.get('map', {}), 'no straight lines for cables')
        for m in cables:
            for k in m['cables']:
                ends = [R['cables'][k]['points'][0], R['cables'][k]['points'][-1]]
                self.assertEqual([[p['lat'], p['lon']] for p in m['pins']], ends, k)

    def test_pylon_lines_are_the_real_ones_and_credited(self):
        R = footage.routes()
        self.assertEqual(set(R['lines']), {'west', 'east'})
        for key, line in R['lines'].items():
            self.assertGreater(len(line), 20, key)  # the real route, bends and all
            self.assertTrue(line[0][0] > 55.7 and line[-1][0] < 55.0, key)  # Scotland to England, north to south
        self.assertIn('OpenStreetMap', footage.map_credit({'lines': ['west']}))
        self.assertEqual(footage.map_credit({'pins': [{'lat': 55.0, 'lon': -2.0, 'name': 'Hexham'}]}), '')

    def test_pins_take_their_fuels_colour(self):  # Max, 23 Dec: gas plants had blue dots, "not red, like usual"
        blue = cover.FUEL['wind']
        self.assertEqual(footage.colour_of({'fuel': 'gas'}, blue), cover.FUEL['gas'])
        self.assertEqual(footage.colour_of({}, blue), blue)
        self.assertEqual(footage.colour_of({'colour': '#2aa952'}, blue), (42, 169, 82))
        self.assertEqual(footage.colour_of({'fuel': 'none'}, blue), footage.NEUTRAL)
        mixed = {'map': {'pins': [{'name': 'Hornsea', 'fuel': 'wind'}, {'name': 'Little Barford', 'fuel': 'gas'}]}}
        self.assertEqual(footage.scene_tone(mixed, cover.FUEL['imports']), cover.FUEL['imports'], 'mixed fuels keep the Reel colour')
        self.assertEqual(footage.scene_tone({'tone': 'gas', 'place': 'Peterhead'}, blue), cover.FUEL['gas'])
        t = next(t for t in footage.TOPICS if t['id'] == 'blackout2019')
        self.assertEqual([p['fuel'] for p in t['scenes'][1]['map']['pins']], ['wind', 'gas'])

    def test_route_map_draws(self):
        with tempfile.TemporaryDirectory() as d:
            spot = {'lines': ['west', 'east'], 'cables': ['western'], 'named': ['western'], 'flow': True, 'name': '',
                    'regions': [{'lat': 56.35, 'lon': -3.75, 'name': 'Scotland'}], 'key': [['Approved', '#2aa952']]}
            self.assertEqual(footage.locator_frames(spot, .5, pathlib.Path(d), 0, cover.FUEL['wind']), 15)
            self.assertEqual(Image.open(pathlib.Path(d) / 'f0014.jpg').size, (1080, 1920))


class FreshClips(unittest.TestCase):  # Max, 20 Dec: the most popular match won every time, so clips came back
    def search(self, avoid):
        mk = lambda i, likes: {'id': i, 'duration': 20, 'tags': 'wind turbine, wind farm', 'likes': likes, 'downloads': 0,
                               'videos': {'large': {'url': f'https://x/{i}.mp4', 'height': 1080}}}
        calls = []

        class Reply(io.BytesIO):
            def __enter__(self):
                return self

        def opener(req, timeout=0):
            calls.append(req.full_url)
            return Reply(json.dumps({'hits': [mk(1, 900), mk(2, 500), mk(3, 100)]}).encode() if 'api/videos' in req.full_url else b'v' * 60_000)
        with mock.patch.dict(os.environ, {'PIXABAY_API_KEY': 'k'}), mock.patch.object(footage.urllib.request, 'urlopen', opener):
            return footage.pixabay('wind turbine', 4, pathlib.Path(tempfile.mkdtemp()), 0, None, avoid), calls

    def test_most_popular_clip_first(self):
        (path, cid), calls = self.search(set())
        self.assertEqual(cid, '1')
        self.assertIn('per_page=80', calls[0])

    def test_skips_clips_recent_reels_showed(self):
        (path, cid), _ = self.search({'1'})
        self.assertEqual(cid, '2')

    def test_reels_only_use_approved_clips_never_twice(self):  # 20 Dec: by-word matching was wrong too often
        asked = []
        with mock.patch.object(footage, 'pixabay_id', side_effect=lambda c, *a: asked.append(str(c)) or (None, None)), \
                mock.patch.object(footage, 'pixabay', side_effect=AssertionError('no searching at post time')):
            footage.make(pathlib.Path(tempfile.mkdtemp()), imageio_ffmpeg.get_ffmpeg_exe(), [{'type': 'reel|footage|topic:cutout|clips:71122'}], None, 'cutout')
        scenes = next(t for t in footage.TOPICS if t['id'] == 'cutout')['scenes']
        want = [str(c) for s in scenes for c in s.get('clips', []) if str(c) != '71122']
        self.assertGreater(len(want), 2)
        self.assertEqual(asked, want, 'the approved clips in scene order, skipping one a Reel showed')

    def test_clips_used_reads_the_tags_and_the_old_list(self):
        used = footage.clips_used([{'type': 'reel|footage|topic:x|clips:11,12'}, {'type': 'picture|x'}])
        self.assertTrue({'11', '12'} <= used)
        self.assertTrue({str(c) for c in json.loads(footage.USED_BEFORE.read_text())} <= used)


class FairGo(unittest.TestCase):  # Max, 20 Dec: retire weak Reels, but barely tested ones get a few goes first
    DAY = 86400 * 1000

    def reel(self, kind, views=None, days_ago=10):
        return {'type': f'reel|{kind}', 'posted': int(time.time() * 1000 - days_ago * self.DAY), 'stats': {'views': views} if views is not None else None}

    def typical(self):  # six ordinary Reels of other kinds, about 200 views each: the bar is twice that
        return [self.reel(f'other{n}', v) for n, v in enumerate((150, 180, 200, 200, 220, 250))]

    def test_three_flops_retire_a_format(self):
        h = self.typical() + [self.reel('world', v) for v in (120, 130, 150)]
        self.assertIn('world', agent.weak_formats(h))
        self.assertEqual(agent.reel_plan(h, 'pm')[0][-1], 'world', 'retired: only if nothing else has a story')

    def test_two_flops_are_not_a_fair_go(self):
        self.assertNotIn('world', agent.weak_formats(self.typical() + [self.reel('world', v) for v in (120, 130)]))

    def test_one_hit_in_three_keeps_a_format(self):
        self.assertNotIn('world', agent.weak_formats(self.typical() + [self.reel('world', v) for v in (120, 900, 130)]))

    def test_a_reel_is_judged_after_its_trial_days(self):
        h = self.typical() + [self.reel('world', v) for v in (120, 130)] + [self.reel('world', 100, days_ago=1)]
        self.assertNotIn('world', agent.weak_formats(h))

    def test_no_judging_without_enough_reels(self):
        self.assertFalse(agent.weak_formats([self.reel('world', v) for v in (10, 20, 30)]))

    def test_untried_formats_go_first_but_never_twice_running(self):
        tried = [self.reel(f, days_ago=20 + n) for f in agent.REEL_FORMATS if f != 'world' for n in range(agent.FAIR_GO)]
        self.assertEqual(agent.reel_plan(tried + [self.reel('world', days_ago=30)], 'pm')[0][0], 'world')
        self.assertNotEqual(agent.reel_plan(tried + [self.reel('world', days_ago=0)], 'pm')[0][0], 'world')

    def test_a_weak_side_gives_its_turns_away(self):
        h = self.typical() + [self.reel('coming', v) for v in (100, 110, 120)] + [self.reel('footage', days_ago=0)]
        self.assertFalse(agent.data_turn(h), 'the data series flopped three times: footage keeps the slot')
        h = self.typical() + [self.reel('news', v) for v in (100, 110, 120)]
        self.assertIs(agent.footage_turn(h, 'noon'), True, 'a news Reel that never got past its trial audience stops leading lunchtime')


class Variety(unittest.TestCase):  # Max, 14 Dec: nearly every Reel was about wind
    def test_recent_fuels(self):
        h = [{'type': 'reel|price|subj:regions', 'posted': 3}, {'type': 'reel|news|fuel:solar', 'posted': 2}, {'type': 'picture|x', 'posted': 4}]
        self.assertEqual(agent.recent_fuels(h), {'wind', 'solar'})

    def test_wind_formats_wait_after_wind(self):
        order, _ = agent.reel_plan([{'type': 'reel|race|subj:regions', 'posted': 1}], 'pm')
        self.assertFalse(set(order[:3]) & set(agent.WIND_FORMATS))

    def test_footage_skips_the_recent_fuel(self):
        t = footage.pick([], avoid={'hydro'})
        self.assertNotEqual(t.get('colour'), 'hydro')


if __name__ == '__main__':
    unittest.main()
