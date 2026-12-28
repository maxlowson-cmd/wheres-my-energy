"""Make data/ground_list.json: the boreholes fetch_ground.py follows, and what's normal in each month at each one. Run by hand, about once a year:

    pip install numpy
    python tools/make_ground.py WORK_FOLDER      (downloads are kept there; the first run takes about an hour, because the service answers slowly)

From the Environment Agency's hydrology data (Open Government Licence): boreholes that are still open, have an automatic gauge that has reported lately,
and hand measurements in at least ten different years for every month. The levels in one month are compared year against year, back to 1990.
"""
import concurrent.futures as cf, csv, datetime as dt, io, json, math, pathlib, sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fetch_ground import API, newest  # noqa: E402
from make_refill import RAIN, ROOT, cached, get  # noqa: E402

MARKS = (13, 28, 50, 72, 87)  # the bands the agency and the British Geological Survey use
LEAST, GAP = 10, 100
MOST = 200  # spread across England; more would make the daily job slow


def stations(work):
    found = json.loads(cached(work, 'boreholes.json', lambda: get(f'{RAIN}/stations?observedProperty=groundwaterLevel&_limit=20000')))['items']
    out = []
    for s in found:
        which = {k: next((m['@id'].split('/')[-1] for m in s.get('measures', []) if k in m['@id']), None) for k in ('dipped', 'logged')}
        if s.get('lat') and all(which.values()) and 'Active' in json.dumps(s.get('status')):
            first = lambda v: v[0] if isinstance(v, list) else v
            out.append({'name': first(s['label']), 'lat': round(first(s['lat']), 4), 'lon': round(first(s['long']), 4), 'measure': which['logged'], 'hand': which['dipped']})
    return out


def by_month(readings):
    """For each month, the level in the middle of it in every year measured close enough either side."""
    days = sorted(readings)
    at = np.array([d.toordinal() for d in days])
    level = np.array([readings[d] for d in days])
    out = []
    for m in range(1, 13):
        got = []
        for y in range(days[0].year, days[-1].year + 1):
            t = dt.date(y, m, 15).toordinal()
            i = np.searchsorted(at, t)
            if i < len(at) and at[i] == t or 0 < i < len(at) and at[i] - at[i - 1] <= GAP:
                got.append(np.interp(t, at, level))
        out.append(got)
    return out


def spread(places):
    """The same boreholes, each next one as far as possible from those before it, so any first few cover the country evenly."""
    left, out = places[1:], places[:1]
    far = lambda p, q: math.hypot((p['lat'] - q['lat']) * 111, (p['lon'] - q['lon']) * 70)
    gap = [far(p, out[0]) for p in left]
    while left:
        i = max(range(len(left)), key=gap.__getitem__)
        out.append(left.pop(i))
        gap.pop(i)
        gap = [min(g, far(p, out[-1])) for g, p in zip(gap, left)]
    return out


def main(work):
    work.mkdir(parents=True, exist_ok=True)
    places, recent = stations(work), (dt.date.today() - dt.timedelta(30)).isoformat()
    with cf.ThreadPoolExecutor(2) as ex:
        last = list(ex.map(lambda p: json.loads(cached(work, p['measure'] + '.latest.json', lambda: json.dumps(newest(p['measure'])))), places))
        live = spread([p for p, r in zip(places, last) if r and r[0] >= recent])[:MOST]
        texts = list(ex.map(lambda p: cached(work, p['hand'] + '.csv', lambda: get(f"{API}{p['hand']}/readings.csv?mineq-date=1990-01-01&_limit=20000")), live))
    out = []
    for p, text in zip(live, texts):
        hand = {dt.date.fromisoformat(r['date']): float(r['value']) for r in csv.DictReader(io.StringIO(text)) if r['value'] and r['quality'] in ('Good', 'Estimated', 'Unchecked')}
        months = by_month(hand) if len(hand) > 40 else [[]]
        if min(map(len, months)) >= LEAST:
            every = list(hand.values())
            out.append({k: p[k] for k in ('name', 'lat', 'lon', 'measure')} | {'years': min(map(len, months)), 'range': [round(float(np.percentile(every, q)), 2) for q in (.5, 99.5)],
                                                                              'months': [[round(float(x), 2) for x in np.percentile(m, MARKS)] for m in months]})
    print(len(places), 'boreholes,', len(live), 'followed up,', len(out), 'with enough history')
    (ROOT / 'data' / 'ground_list.json').write_text(json.dumps({'places': out}, ensure_ascii=False, separators=(',', ':')), encoding='utf8')


if __name__ == '__main__':
    main(pathlib.Path(sys.argv[1]))
