"""The regional forecast backup: when the feed is down, the build carries on from our last good forecast."""
import datetime as dt, json, pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import forecast_backup as fb  # noqa: E402

UTC = dt.timezone.utc


def stored(start='2026-12-19T00:00Z', slots=96):
    return {'taken': '2026-12-19T18:07:00Z', 'start': start,
            'regions': {'1': list(range(slots)), '2': list(range(100, 100 + slots))},
            'mix': {'18': [[k] for k in range(slots)]}}


class Extend(unittest.TestCase):
    def test_inside_range_keeps_values(self):
        regions, mix = fb.extend(stored(), dt.datetime(2026, 12, 19, 12, tzinfo=UTC), dt.datetime(2026, 12, 19, 13, tzinfo=UTC))
        self.assertEqual(regions[1], [24, 25])
        self.assertEqual(mix[18], [[24], [25]])

    def test_past_the_end_repeats_latest_day_same_time(self):
        start = dt.datetime(2026, 12, 21, 0, tzinfo=UTC)  # stored data ends at the start of 21 Dec
        regions, _ = fb.extend(stored(), start, start + dt.timedelta(hours=72))
        self.assertEqual(len(regions[1]), 144)
        self.assertEqual(regions[1][0], 48)       # 00:00 comes from 20 Dec 00:00
        self.assertEqual(regions[1][27], 75)      # 13:30
        self.assertEqual(regions[1][48 + 27], 75)  # and the same every later day
        self.assertEqual(regions[2][100], 100 + 48 + 4)

    def test_short_backup_refused(self):
        with self.assertRaises(ValueError):
            fb.extend(stored(slots=20), dt.datetime(2026, 12, 19, tzinfo=UTC), dt.datetime(2026, 12, 20, tzinfo=UTC))

    def test_reads_page_snapshot(self):
        page = '<script>const SNAPSHOT = ' + json.dumps({**stored(), 'fuels': ['gas'], 'prices': []}) + ';\nconst X = 1;</script>'
        self.assertEqual(fb.from_page(page)['start'], '2026-12-19T00:00Z')

    def test_too_old_refused(self):
        import os, tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
            json.dump(stored(), f)
        os.environ['FORECAST_BACKUP_FILE'] = f.name
        try:
            with self.assertRaises(RuntimeError):
                fb.estimate(dt.datetime(2026, 12, 30, tzinfo=UTC), dt.datetime(2026, 12, 30, 12, tzinfo=UTC))
            got = fb.estimate(dt.datetime(2026, 12, 21, tzinfo=UTC), dt.datetime(2026, 12, 21, 12, tzinfo=UTC))
            self.assertEqual(got['taken'], '2026-12-19T18:07:00Z')
            self.assertEqual(len(got['regions'][1]), 120)
        finally:
            del os.environ['FORECAST_BACKUP_FILE']
            os.unlink(f.name)


if __name__ == '__main__':
    unittest.main()
