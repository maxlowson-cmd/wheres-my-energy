"""How likely a reservoir is to fill up, and how much rain that takes. Shared by make_refill.py (which works out the numbers in
data/refill.json from past winters) and fetch_levels.py (which uses them every day).

The sum behind it: the chance of being full by a date goes up with the rain that falls by then (compared with a normal winter),
the days left and how fast the reservoir has risen in the last six weeks, and down with how far it has to go. The five weights come
from 45 reservoirs and up to 24 winters of the companies' own levels, plus a small number for each reservoir with its own history that
fills faster or slower than most ("habit"; Colliford is slow). Checked on winters it hadn't seen, it was right about as often as it
said it would be (see "check" in data/refill.json). It knows nothing about pumping limits or repairs at one reservoir.
"""
import datetime as dt, math

WEEKS = 31  # weekly rain totals per winter, from 1 October into early May
SPAN = 42   # days of change in level that count as "lately"
ENDS = ((1, 31), (2, 28), (3, 31), (4, 30))
DAY = dt.timedelta(days=1)
MOST = 160  # mm in a day; the wettest real one at these gauges was 157 (Burnbanks, December 2015), and a few faulty readings say 300 to 600


def features(short, rain, days, rise):
    """short: points left to fill; rain: as a share of normal; rise: points gained in the last six weeks."""
    return 1, math.log(short + 3), math.log(max(days, 1) / 100), math.log(rain + .05), rise / 20


def chance(w, short, rain, days, rise, habit=0):
    return 1 / (1 + math.exp(-max(-30, min(30, habit + sum(a * b for a, b in zip(w, features(short, rain, days, rise)))))))


def rain_needed(w, short, days, rise, habit=0):
    """The rain, as a share of normal, that makes it as likely as not to be full by then."""
    a, b, c, _, e = features(short, 1, days, rise)
    return max(0, math.exp(-(habit + w[0] * a + w[1] * b + w[2] * c + w[4] * e) / w[3]) - .05)


def winter(day):
    """The year a winter starts in, or None from May to September, when reservoirs normally fall."""
    return day.year if day.month >= 10 else day.year - 1 if day.month <= 4 else None


def fallen(weeks, start, end):
    """Rain from the day after start to end, in mm, out of one winter's weekly totals."""
    first, total = dt.date(winter(start), 10, 1), 0
    a, b = (start - first).days + 1, (end - first).days + 1
    for i, mm in enumerate(weeks):
        total += mm * max(0, min(b, 7 * i + 7) - max(a, 7 * i)) / 7
    return total


def estimate(w, level, before, on, past, ahead=None, habit=0):
    """level: % full on the day `on`; before: % full six weeks earlier; past: {winter: weekly rain}; ahead: {day: mm}, rain since then and forecast.
    Returns the chance of being full by the end of each month left this winter, and the rain it takes, or None out of season."""
    y = winter(on)
    if y is None or before is None:
        return None
    short, rise, out = 100 - level, level - before, []
    known = 0
    while ahead and on + DAY * (known + 1) in ahead:
        known += 1
    for m, d in ENDS:
        end = dt.date(y + 1, m, d)
        days = (end - on).days
        if days < 25:
            continue
        whole = {z: fallen(v, on.replace(year=on.year - y + int(z)), end.replace(year=int(z) + 1)) for z, v in past.items()}
        normal = sorted(whole.values())[len(whole) // 2]
        k = min(known, days)
        soon = sum(ahead[on + DAY * (i + 1)] for i in range(k)) if k else 0
        odds = []
        for z, v in past.items():
            s = on.replace(year=on.year - y + int(z))
            rain = whole[z] if not k else soon + (fallen(v, s + DAY * k, end.replace(year=int(z) + 1)) if k < days else 0)
            odds.append(chance(w, short, rain / normal, days, rise, habit))
        out.append({'by': end.isoformat(), 'chance': sum(odds) / len(odds), 'normal': round(normal), 'need': rain_needed(w, short, days, rise, habit)})
    for a, b in zip(out, out[1:]):
        b['chance'] = max(a['chance'], b['chance'])  # once full by January, it counts as full by February
    return out or None
