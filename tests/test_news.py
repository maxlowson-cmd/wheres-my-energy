"""social/news.py: yesterday's record, counted in days of the calendar, and only claimed when the data covers the stretch."""
import datetime as dt, pathlib, sys, unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import news

END = dt.date(2026, 12, 27)  # the morning the Reel is made: yesterday is the 26th


def slots(winds, missing=()):
    """Half hours for each day, oldest first, with the day's wind share from winds (the last is yesterday); days in missing
    have no data at all, as when the grid data has a gap."""
    out, first = [], END - dt.timedelta(days=len(winds))
    for i, wind in enumerate(winds):
        day = first + dt.timedelta(days=i)
        if i in missing:
            continue
        start = dt.datetime.combine(day, dt.time(), tzinfo=news.LONDON).astimezone(dt.timezone.utc)
        for h in range(48):
            at = start + dt.timedelta(minutes=30 * h)
            out.append((at.strftime('%Y-%m-%dT%H:%MZ'), {18: [60 - wind, wind, 15, 8, 5, 0, 1, 0, 0]}))  # gas, wind, nuclear, ...
    return out


class Records(unittest.TestCase):
    def test_a_record_with_nothing_higher_counts_the_whole_year_not_the_days_with_data(self):
        # Boxing Day 2026: the windiest day in a year, but 10 days without data made the caption say "the most in 355 days"
        winds = [30 + (i % 10) for i in range(365)] + [55]
        story = news.story(slots(winds, missing={40, 80, 120, 160, 200, 240, 280, 300, 340, 360}))
        self.assertEqual((story['kind'], story['fuel'], story['since']), ('high', 'wind', None))
        self.assertEqual(story['days'], 365)  # the page says "in a whole year" from 360

    def test_a_most_since_still_counts_the_days_in_between(self):
        winds = [30] * 99 + [56] + [30 + (i % 5) for i in range(19)] + [55]  # yesterday beaten only by the day 20 days back
        story = news.story(slots(winds, missing={105}))  # one day in 19 missing is fine
        self.assertEqual((story['kind'], story['fuel'], story['days']), ('high', 'wind', 19))
        self.assertEqual(story['since'], (END - dt.timedelta(days=21)).isoformat())

    def test_no_record_when_too_much_of_its_stretch_is_missing(self):
        winds = [30] * 99 + [56] + [30 + (i % 5) for i in range(19)] + [55]
        story = news.story(slots(winds, missing={102, 105, 108, 111, 114}))  # 5 of the 19 days: one of them might have beaten it
        self.assertEqual(story['kind'], 'swing')


if __name__ == '__main__':
    unittest.main()
