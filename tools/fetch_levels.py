"""How full the reservoirs are, how much rain each needs, and how likely it is to fill up this winter. Writes data/levels.json for the /water/ page.

- levels: the Environment Agency's weekly map of key reservoirs (gov.uk, Open Government Licence), which is only published as a picture, so
  the numbers are read off it: every circle is always in the same place, and each digit is compared with examples in data/level_digits.json.
  A number that isn't clear, or has jumped too far in a week, is left out and the last good one stays, with its own date.
- three more from Southern Water's daily file on Stream (CC BY 4.0)
- last year's level and what's normal for the time of year: month-end levels since 2018 in data/level_history.json, then our own readings
- the past year's rain at a gauge near each reservoir: Environment Agency hydrology data (Open Government Licence)
- rain since the reading and the next two weeks' forecast at each reservoir's rain gauge: Open-Meteo (CC BY 4.0). Without it, past winters alone are used.
Run daily by .github/workflows/levels.yml, or by hand: pip install numpy pillow && python tools/fetch_levels.py
"""
import base64, calendar, concurrent.futures as cf, csv, datetime as dt, io, json, pathlib, re, sys, time, urllib.parse, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from path import path  # noqa: E402
from refill import DAY, MOST, SPAN, estimate  # noqa: E402

DATA = pathlib.Path(__file__).resolve().parent.parent / 'data'
GOV = 'https://www.gov.uk'
STREAM = 'https://services-eu1.arcgis.com/XxS6FebPX29TRGDJ/arcgis/rest/services'
SIDE = 2008  # the picture's width and height; if that changes the circles have moved too
CIRCLES = {'kielder': (952, 220), 'teesdale': (1025, 413), 'haweswater': (903, 493), 'yorkshire': (1042, 659), 'pennines': (1010, 712), 'derwent': (1083, 775), 'dee': (739, 893), 'carsington': (1120, 873),
           'vyrnwy': (759, 976), 'blithfield': (1051, 963), 'dove': (1184, 995), 'rutland': (1300, 1006), 'clywedog': (723, 1060), 'elan': (728, 1121), 'draycote': (1164, 1114), 'grafham': (1360, 1126),
           'abberton': (1594, 1258), 'farmoor': (1160, 1294), 'lee': (1421, 1320), 'hanningfield': (1524, 1314), 'blagdon': (884, 1423), 'chew': (933, 1417), 'thames': (1330, 1388), 'boughbeech': (1453, 1459),
           'bewl': (1507, 1500), 'ardingly': (1410, 1511), 'wimbleball': (733, 1505), 'clatworthy': (787, 1503), 'roadford': (591, 1620), 'colliford': (523, 1674), 'stithians': (393, 1771)}
RAIN = 'https://environment.data.gov.uk/hydrology/id'
SOUTHERN = {'Darwell': 'darwell', 'Powdermill': 'powdermill', 'Weirwood': 'weirwood'}
MONTHS = 'January February March April May June July August September October November December'.split()
JUMP = 25  # points in a week; the fastest seen so far is 18
KEEP = 120  # readings kept for each reservoir: over two years, so last year's is always there


def get(url, tries=3):
    for i in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'wme-levels/1.0'}), timeout=60).read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def load(url):
    return json.loads(get(url))


# reading the picture

def digits(im, x, y):
    """The digits inside one circle, each as a 12 by 18 grid of dots."""
    import numpy as np
    from PIL import Image
    a = np.asarray(im.crop((x - 23, y - 14, x + 23, y + 15))).astype(int)
    yy, xx = np.mgrid[-14:15, -23:23]
    inside = xx ** 2 + yy ** 2 < 400
    dark, light = (a.sum(2) < 200) & inside, (a.min(2) > 200) & inside
    ink = light if light.sum() > dark.sum() else dark
    cols = np.where(ink.any(0))[0]
    if not len(cols):
        return []
    runs = np.split(cols, np.where(np.diff(cols) > 1)[0] + 1)
    if len(runs) == 1 and len(cols) > 18:
        runs = [cols[:len(cols) // 2], cols[len(cols) // 2:]]
    out = []
    for r in runs:
        if len(r) >= 4:
            g = ink[:, r[0]:r[-1] + 1]
            rows = np.where(g.any(1))[0]
            g = Image.fromarray((g[rows[0]:rows[-1] + 1] * 255).astype('uint8')).resize((12, 18), Image.BILINEAR)
            out.append(np.asarray(g).ravel() > 127)
    return out


def read(im, known):
    """{reservoir: % full}, leaving out any number that isn't clear."""
    import numpy as np
    names = np.array([n for n, v in known.items() for _ in v])
    dots = np.array([[c == '1' for c in bin(int(h, 16))[2:].zfill(216)] for v in known.values() for h in v])
    out = {}
    for key, (x, y) in CIRCLES.items():
        text = ''
        for g in digits(im, x, y):
            off = (dots != g).mean(1)
            best = off.argmin()
            if off[best] > .14 or off[names != names[best]].min() - off[best] < .01:
                text = ''
                break
            text += names[best]
        if text and (len(text) == 2 or text == '100'):
            out[key] = int(text)
    return out


def newest():
    """(the Tuesday the levels are for, the picture's address) from the agency's latest weekly report that has the map."""
    found = load(GOV + '/api/search.json?q=dry+weather+and+drought+in+england+summary+reports&count=30&fields=title,link')['results']
    reports = {}
    for link in {r['link'] for r in found if re.search('drought-in-england.*summary-reports$', r['link'])}:
        for a in load(GOV + '/api/content' + link)['details'].get('attachments', []):
            m = re.search(r'to (\d+) (%s) (\d{4})$' % '|'.join(MONTHS), a.get('title', ''))
            if m and a.get('url', '').startswith('/government'):
                reports[dt.date(int(m[3]), MONTHS.index(m[2]) + 1, int(m[1]))] = a['url']
    for end in sorted(reports, reverse=True)[:3]:
        pics = re.findall(r'https://assets\.publishing\.service\.gov\.uk/[^"\\ ]+?eservoir[^"\\ ]*?\.(?:svg|png)', get(GOV + '/api/content' + reports[end]).decode())
        if pics:
            return end - DAY * ((end.weekday() - 1) % 7), pics[0]
    raise ValueError('no weekly map found')


def picture(raw):
    from PIL import Image
    m = re.search(rb'data:image/png;base64,([^"]+)"', raw)
    im = Image.open(io.BytesIO(base64.b64decode(re.sub(rb'\s|\\n', b'', m[1])) if m else raw)).convert('RGB')
    if im.size != (SIDE, SIDE):
        raise ValueError(f'the map is now {im.size}')
    return im


def southern():
    """{reservoir: {day: % full}} for the last few weeks, from this year's file, or last year's in early January."""
    names = [s['name'] for s in load(STREAM + '?f=json')['services']]
    year = max(int(m[1]) for n in names for m in [re.fullmatch(r'Southern_Water_Monthly_Reservoir_Levels_(20\d\d)', n)] if m)
    q = urllib.parse.urlencode({'where': '1=1', 'outFields': 'RESERVOIR_NAME,DATE,CURRENT_PERCENTAGE', 'orderByFields': 'DATE DESC', 'resultRecordCount': 400, 'returnGeometry': 'false', 'f': 'json'})
    out = {}
    for f in load(f'{STREAM}/Southern_Water_Monthly_Reservoir_Levels_{year}/FeatureServer/0/query?{q}')['features']:
        a = f['attributes']
        if a['RESERVOIR_NAME'] in SOUTHERN and a['CURRENT_PERCENTAGE'] is not None:
            day = dt.date(1970, 1, 1) + DAY * (a['DATE'] // 86400000)
            if day.weekday() == 1 or not out.get(SOUTHERN[a['RESERVOIR_NAME']]):  # Tuesdays, like the agency's map, and the newest day
                out.setdefault(SOUTHERN[a['RESERVOIR_NAME']], {})[day] = round(a['CURRENT_PERCENTAGE'])
    return out


def merge(seen, new):
    """Add readings to what we have, refusing any that jump further than water could."""
    for key, readings in new.items():
        have = seen.setdefault(key, {})
        for day, full in sorted(readings.items()):
            last = max((d for d in have if d < day.isoformat()), default=None)
            if last and abs(full - have[last]) > JUMP * max(1, (day - dt.date.fromisoformat(last)).days / 7):
                print('left out', key, day, full, 'after', have[last])
                continue
            have[day.isoformat()] = full
        seen[key] = dict(sorted(have.items())[-KEEP:])


def rain(places):
    """{reservoir: {day: mm}} for the last two weeks and the next two, or {} if the forecast service is busy."""
    keys = list(places)
    q = urllib.parse.urlencode({'latitude': ','.join(str(places[k]['lat']) for k in keys), 'longitude': ','.join(str(places[k]['lon']) for k in keys),
                                'daily': 'precipitation_sum', 'past_days': 21, 'forecast_days': 14, 'timezone': 'Europe/London'}, safe=',/')
    try:
        got = load('https://api.open-meteo.com/v1/forecast?' + q)
        return {k: {dt.date.fromisoformat(d): mm for d, mm in zip(g['daily']['time'], g['daily']['precipitation_sum']) if mm is not None} for k, g in zip(keys, got)}
    except Exception as e:
        print('no forecast this time:', repr(e)[:120])
        return {}


def fallen(places, today):
    """{reservoir: {day: mm}} at each one's rain gauge since the start of this month last year. A gauge that doesn't answer is left out."""
    since = today.replace(year=today.year - 1, day=1)
    def one(key):
        try:
            rows = csv.DictReader(io.StringIO(get(f"{RAIN}/measures/{places[key]['measure']}/readings.csv?mineq-date={since}&_limit=1000").decode()))
            return key, {dt.date.fromisoformat(r['date']): float(r['value']) for r in rows if r.get('value') and float(r['value']) <= MOST}
        except Exception as e:
            print('no rain gauge for', key, repr(e)[:100])
            return key, {}
    with cf.ThreadPoolExecutor(2) as ex:  # the service refuses more than a few at a time
        return dict(ex.map(one, places))


def by_month(past, ahead, months, today):
    """[[month, mm so far, mm forecast, mm in a normal month]] for the past year and the two weeks ahead. A month with too many days missing has None."""
    if not past:
        return []
    days, out = {**{d: mm for d, mm in ahead.items() if d < today}, **past}, []
    last = max([today, *ahead])
    y, m = today.year - 1, today.month
    while (y, m) <= (last.year, last.month):
        n = calendar.monthrange(y, m)[1]
        gone = [dt.date(y, m, i + 1) for i in range(n) if dt.date(y, m, i + 1) < today]
        have = [days[d] for d in gone if d in days]
        fell = round(sum(have) * len(gone) / len(have)) if have and len(have) >= .8 * len(gone) else None if gone else 0
        out.append([f'{y}-{m:02}', fell, round(sum(mm for d, mm in ahead.items() if d >= today and (d.year, d.month) == (y, m))), round(months[m - 1])])
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def level_on(readings, day, gap=45):
    """The level on a day, on a straight line between the readings either side of it, or None if they're too far apart."""
    before, after = max((d for d in readings if d <= day), default=None), min((d for d in readings if d >= day), default=None)
    if not before or not after or (after - before).days > gap:
        return None
    return readings[before] + (readings[after] - readings[before]) * ((day - before).days / max(1, (after - before).days))


def same_day(day, year):
    return dt.date(year, day.month, min(day.day, 28) if day.month == 2 else day.day)


def usual(readings, day):
    """(this time last year, the average for this day over the years before, how many years), with None where there aren't enough."""
    past = {y: level_on(readings, same_day(day, y)) for y in range(2018, day.year)}
    past = {y: v for y, v in past.items() if v is not None}
    last = past.get(day.year - 1)
    return None if last is None else round(last), round(sum(past.values()) / len(past)) if len(past) >= 5 else None, len(past)


def normals(readings, on):
    """A function giving the normal level on any date near `on`: the average for that date over the years before this one."""
    def normal(day):
        got = [v for y in range(2018, on.year) for v in [level_on(readings, same_day(day, y + day.year - on.year))] if v is not None]
        return sum(got) / len(got) if len(got) >= 5 else None
    return normal


def work_out(refill, seen, ahead, today, history, where, past):
    """The page's file: for each reservoir its latest level, and its chances if this is the season for filling up."""
    out = {}
    for key, p in refill['places'].items():
        days = sorted(seen.get(key, {}))
        if not days:
            continue
        on, full = dt.date.fromisoformat(days[-1]), seen[key][days[-1]]
        row = {'name': p['name'], 'reservoirs': p['reservoirs'], 'full': full, 'on': days[-1], 'mm': p['mm']}
        before = [d for d in days if abs((on - dt.date.fromisoformat(d)).days - SPAN) <= 4]
        if before:
            row['was'] = seen[key][min(before, key=lambda d: abs((on - dt.date.fromisoformat(d)).days - SPAN))]
        readings = {dt.date.fromisoformat(d): v for d, v in {**history.get(key, {}), **seen[key]}.items()}
        row['year_ago'], row['normal'], row['years'] = usual(readings, on)
        year = [on - DAY * n for n in range(364, -1, -14)]
        row['line'] = [[d.isoformat(), v if v is None else round(v), usual(readings, d)[1]] for d in year for v in [level_on(readings, d)]]
        soon, normal = ahead.get(key, {}), normals(readings, on)
        if (today - on).days <= 21:
            row['path'] = [[*p, round(normal(dt.date.fromisoformat(p[0])))] for p in path(where['weights'], on, full, row.get('was'), normal, where['places'][key]['months'], soon)]
        spot = where['places'][key]
        row['gauge'] = [spot['gauge'], spot['lat'], spot['lon']]
        row['rain'] = by_month(past.get(key), soon, where['places'][key]['months'], today)
        if ahead.get(key):
            row['next'] = round(sum(mm for d, mm in ahead[key].items() if d >= today))
        if p.get('held'):
            row['held'] = True
        elif full < 97 and (today - on).days <= 21:
            est = estimate(refill['weights'], full, row.get('was'), on, p['rain'], ahead.get(key), p['habit'])
            if est:
                row['odds'] = [{'by': e['by'], 'chance': round(e['chance'], 2), 'normal': e['normal'], 'need': round(e['need'], 2)} for e in est]
        out[key] = row
    return out


def main():
    today = dt.date.today()
    file = DATA / 'levels.json'
    refill = json.loads((DATA / 'refill.json').read_text(encoding='utf8'))
    history = json.loads((DATA / 'level_history.json').read_text(encoding='utf8'))['levels']
    where = json.loads((DATA / 'level_path.json').read_text(encoding='utf8'))
    old = json.loads(file.read_text(encoding='utf8')) if file.exists() else {'seen': {}}
    seen = old['seen']
    try:
        day, url = newest()
        if old.get('map') != url:
            got = read(picture(get(url)), json.loads((DATA / 'level_digits.json').read_text(encoding='utf8')))
            if len(got) < len(CIRCLES) * .8:
                raise ValueError(f'only {len(got)} numbers were clear, so the map may have changed')
            merge(seen, {k: {day: v} for k, v in got.items()})
            old['map'] = url
            print(day, len(got), 'levels read')
    except Exception as e:  # keep last week's, which carry their own date on the page
        print('weekly map not read:', repr(e)[:160])
    try:
        merge(seen, southern())
    except Exception as e:
        print('Southern Water not read:', repr(e)[:160])
    ahead = rain(refill['places'])
    places = work_out(refill, seen, ahead, today, history, where, fallen(where['places'], today))
    for key, row in places.items():  # a gauge that didn't answer today keeps yesterday's rain
        row['rain'] = row['rain'] or old.get('places', {}).get(key, {}).get('rain', [])
    file.write_text(json.dumps({'made': today.isoformat(), 'forecast': bool(ahead), 'map': old.get('map'), 'places': places, 'seen': seen},
                               ensure_ascii=False, separators=(',', ':')), encoding='utf8')


if __name__ == '__main__':
    main()
