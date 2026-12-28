"""Whether the water underground is high or low for the time of year, at boreholes across England. Writes data/ground.json for the /water/ page.

- the newest level in each borehole: Environment Agency hydrology data (Open Government Licence)
- data/ground_list.json, made by make_ground.py, holds what's normal in each month at each one, from at least ten years of hand measurements
Run daily by .github/workflows/levels.yml, but it only asks again every third day. By hand: python tools/fetch_ground.py
"""
import calendar, concurrent.futures as cf, datetime as dt, json, pathlib, sys, time, urllib.error, urllib.request

DATA = pathlib.Path(__file__).resolve().parent.parent / 'data'
API = 'https://environment.data.gov.uk/hydrology/id/measures/'
LIMIT = 420  # seconds to spend asking; any left over keep their last reading


def newest(measure):
    """(day, metres) or None."""
    for i in range(6):
        try:
            got = json.loads(urllib.request.urlopen(urllib.request.Request(f'{API}{measure}/readings.json?latest', headers={'User-Agent': 'wme-levels/1.0'}), timeout=30).read())['items']
            return (got[0]['dateTime'][:10], got[0]['value']) if got and 'value' in got[0] else None
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == 5:
                raise
            time.sleep(2 + 2 * i)  # it asks us to slow down now and then


def normal(months, day):
    """The five marks for a date (13, 28, 50, 72 and 87 in every 100 years are below them), on a straight line between the middles of two months."""
    part = (day.day - 15) / calendar.monthrange(day.year, day.month)[1]
    a, b = months[day.month - 1], months[(day.month if part > 0 else day.month - 2) % 12]
    return [x + (y - x) * abs(part) for x, y in zip(a, b)]


def rank(place, day, level):
    """-2 much lower than normal, -1 lower, 0 normal, 1 higher, 2 much higher; None if the reading can't be right."""
    low, high = place['range']
    if not low - (high - low) / 4 <= level <= high + (high - low) / 4:
        return None
    m = normal(place['months'], day)
    return -2 if level < m[0] else -1 if level < m[1] else 2 if level > m[4] else 1 if level > m[3] else 0


def main():
    today, file = dt.date.today(), DATA / 'ground.json'
    old = json.loads(file.read_text(encoding='utf8')) if file.exists() else {'made': '2000-01-01', 'levels': {}}
    if (today - dt.date.fromisoformat(old['made'])).days < 3 and '--now' not in sys.argv:
        return print('boreholes are recent enough')
    places, end = json.loads((DATA / 'ground_list.json').read_text(encoding='utf8'))['places'], time.time() + LIMIT
    def one(p):
        try:
            return newest(p['measure']) if time.time() < end else None
        except Exception as e:
            print('no reading for', p['name'], repr(e)[:80])
    with cf.ThreadPoolExecutor(2) as ex:
        got = {p['measure']: r for p, r in zip(places, ex.map(one, places)) if r}
    if len(got) < len(places) / 2:
        return print('only', len(got), 'answered, so the old ones stay')
    out = {}
    for p in places:
        r = got.get(p['measure']) or old['levels'].get(p['measure'])
        if r:
            out[p['measure']] = [r[0], r[1], rank(p, dt.date.fromisoformat(r[0]), r[1])]
    file.write_text(json.dumps({'made': today.isoformat(), 'levels': out}, separators=(',', ':')), encoding='utf8')
    print(len(got), 'of', len(places), 'boreholes answered')


if __name__ == '__main__':
    main()
