"""Footage Reel and headline cover tests. Offline: no Pexels key, so every scene uses our own photos.

Run: python -m unittest discover -s tests -v
"""
import datetime as dt, io, json, os, pathlib, re, sys, tempfile, unittest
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

    def test_evenings_alternate(self):
        self.assertTrue(agent.footage_turn([], 'pm'))
        self.assertFalse(agent.footage_turn([posted(20, 'reel|footage|topic:x')], 'pm'))
        self.assertTrue(agent.footage_turn([posted(20, 'reel|race', 2), posted(20, 'reel|footage|topic:x', 1)], 'pm'))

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

    def test_headline_falls_back_without_claude(self):
        with mock.patch.dict(sys.modules, {'anthropic': None}):
            h = agent.reel_headline({'voice': [[0, 'Quick one: how windy was Britain yesterday?']], 'caption': 'x'})
        self.assertTrue(h.startswith('Quick one'))

class Places(unittest.TestCase):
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
        self.assertTrue(footage.on_topic('wind turbines, energy', 'wind turbines sea aerial'))
        self.assertFalse(footage.on_topic('sunset, sky, clouds', 'wind farm sunset'))
        for t in footage.TOPICS:  # every scene has a subject word to match on
            for s in t['scenes']:
                self.assertTrue(s.get('need') or [w for w in s['q'].split() if w.lower() not in footage.GENERIC], s['q'])

    def test_map_scene_draws_a_locator(self):
        with tempfile.TemporaryDirectory() as d:
            n = footage.locator_frames({'lat': 53.885, 'lon': 1.791, 'name': 'Hornsea 2', 'from': {'lat': 53.912, 'lon': -0.168}}, 1.0, pathlib.Path(d), 0, (88, 160, 220))
            self.assertEqual(n, 30)
            self.assertEqual(Image.open(pathlib.Path(d) / 'f0029.jpg').size, (1080, 1920))

    def test_map_spots_are_in_britain(self):
        for t in footage.TOPICS:
            for s in t['scenes']:
                for m in (s['map'].get('pins') or [s['map']]) if s.get('map') else ():
                    self.assertTrue(49.5 < m['lat'] < 61 and -8.7 < m['lon'] < (10 if s['map'].get('link') else 2.6), t['id'])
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
