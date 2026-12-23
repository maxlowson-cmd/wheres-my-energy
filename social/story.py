"""Story Reels (Max, 22 Dec: "the reels are just quite shallow ... We have a vast amount of data at our fingertips").
One real finding from yesterday's grid, told the way a good explainer would: what happened, where (on our map), why,
what it means for the viewer and what's being done. It is drawn with the footage Reel's maps, approved clips and photos.

The first story is the switch-off: on a windy day the grid turns Scottish wind farms down, because the cables south are
full, and turns gas plants further south up to fill the gap. Every number comes from the grid's balancing records for
that day; the only fixed facts are the yearly share and the new cable, kept below with where they come from.

Run it by hand to see the facts and the script:  python social/story.py 2026-12-21"""
import collections, csv, datetime as dt, json, math, os, pathlib, re, sys, urllib.request

API = 'https://data.elexon.co.uk/bmrs/api/v1'
HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE.parent / 'data'
HOME_KWH_A_DAY = 2700 / 365  # a typical home uses about 2,700 kWh a year
MIN_WIND_CUT_MWH = 3000  # below this the switch-off isn't a story (21 Dec 2026 had 10,884 MWh)
SWITCH_OFF_EVERY_DAYS = 14  # the same story every windy day would be "the same old" (Max, 22 Dec)
YEAR_SHARE = 'one in every eight'  # 13% of British wind was turned off for grid limits in 2025/26 (the grid operator's yearly balancing review)
FIX = {'line': "The fix is being built: a 2 gigawatt cable under the sea, from East Lothian to County Durham, due in 2029.",
       'pins': [{'lat': 55.968, 'lon': -2.408, 'name': 'Torness', 'fuel': 'none'}, {'lat': 54.80, 'lon': -1.36, 'name': 'Hawthorn Pit', 'fuel': 'none'}],
       'cable': 'egl1'}  # Eastern Green Link 1: 2 GW, 196 km, operational by 2029; drawn along its route under the sea (routes.json)
STAGE_COLOUR = {'building': '#e4572e', 'approved': '#2aa952', 'planning': '#e0a91b', 'proposed': '#8a8fa3'}  # as the /data-centres/ map (datacentres.COLOURS)
STAGE_KEY = {'building': 'Being built', 'approved': 'Approved', 'planning': 'In planning', 'proposed': 'Proposed'}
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
    try:  # what the grid paid for it (a story without the money still stands)
        pay = payments(day, lambda f, p: (f == 'WIND' and in_scotland(p[1], p[2])) or (f in ('CCGT', 'OCGT') and not in_scotland(p[1], p[2])), ref)
    except Exception as e:
        print('payments not read:', str(e)[:120])
        pay = None
    return {'day': day, 'wind_cut': wind_cut, 'wind_day': wind_day, 'wind_scot': wind_scot.most_common(), 'gas_scot': gas_scot.most_common(),
            'gas_south': gas_south.most_common(), 'scot_cut': sum(wind_scot.values()) + sum(gas_scot.values()), 'south_up': sum(gas_south.values()), 'pay': pay}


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


def pins(places, most=3, fuel=None):
    """A pin for each place the line names, in its fuel's colour. Neighbours that share a name (Moray West and Moray East)
    share one pin, "Moray West & East", because two pins that close hide each other."""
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
            out.append({'lat': lat, 'lon': lon, 'name': short, **({'fuel': fuel} if fuel else {})})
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
              {'q': 'map', 'big': 'Switched off', 'line': f"The biggest cuts were at {names(f['wind_scot'])}.", 'map': {'pins': pins(f['wind_scot'], 3, 'wind'), 'name': ''}}]
    if f['gas_scot'] and sum(m for _, m in f['gas_scot']) > 1000:
        gas = names(f['gas_scot'], 1)
        scenes.append({'q': gas, 'big': 'Gas turned down too', 'line': f"The gas plant at {gas} was turned down too.", 'tone': 'gas',
                       **({'place': gas} if has_photo(gas) else {'map': {'pins': pins(f['gas_scot'], 1, 'gas'), 'name': ''}})})
    balanced = f['south_up'] and .5 <= f['south_up'] / max(1, f['scot_cut']) <= 2
    if balanced:
        scenes.append({'q': 'map', 'big': 'Gas turned up', 'line': f"Meanwhile, gas plants further south were turned up to fill the gap, led by {names(f['gas_south'])}.",
                       'map': {'pins': pins(f['gas_south'], 3, 'gas'), 'name': ''}})  # gas pins in gas's colour, like every map of ours (Max, 23 Dec)
        scenes.append({'q': 'map', 'big': 'Cables full', 'line': "That's the tell-tale sign the cables carrying Scotland's power south were full: two lines of pylons, and one under the sea.",
                       'map': {'lines': ['west', 'east'], 'cables': ['western'], 'flow': True, 'name': '',  # the real links, not two pins (Max, 23 Dec)
                               'regions': [{'lat': 56.35, 'lon': -3.75, 'name': 'Scotland'}, {'lat': 54.45, 'lon': -2.15, 'name': 'England'}]}})
    paid = next((n for n in (re.sub(r'\s+(Power Station|CCGT)$', '', p[0][0]) for p in f['gas_south']) if has_photo(n)), None)
    wind_paid = sum(v for p, v in (f.get('pay') or {}).get('bid', {}).items() if in_scotland(p[1], p[2]))
    twice = bool(f.get('pay')) and wind_paid > 0  # on a dear day, wind farms on fixed-price deals pay the grid to stop (22 Dec 2026): then it isn't twice
    scenes += [{'q': 'offshore wind', 'photo': 'offshore', 'near': 'Barrow', 'big': '1 in 8 switched off',
                'line': f"It's not rare. Last year about {YEAR_SHARE} units of British wind power was switched off like this."},
               {'q': paid or 'gas', 'big': 'You pay twice' if twice else 'You pay for the gas', **({'place': paid} if paid else {'photo': 'gas'}),
                'line': "And we pay twice: once to switch the wind off, and again for the gas that replaces it." if twice
                else "And we all pay for the gas that replaces it, on our bills."},
               {'q': 'map', 'big': 'Due in 2029', 'line': FIX['line'], 'map': {'pins': FIX['pins'], 'cables': [FIX['cable']], 'named': [FIX['cable']], 'name': ''}}]
    return {'id': 'story-switchoff', 'format': 'story', 'story': 'switchoff', 'cover': f"Britain switched off {worth} homes' worth of wind",
            'kicker_full': 'Yesterday on the grid', 'colour': 'wind', 'mapfuel': 'none', 'ask': 'Should Britain build these cables faster?', 'scenes': scenes,
            'caption': f"{when}, the grid switched off wind farms in Scotland and turned up gas plants further south, because the cables carrying "
                       f"Scotland's power south were full. The biggest cuts were at {names(f['wind_scot'])}. A new 2 GW cable under the sea is due in 2029."}


TWICE = 'about twice'  # Scotland made 18.2% of UK electricity in 2024 and used 9.8% of it (the government's regional electricity statistics, Dec 2025)
ONE_PRICE = dt.date(2025, 7, 10)  # the government kept one national price for power, and ruled out prices by area (its market review's summer update)
NEW_LINKS = {'line': "What will change it: two new cables under the sea, from Torness and Peterhead, both due in 2029.",
             'pins': [{'lat': 55.968, 'lon': -2.408, 'name': 'Torness', 'fuel': 'none'}, {'lat': 54.80, 'lon': -1.36, 'name': 'Hawthorn Pit', 'fuel': 'none'},
                      {'lat': 57.462, 'lon': -1.808, 'name': 'Peterhead', 'fuel': 'none'}, {'lat': 53.736, 'lon': -0.995, 'name': 'Drax', 'fuel': 'none'}],
             'cables': ['egl1', 'egl2']}  # Eastern Green Links 1 and 2, 2 GW each, both due 2029 (routes.json has where they run)


NEAR = {'Seabank': 'near Bristol', "Connah's Quay": 'in north Wales', 'Grain': 'in Kent', 'Damhead Creek': 'in Kent', 'Pembroke': 'in Pembrokeshire',
        'Staythorpe': 'in Nottinghamshire', 'Saltend': 'near Hull', 'Rocksavage': 'in Cheshire', 'Severn Power': 'near Newport', 'Marchwood': 'near Southampton'}


def payments(day, keep, ref=None):
    """Pounds the grid paid units on `day` for its bids and offers, from its settlement estimates: {'bid': {place: £},
    'offer': {place: £}}, only units where keep(fuel, place). Positive means the grid paid the unit; negative means the
    unit paid the grid (a wind farm on a fixed-price deal can pay to be turned down when power prices are high)."""
    ref = ref or {u['elexonBmUnit']: u for u in get('/reference/bmunits/all')}
    out = {}
    for bo in ('bid', 'offer'):
        paid = collections.Counter()
        for r in get(f'/balancing/settlement/indicative/cashflows/all/{bo}/{day:%Y-%m-%d}'):
            p = place(r['bmUnit'])
            if p and keep((ref.get(r['bmUnit']) or {}).get('fuelType'), p):
                paid[p] += r.get('totalCashflow') or 0
        out[bo] = paid
    return out


def pounds(x):
    """11,097,099 -> '11 million'; 905,000 -> '900,000' (the voice says the words)."""
    return f'{x / 1e6:.0f} million' if x >= 1.5e6 else f'{round(x, -5 if x >= 1e5 else -3):,.0f}'


def free_power(day, when='Yesterday'):
    """The answer to the comment most liked under the first switch-off Reel: "Give Scotland free electricity?" (Max, 23 Dec:
    "It's getting quite a lot of people angry ... explaining why Scotland can't give free energy for free"). Told from
    that day's switch-off and what the grid paid for it, so every number is the day's own; None on a calm day."""
    f = switch_off(day)
    pay = f.get('pay')
    if f['wind_cut'] < MIN_WIND_CUT_MWH or not f['wind_scot'] or not f['gas_south'] or not pay:
        return None
    gas_paid = sum(v for (n, lat, lon), v in pay['offer'].items() if not in_scotland(lat, lon))
    wind_bids = {p: v for p, v in pay['bid'].items() if in_scotland(p[1], p[2])}
    wind_got = sum(v for v in wind_bids.values() if v > 0)
    farms = len(f['wind_scot'])
    top = f['wind_scot'][:2]
    two = names(top, 2)
    if len(top) == 2 and short_name(top[0][0][0]).split()[0] == short_name(top[1][0][0]).split()[0]:
        two = f"{short_name(top[0][0][0])} and {short_name(top[1][0][0]).split(None, 1)[1]}"  # "Moray West and East"
    mostly = sum(m for _, m in top) > sum(m for _, m in f['wind_scot']) / 2
    paid_back = -sum(min(0, wind_bids.get(p, 0)) for p, _ in top)  # what the biggest two paid the grid to be turned down
    if gas_paid < 1e6 or wind_got * 5 > gas_paid:
        return None  # the story is the gas bill dwarfing the wind farms' pay; on another day it may not be
    last = 'last year' if dt.date.today().year == ONE_PRICE.year + 1 else f'in {ONE_PRICE:%B %Y}'
    paid = next((p for p, _ in f['gas_south'] if has_photo(short_name(p[0]))), None)  # the busiest gas plant we have a real photo of
    like = f", like {short_name(paid[0])}{' ' + NEAR[short_name(paid[0])] if short_name(paid[0]) in NEAR else ''}," if paid else ''
    gas_line = f"Switching wind off isn't free either. The grid paid gas plants further south{like} about {pounds(gas_paid)} pounds to turn up."
    scenes = [
        {'q': 'onshore wind', 'photo': 'onshore', 'near': 'Lammermuir', 'big': "Why isn't it free?",
         'line': "You asked: if Scotland's wind gets switched off, why not give it to Scots for free?"},
        {'q': 'map', 'big': f'{farms} wind farms turned down', 'map': {'dots': [{'lat': lat, 'lon': lon, 'fuel': 'wind'} for (_, lat, lon), _m in f['wind_scot']], 'name': ''},
         'line': f"{when}, the grid turned down {farms} wind farms in Scotland, {'mostly' if mostly else 'most of all'} at {two}."},
        {'q': 'offshore wind', 'photo': 'offshore', 'near': 'Aberdeen', 'big': 'Never made',
         'line': "First, that power was never made: the turbines were slowed down, so there's nothing to hand out."},
        {'q': 'map', 'big': 'Lines full', 'line': f"Scotland already makes {TWICE} the electricity it uses, and the lines carrying the rest south were full.",
         'map': {'lines': ['west', 'east'], 'cables': ['western'], 'flow': True, 'name': '',
                 'regions': [{'lat': 56.35, 'lon': -3.75, 'name': 'Scotland'}, {'lat': 54.45, 'lon': -2.15, 'name': 'England'}]}},
        {'q': 'gas', 'big': f'£{pounds(gas_paid)} for gas', 'tone': 'gas', 'line': gas_line,
         **({'place': short_name(paid[0])} if paid else {'map': {'pins': pins(f['gas_south'], 3, 'gas'), 'name': ''}})},
    ]
    if paid_back > 1e5:
        scenes.append({'q': 'map', 'big': f'{two.split()[0]} paid the grid', 'map': {'pins': pins(top, 2, 'wind'), 'name': ''},
                       'line': f"The wind farms got far less. {two} even paid the grid about {pounds(paid_back)} pounds to switch off."})
    scenes += [
        {'q': 'homes', 'photo': 'home', 'near': 'Galashiels', 'big': "On everyone's bills", 'line': "That cost lands on everyone's bills, Scotland's too."},
        {'q': 'pylons', 'photo': 'pylons', 'big': 'One price for Britain',
         'line': f"Could Scots at least pay less? Power is traded at one price across Britain, and {last} the government chose to keep it that way."},
        {'q': 'map', 'big': 'Due in 2029', 'line': NEW_LINKS['line'], 'map': {'pins': NEW_LINKS['pins'], 'cables': NEW_LINKS['cables'], 'name': ''}},
    ]
    return {'id': 'story-freepower', 'format': 'story', 'story': 'freepower', 'cover': "Why Scotland's spare wind isn't free",
            'kicker_full': 'You asked', 'colour': 'wind', 'mapfuel': 'none', 'ask': "Should power be cheaper where it's made?", 'scenes': scenes,
            'caption': f"Why isn't Scotland's switched-off wind free? {when}, the grid turned down {farms} wind farms in Scotland, {'mostly' if mostly else 'most of all'} at {two}. "
                       f"That power was never made, so there's nothing to give away. Scotland already makes {TWICE} the electricity it uses, and the lines carrying the rest south were full.\n\n"
                       f"Switching wind off isn't free either: that day the grid paid gas plants further south about £{pounds(gas_paid)} to turn up, and that goes on everyone's bills. "
                       + (f"{two} even paid the grid about £{pounds(paid_back)} to switch off. " if paid_back > 1e5 else '')
                       + f"Power is traded at one price across Britain, and {last} the government chose to keep it that way rather than price it by area. "
                       f"Two new 2 GW cables under the sea, from Torness and Peterhead, are due in 2029."}


STAGE = {'building': 'is being built', 'approved': 'is approved', 'planning': 'is in planning', 'proposed': 'is proposed'}
OLD_STATION = re.compile(r'former\b.*power station', re.I)


def coal_to_ai():
    """Deep dive: Britain's old power stations are becoming data centres. Every number and name comes from our list of
    planned data centres (data/data_centres.json, the same list as the /data-centres/ page), so it stays current."""
    P = json.loads((DATA / 'data_centres.json').read_text(encoding='utf8'))['projects']
    find = lambda word: next(p for p in P if word in p['name'].lower())
    old = [p for p in P if OLD_STATION.search(p.get('address') or '')]
    rat, blyth, cot, did, egg = find('ratcliffe'), find('cambois'), find('cottam'), find('didcot a'), find('eggborough')
    pin = lambda p, name: {'lat': p['lat'], 'lon': p['lon'], 'name': name, 'colour': STAGE_COLOUR[p['stage']]}  # each in its stage's colour, as on our map
    dot = lambda p: {'lat': p['lat'], 'lon': p['lon'], 'colour': STAGE_COLOUR[p['stage']]}
    key = lambda ps: [[STAGE_KEY[g], STAGE_COLOUR[g]] for g in STAGE_COLOUR if any(p['stage'] == g for p in ps)]  # what the colours mean
    sized = sum(p['mw'] for p in P if p.get('mw')) / 1000
    compare = summer_compare(sized)
    money = re.search(r'£(\d+)bn', blyth.get('note') or '')
    north, south = max(old, key=lambda p: p['lat']), min(old, key=lambda p: p['lat'])
    site = lambda p: re.sub(r'\s+power station.*$', '', p['name'], flags=re.I)
    scenes = [
        {'q': 'power station', 'photo': 'gas', 'near': 'Saltend', 'big': 'Coal to data centres',
         'line': "Britain's old power stations are being lined up for data centres."},
        {'q': 'map', 'big': f'{len(old)} old sites', 'map': {'dots': [dot(p) for p in old], 'key': key(old), 'name': ''},
         'line': f"We've found {len(old)} with plans, from {site(north)} in the north to {site(south)} in the south."},
        {'q': 'map', 'big': f"{rat['mw']:,} MW {rat['stage']}", 'map': {'pins': [pin(rat, 'Ratcliffe-on-Soar')], 'name': ''},
         'line': f"Ratcliffe-on-Soar, Britain's last coal power station, shut in 2024. Now a {rat['mw']:,} megawatt data centre {STAGE[rat['stage']]} there."},
        {'q': 'Blyth', 'place': 'Blyth harbour', 'big': 'AI campus' + (', being built' if blyth['stage'] == 'building' else ''),
         'line': f"At Blyth in Northumberland, an AI campus{f' worth up to {money[1]} billion pounds' if money else ''} {STAGE[blyth['stage']]} where a coal station once stood."},
        {'q': 'map', 'big': 'Amazon and Microsoft', 'map': {'pins': [pin(did, 'Didcot A'), pin(egg, 'Eggborough')], 'name': ''},
         'line': "Amazon has approval for the old Didcot A site in Oxfordshire, and Microsoft for Eggborough in Yorkshire."
         if (did['stage'], egg['stage']) == ('approved', 'approved') else "Amazon has plans for the old Didcot A site, and Microsoft for Eggborough in Yorkshire."},
    ]
    if 'nuclear' in (cot.get('note') or '').lower():
        scenes.append({'q': 'Cottam', 'big': 'Nuclear powered?', **({'place': 'Cottam'} if has_photo('Cottam') else {'map': {'pins': [pin(cot, 'Cottam')], 'name': ''}}),
                       'line': f"And at Cottam, a {cot['mw']:,} megawatt one {STAGE[cot['stage']]} to run on its own small nuclear reactors."})
    scenes += [
        {'q': 'pylons', 'photo': 'pylons', 'big': 'Ready-made grid link', 'line': "Why old power stations? They already have big connections to the grid, and new sites can wait years for one."},
        {'q': 'map', 'big': f'{len(P)} planned', 'map': {'dots': [dot(p) for p in sorted(P, key=lambda p: -p['lat'])], 'key': key(P), 'name': ''},
         'line': f"Across Britain we track {len(P)} planned data centres. Where a size is published, they add up to {'almost ' if sized % 1 > .5 else 'about '}{math.ceil(sized) if sized % 1 > .5 else round(sized)} gigawatts."},
        {'q': 'power station', 'photo': 'gas', 'near': 'Staythorpe', 'big': compare[0], 'line': f"{compare[1]} Only {sum(p['stage'] == 'building' for p in P)} are being built so far."},
    ]
    return {'id': 'story-coal-to-ai', 'format': 'story', 'story': 'coal-to-ai', 'cover': "Britain's old power stations are becoming data centres",
            'kicker_full': 'Deep dive', 'colour': 'gas', 'mapfuel': 'none', 'ask': 'Would you want one where your old power station was?', 'scenes': scenes,
            'caption': f"Britain's old power stations are being turned into data centres: Ratcliffe-on-Soar, Blyth, Didcot A, Eggborough, Cottam and more. "
                       f"We track {len(P)} planned data centres across Britain, about {round(sized)} GW where a size is published. See every one on our map."}


def summer_compare(gw):
    """(big caption, line) comparing gw with what Britain's big power stations make on an average summer day, from our
    52-week history (25 GW in June to August 2026)."""
    h = json.loads((DATA / 'unit_history.json').read_text(encoding='utf8'))
    summer = [mw for week, mw in zip(h['weeks'], h['gb']) if week[5:7] in ('06', '07', '08')]
    r = gw * 1000 / (sum(summer) / len(summer))
    if r > 1.2:
        return 'More than a summer day', "That's more power than all of Britain's big power stations make on an average summer day."
    if r >= .85:
        return 'A whole summer day', "That's about as much power as all of Britain's big power stations make on an average summer day."
    return f'{round(r * 100)}% of a summer day', f"That's {round(r * 100)}% of what all of Britain's big power stations make on an average summer day."


def share_words(x):
    """0.75 -> 'three quarters'; otherwise a whole percentage."""
    for lo, hi, words in ((.72, .78, 'three quarters'), (.63, .70, 'two thirds'), (.47, .53, 'half'), (.31, .36, 'a third'), (.23, .27, 'a quarter')):
        if lo <= x <= hi:
            return words
    return f'{round(x * 100)}%'


def gas_backup():
    """Deep dive: gas has become Britain's backup. From our 52-week history of every grid unit (data/unit_history.json,
    the station pages' trends) and the grid's own list of units (fuel and size)."""
    h = json.loads((DATA / 'unit_history.json').read_text(encoding='utf8'))
    ref = {u['elexonBmUnit']: u for u in get('/reference/bmunits/all') if u.get('elexonBmUnit')}
    weeks, gb, U = h['weeks'], h['gb'], h['units']
    fuel = lambda u: (ref.get(u) or {}).get('fuelType')
    size = lambda u: float((ref.get(u) or {}).get('generationCapacity') or 0)
    gas = [u for u in U if fuel(u) in ('CCGT', 'OCGT')]
    wind = [u for u in U if fuel(u) == 'WIND']
    fleet = sum(size(u) for u in gas)
    share = [sum(U[u][i] for u in gas) / gb[i] for i in range(len(weeks))]
    windy = [sum(U[u][i] for u in wind) / gb[i] for i in range(len(weeks))]
    used = sum(sum(U[u]) / len(weeks) for u in gas) / fleet
    hi, lo = max(range(len(weeks)), key=share.__getitem__), min(range(len(weeks)), key=share.__getitem__)
    usual_wind = sorted(windy)[len(windy) // 2]
    plants = collections.defaultdict(lambda: [0.0, 0.0, None])
    for u in gas:
        p = place(u)
        if p:
            short = short_name(p[0])
            plants[short][0] += size(u)
            plants[short][1] += sum(U[u]) / len(weeks)
            plants[short][2] = p
    idle_use, idle, (_, lat, lon) = min((v[1] / v[0], k, v[2]) for k, v in plants.items() if v[0] >= 400)
    pct = lambda x: 'under 1%' if x < .01 else f'{round(x * 100)}%'
    week = lambda i: f"{dt.date.fromisoformat(weeks[i]):%-d %B}"
    chart = {'values': [round(x, 4) for x in share], 'weeks': weeks, 'fmt': '{:.0%}'}
    calm = windy[hi] < usual_wind * .8
    breezy = windy[lo] > usual_wind * 1.15
    scenes = [
        {'q': 'gas power station', 'photo': 'gas', 'near': 'Uskmouth', 'big': f'{round((1 - used) * 100)}% unused',
         'line': f"Britain has {round(fleet / 1000)} gigawatts of gas power stations. Over the last year, {share_words(1 - used)} of that power sat unused."},
        {'q': idle, 'big': f'{idle}: {pct(idle_use)}', **({'place': idle} if has_photo(idle) else {'map': {'pins': [{'lat': lat, 'lon': lon, 'name': idle, 'fuel': 'gas'}], 'name': ''}}),
         'line': f"{idle} ran at {'less than 1%' if idle_use < .01 else 'just ' + pct(idle_use)} of its full power all year."},
        {'q': 'chart', 'big': f'{share[hi]:.0%} gas', 'chart': dict(chart, mark=[[hi, f'{share[hi]:.0%}']]),
         'line': f"So why keep them? Look at the week of {week(hi)}{', when the wind dropped' if calm else ''}. Gas made {share[hi]:.0%} of our electricity."},
        {'q': 'chart', 'big': f'{share[lo]:.0%} gas', 'chart': dict(chart, drawn=True, mark=[[hi, f'{share[hi]:.0%}'], [lo, f'{share[lo]:.0%}']]),
         'line': f"In the week of {week(lo)}{', with plenty of wind' if breezy else ''}, it made just {share[lo]:.0%}."},
        {'q': 'gas power station', 'photo': 'gas', 'near': 'Peterhead', 'big': 'The backup',
         'line': "That's gas's job now: Britain's backup, kept ready for the weeks the wind drops."},
        {'q': 'battery', 'photo': 'battery', 'big': 'Hours, not weeks',
         'line': "Batteries can cover a few hours. A whole still week is the next big problem to solve."},
    ]
    return {'id': 'story-gas-backup', 'format': 'story', 'story': 'gas-backup', 'cover': 'Gas has become Britain\'s backup',
            'kicker_full': 'Deep dive', 'colour': 'gas', 'mapfuel': 'none', 'ask': 'What should take over from gas on still winter weeks?', 'scenes': scenes,
            'caption': f"Britain has about {round(fleet / 1000)} GW of gas power stations, but over the last year they used only {round(used * 100)}% of that power. "
                       f"Gas made {share[hi]:.0%} of our electricity in the week of {week(hi)} and {share[lo]:.0%} in the week of {week(lo)}. It has become the backup for still weeks."}


DIGS = {'coal-to-ai': coal_to_ai, 'gas-backup': gas_backup}  # researched deep dives: each told once, at most one a week (the plan's "once a week" investigations)
DIG_EVERY_DAYS = 6


def dig(history):
    """The next deep dive not yet told, or None (told them all, or one went out this week)."""
    if any(told(history, k, DIG_EVERY_DAYS) for k in DIGS):
        return None
    return next((make() for k, make in DIGS.items() if not told(history, k, 3650)), None)


def pick(history, day=None):
    """Yesterday's story; else a deep dive; else None (then the slot takes its usual Reel). REEL_TOPIC names one in a test
    (switchoff, coal-to-ai), told or not; freepower is only ever made when asked for."""
    day = day or dt.date.today() - dt.timedelta(days=1)
    want = os.environ.get('REEL_TOPIC', '')
    if want in DIGS:
        return DIGS[want]()
    if want == 'freepower':  # an answer to the comments, made on request (Max, 23 Dec)
        return free_power(day, 'Yesterday' if day == dt.date.today() - dt.timedelta(days=1) else f'On {day:%A}')
    if want == 'switchoff':
        history = ()
    if not told(history, 'switchoff', SWITCH_OFF_EVERY_DAYS):
        when = 'Yesterday' if day == dt.date.today() - dt.timedelta(days=1) else f'On {day:%A}'
        t = topic(switch_off(day), when)
        if t:
            return t
    return dig(history)


if __name__ == '__main__':
    d = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today() - dt.timedelta(days=1)
    f = switch_off(d)
    print(json.dumps({k: (v if not isinstance(v, list) else v[:5]) for k, v in f.items() if k != 'day'}, default=str, indent=1))
    t = topic(f, f'On {d:%A}')
    for s in (t or {}).get('scenes', []):
        print('-', s['big'], '|', s['line'], '|', s.get('map', {}).get('pins') or s.get('clips'))
