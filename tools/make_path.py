"""Make data/level_path.json: what fetch_levels.py needs to draw each reservoir's rain and where its level is likely to go. Run by hand, about once a year:

    pip install numpy
    python tools/make_path.py WORK_FOLDER      (downloads are kept there, so a second run is quick)

- past levels: data/level_history.json, the Environment Agency's month-end levels since 2018
- daily rain since 2002, at the gauge in data/refill.json, or the nearest one still working: Environment Agency hydrology data, Open Government Licence
"""
import concurrent.futures as cf, csv, datetime as dt, io, json, pathlib, sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fetch_levels import level_on, same_day  # noqa: E402
from make_refill import PLACES, RAIN, ROOT, WALES, cached, get  # noqa: E402
from path import AHEAD, DAY, LINES, SOON, features, normal_rain  # noqa: E402
from refill import MOST  # noqa: E402


def gauge(work, key, place):
    """The place's own gauge if it has reported lately, else the nearest that has, with at least ten years of days."""
    _, lat, lon, _ = PLACES[key]
    def load():
        near = json.loads(get(f'{RAIN}/stations?observedProperty=rainfall&lat={lat}&long={lon}&dist={60 if key in WALES else 25}&_limit=200'))['items']
        label = lambda s: s['label'] if isinstance(s['label'], str) else s['label'][0]
        near.sort(key=lambda s: (label(s) != place['gauge'], (s['lat'] - lat) ** 2 + (.62 * (s['long'] - lon)) ** 2))
        year = (dt.date.today() - DAY * 380).isoformat()
        for s in near[:15]:
            m = json.loads(get(f"{RAIN}/measures?station={s['notation']}&observedProperty=rainfall&periodName=daily"))['items']
            if not m:
                continue
            rows = csv.DictReader(io.StringIO(get(f"{RAIN}/measures/{m[0]['notation']}/readings.csv?mineq-date=2002-10-01&_limit=20000")))
            days = {r['date']: float(r['value']) for r in rows if r.get('value') and float(r['value']) <= MOST}
            if len(days) > 3650 and sum(d > year for d in days) > 340 and len(stuck({d: mm for d, mm in days.items() if d > year})) < 3:
                return json.dumps({'gauge': label(s), 'lat': round(s['lat'], 3), 'lon': round(s['long'], 3), 'measure': m[0]['notation'], 'days': days})
        raise ValueError('no working gauge near ' + key)
    return json.loads(cached(work, f'daily-{key}.json', load))


def stuck(days):
    """Months with next to no rain. One can be real (July 2026 was), but several in a year mean a blocked gauge."""
    total = {}
    for d, mm in days.items():
        total.setdefault(d[:7], []).append(mm)
    return {m for m, v in total.items() if len(v) > 25 and sum(v) < 1}


def monthly(days):
    """What normally falls in each month, in mm: the average day times the days in the month."""
    each, dry = [[] for _ in range(12)], stuck(days)
    dry = dry if len(dry) > 12 else set()
    for d, mm in days.items():
        if d[:7] not in dry:
            each[int(d[5:7]) - 1].append(mm)
    return [round(sum(v) / len(v) * n, 1) for v, n in zip(each, (31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31))]


def examples(history, gauges):
    """Every past case we can score: (place, year, month, which distance ahead, the features, the normal level then, the level then)."""
    out = []
    for key, past in history.items():
        readings = {dt.date.fromisoformat(d): v for d, v in past.items()}
        rain, months = {dt.date.fromisoformat(d): v for d, v in gauges[key]['days'].items()}, gauges[key]['months']
        years = range(2018, max(readings).year + 1)
        on = lambda day, back=0: {y: level_on(readings, same_day(day, y) + DAY * back) for y in years}
        for start in sorted(readings):
            soon = [rain.get(start + DAY * (i + 1)) for i in range(SOON)]
            if None in soon:
                continue
            now, was = on(start), on(start, -42)
            for h, n in enumerate(AHEAD):
                then = on(start, n)
                y = start.year
                if None in (now[y], was[y], then[y]):
                    continue
                others = [z for z in years if z != y and None not in (now[z], was[z], then[z])]
                if len(others) < 5:
                    continue
                a, b, c = (sum(v[z] for z in others) / len(others) for v in (now, was, then))
                out.append((key, y, start.month, h, features(now[y], a, c, now[y] - was[y], a - b, sum(soon) / normal_rain(months, start)), c, then[y]))
    return out


def line(a, normal, level, tau):
    """The weights that leave a share tau of past levels below the line. Cases already at the brim don't pull on it."""
    y, room = level - normal, 100 - normal
    b = np.zeros(a.shape[1])
    b[1] = 5
    for i in range(60):
        gap = y - a @ b
        w = np.where(gap > 0, tau, 1 - tau) / np.maximum(abs(gap), .5)
        if i > 10 and (a @ b < room + 1).sum() >= 60:
            w = w * (a @ b < room + 1)
        b = np.linalg.solve((a * w[:, None]).T @ a + np.eye(len(b)) * .5, (a * w[:, None]).T @ y)
    return b


def main(work):
    work.mkdir(parents=True, exist_ok=True)
    refill = json.loads((ROOT / 'data' / 'refill.json').read_text(encoding='utf8'))['places']
    history = json.loads((ROOT / 'data' / 'level_history.json').read_text(encoding='utf8'))['levels']
    with cf.ThreadPoolExecutor(2) as ex:
        gauges = dict(zip(refill, ex.map(lambda k: gauge(work, k, refill[k]), refill)))
    for g in gauges.values():
        g['months'] = monthly(g['days'])
    rows = examples(history, gauges)
    year, month, far = (np.array([r[i] for r in rows]) for i in (1, 2, 3))
    a, normal, level = np.array([r[4] for r in rows], float), np.array([r[5] for r in rows]), np.array([r[6] for r in rows], float)
    # each month learns from itself and its neighbours; tested one year at a time, on weights that never saw that year
    said, weights = np.zeros((len(rows), 3)), []
    for m in range(1, 13):
        weights.append([])
        for h in range(len(AHEAD)):
            near = (far == h) & np.isin(month, [(m - 2) % 12 + 1, m, m % 12 + 1])
            weights[-1].append([[round(float(x), 2) for x in line(a[near], normal[near], level[near], t)] for t in LINES])
            for y in set(year):
                test, use = (far == h) & (month == m) & (year == y), near & (year != y)
                if test.any():
                    said[test] = np.sort(np.stack([np.clip(normal[test] + a[test] @ line(a[use], normal[use], level[use], t), 0, 100) for t in LINES], 1), 1)
    inside = (level >= said[:, 0] - .5) & (level <= said[:, 2] + .5)
    check = [{'days': n, 'cases': int((far == h).sum()), 'inside': round(float(inside[far == h].mean()), 2), 'off': round(float(abs(level - said[:, 1])[far == h].mean()), 1),
              'normal_off': round(float(abs(level - normal)[far == h].mean()), 1)} for h, n in enumerate(AHEAD)]
    for c in check:
        print(c)
    print('below', round(float((level < said[:, 0] - .5).mean()), 2), 'well below normal in December, 4 months on:', *(round(float(f), 2) for k in [(month == 12) & (a[:, 1] < -1.5)] for f in (k.sum(), inside[k].mean(), abs(level - said[:, 1])[k].mean(), abs(level - normal)[k].mean())))
    places = {k: {x: g[x] for x in ('gauge', 'lat', 'lon', 'measure', 'months')} for k, g in gauges.items()}
    (ROOT / 'data' / 'level_path.json').write_text(json.dumps({'check': check, 'weights': weights, 'places': places}, ensure_ascii=False, separators=(',', ':')), encoding='utf8')


if __name__ == '__main__':
    main(pathlib.Path(sys.argv[1]))
