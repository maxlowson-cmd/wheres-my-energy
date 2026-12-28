"""Underground water levels in boreholes."""
import datetime as dt, json, pathlib, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
import fetch_ground, water

PLACES = json.loads((ROOT / 'data' / 'ground_list.json').read_text(encoding='utf8'))['places']
NOW = json.loads((ROOT / 'data' / 'ground.json').read_text(encoding='utf8'))


class Ground(unittest.TestCase):
    def test_normal_moves_smoothly(self):
        months = [[m + i for i in range(5)] for m in range(12)]
        self.assertEqual(fetch_ground.normal(months, dt.date(2026, 3, 15)), [2, 3, 4, 5, 6])
        self.assertEqual(fetch_ground.normal(months, dt.date(2026, 6, 30))[0], 5.5)
        self.assertAlmostEqual(fetch_ground.normal(months, dt.date(2026, 1, 1))[0], 11 * 14 / 31)  # between December and January

    def test_rank(self):
        p = {'range': [0, 20], 'months': [[4, 8, 10, 12, 16]] * 12}
        self.assertEqual([fetch_ground.rank(p, dt.date(2026, 5, 5), x) for x in (-6, 1, 6, 10, 14, 18, 26)], [None, -2, -1, 0, 1, 2, None])  # the ends can't be right

    def test_the_list(self):
        self.assertGreater(len(PLACES), 100)
        self.assertEqual(len({p['measure'] for p in PLACES}), len(PLACES))
        for p in PLACES:
            self.assertTrue(49.8 < p['lat'] < 55.9 and -6.5 < p['lon'] < 1.9, p['name'])
            self.assertGreaterEqual(p['years'], 10)
            self.assertTrue(len(p['months']) == 12 and all(m == sorted(m) and len(m) == 5 for m in p['months']), p['name'])

    def test_the_page_file(self):
        made = dt.date.fromisoformat(NOW['made'])
        rows = water.ground(made)
        self.assertGreater(len(rows), 100)
        self.assertTrue(all(r[3] in (-2, -1, 0, 1, 2) for r in rows))
        self.assertEqual(water.ground(made + dt.timedelta(120)), [])


if __name__ == '__main__':
    unittest.main()
