"""The levels estimated from satellite heights."""
import datetime as dt, json, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
import fetch_heights, water

LIST = json.loads((ROOT / 'data' / 'heights_list.json').read_text(encoding='utf8'))
NOW = json.loads((ROOT / 'data' / 'heights.json').read_text(encoding='utf8'))
HEAD = 'lake_id,time_str,wse,wse_u,quality_f,dark_frac\n'


class Heights(unittest.TestCase):
    def test_poor_readings_are_dropped(self):
        rows = [f'1,2026-0{m}-0{d}T10:00:00Z,{100 + m / 10},.1,0,.1' for m in range(1, 7) for d in (1, 5)]
        bad = ['1,no_data,-999999999999.0,-999999999999.0,-999,-999999999999.0', '1,2026-03-03T10:00:00Z,130,.1,0,.1', '1,2026-03-04T10:00:00Z,100.3,.1,3,.1', '1,2026-04-03T10:00:00Z,100.4,.1,1,.9',
               '1,2026-05-01T22:00:00Z,101,.5,2,.1']  # none, a spike, bad quality, mostly dark, and a worse second look at the same day
        got = fetch_heights.heights(HEAD + '\n'.join(rows[:6] + bad + rows[6:]))
        self.assertEqual([h for _, h in got], [100 + m / 10 for m in range(1, 7) for _ in (1, 5)])
        self.assertEqual(fetch_heights.heights(''), [])

    def test_height_to_level(self):
        self.assertEqual([fetch_heights.full(h, 100, 10) for h in (101, 100, 95, 80)], [100, 100, 50, 0])
        seen = [(dt.date(2025, 12, 1) + dt.timedelta(10 * i), 100 - i / 10) for i in range(39)]
        row = fetch_heights.work_out({'top': 100, 'depth': 10}, seen)
        self.assertEqual((row['full'], row['on'], row['year_ago']), (60, '2026-12-16', 100))
        self.assertIsNone(fetch_heights.work_out({'top': 100, 'depth': 10}, seen[:5]))

    def test_the_list(self):
        published = {tuple(r) for p in json.loads((ROOT / 'data' / 'levels.json').read_text(encoding='utf8'))['places'].values() for r in p['reservoirs']}
        self.assertEqual(len({p.get('lake') or p['gauge'] for p in LIST['places']}), len(LIST['places']))
        self.assertFalse(published & {(p['name'], p['lat']) for p in LIST['places']})  # a published level always wins
        self.assertTrue(LIST['check']['typical'] <= 5 and LIST['check']['within10'] >= .85)

    def test_always_shown_as_an_estimate(self):
        ls = water.estimates(dt.date.fromisoformat(NOW['made']))
        self.assertGreater(len(ls), 50)
        for p in ls:
            self.assertEqual(p['full'] % 5, 0)
            self.assertIn('about', water.level(p))
            self.assertIn('estimate', p['say'][0])
        self.assertEqual(water.estimates(dt.date.fromisoformat(NOW['made']) + dt.timedelta(90)), [])


if __name__ == '__main__':
    unittest.main()
