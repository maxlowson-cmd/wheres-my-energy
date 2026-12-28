"""Where a reservoir's level is likely to go over the next four months. Shared by make_path.py (which works out the numbers in
data/level_path.json from past years) and fetch_levels.py (which uses them every day).

The sum behind it: start from the normal level for the date ahead, then add how far the reservoir is from normal now, how its last six
weeks compare with normal, and how wet the next two weeks look. Each month of the year and each distance ahead has its own weights, for a low,
a middle and a high line. In past years it hadn't seen, about 8 in 10 levels landed between the low and high lines (see "check" in the file).
"""
import calendar, datetime as dt

AHEAD = (30, 60, 90, 120)  # days
SOON = 14  # days of rain ahead that count
LINES = (.1, .5, .9)
DAY = dt.timedelta(days=1)


def features(level, normal, then, rise, usual_rise, wet):
    """level and normal: % full now; then: the normal level at the date ahead; rise: points gained in six weeks; wet: the next two weeks' rain as a share of normal."""
    return 1, (level - normal) / 10, (rise - usual_rise) / 10, (100 - then) / 10, max(-1, min(2, wet - 1))


def normal_rain(months, start, days=SOON):
    """What normally falls in the days after start, in mm, from the 12 monthly normals."""
    each = [start + DAY * (i + 1) for i in range(days)]
    return sum(months[d.month - 1] / calendar.monthrange(d.year, d.month)[1] for d in each)


def path(weights, on, level, before, normal_on, months, ahead):
    """[[date, low, middle, high]] for the next four months, or [] without enough history. normal_on: a function giving the normal level on a date."""
    now, was = normal_on(on), normal_on(on - 42 * DAY)
    if before is None or now is None or was is None:
        return []
    soon = [ahead.get(on + DAY * (i + 1)) for i in range(SOON)] if ahead else [None]
    wet = 1 if None in soon else sum(soon) / normal_rain(months, on)
    out = []
    for n, w in zip(AHEAD, weights[on.month - 1]):
        then = normal_on(on + DAY * n)
        if then is None:
            return []
        f = features(level, now, then, level - before, now - was, wet)
        out.append([(on + DAY * n).isoformat()] + sorted(round(max(0, min(100, then + sum(a * b for a, b in zip(line, f))))) for line in w))
    return out
