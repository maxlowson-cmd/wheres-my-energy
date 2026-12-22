"""Story Reels (Max, 22 Dec: "the reels are just quite shallow ... We have a vast amount of data at our fingertips").
One real finding from yesterday's grid, told the way a good explainer would: what happened, where (on our map), why,
what it means for the viewer and what's being done. It is drawn with the footage Reel's maps, approved clips and photos.

The first story is the switch-off: on a windy day the grid turns Scottish wind farms down, because the cables south are
full, and turns gas plants further south up to fill the gap. Every number comes from the grid's balancing records for
that day; the only fixed facts are the yearly share and the new cable, kept below with where they come from.

Run it by hand to see the facts and the script:  python social/story.py 2026-12-21"""
import collections, csv, datetime as dt, json, math, pathlib, re, sys, urllib.request

API = 'https://data.elexon.co.uk/bmrs/api/v1'
HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE.parent / 'data'
HOME_KWH_A_DAY = 2700 / 365  # a typical home uses about 2,700 kWh a year
MIN_WIND_CUT_MWH = 3000  # below this the switch-off isn't a story (21 Dec 2026 had 10,884 MWh)
SWITCH_OFF_EVERY_DAYS = 14  # the same story every windy day would be "the same old" (Max, 22 Dec)
YEAR_SHARE = 'one in every eight'  # 13% of British wind was turned off for grid limits in 2025/26 (the grid operator's yearly balancing review)
FIX = {'line': "The fix is being built: a 2 gigawatt cable under the sea, from East Lothian to County Durham, due in 2029.",
       'pins': [{'lat': 55.97, 'lon': -2.40, 'name': 'Torness'}, {'lat': 54.80, 'lon': -1.35, 'name': 'Hawthorn Pit'}]}  # Eastern Green Link 1: 2 GW, 196 km, operational by 2029
NEW_FARMS = {  # big wind farms too new for the station list: where they are
    'MOWWO': ('Moray West', 58.10, -3.18), 'SGRWO': ('Seagreen', 56.60, -1.75), 'NNGAO': ('Neart na Gaoithe', 56.27, -2.32),
    'DBAWO': ('Dogger Bank', 54.75, 1.92), 'DBBWO': ('Dogger Bank', 54.75, 1.92), 'VKNGW': ('Viking', 60.30, -1.25),
    'EAAO': ('East Anglia One', 52.23, 2.48), 'MOWEO': ('Moray East', 58.19, -2.72), 'BEATO': ('Beatrice', 58.13, -3.07)}


def get(path):
    req = urllib.request.Request(API + path, headers={'User-Agent': 'wheresmyenergyfrom.co.uk story reel'})
    with urllib.request.urlopen(req, timeout=120) as r:
        got = json.loads(r.read())
    return got.get('data', got) if isinstance(got, dict) else got


def in_scotland(lat, lon):
    """North of the border (Solway Firth to Berwick), offshore waters included."""
    return lat > 54.95 + (lon + 3.05) * (55.77 - 54.95) / (3.05 - 2.03) if lon < -2.03 else lat > 55.77


_PLACES = None


def place(unit, name=''):
    """(station name, lat, lon) for a grid unit code such as T_MOWEO-1, or None."""
    global _PLACES
    if _PLACES is None:
        loc = {r['dictionary_id']: r for r in csv.DictReader(open(DATA / 'locs.csv', encoding='utf8')) if r.get('latitude')}
        _PLACES = {}
        for r in csv.DictReader(open(DATA / 'ids.csv', encoding='utf8')):
            if r['dictionary_id'] in loc:
                for code in (r['sett_bmu_id'] or '').split(','):
                    if code.strip():
                        _PLACES[code.strip()] = (r['name'].strip(), float(loc[r['dictionary_id']]['latitude']), float(loc[r['dictionary_id']]['longitude']))
    if unit in _PLACES:
        return _PLACES[unit]
    stem = re.sub(r'^[A-Z]_|[-\d]+[A-Z]?$', '', unit)
    if stem in NEW_FARMS:
        return NEW_FARMS[stem]
    return next((v for k, v in _PLACES.items() if re.sub(r'^[A-Z]_|[-\d]+[A-Z]?$', '', k) == stem), None)


def switch_off(day):
    """What the grid turned down and up on `day` (a date), by place, from its balancing records."""
    ref = {u['elexonBmUnit']: u for u in get('/reference/bmunits/all')}
    fuel = lambda u: (ref.get(u) or {}).get('fuelType')
    down, up = collections.Counter(), collections.Counter()
    for bo, into in (('bid', down), ('offer', up)):
        for r in get(f'/balancing/settlement/acceptance/volumes/all/{bo}/{day:%Y-%m-%d}'):
            into[r['bmUnit']] += abs(r.get('totalVolumeAccepted') or 0)
    wind_day = sum(r['generation'] / 2 for r in get(f'/datasets/FUELHH?settlementDateFrom={day:%Y-%m-%d}&settlementDateTo={day:%Y-%m-%d}&format=json') if r['fuelType'] == 'WIND')

    def by_place(counter, keep):
        out = collections.Counter()
        for u, mwh in counter.items():
            p = place(u)
            if p and keep(fuel(u), p):
                out[p] += mwh
        return out
    wind_scot = by_place(down, lambda f, p: f == 'WIND' and in_scotland(p[1], p[2]))
    gas_scot = by_place(down, lambda f, p: f in ('CCGT', 'OCGT') and in_scotland(p[1], p[2]))
    gas_south = by_place(up, lambda f, p: f in ('CCGT', 'OCGT') and not in_scotland(p[1], p[2]))
    wind_cut = sum(mwh for u, mwh in down.items() if fuel(u) == 'WIND')
    return {'day': day, 'wind_cut': wind_cut, 'wind_day': wind_day, 'wind_scot': wind_scot.most_common(), 'gas_scot': gas_scot.most_common(),
            'gas_south': gas_south.most_common(), 'scot_cut': sum(wind_scot.values()) + sum(gas_scot.values()), 'south_up': sum(gas_south.values())}


TIDY = {'Connahs Quay': "Connah's Quay"}


def short_name(name):
    name = re.sub(r'\s+(Offshore )?(Wind ?Farm|Power Station|CCGT|Phase \w+|\d+)$', '', name).strip()
    return TIDY.get(name, name)


def names(places, most=3):
    """'A, B and C' from the biggest places, merging the parts of one farm (Moray East and West stay apart)."""
    seen = []
    for (name, *_), _mwh in places:
        short = short_name(name)
        if short not in seen:
            seen.append(short)
    seen = seen[:most]
    return ', '.join(seen[:-1]) + (' and ' if len(seen) > 1 else '') + seen[-1] if seen else ''


def pins(places, most=3):
    """A pin for each place the line names. Neighbours that share a name (Moray West and Moray East) share one pin,
    "Moray West & East", because two pins that close hide each other."""
    out, seen = [], []
    for (name, lat, lon), _mwh in places:
        short = short_name(name)
        if short in seen:
            continue
        seen.append(short)
        twin = next((q for q in out if math.hypot(lat - q['lat'], (lon - q['lon']) * .6) < .8 and q['name'].split()[0] == short.split()[0]), None)
        if twin and ' ' in short and '&' not in twin['name']:
            twin['name'] += ' & ' + short.split(None, 1)[1]
            twin['lat'], twin['lon'] = round((twin['lat'] + lat) / 2, 3), round((twin['lon'] + lon) / 2, 3)
        elif all(math.hypot(lat - q['lat'], (lon - q['lon']) * .6) > .25 for q in out):  # two pins on one spot would hide each other's names
            out.append({'lat': lat, 'lon': lon, 'name': short})
        if len(seen) == most:
            break
    return out


def homes(mwh):
    """'1.5 million' homes for a day."""
    n = mwh * 1000 / HOME_KWH_A_DAY
    return f'{n / 1e6:.1f} million' if n >= 1e6 else f'{round(n, -3):,.0f}'


def told(history, kind, days):
    since = (dt.datetime.now(dt.timezone.utc).timestamp() - days * 86400) * 1000
    return any(f'|story:{kind}' in str(r.get('type', '')) and float(r.get('posted') or 0) >= since for r in history)


def has_photo(name):
    import footage
    return footage.place_photo(name)[0] is not None


def topic(facts, when='Yesterday'):
    """The switch-off as a footage-style topic: each scene a spoken line, a big caption and our own map or a real photo
    of the place (no stock clips, so the approved clips stay for the footage Reels)."""
    f = facts
    if f['wind_cut'] < MIN_WIND_CUT_MWH or not f['wind_scot']:
        return None
    worth = homes(sum(m for _, m in f['wind_scot']))
    scenes = [{'q': 'offshore wind', 'photo': 'offshore', 'near': 'Aberdeen', 'big': f"{worth} homes' worth",
               'line': f"{when}, Britain switched off enough Scottish wind power to run {worth} homes for the day."},
              {'q': 'map', 'big': 'Switched off', 'line': f"The biggest cuts were at {names(f['wind_scot'])}.", 'map': {'pins': pins(f['wind_scot'], 3), 'name': ''}}]
    if f['gas_scot'] and sum(m for _, m in f['gas_scot']) > 1000:
        gas = names(f['gas_scot'], 1)
        scenes.append({'q': gas, 'big': 'Gas turned down too', 'line': f"The gas plant at {gas} was turned down too.",
                       **({'place': gas} if has_photo(gas) else {'map': {'pins': pins(f['gas_scot'], 1), 'name': ''}})})
    balanced = f['south_up'] and .5 <= f['south_up'] / max(1, f['scot_cut']) <= 2
    if balanced:
        scenes.append({'q': 'map', 'big': 'Gas turned up', 'line': f"Meanwhile, gas plants further south were turned up to fill the gap, led by {names(f['gas_south'])}.",
                       'map': {'pins': pins(f['gas_south'], 3), 'name': ''}})
        scenes.append({'q': 'map', 'big': 'Cables full', 'line': "That's the tell-tale sign the cables carrying Scotland's power south were full, so the wind had nowhere to go.",
                       'map': {'pins': [{'lat': 56.4, 'lon': -3.6, 'name': 'Scotland'}, {'lat': 54.2, 'lon': -1.7, 'name': 'England'}], 'link': True, 'name': ''}})
    paid = next((n for n in (re.sub(r'\s+(Power Station|CCGT)$', '', p[0][0]) for p in f['gas_south']) if has_photo(n)), None)
    scenes += [{'q': 'offshore wind', 'photo': 'offshore', 'near': 'Barrow', 'big': '1 in 8 switched off',
                'line': f"It's not rare. Last year about {YEAR_SHARE} units of British wind power was switched off like this."},
               {'q': paid or 'gas', 'big': 'You pay twice', **({'place': paid} if paid else {'photo': 'gas'}),
                'line': "And we pay twice: once to switch the wind off, and again for the gas that replaces it."},
               {'q': 'map', 'big': 'Due in 2029', 'line': FIX['line'], 'map': {'pins': FIX['pins'], 'link': True, 'name': ''}}]
    return {'id': 'story-switchoff', 'format': 'story', 'story': 'switchoff', 'cover': f"Britain switched off {worth} homes' worth of wind",
            'kicker_full': 'Yesterday on the grid', 'colour': 'wind', 'mapfuel': 'none', 'ask': 'Should Britain build these cables faster?', 'scenes': scenes,
            'caption': f"{when}, the grid switched off wind farms in Scotland and turned up gas plants further south, because the cables carrying "
                       f"Scotland's power south were full. The biggest cuts were at {names(f['wind_scot'])}. A new 2 GW cable under the sea is due in 2029."}


def pick(history, day=None):
    """Yesterday's story, or None when there isn't one worth telling (then the slot takes its usual Reel)."""
    day = day or dt.date.today() - dt.timedelta(days=1)
    if told(history, 'switchoff', SWITCH_OFF_EVERY_DAYS):
        return None
    when = 'Yesterday' if day == dt.date.today() - dt.timedelta(days=1) else f'On {day:%A}'
    return topic(switch_off(day), when)


if __name__ == '__main__':
    d = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today() - dt.timedelta(days=1)
    f = switch_off(d)
    print(json.dumps({k: (v if not isinstance(v, list) else v[:5]) for k, v in f.items() if k != 'day'}, default=str, indent=1))
    t = topic(f, f'On {d:%A}')
    for s in (t or {}).get('scenes', []):
        print('-', s['big'], '|', s['line'], '|', s.get('map', {}).get('pins') or s.get('clips'))
