"""Make data/refill.json: what fetch_levels.py needs to say how likely each reservoir is to fill up. Run by hand, about once a year:

    pip install numpy
    python tools/make_refill.py WORK_FOLDER      (downloads are kept there, so a second run is quick)

- past reservoir levels: the companies' own files on Stream (streamwaterdata.co.uk), CC BY 4.0
- rain since 2002, at the gauge nearest each reservoir with a long enough record: Environment Agency hydrology data, Open Government Licence
"""
import collections, concurrent.futures as cf, csv, datetime as dt, io, json, math, pathlib, re, sys, time, urllib.parse, urllib.request

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from refill import DAY, ENDS, MOST, SPAN, WEEKS, chance, fallen, features, winter  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
STREAM = 'https://services-eu1.arcgis.com/XxS6FebPX29TRGDJ/arcgis/rest/services'
RAIN = 'https://environment.data.gov.uk/hydrology/id'
FILES = ['Southern_Water_Monthly_Reservoir_Levels_2002_to_Present', 'SES_Water_Reservoir_Levels', 'South_West_Water_(SWB)_Reservoir_Levels', 'ST_reservoir_level_2023', 'ST_reservoir_level_2024',
         'Severn_Trent_Water_Raw_Water_Storage_-_Reservoir_Levels_2025', 'United_Utilities_Reservoir_Levels_2023', 'United_Utilities_Reservoir_Levels_2024', 'United_Utilities_Reservoir_Levels_2025']
# key: (what the page calls it, where, the names of its reservoirs in data/water.json). More than one reservoir = the level is for the group
PLACES = {
    'kielder': ('Kielder Water', 55.18, -2.50, ['Kielder Water']),
    'teesdale': ('Teesdale group', 54.60, -2.15, ['Cow Green Reservoir', 'Balderhead Reservoir', 'Selset Reservoir', 'Grassholme Reservoir', 'Hury Reservoir', 'Blackton Reservoir']),
    'haweswater': ('Haweswater and Thirlmere', 54.52, -2.80, ['Haweswater Reservoir', 'Thirlmere']),
    'yorkshire': ('Yorkshire group', 53.95, -1.90, 'YWS'),
    'pennines': ('Pennines group', 53.65, -2.20, []),  # the agency doesn't list which reservoirs it counts, so none are named
    'derwent': ('Derwent Valley', 53.40, -1.74, ['Ladybower Reservoir', 'Derwent Reservoir@53.4', 'Howden Reservoir']),
    'dee': ('Dee system', 52.95, -3.60, ['Llyn Celyn', 'Llyn Brenig']),
    'carsington': ('Carsington and Ogston', 53.06, -1.63, ['Carsington Water', 'Ogston Reservoir']),
    'vyrnwy': ('Lake Vyrnwy', 52.77, -3.47, ['Lake Vyrnwy']),
    'blithfield': ('Blithfield Reservoir', 52.82, -1.91, ['Blithfield Reservoir']),
    'dove': ('Dove group', 52.81, -1.45, ['Foremark Reservoir', 'Staunton Harold Reservoir']),
    'rutland': ('Rutland Water', 52.66, -.62, ['Rutland Water']),
    'clywedog': ('Llyn Clywedog', 52.48, -3.61, ['Llyn Clywedog']),
    'elan': ('Elan Valley reservoirs', 52.27, -3.60, ['Elan Valley reservoirs']),
    'draycote': ('Draycote Water', 52.32, -1.33, ['Draycote Water']),
    'grafham': ('Grafham Water', 52.30, -.32, ['Grafham Water']),
    'abberton': ('Abberton Reservoir', 51.82, .87, ['Abberton Reservoir']),
    'farmoor': ('Farmoor', 51.75, -1.36, ['Farmoor No. 1 Reservoir', 'Farmoor No. 2 Reservoir']),
    'lee': ('Lower Lee group', 51.62, -.03, ['King George V Reservoir', 'William Girling Reservoir', 'Banbury Reservoir', 'Lockwood Reservoir', 'East Warwick Reservoir', 'West Warwick Reservoir',
                                             'High Maynard Reservoir', 'Walthamstow No.4 Reservoir', 'Walthamstow No.5 Reservoir']),
    'hanningfield': ('Hanningfield Reservoir', 51.65, .50, ['Hanningfield Reservoir']),
    'blagdon': ('Blagdon Lake', 51.33, -2.71, ['Blagdon Lake']),
    'chew': ('Chew Valley Lake', 51.34, -2.62, ['Chew Valley Lake']),
    'thames': ('Lower Thames group', 51.41, -.42, ['The Queen Mother Reservoir', 'Queen Mary Reservoir', 'Wraysbury Reservoir', 'King George VI Reservoir', 'Queen Elizabeth II Reservoir', 'Staines South Reservoir',
                                                   'Staines North Reservoir', 'Island Barn Reservoir', 'Bessborough Reservoir', 'Knight Reservoir']),
    'boughbeech': ('Bough Beech Reservoir', 51.21, .13, ['Bough Beech Reservoir']),
    'bewl': ('Bewl Water', 51.07, .39, ['Bewl Water']),
    'ardingly': ('Ardingly Reservoir', 51.04, -.10, ['Ardingly Reservoir']),
    'wimbleball': ('Wimbleball Lake', 51.07, -3.47, ['Wimbleball Lake']),
    'clatworthy': ('Clatworthy Reservoir', 51.07, -3.36, ['Clatworthy Reservoir']),
    'roadford': ('Roadford Lake', 50.70, -4.23, ['Roadford Lake']),
    'colliford': ('Colliford Lake', 50.52, -4.57, ['Colliford Lake']),
    'stithians': ('Stithians Reservoir', 50.19, -5.18, ['Stithians Reservoir']),
    # not on the agency's map, but Southern Water publishes them itself
    'darwell': ('Darwell Reservoir', 50.96, .44, ['Darwell Reservoir']),
    'powdermill': ('Powdermill Reservoir', 50.95, .56, ['Powdermill Reservoir']),
    'weirwood': ('Weir Wood Reservoir', 51.09, -.01, ['Weir Wood Reservoir'])}
WALES = {'dee', 'vyrnwy', 'clywedog', 'elan'}  # the gauge is over the border in drier country, so only its wet and dry years are used, never its millimetres
# past levels to learn from: a word in the reservoir's name -> whose rain gauge
LEARN = {'Bewl': 'bewl', 'Darwell': 'darwell', 'Weirwood': 'weirwood', 'Powdermill': 'powdermill', 'Bough Beech': 'boughbeech', 'Roadford': 'roadford', 'Colliford': 'colliford', 'Wimbleball': 'wimbleball',
         'Stithians': 'stithians', 'DRAYCOTE': 'draycote', 'STAUNTON': 'dove', 'FOREMARK': 'dove', 'CARSINGTON': 'carsington', 'OGSTON': 'carsington', 'TITTESWORTH': 'derwent', 'LADYBOWER': 'derwent',
         'HOWDEN': 'derwent', 'DERWENT RES': 'derwent'}


def cached(work, name, make):
    f = work / name
    if not f.exists():
        f.write_text(make(), encoding='utf8')
    return f.read_text(encoding='utf8')


def get(url):
    for i in range(6):
        try:
            return urllib.request.urlopen(url, timeout=60).read().decode()
        except Exception:
            if i == 5:
                raise
            time.sleep(3 + 4 * i)  # the rain service asks us to slow down now and then


def stream(work, name):
    def load():
        base = f'{STREAM}/{urllib.parse.quote(name)}/FeatureServer'
        meta = json.loads(get(base + '?f=json'))
        layer = f"{base}/{((meta.get('layers') or []) + (meta.get('tables') or []))[0]['id']}"
        info = json.loads(get(layer + '?f=json'))
        ask = lambda **k: json.loads(get(layer + '/query?' + urllib.parse.urlencode({'where': '1=1', 'outFields': '*', 'f': 'json', 'returnGeometry': 'false', **k})))
        step = min(2000, info.get('maxRecordCount', 1000))
        with cf.ThreadPoolExecutor(6) as ex:
            pages = ex.map(lambda o: ask(resultOffset=o, resultRecordCount=step, orderByFields=info['objectIdField'])['features'], range(0, ask(returnCountOnly='true')['count'], step))
            return json.dumps([f['attributes'] for p in pages for f in p])
    return json.loads(cached(work, re.sub(r'\W', '_', name) + '.json', load))


def day(v):
    if isinstance(v, (int, float)):
        return dt.date(1970, 1, 1) + DAY * int(v // 86400000)
    return dt.date.fromisoformat(str(v)[:10].replace('/', '-'))


def levels(work):
    """{reservoir: {day: % full}} from the companies' files, and the size and latitude of United Utilities' ones."""
    out, uu = collections.defaultdict(dict), {}
    for name in FILES:
        for r in stream(work, name):
            r = {k.upper(): v for k, v in r.items()}
            if r.get('CURRENT_PERCENTAGE') is None or not r.get('DATE'):
                continue
            n = r['RESERVOIR_NAME'].strip()
            out[n][day(r['DATE'])] = float(r['CURRENT_PERCENTAGE']) * (100 if name.startswith('United') else 1)
            if name.startswith('United'):
                uu[n] = float(r['LATITUDE'] or 0), float(r['CAPACITY'] or 0)
    return out, uu


def winters(readings):
    """{winter: weekly mm}, for winters with nearly every day measured."""
    out = {}
    for y in range(2002, dt.date.today().year):
        weeks = []
        for i in range(WEEKS):
            v = [readings[d] for d in (dt.date(y, 10, 1) + DAY * (7 * i + j) for j in range(7)) if d in readings]
            if len(v) < 5:
                break
            weeks.append(round(sum(v) * 7 / len(v), 1))
        if len(weeks) == WEEKS:
            out[y] = weeks
    return out


def gauge(work, key):
    """The nearest working rain gauge with at least 15 full winters."""
    _, lat, lon, _ = PLACES[key]
    def load():
        near = json.loads(get(f'{RAIN}/stations?observedProperty=rainfall&lat={lat}&long={lon}&dist={60 if key in WALES else 25}&_limit=200'))['items']
        near.sort(key=lambda s: (s['lat'] - lat) ** 2 + (.62 * (s['long'] - lon)) ** 2)
        best = None
        for s in near[:14]:
            m = json.loads(get(f"{RAIN}/measures?station={s['notation']}&observedProperty=rainfall&periodName=daily"))['items']
            if not m:
                continue
            rows = csv.DictReader(io.StringIO(get(f"{RAIN}/measures/{m[0]['notation']}/readings.csv?mineq-date=2002-10-01&_limit=20000")))
            w = winters({dt.date.fromisoformat(r['date']): float(r['value']) for r in rows if r.get('value') and float(r['value']) <= MOST})
            if not best or len(w) > len(best['rain']):
                best = {'gauge': s['label'] if isinstance(s['label'], str) else s['label'][0], 'lat': round(s['lat'], 3), 'lon': round(s['long'], 3), 'rain': w}
            if len(w) >= 15:
                break
        return json.dumps(best)
    return json.loads(cached(work, f'gauge-{key}.json', load))


def near(series, d, slack=4):
    return next((series[d + DAY * s] for i in range(slack + 1) for s in (i, -i) if d + DAY * s in series), None)


def examples(series, gauges):
    """Every past case we can score: (reservoir, winter, points short, rain so far this period as a share of normal, days, recent rise, did it fill, rain in the other winters)."""
    out, memo = [], {}
    for name, (s, key) in series.items():
        past = {int(k): v for k, v in gauges[key]['rain'].items()}
        for m, d in ((10, 20), (11, 10), (12, 1), (12, 21), (1, 10), (2, 1), (2, 20)):
            for e in ENDS:
                for y in past:
                    start, end = dt.date(y + (m < 7), m, d), dt.date(y + 1, *e)
                    days = (end - start).days
                    now, was = near(s, start), near(s, start - DAY * SPAN)
                    later = [v for k, v in s.items() if start <= k <= end] if days >= 25 and now is not None else []
                    if was is None or now is None or not 5 <= now < 95 or len(later) < max(3, days / 12):
                        continue
                    if (key, m, d, e) not in memo:
                        memo[key, m, d, e] = {z: fallen(v, dt.date(z + (m < 7), m, d), dt.date(z + 1, *e)) for z, v in past.items()}
                    rain = memo[key, m, d, e]
                    normal = sorted(rain.values())[len(rain) // 2]
                    out.append((name, y, 100 - now, rain[y] / normal, days, now - was, max(later) >= 97, [v / normal for z, v in rain.items() if z != y]))
    return out


def learn(rows, weight, names):
    """The five weights every reservoir shares, and each one's own habit, held close to nought unless its history says otherwise."""
    a, y = np.array([[*features(*r[2:6]), *(r[0] == n for n in names)] for r in rows], float), np.array([r[6] for r in rows], float)
    b, hold = np.zeros(a.shape[1]), np.array([.3] * 5 + [8] * len(names))
    for _ in range(25):
        p = 1 / (1 + np.exp(-np.clip(a @ b, -30, 30)))
        b += np.linalg.solve((a * (weight * p * (1 - p))[:, None]).T @ a + np.diag(hold), a.T @ (weight * (y - p)) - hold * b)
    return b[:5], dict(zip(names, b[5:]))


def main(work):
    work.mkdir(parents=True, exist_ok=True)
    with cf.ThreadPoolExecutor(2) as ex:
        gauges = dict(zip(PLACES, ex.map(lambda k: gauge(work, k), PLACES)))
    for k, g in gauges.items():
        print(f"{k:13} {g['gauge']:32} {len(g['rain'])} winters")
    all_levels, uu = levels(work)
    series = {n: (s, next(k for w, k in LEARN.items() if w in n)) for n, s in all_levels.items() if any(w in n for w in LEARN)}
    series.update({n: (all_levels[n], 'haweswater' if lat > 54.2 else 'pennines') for n, (lat, size) in uu.items() if size > 1500})
    rows = examples(series, gauges)
    count = collections.Counter(r[0] for r in rows)
    weight = np.array([count[r[0]] ** -.5 for r in rows])
    weight /= weight.mean()
    # check it on winters it hasn't seen
    names = sorted(count)
    said, year = np.zeros(len(rows)), np.array([r[1] for r in rows])
    for y in set(year):
        w, habit = learn([r for r in rows if r[1] != y], weight[year != y], names)
        for i in np.where(year == y)[0]:
            r = rows[i]
            said[i] = np.mean([chance(w, r[2], x, r[4], r[5], habit[r[0]]) for x in r[7]])
    did = np.array([r[6] for r in rows], float)
    check = [[round(float(said[m].mean()), 2), round(float(did[m].mean()), 2), int(m.sum())] for a in (0, .2, .4, .6, .8) for m in [(said >= a) & (said < a + .2 + (a == .8))]]
    print(len(count), 'reservoirs', len(set(year)), 'winters', len(rows), 'cases; said, happened, cases:', check, 'score', round(float(((said - did) ** 2).mean()), 3), 'against', round(float(did.mean() * (1 - did.mean())), 3))
    ours = json.loads((ROOT / 'data' / 'water.json').read_text(encoding='utf8'))['reservoirs']
    weights, habit = learn(rows, weight, names)
    own = lambda k: [h for n, h in habit.items() if series[n][1] == k and n != 'TITTESWORTH' and (k != 'haweswater' or n in ('Haweswater', 'Thirlmere'))]
    places = {}
    for k, (name, lat, lon, members) in PLACES.items():
        if isinstance(members, str):
            idx = [i for i, r in enumerate(ours) if members in r[4]]
        else:
            want = [(m.split('@')[0], float(m.split('@')[1]) if '@' in m else None) for m in members]
            idx = [i for n, at in want for i, r in enumerate(ours) if r[2] == n and (at is None or abs(r[0] - at) < .2)]
            assert len(idx) == len(members), (k, len(idx), members)
        places[k] = {'name': name, 'lat': lat, 'lon': lon, 'reservoirs': [[ours[i][2], ours[i][0]] for i in idx], 'mm': k not in WALES, 'habit': round(float(np.mean(own(k))), 2) if own(k) else 0, **gauges[k]}
    places['kielder']['held'] = True  # kept below full on purpose in winter, to leave room for flood water (the agency's note on its map)
    out = {'weights': [round(float(x), 3) for x in weights], 'check': check, 'learned': {'reservoirs': len(count), 'winters': len(set(year))}, 'places': places}
    (ROOT / 'data' / 'refill.json').write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf8')


if __name__ == '__main__':
    main(pathlib.Path(sys.argv[1]))
