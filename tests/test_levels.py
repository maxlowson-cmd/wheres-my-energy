import datetime as dt, json, pathlib, sys, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
import fetch_levels, refill, water

R = json.loads((ROOT / 'data' / 'refill.json').read_text(encoding='utf8'))
L = json.loads((ROOT / 'data' / 'levels.json').read_text(encoding='utf8'))
H = json.loads((ROOT / 'data' / 'level_history.json').read_text(encoding='utf8'))['levels']
ON = dt.date(2026, 12, 22)


def est(key, level, before, ahead=None, on=ON):
    p = R['places'][key]
    return refill.estimate(R['weights'], level, before, on, p['rain'], ahead, p['habit'])


class Levels(unittest.TestCase):
    def test_chances_move_the_right_way(self):
        low, high = est('rutland', 40, 35), est('rutland', 80, 75)
        for a, b in zip(low, high):
            self.assertLess(a['chance'], b['chance'])
            self.assertGreater(a['need'], b['need'])
        self.assertEqual([e['chance'] for e in low], sorted(e['chance'] for e in low))
        dry, wet = ({ON + refill.DAY * (i + 1): mm for i in range(18)} for mm in (0, 12))
        self.assertLess(est('rutland', 65, 60, dry)[1]['chance'], est('rutland', 65, 60)[1]['chance'])
        self.assertGreater(est('rutland', 65, 60, wet)[1]['chance'], est('rutland', 65, 60)[1]['chance'])

    def test_no_guess_out_of_season_or_without_a_trend(self):
        self.assertIsNone(est('rutland', 65, 70, on=dt.date(2026, 7, 1)))
        self.assertIsNone(est('rutland', 65, None))

    def test_checked_against_winters_it_had_not_seen(self):
        for said, happened, cases in R['check']:
            self.assertLess(abs(said - happened), .08)
            self.assertGreater(cases, 100)

    def test_every_place_is_on_the_map(self):
        ours = {(r[2], r[0]) for r in json.loads((ROOT / 'data' / 'water.json').read_text(encoding='utf8'))['reservoirs']}
        self.assertEqual(set(R['places']), set(fetch_levels.CIRCLES) | set(fetch_levels.SOUTHERN.values()))
        for k, p in R['places'].items():
            self.assertGreaterEqual(len(p['rain']), 15, k)
            for name, lat in p['reservoirs']:
                self.assertIn((name, lat), ours)

    def test_a_wild_jump_is_refused(self):
        seen = {'bewl': {'2026-12-15': 39}}
        fetch_levels.merge(seen, {'bewl': {ON: 92}})
        self.assertNotIn('2026-12-22', seen['bewl'])
        fetch_levels.merge(seen, {'bewl': {ON: 42}})
        self.assertEqual(seen['bewl']['2026-12-22'], 42)

    def test_reads_the_digits_in_a_circle(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('needs pillow')
        known = json.loads((ROOT / 'data' / 'level_digits.json').read_text(encoding='utf8'))
        im = Image.new('RGB', (fetch_levels.SIDE, fetch_levels.SIDE), (255, 165, 0))
        x, y = fetch_levels.CIRCLES['bewl']
        for n, digit in enumerate('42'):
            dots = bin(int(known[digit][0], 16))[2:].zfill(216)
            for i, c in enumerate(dots):
                if c == '1':
                    im.putpixel((x - 14 + 15 * n + i % 12, y - 9 + i // 12), (0, 0, 0))
        self.assertEqual(fetch_levels.read(im, known), {'bewl': 42})

    def test_forecast_service_down_still_gives_an_answer(self):
        with mock.patch.object(fetch_levels, 'load', side_effect=OSError('busy')):
            self.assertEqual(fetch_levels.rain(R['places']), {})
        out = fetch_levels.work_out(R, L['seen'], {}, dt.date(2026, 12, 27), H)
        self.assertTrue(out['roadford']['odds'])
        self.assertNotIn('next', out['roadford'])

    def test_forecast_is_used(self):
        days = [str(dt.date(2026, 12, 6) + refill.DAY * i) for i in range(35)]
        reply = [{'daily': {'time': days, 'precipitation_sum': [2.0] * 35}} for _ in R['places']]
        with mock.patch.object(fetch_levels, 'load', return_value=reply):
            ahead = fetch_levels.rain(R['places'])
        out = fetch_levels.work_out(R, L['seen'], ahead, dt.date(2026, 12, 27), H)
        self.assertEqual(out['roadford']['next'], 28)

    def test_last_year_and_normal(self):
        at = {dt.date(y, m, d): v for y in range(2018, 2026) for m, d, v in ((11, 30, 60), (12, 31, 91))}
        at[dt.date(2025, 11, 30)], at[dt.date(2025, 12, 31)] = 20, 51
        self.assertEqual(fetch_levels.usual(at, dt.date(2026, 12, 21)), (41, 76, 8))  # 21 of the 31 days between the two readings
        self.assertEqual(fetch_levels.usual({dt.date(2025, 12, 22): 50}, ON), (50, None, 1))  # one year isn't a normal
        self.assertEqual(fetch_levels.usual({}, dt.date(2028, 2, 29))[1], None)
        for key, past in H.items():
            self.assertTrue(all(0 <= v <= 100 for v in past.values()), key)
            self.assertGreaterEqual(fetch_levels.usual({dt.date.fromisoformat(d): v for d, v in past.items()}, ON)[2], 7, key)

    def test_emptiest_come_first(self):
        full = [p['full'] for p in water.levels(dt.date.fromisoformat(L['made']))]
        self.assertEqual(full, sorted(full))

    def test_what_the_page_says(self):
        p = {'full': 65, 'mm': True, 'next': 30, 'odds': [{'by': '2027-01-31', 'chance': .2, 'normal': 60, 'need': 2.8}, {'by': '2027-03-31', 'chance': .71, 'normal': 163, 'need': .6}]}
        self.assertEqual(water.say(p, ON), ['Likely to be full by the end of March, with about a 7 in 10 chance.', 'It needs about 100 mm of rain by then. Normal is 160 mm.', 'About 30 mm is forecast in the next two weeks.'])
        self.assertEqual(water.say({'full': 60, 'mm': True}, ON), [])
        self.assertEqual(water.say({'full': 60, 'mm': True, 'normal': 84, 'year_ago': 77}, ON), ['Normal for this time of year is 84%. This time last year it was 77%.'])
        self.assertEqual(water.say({'full': 87, 'mm': True, 'held': True}, ON), ['Kept a little below full in winter, to leave room for flood water.'])


if __name__ == '__main__':
    unittest.main()
