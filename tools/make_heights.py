"""Make data/heights_list.json: the reservoirs fetch_heights.py can estimate from space. Run by hand, about once a year:

    pip install numpy
    python tools/make_heights.py WORK_FOLDER      (downloads are kept there, so a second run is quick)

WORK_FOLDER needs lakes.csv: the UK rows (longitude -8.7 to 2, latitude 49.8 to 61) of SWOT_global_lake_attributes_v1.csv, from the Global Lake Storage Phenology dataset,
https://zenodo.org/records/23718039 (CC BY 4.0), which gives each lake's number, place and area.
A reservoir is left out if its size isn't published, two reservoirs share one lake, it has too few good readings, the lake found is oddly far off, deep or spiky,
or the companies' own levels on Stream (CC BY 4.0) show the estimate is poor there.
"""
import collections, concurrent.futures as cf, csv, datetime as dt, json, math, pathlib, re, sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fetch_heights import ask, full, heights  # noqa: E402
from fetch_levels import level_on  # noqa: E402
from make_refill import ROOT, cached, levels, near  # noqa: E402

# read from its own gauge instead: the satellite sees it too rarely, but the 13 days both have agree closely. (Lower Rivington's gauge doesn't match the company's levels, so it isn't used.)
GAUGED = {('Derwent Reservoir', 54.869): {'gauge': '3594facd-dd19-474b-9dc8-60d56873b04b-level-max-86400-m-qualified', 'live': '023060-level-stage-i-15_min-m', 'top': -.11}}  # top: its 95th percentile since 2018
LEAST = 60  # good readings since July 2023


def km(a, b, c, d):
    return math.hypot((a - c) * 111.2, (b - d) * 111.2 * math.cos(math.radians(a)))


def plain(name):
    return ' '.join(re.sub(r'\b(reservoirs?|res|water|lake|no)\b|[^a-z0-9 ]', '', name.lower()).split())


def official():
    """{(name, latitude): {day: % full}} for the reservoirs the agency's map gives one by one."""
    now = json.loads((ROOT / 'data' / 'levels.json').read_text(encoding='utf8'))
    past = json.loads((ROOT / 'data' / 'level_history.json').read_text(encoding='utf8'))['levels']
    return {tuple(p['reservoirs'][0]): {dt.date.fromisoformat(d): v for d, v in {**past.get(k, {}), **now['seen'][k]}.items()} for k, p in now['places'].items() if len(p['reservoirs']) == 1 and k != 'elan'}, \
        {tuple(r) for p in now['places'].values() for r in p['reservoirs']}


def main(work):
    lakes = [(r['lake_id'], float(r['lat']), float(r['lon']), float(r['A_geod_km2'])) for r in csv.DictReader((work / 'lakes.csv').open(encoding='utf8'))]
    found = {}
    for lat, lon, name, size, _ in (r[:5] for r in json.loads((ROOT / 'data' / 'water.json').read_text(encoding='utf8'))['reservoirs']):
        close = [(x[3] / (.3 + km(lat, lon, x[1], x[2])) ** 2, x) for x in lakes if km(lat, lon, x[1], x[2]) < min(4, .8 + 1.2 * math.sqrt(x[3]))]
        if close and size:
            x = max(close)[1]
            found[name, lat] = {'lake': x[0], 'area': x[3], 'off': km(lat, lon, x[1], x[2]), 'depth': size / 1000 / x[3]}
    shared = collections.Counter(p['lake'] for p in found.values())
    end = dt.date.today()
    with cf.ThreadPoolExecutor(4) as ex:
        texts = dict(zip(found, ex.map(lambda p: cached(work, f"swot-{p['lake']}.csv", lambda: ask(p['lake'], '2023-07-01', end)), found.values())))
    known, listed = official()
    theirs = collections.defaultdict(list)
    for name, series in levels(work)[0].items():
        theirs[plain(name)].append(series)
    names = collections.Counter(plain(n) for n, _ in found)
    out, tests, why = [], [], collections.Counter()
    for (name, lat), p in found.items():
        if (name, lat) in GAUGED:
            out.append({'name': name, 'lat': lat, 'depth': round(p['depth'], 2), 'checked': False, **GAUGED[name, lat]})
            continue
        seen = heights(texts[name, lat])
        if len(seen) < LEAST:
            why['few readings'] += 1
            continue
        top = float(np.percentile([h for _, h in seen], 95))
        if shared[p['lake']] > 1 or p['off'] > 1.5 * math.sqrt(p['area']) or not 2 <= p['depth'] <= 40 or p['area'] < .06 or max(h for _, h in seen) - top > 2.5:
            why['doubtful lake'] += 1
            continue
        series = known.get((name, lat))
        real = lambda d: level_on(series, d) if series else near(theirs[plain(name)][0], d) if len(theirs[plain(name)]) == 1 and names[plain(name)] == 1 else None
        gaps = [abs(full(h, top, p['depth']) - min(100, v)) for d, h in seen for v in [real(d)] if v is not None]
        miss = float(np.mean(gaps)) if len(gaps) >= 15 else None
        if miss is not None:
            tests.append((name, miss, float(np.mean([g <= 10 for g in gaps]))))
        if (name, lat) in listed:
            continue
        if miss is not None and miss > 8:
            why['poor when checked'] += 1
            continue
        out.append({'name': name, 'lat': lat, 'lake': p['lake'], 'top': round(top, 2), 'depth': round(p['depth'], 2), 'checked': miss is not None})
    off = np.array([t[1] for t in tests])
    check = {'reservoirs': len(tests), 'typical': round(float(np.median(off)), 1), 'within10': round(float(np.mean([t[2] for t in tests])), 2)}
    print(check, 'poor:', [(t[0], round(t[1])) for t in tests if t[1] > 8], dict(why), len(out), 'kept,', sum(p['checked'] for p in out), 'of them checked')
    (ROOT / 'data' / 'heights_list.json').write_text(json.dumps({'check': check, 'places': out}, ensure_ascii=False, separators=(',', ':')), encoding='utf8')


if __name__ == '__main__':
    main(pathlib.Path(sys.argv[1]))
