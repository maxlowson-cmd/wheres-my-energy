"""The data Reels (Max asked for all four series, 17 Dec 2026): coming to your area, just switched on, the battery boom,
built vs blocked. Stories come from data/repd.csv; drawing is checked on one short map."""
import os, pathlib, sys, tempfile, unittest
from unittest import mock

os.environ.setdefault('SOCIAL_KEY', 'test-key')

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import coming  # noqa: E402
import agent  # noqa: E402


class Stories(unittest.TestCase):
    def test_every_series_has_a_story(self):
        for name, fn in coming.SERIES.items():
            st = fn(()) if name != 'coming' else fn((), 'East Midlands')
            with self.subTest(name):
                self.assertIsNotNone(st)
                self.assertGreaterEqual(len(st['scenes']), 4)
                for headline, line, _ in st['scenes']:
                    self.assertTrue(headline and line.endswith(('.', '?')), line)
                    self.assertNotIn('gigawatts battery', line)  # 'a 1.2 gigawatt battery'
                self.assertNotIn('postcode', st['caption'].lower())

    def test_each_cover_says_something_the_label_doesnt(self):  # Max, 28 Dec: covers read "JUST SWITCHED ON / Just switched on"
        for name, fn in coming.SERIES.items():
            st = fn(()) if name != 'coming' else fn((), 'East Midlands')
            with self.subTest(name):
                self.assertNotEqual(st['headline'].lower(), st['kicker'].lower())
                self.assertLessEqual(len(st['headline']), 40, st['headline'])
                if name != 'coming':
                    self.assertRegex(st['headline'], r'\d', 'a number from the Reel itself')

    def test_regions_take_turns(self):
        first = coming.pick_region([])
        self.assertNotEqual(coming.pick_region([{'type': f'reel|coming|region:{first}', 'posted': 1}]), first)

    def test_national_series_wait_six_weeks(self):
        today = agent.dt.date.today().isoformat()
        told = [{'type': f'reel|coming|series:{s}', 'day': today} for s in coming.SLOW]
        self.assertEqual(coming.pick_series(told), 'coming')
        self.assertIn(coming.pick_series([]), coming.SLOW)

    def test_sizes_read_naturally(self):
        self.assertEqual(coming.size(1200), '1.2 gigawatts')
        self.assertEqual(coming.size(1200, adj=True), '1.2 gigawatt')
        self.assertEqual(coming.size(500, True), '500 MW')

    def test_footage_slot_alternates_with_data(self):
        with mock.patch.dict(os.environ, {'REEL_FORMAT': ''}):
            self.assertTrue(agent.data_turn([{'type': 'reel|footage|x', 'posted': 2}, {'type': 'reel|coming|x', 'posted': 1}]))
            self.assertFalse(agent.data_turn([{'type': 'reel|coming|x', 'posted': 2}, {'type': 'reel|footage|x', 'posted': 1}]))

    def test_map_draws(self):
        f = coming.facts('North East')
        with tempfile.TemporaryDirectory() as d:
            n = coming.map_frames(f, .5, pathlib.Path(d), 0, coming.GB, coming.bounds(f['projects']))
            self.assertEqual(n, coming.FPS // 2)
            self.assertTrue((pathlib.Path(d) / 'f0000.jpg').exists())


if __name__ == '__main__':
    unittest.main()
