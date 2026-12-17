"""Twelve months of metered output for every grid power station unit, as weekly averages, for the trend charts on the station pages.

Reads units_ref.json (written by refresh.py; else the grid's own unit list), asks the grid's settlement data (B1610: what each unit actually generated, per half hour)
for the last 52 full weeks, and writes data/unit_history.json:
  {"weeks": ["2025-12-15", ...], "gb": [27000, ...], "units": {"T_DRAXX-1": [645, 650, ...], ...}}
Each number is the unit's average output in MW over that week (Monday to Sunday). Pumping is not counted as output.
Settlement data arrives a few days late, so the newest week is the last full week that has ended at least 6 days ago.
Run weekly by .github/workflows/history.yml, or by hand: python tools/fetch_history.py
"""
import collections, datetime as dt, json, pathlib, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from stations import FUEL_OF  # noqa: E402

API = 'https://data.elexon.co.uk/bmrs/api/v1/datasets/B1610/stream'
WEEKS = 52
BATCH = 5
RUN = {'II': 1, 'SF': 2, 'R1': 3, 'R2': 4, 'R3': 5, 'RF': 6, 'DF': 7}  # settlement runs, earliest to final


def week_list(today):
    last_end = today - dt.timedelta(days=6)
    last_sunday = last_end - dt.timedelta(days=(last_end.weekday() + 1) % 7)
    last_monday = last_sunday - dt.timedelta(days=6)
    return [last_monday - dt.timedelta(weeks=i) for i in range(WEEKS - 1, -1, -1)]


def fetch(units, start, end):
    q = urllib.parse.urlencode([('settlementDateFrom', start.isoformat()), ('settlementDateTo', end.isoformat())] + [('bmUnit', u) for u in units])
    for attempt in range(4):
        try:
            req = urllib.request.Request(f'{API}?{q}', headers={'User-Agent': 'wme-history/1.0', 'Accept': 'application/json'})
            return json.load(urllib.request.urlopen(req, timeout=180))
        except Exception as e:  # the grid's API has the odd slow minute: wait and try again
            if attempt == 3:
                print('gave up on', units, repr(e))
                return []
            time.sleep(5 * (attempt + 1))


def britain(weeks, start, end, index):
    """Britain's average total generation each week, in MW, counting every fuel and import (the same total the live gauge uses)."""
    q = urllib.parse.urlencode({'settlementDateFrom': start.isoformat(), 'settlementDateTo': end.isoformat()})
    req = urllib.request.Request(f'https://data.elexon.co.uk/bmrs/api/v1/datasets/FUELHH/stream?{q}', headers={'User-Agent': 'wme-history/1.0'})
    rows = json.load(urllib.request.urlopen(req, timeout=300))
    per = collections.defaultdict(float)
    for r in rows:
        per[(r['settlementDate'], r['settlementPeriod'])] += max(float(r['generation'] or 0), 0)
    tot, n = [0.0] * len(weeks), [0] * len(weeks)
    for (day, _), mw in per.items():
        d = dt.date.fromisoformat(day)
        i = index.get(d - dt.timedelta(days=d.weekday()))
        if i is not None:
            tot[i] += mw; n[i] += 1
    return [round(t / c) if c else None for t, c in zip(tot, n)]


def main():
    try:
        ref = [{'unit': u['unit'], 'fuel': u['fuel'], 'cap': u['capacity_mw']} for u in json.loads((HERE / 'units_ref.json').read_text(encoding='utf8'))]
    except OSError:  # on Actions there's no build output: ask the grid for its list of units
        req = urllib.request.Request('https://data.elexon.co.uk/bmrs/api/v1/reference/bmunits/all', headers={'User-Agent': 'wme-history/1.0'})
        ref = [{'unit': b['elexonBmUnit'], 'fuel': b.get('fuelType'), 'cap': float(b.get('generationCapacity') or 0)}
               for b in json.load(urllib.request.urlopen(req, timeout=120)) if b.get('elexonBmUnit')]
    units = sorted({u['unit'] for u in ref if FUEL_OF.get(u['fuel'] or '') and u['cap'] > 0})
    weeks = week_list(dt.date.today())
    start, end = weeks[0], weeks[-1] + dt.timedelta(days=6)
    index = {w: i for i, w in enumerate(weeks)}
    total = collections.defaultdict(lambda: [0.0] * WEEKS)
    batches = [units[i:i + BATCH] for i in range(0, len(units), BATCH)]
    with ThreadPoolExecutor(4) as pool:
        for rows in pool.map(lambda b: fetch(b, start, end), batches):
            seen = {}
            for r in rows:  # one row per unit, half hour and settlement run: keep the latest run for each half hour
                k = (r['bmUnit'], r['settlementDate'], r['settlementPeriod'])
                if k not in seen or RUN.get(r.get('settlementRunType'), 0) > RUN.get(seen[k].get('settlementRunType'), 0):
                    seen[k] = r
            for (u, day, _), r in seen.items():
                d = dt.date.fromisoformat(day)
                i = index.get(d - dt.timedelta(days=d.weekday()))
                if i is not None:
                    total[u][i] += max(float(r['quantity'] or 0), 0)  # MWh in the half hour
    gb = britain(weeks, start, end, index)
    hours = 7 * 24
    out = {u: [round(v * 1.0 / hours) for v in vals] for u, vals in total.items() if any(vals)}  # MWh over a week / hours = average MW
    (HERE / 'data' / 'unit_history.json').write_text(json.dumps({'weeks': [w.isoformat() for w in weeks], 'gb': gb, 'units': out}, separators=(',', ':')), encoding='utf8')
    print(f'{len(out)} of {len(units)} units, weeks {weeks[0]} to {weeks[-1]}')


if __name__ == '__main__':
    main()
