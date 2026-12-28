"""How full reservoirs with no published level are, estimated from how high the water is seen from space. Writes data/heights.json for the /water/ pages.

- heights: the SWOT satellite (NASA and CNES), which passes over each reservoir every week or two, through NASA's free Hydrocron service
- one reservoir's own height gauge, from the Environment Agency (Open Government Licence)
- data/heights_list.json, made by make_heights.py, says which reservoirs can be read well enough, how high each is when full and how deep it is
The sum: every metre below full is that metre's share of the reservoir's average depth. Where companies publish levels to compare it with, it's usually 3 to 5 points out.
Run daily by .github/workflows/levels.yml, but it only asks for new heights every third day. By hand: python tools/fetch_heights.py
"""
import concurrent.futures as cf, csv, datetime as dt, io, json, pathlib, statistics, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fetch_levels import DATA, level_on  # noqa: E402
from refill import DAY  # noqa: E402

API = 'https://soto.podaac.earthdatacloud.nasa.gov/hydrocron/v1/timeseries?'
FIELDS = 'lake_id,time_str,wse,wse_u,quality_f,dark_frac'


def ask(lake, start, end):
    """The satellite's readings of one lake, as text, or '' where it has none."""
    q = urllib.parse.urlencode({'feature': 'PriorLake', 'feature_id': lake, 'start_time': f'{start}T00:00:00Z', 'end_time': f'{end}T00:00:00Z', 'output': 'csv', 'fields': FIELDS})
    for i in range(3):
        try:
            text = urllib.request.urlopen(urllib.request.Request(API + q, headers={'User-Agent': 'wme-levels/1.0'}), timeout=40).read().decode()
            return json.loads(text)['results']['csv'] if text.lstrip().startswith('{') else text
        except urllib.error.HTTPError as e:
            if e.code == 400:  # its answer when there are no readings
                return ''
            if i == 2:
                raise
        except Exception:
            if i == 2:
                raise
        time.sleep(3 * (i + 1))


def heights(text):
    """[(day, metres)], the best reading of each day, without the poor ones and the ones far from their neighbours."""
    days = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r['time_str'] == 'no_data':
            continue
        height, unsure, quality, dark = float(r['wse']), float(r['wse_u']), int(float(r['quality_f'])), float(r['dark_frac'])
        if height > -1000 and quality < 3 and dark <= .6:
            days.setdefault(dt.date.fromisoformat(r['time_str'][:10]), []).append((quality, unsure, height))
    seen = [(d, min(v)[2]) for d, v in sorted(days.items())]
    out = []
    for i, (d, h) in enumerate(seen):
        near = [x for _, x in seen[max(0, i - 3):i + 4]]
        mid = statistics.median(near)
        if abs(h - mid) < max(1.2, 3 * statistics.median(abs(x - mid) for x in near)):
            out.append((d, h))
    return out


def gauge(place, start):
    """[(day, metres)] from a reservoir's own gauge: the highest of each day, then the newest reading, which is a couple of weeks fresher."""
    load = lambda url: urllib.request.urlopen(urllib.request.Request('https://environment.data.gov.uk/' + url, headers={'User-Agent': 'wme-levels/1.0'}), timeout=60).read().decode()
    days = {r['date']: float(r['value']) for r in csv.DictReader(io.StringIO(load(f"hydrology/id/measures/{place['gauge']}/readings.csv?mineq-date={start}&_limit=1000"))) if r.get('value')}
    for r in json.loads(load(f"flood-monitoring/id/measures/{place['live']}/readings?latest"))['items']:
        days[r['dateTime'][:10]] = r['value']
    return [(dt.date.fromisoformat(d), h) for d, h in sorted(days.items())]


def full(height, top, depth):
    return 100 * max(0, min(1, 1 - max(0, top - height) / depth))


def nearest_five(x):
    return 5 * round(x / 5)


def work_out(place, seen):
    """One reservoir's file entry, to the nearest 5%, or None without enough readings."""
    if len(seen) < 8:
        return None
    levels = {d: full(h, place['top'], place['depth']) for d, h in seen}
    on = max(levels)
    last, before = level_on(levels, on - 365 * DAY), level_on(levels, on - 42 * DAY)
    year = [on - DAY * n for n in range(364, -1, -14)]
    return {'full': nearest_five(levels[on]), 'on': on.isoformat(), 'was': None if before is None else nearest_five(before), 'year_ago': None if last is None else nearest_five(last),
            'line': [[d.isoformat(), None if v is None else round(v), None] for d in year for v in [level_on(levels, d)]]}


def main():
    today, file = dt.date.today(), DATA / 'heights.json'
    old = json.loads(file.read_text(encoding='utf8')) if file.exists() else {'made': '2000-01-01', 'places': {}}
    if (today - dt.date.fromisoformat(old['made'])).days < 3 and '--now' not in sys.argv:
        return print('heights are recent enough')
    places = json.loads((DATA / 'heights_list.json').read_text(encoding='utf8'))['places']
    def one(p):
        try:
            return work_out(p, gauge(p, today - 420 * DAY) if 'gauge' in p else heights(ask(p['lake'], today - 420 * DAY, today + DAY)))
        except Exception as e:
            print('no heights for', p['name'], repr(e)[:100])
    with cf.ThreadPoolExecutor(4) as ex:
        got = {f"{p['name']}|{p['lat']}": row for p, row in zip(places, ex.map(one, places)) if row}
    if len(got) < len(places) / 2:
        return print('only', len(got), 'answered, so the old ones stay')
    file.write_text(json.dumps({'made': today.isoformat(), 'places': {**{k: v for k, v in old['places'].items() if k in {f"{p['name']}|{p['lat']}" for p in places}}, **got}}, ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    print(len(got), 'of', len(places), 'reservoirs estimated')


if __name__ == '__main__':
    main()
