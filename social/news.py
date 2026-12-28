"""Yesterday's news for the "what happened yesterday" Reel: the most surprising thing Britain's power did yesterday, measured
against the last year. A record share (the most wind since March, the least gas in a year) when there is one, or the
biggest swing within the day when there isn't. Fetched when the Reel is made; never names where the figures come from."""
import collections, datetime as dt, json, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

FUELS = ['gas', 'wind', 'nuclear', 'imports', 'biomass', 'solar', 'hydro', 'coal', 'other']
LONDON = ZoneInfo('Europe/London')
API = 'https://api.carbonintensity.org.uk/regional/intensity/{}/{}'
# how much a record counts, by fuel and direction: a wind high or a gas low is a story people care about; a biomass high isn't
WEIGHT = {('wind', 'high'): 1.3, ('gas', 'low'): 1.3, ('solar', 'high'): 1.1, ('gas', 'high'): 1.1, ('wind', 'low'): 1.0,
          ('imports', 'high'): .9, ('nuclear', 'low'): .8, ('nuclear', 'high'): .6, ('imports', 'low'): .6}
MIN_DAYS = 14  # a "most since" shorter than two weeks isn't news
MAX_GAP = .1  # days missing from the data might have beaten a record, so one needs data for nine days in ten of the days it covers


def _pull(span):
    a, b = span
    url = API.format(f'{a:%Y-%m-%dT%H:%MZ}', f'{b:%Y-%m-%dT%H:%MZ}')
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'where-my-energy/1.0'})
            with urllib.request.urlopen(req, timeout=120) as r:
                return [row for row in json.load(r)['data'] if row['from'] < f'{b:%Y-%m-%dT%H:%MZ}']
        except Exception:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def fetch(now=None):
    """Half-hours for the last 366 days up to this morning's UK midnight: [(from utc iso, {region id: [shares by FUELS]})]."""
    now = now or dt.datetime.now(dt.timezone.utc)
    end = now.astimezone(LONDON).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc)
    t, spans = end - dt.timedelta(days=366), []
    while t < end:
        spans.append((t, min(t + dt.timedelta(days=13), end)))
        t += dt.timedelta(days=13)
    with ThreadPoolExecutor(3) as ex:
        chunks = list(ex.map(_pull, spans))
    out, seen = [], set()
    for rows in chunks:
        for row in rows:
            if row['from'] in seen:
                continue
            seen.add(row['from'])
            regs = {}
            for reg in row['regions']:
                perc = {m['fuel']: m['perc'] for m in reg['generationmix']}
                regs[reg['regionid']] = [perc.get(f, 0) for f in FUELS]
            out.append((row['from'], regs))
    return sorted(out)


def _day(iso):
    return dt.datetime.strptime(iso, '%Y-%m-%dT%H:%MZ').replace(tzinfo=dt.timezone.utc).astimezone(LONDON).date()


def story(slots, avoid=()):
    """The day's story from fetch()'s half-hours, or None when there's too little data. Shares are % of Britain's power."""
    days = collections.defaultdict(list)
    for iso, regs in slots:
        if 18 in regs:
            days[_day(iso)].append((iso, regs))
    full = sorted(d for d, rows in days.items() if len(rows) >= 44)
    if len(full) < 60:
        return None
    yday = full[-1]
    mean = lambda rows, rid=18: [sum(r[1][rid][k] for r in rows if rid in r[1]) / max(1, sum(1 for r in rows if rid in r[1])) for k in range(len(FUELS))]
    daily = {d: mean(days[d]) for d in full}
    past = [d for d in full if d < yday]
    best = None
    for (fuel, way), w in WEIGHT.items():
        k = FUELS.index(fuel)
        v = daily[yday][k]
        beaten = [d for d in past if (daily[d][k] >= v if way == 'high' else daily[d][k] <= v)]
        since = beaten[-1] if beaten else None
        # in days of the calendar, not days with data: Boxing Day 2026 was the windiest day in a year, but with 10 days
        # missing from the data the Reel said "the most in 355 days" (found 28 Dec 2026)
        n = (yday - since).days - 1 if since else (yday - past[0]).days
        if n - sum(1 for d in past if not since or d > since) > MAX_GAP * n:
            continue  # too much of that stretch is missing to be sure nothing beat it
        if fuel in avoid or (fuel == 'gas' and way == 'low' and 'wind' in avoid):  # a fuel the last Reels were about counts for less (Max, 14 Dec: too much wind)
            w *= .35
        if n >= MIN_DAYS and (best is None or n * w > best['score']):
            best = {'kind': way, 'fuel': fuel, 'days': n, 'since': since.isoformat() if since else None, 'score': n * w}
    hourly = {f: [round(r[1][18][k], 1) for r in sorted(days[yday])] for k, f in enumerate(FUELS)}
    if best is None:  # no record: the day's biggest swing, which every windy or sunny day has
        fuel = max(('wind', 'solar', 'gas'), key=lambda f: max(hourly[f]) - min(hourly[f]))
        best = {'kind': 'swing', 'fuel': fuel, 'days': 0, 'since': None, 'score': 0}
    fuel = best['fuel']; k = FUELS.index(fuel)
    year = [round(daily[d][k], 1) for d in full[-365:]]
    h = hourly[fuel]
    lo, hi = min(range(len(h)), key=h.__getitem__), max(range(len(h)), key=h.__getitem__)
    regions = {str(rid): round(mean(days[yday], rid)[k], 1) for rid in range(1, 15)}
    rival = 'gas' if fuel != 'gas' else 'wind'
    return {**best, 'date': yday.isoformat(), 'v': round(daily[yday][k], 1), 'avg': round(sum(year) / len(year), 1),
            'year': year, 'hourly': hourly[fuel], 'lo': lo, 'hi': hi, 'regions': regions,
            'rival': rival, 'rivalV': round(daily[yday][FUELS.index(rival)], 1), 'rivalAvg': round(sum(daily[d][FUELS.index(rival)] for d in full[-365:]) / len(full[-365:]), 1)}


def today(now=None, avoid=()):
    try:
        return story(fetch(now), avoid)
    except Exception as e:  # no news Reel today; the other formats carry on
        print('news not fetched:', str(e)[:160])
        return None
