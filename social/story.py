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
YEAR_TITLE = 'Last year, 1 in 8 units of wind was switched off'  # every title makes sense alone; it need not be a full sentence (Max, 27 Dec 2026)
YEAR_SHARE = 'one in every eight'  # 13% of British wind was turned off for grid limits in 2025/26 (the grid operator's yearly balancing review)
FIX = {'big': 'A new cable under the sea is due in 2029', 'line': "The good news: the grid is catching up. A 2 gigawatt cable under the sea, from East Lothian to County Durham, is being built now, due in 2029.",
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
    balanced = f['south_up'] and .5 <= f['south_up'] / max(1, f['scot_cut']) <= 2  # gas further south filled the gap: the cables south were full
    why = "the cables carrying Scotland's wind power south were full, so the grid had to" if balanced else "there was more Scottish wind than the grid could carry, so it had to"
    scenes = [{'q': 'offshore wind', 'photo': 'offshore', 'near': 'Aberdeen', 'big': f"The grid switched off enough wind for {worth} homes",  # the reason first (Max, 23 Dec: "When the cables are at max capacity, wind turbines have to be turned down as there's nowhere to go")
               'line': f"{when}, {why} switch off enough to run {worth} homes for the day."},
              {'q': 'map', 'big': "Scotland's wind farms took the biggest cuts", 'line': f"The biggest cuts were at {names(f['wind_scot'])}.", 'map': {'pins': pins(f['wind_scot'], 3, 'wind'), 'name': ''}}]
    if f['gas_scot'] and sum(m for _, m in f['gas_scot']) > 1000:
        gas = names(f['gas_scot'], 1)
        scenes.append({'q': gas, 'big': 'The grid turned down a gas plant in Scotland too', 'line': f"The gas plant at {gas} was turned down too.", 'tone': 'gas',
                       **({'place': gas} if has_photo(gas) else {'map': {'pins': pins(f['gas_scot'], 1, 'gas'), 'name': ''}})})
    if balanced:
        scenes.append({'q': 'map', 'big': 'The grid turned up gas plants further south', 'line': f"Meanwhile, gas plants further south were turned up to fill the gap, led by {names(f['gas_south'])}.",
                       'map': {'pins': pins(f['gas_south'], 3, 'gas'), 'name': ''}})  # gas pins in gas's colour, like every map of ours (Max, 23 Dec)
        scenes.append({'q': 'map', 'big': 'The cables south were already full', 'line': "The wind power had nowhere to go: the two lines of pylons and the cable under the sea were already full.",
                       'map': {'lines': ['west', 'east'], 'cables': ['western'], 'flow': True, 'name': '',  # the real links, not two pins (Max, 23 Dec)
                               'regions': [{'lat': 56.35, 'lon': -3.75, 'name': 'Scotland'}, {'lat': 54.45, 'lon': -2.15, 'name': 'England'}]}})
    paid = next((n for n in (re.sub(r'\s+(Power Station|CCGT)$', '', p[0][0]) for p in f['gas_south']) if has_photo(n)), None)
    wind_paid = sum(v for p, v in (f.get('pay') or {}).get('bid', {}).items() if in_scotland(p[1], p[2]))
    twice = bool(f.get('pay')) and wind_paid > 0  # on a dear day, wind farms on fixed-price deals pay the grid to stop (22 Dec 2026): then it isn't twice
    scenes += [{'q': 'offshore wind', 'photo': 'offshore', 'near': 'Barrow', 'big': YEAR_TITLE,
                'line': f"It's not rare. Last year about {YEAR_SHARE} units of British wind power was switched off like this."},
               {'q': paid or 'gas', 'big': "Everyone's bills pay for the switch-off" if twice else "Everyone's bills pay for the gas that fills the gap", **({'place': paid} if paid else {'photo': 'gas'}),
                'line': "Switching wind off, and the gas that replaces it, both land on everyone's bills." if twice
                else "The gas that replaces it lands on everyone's bills."},
               {'q': 'map', 'big': FIX['big'], 'line': FIX['line'], 'map': {'pins': FIX['pins'], 'cables': [FIX['cable']], 'named': [FIX['cable']], 'name': ''}}]
    return {'id': 'story-switchoff', 'format': 'story', 'story': 'switchoff', 'cover': f"Britain switched off {worth} homes' worth of wind",
            'kicker_full': 'Yesterday on the grid', 'colour': 'wind', 'mapfuel': 'none', 'ask': 'Which would you build first: more cables or more batteries?', 'scenes': scenes,
            'caption': f"{when}, the grid switched off wind farms in Scotland and turned up gas plants further south, because the cables carrying "
                       f"Scotland's power south were full. The biggest cuts were at {names(f['wind_scot'])}. The good news: the grid is catching up, and a new 2 GW cable "
                       f"under the sea is being built now, due in 2029."}


TWICE = 'about twice'  # Scotland made 18.2% of UK electricity in 2024 and used 9.8% of it (the government's regional electricity statistics, Dec 2025)
BLACKHILLOCK = dt.date(2025, 3, 3)  # a 200 MW battery at Blackhillock in Moray started work, sited to ease the grid jam from the offshore wind farms nearby (its owner Zenobe, 3 Mar 2025)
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


def ago(d):
    """How a past date reads on the day the Reel is made: 'this year', 'last year' or 'in 2024'."""
    y = dt.date.today().year - d.year
    return 'this year' if y <= 0 else 'last year' if y == 1 else f'in {d.year}'


def free_power(day, when='Yesterday'):
    """The answer to the comment most liked under the first switch-off Reel: "Give Scotland free electricity?" (Max, 23 Dec:
    "It's getting quite a lot of people angry ... explaining why Scotland can't give free energy for free").
    One thread, in the order the question asks it (Max archived the first cut, 23 Dec: "I don't think it makes too much
    sense"): why it can't be free (the lines south are full, so the power is never made), why it isn't cheaper (one price
    across Britain), what turning it down costs, and then hope, because the grid is catching up (Max, 23 Dec: "I want to
    give people hope and not be pissed off about the government ... work is being done it just needs to catch up").
    No blame, no side stories, and no money figure: the day's gas payments can't be split between this and the grid's
    other needs. None on a calm day."""
    f = switch_off(day)
    if f['wind_cut'] < MIN_WIND_CUT_MWH or not f['wind_scot'] or not f['gas_south']:
        return None
    farms = len(f['wind_scot'])
    scenes = [
        {'q': 'onshore wind', 'photo': 'onshore', 'near': 'Lammermuir', 'big': "Why isn't Scotland's spare wind free?",
         'line': f"You asked: Scotland makes {TWICE} the electricity it uses. So why isn't it free for Scots, or at least cheaper?"},
        {'q': 'map', 'big': 'Scotland sends its spare wind south', 'line': "On windy days, Scotland makes far more than it needs, so the rest has to travel south.",
         'map': {'lines': ['west', 'east'], 'cables': ['western'], 'flow': True, 'name': '',
                 'regions': [{'lat': 56.35, 'lon': -3.75, 'name': 'Scotland'}, {'lat': 54.45, 'lon': -2.15, 'name': 'England'}]}},
        {'q': 'map', 'big': f'The grid turned down {farms} Scottish wind farms', 'map': {'dots': [{'lat': lat, 'lon': lon, 'fuel': 'wind'} for (_, lat, lon), _m in f['wind_scot']], 'name': ''},
         'line': f"When the cables south are full, wind farms have to be turned down, as the power has nowhere to go. {when}, that was {farms} farms in Scotland."},
        {'q': 'offshore wind', 'photo': 'offshore', 'near': 'Aberdeen', 'big': 'Switched-off wind makes no power to give away', 'line': "That power was never made, so there was nothing to give away."},
        {'q': 'pylons', 'photo': 'pylons', 'big': 'Power is priced the same across Britain', 'line': "As for cheaper: power is priced the same across Britain, wherever it's made."},
        {'q': 'map', 'big': 'Gas plants further south fill the gap', 'map': {'pins': pins(f['gas_south'], 3, 'gas'), 'name': ''},
         'line': "Turning wind down costs money too: the grid pays gas plants further south to fill the gap, and that lands on everyone's bills."},
        {'q': 'battery', 'photo': 'battery', 'near': 'Camilla', 'big': 'The grid is catching up',
         'line': f"The good news: the grid is catching up. In Moray, a 200 megawatt battery at Blackhillock opened {ago(BLACKHILLOCK)} to ease the jam from wind farms nearby."},
        {'q': 'map', 'big': 'Two new cables under the sea are due in 2029', 'line': "And two new cables under the sea, from Torness and Peterhead, are being built now. Both are due in 2029.",
         'map': {'pins': NEW_LINKS['pins'], 'cables': NEW_LINKS['cables'], 'name': ''}},
    ]
    # an answer to our followers' own comments goes to them first, not to a trial audience of strangers (Max chose this, 23 Dec)
    return {'id': 'story-freepower', 'format': 'story', 'story': 'freepower', 'trial': False, 'cover': "Why isn't Scotland's spare wind free?",
            'kicker_full': 'You asked', 'colour': 'wind', 'mapfuel': 'none', 'ask': "What would you do with Scotland's spare wind?", 'scenes': scenes,
            'caption': f"Why isn't Scotland's spare wind free for Scots, or at least cheaper? Scotland makes {TWICE} the electricity it uses, so on windy days "
                       f"the rest has to travel south. When the cables south are full, wind farms have to be turned down, as the power has nowhere to go. "
                       f"{when}, that was {farms} farms in Scotland. That power was never made, "
                       f"so there was nothing to give away.\n\n"
                       f"Power is priced the same across Britain, wherever it's made. Turning wind down costs money too: the grid pays gas plants further "
                       f"south to fill the gap, and that lands on everyone's bills.\n\n"
                       f"The good news: the grid is catching up. A 200 MW battery at Blackhillock in Moray opened in {BLACKHILLOCK.year} to ease the jam, and two new "
                       f"2 GW cables under the sea, from Torness and Peterhead, are being built now. Both are due in 2029."}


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
        {'q': 'power station', 'photo': 'gas', 'near': 'Saltend', 'big': 'Old power stations are becoming data centres',
         'line': "Britain's old power stations are being lined up for data centres."},
        {'q': 'map', 'big': f'{len(old)} old power station sites have data centre plans', 'map': {'dots': [dot(p) for p in old], 'key': key(old), 'name': ''},
         'line': f"We've found {len(old)} with plans, from {site(north)} in the north to {site(south)} in the south."},
        {'q': 'map', 'big': f"A {rat['mw']:,} MW data centre {STAGE[rat['stage']]} at Ratcliffe", 'map': {'pins': [pin(rat, 'Ratcliffe-on-Soar')], 'name': ''},
         'line': f"Ratcliffe-on-Soar, Britain's last coal power station, shut in 2024. Now a {rat['mw']:,} megawatt data centre {STAGE[rat['stage']]} there."},
        {'q': 'Blyth', 'place': 'Blyth harbour', 'big': f"An AI campus {STAGE[blyth['stage']]} at Blyth",
         'line': f"At Blyth in Northumberland, an AI campus{f' worth up to {money[1]} billion pounds' if money else ''} {STAGE[blyth['stage']]} where a coal station once stood."},
        {'q': 'map', 'big': 'Amazon and Microsoft have old sites too', 'map': {'pins': [pin(did, 'Didcot A'), pin(egg, 'Eggborough')], 'name': ''},
         'line': "Amazon has approval for the old Didcot A site in Oxfordshire, and Microsoft for Eggborough in Yorkshire."
         if (did['stage'], egg['stage']) == ('approved', 'approved') else "Amazon has plans for the old Didcot A site, and Microsoft for Eggborough in Yorkshire."},
    ]
    if 'nuclear' in (cot.get('note') or '').lower():
        scenes.append({'q': 'Cottam', 'big': 'A data centre at Cottam could run on nuclear', **({'place': 'Cottam'} if has_photo('Cottam') else {'map': {'pins': [pin(cot, 'Cottam')], 'name': ''}}),
                       'line': f"And at Cottam, a {cot['mw']:,} megawatt one {STAGE[cot['stage']]} to run on its own small nuclear reactors."})
    scenes += [
        {'q': 'pylons', 'photo': 'pylons', 'big': 'Old power stations already have grid links', 'line': "Why old power stations? They already have big connections to the grid, and new sites can wait years for one."},
        {'q': 'map', 'big': f'We track {len(P)} planned data centres', 'map': {'dots': [dot(p) for p in sorted(P, key=lambda p: -p['lat'])], 'key': key(P), 'name': ''},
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
        return "Data centres would need more than a summer day's power", "That's more power than all of Britain's big power stations make on an average summer day."
    if r >= .85:
        return "Data centres would need a whole summer day's power", "That's about as much power as all of Britain's big power stations make on an average summer day."
    return f"Data centres would need {round(r * 100)}% of a summer day's power", f"That's {round(r * 100)}% of what all of Britain's big power stations make on an average summer day."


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
        {'q': 'gas power station', 'photo': 'gas', 'near': 'Uskmouth', 'big': f"{share_words(1 - used)[0].upper()}{share_words(1 - used)[1:]} of Britain's gas power sat unused",
         'line': f"Britain has {round(fleet / 1000)} gigawatts of gas power stations. Over the last year, {share_words(1 - used)} of that power sat unused."},
        {'q': idle, 'big': f'{idle} gas plant ran at {pct(idle_use)} all year', **({'place': idle} if has_photo(idle) else {'map': {'pins': [{'lat': lat, 'lon': lon, 'name': idle, 'fuel': 'gas'}], 'name': ''}}),
         'line': f"{idle} ran at {'less than 1%' if idle_use < .01 else 'just ' + pct(idle_use)} of its full power all year."},
        {'q': 'chart', 'big': f'When the wind dropped, gas made {share[hi]:.0%} of our power', 'chart': dict(chart, mark=[[hi, f'{share[hi]:.0%}']]),
         'line': f"So why keep them? Look at the week of {week(hi)}{', when the wind dropped' if calm else ''}. Gas made {share[hi]:.0%} of our electricity."},
        {'q': 'chart', 'big': f'In a windy week, gas made just {share[lo]:.0%} of our power', 'chart': dict(chart, drawn=True, mark=[[hi, f'{share[hi]:.0%}'], [lo, f'{share[lo]:.0%}']]),
         'line': f"In the week of {week(lo)}{', with plenty of wind' if breezy else ''}, it made just {share[lo]:.0%}."},
        {'q': 'gas power station', 'photo': 'gas', 'near': 'Peterhead', 'big': "Gas is now Britain's backup",
         'line': "That's gas's job now: Britain's backup, kept ready for the weeks the wind drops."},
        {'q': 'battery', 'photo': 'battery', 'big': 'Batteries last hours, not weeks',
         'line': "Batteries can cover a few hours. A whole still week is the next big problem to solve."},
    ]
    return {'id': 'story-gas-backup', 'format': 'story', 'story': 'gas-backup', 'cover': 'Gas has become Britain\'s backup',
            'kicker_full': 'Deep dive', 'colour': 'gas', 'mapfuel': 'none', 'ask': 'What should take over from gas on still winter weeks?', 'scenes': scenes,
            'caption': f"Britain has about {round(fleet / 1000)} GW of gas power stations, but over the last year they used only {round(used * 100)}% of that power. "
                       f"Gas made {share[hi]:.0%} of our electricity in the week of {week(hi)} and {share[lo]:.0%} in the week of {week(lo)}. It has become the backup for still weeks."}


FUTURE = '#c2257a'  # the new lines' colour on /future/: magenta, which no fuel uses
FUTURE_PLANNED = '#7e4f6c'  # the same, dimmed, for lines and substations not being built yet
LINE_YEARS = '12 to 14'  # years from need to switch-on for a new transmission line, and "large wind farms are built in half this time" (the Electricity Networks Commissioner's report, Aug 2023)
EGL2_STARTED = 2024  # Eastern Green Link 2's construction began in late 2024 (content-tone notes; National Grid marked two years of building in 2026)
PENZANCE = {'lat': 50.118, 'lon': -5.537, 'name': 'Penzance', 'fuel': 'none'}  # the far end of Cornwall, so the map shows the half the big lines don't reach
REGION_GAS = {'South Wales': .679, 'South West': .661, 'North Scotland': .009}  # gas's share of each region's electricity over the 52 weeks to 27 Dec 2026, from the regional mix our area pages show (South Wales the highest of the 14 regions; North Scotland: 95.7% wind; Britain as a whole: 25.9% gas)
HINKLEY_B_SHUT = 2022  # Hinkley Point B, Somerset's nuclear plant, stopped generating on 1 Aug 2022 (EDF)
HINKLEY_C = {'lat': 51.207, 'lon': -3.135, 'name': 'Hinkley Point C', 'fuel': 'nuclear', 'due': 2030}  # unit 1 "operational in 2030" (EDF, reported 9 Oct 2026)
NEW_SOMERSET_LINE = 'LD'  # OpenStreetMap's ref for the new T-pylon line from Hinkley towards Seabank, "fully energised 08-08-2026"; the gap in it is the stretch buried under the Mendips
END_OF_LINE = {'lat': 50.395, 'lon': -4.9, 'name': 'Indian Queens', 'fuel': 'none'}  # where the 400 kV network ends, halfway into Cornwall (data/lines.json; the local MP and the energy minister said so in the Commons, 22 Oct 2024)
CELTIC_SEA = [{'lat': 51.0, 'lon': -5.9, 'name': 'Celtic Sea', 'fuel': 'wind'}, {'lat': 51.03, 'lon': -4.13, 'name': 'North Devon', 'fuel': 'none'}]  # 1.5 GW of the Celtic Sea's floating wind is to connect into North Devon, ready "by 2035 or in some cases sooner" (the grid operator's Celtic Sea design, Sep 2024)
DEVON_CORNWALL = lambda lat, lon: lat < 51.25 and lon < -3.2  # south of the Bristol Channel, west of Somerset
SOUTH_WEST = lambda lat, lon: lat < 51.25 and lon < -2.9  # the stretch of the 400 kV network the map shows: Somerset, Devon and Cornwall


def osm_lines(keep):
    """The real 400 kV lines (data/lines.json, from OpenStreetMap) that keep(way) picks, as map paths, leaving out the short
    bays inside substations."""
    ways = json.loads((DATA / 'lines.json').read_text(encoding='utf8'))['elements']
    return [{'pts': [[p['lat'], p['lon']] for p in w['geometry']]} for w in ways
            if len(w.get('geometry') or ()) > 2 and (w.get('tags') or {}).get('line') != 'bay' and keep(w)]


def south_west():
    """Deep dive (Max, 27 Dec 2026): "where new cables are being put in, substations. The need for them, the lack of them
    in some areas", "cornwall is most reliant on gas, but it doesn't seem like it's getting any cables built", and "show
    it that progress is being made ... and the reason for why it's being done a certain way". The new lines and substations
    are our /future/ list (data/future_grid.json), so the counts stay current; the real lines are OpenStreetMap's."""
    G = json.loads((DATA / 'future_grid.json').read_text(encoding='utf8'))
    lines, subs = G['lines'], G['substations']
    reach = [l['name'] for l in lines if any(DEVON_CORNWALL(*q) for _, pts in l['parts'] for q in pts)]
    building = [l for l in lines if l['stage'] == 'building']
    egl2 = next(l for l in lines if l['name'] == 'Eastern Green Link 2')
    sw, north = REGION_GAS['South West'], REGION_GAS['North Scotland']
    ink = lambda stage: FUTURE if stage == 'building' else FUTURE_PLANNED  # what's being built now stands out (Max, 27 Dec: show the progress)
    grid = osm_lines(lambda w: all(SOUTH_WEST(p['lat'], p['lon']) for p in w['geometry']))
    somerset = [dict(p, colour=FUTURE) for p in osm_lines(lambda w: (w.get('tags') or {}).get('ref') == NEW_SOMERSET_LINE)]
    still = [dict(p, drawn=True) for p in grid]  # the same stretch of network, already drawn, for the maps that follow it
    gap = (f"But none of the {len(lines)} reach Devon or Cornwall." if not reach else
           f"But only {len(reach)} of the {len(lines)} reach Devon or Cornwall.")
    scenes = [
        {'q': 'map', 'big': f'The South West got {share_words(sw)} of its power from gas',
         'map': {'pins': [{'lat': 57.6, 'lon': -4.4, 'name': 'North of Scotland', 'fuel': 'wind'}, {'lat': 50.55, 'lon': -4.0, 'name': 'South West', 'fuel': 'gas'}], 'name': ''},
         'line': f"Over the past year, about {share_words(sw)} of the South West's electricity came from gas. In the North of Scotland, {'under 1%' if north < .01 else f'{north:.0%}'}."},
        {'q': 'offshore wind', 'photo': 'offshore', 'near': 'Aberdeen', 'big': YEAR_TITLE, 'tone': 'wind',
         'line': f"Most of Britain's wind is up north, and the lines carrying it south are often full. Last year, about {YEAR_SHARE} units of British wind was switched off because of it."},
        {'q': 'map', 'big': f'Britain plans {len(lines)} new power lines and cables',
         'map': {'paths': [{'pts': pts, 'dash': kind == 'sea', 'colour': ink(l['stage'])} for l in lines for kind, pts in l['parts']],
                 'dots': [{'lat': s['lat'], 'lon': s['lon'], 'colour': ink(s['stage'])} for s in subs],
                 'key': [['Being built', FUTURE], ['Planned', FUTURE_PLANNED]], 'osm': any(l.get('osm') for l in lines), 'name': ''},
         'line': f"So Britain is building. We track {len(lines)} new lines and undersea cables, and {len(subs)} new substations. {len(building)} of the lines are being built right now."},
        {'q': 'map', 'big': f"A cable from Scotland to Yorkshire is due in {egl2['due']}", 'tone': 'wind', 'map': {'cables': ['egl2'], 'named': ['egl2'], 'pins': NEW_LINKS['pins'][2:], 'name': ''},
         'line': f"Like Eastern Green Link 2: {egl2['km']} kilometres from Peterhead to Drax, mostly under the North Sea. Being built since {EGL2_STARTED}, due in {egl2['due']}."},
        {'q': 'pylons', 'photo': 'pylons', 'near': 'Lincolnshire', 'big': f'A big power line takes {LINE_YEARS} years',
         'line': f"Why this order? A big new power line takes {LINE_YEARS} years from plan to switch-on. A large wind farm, about half that. So the wind came first, and the lines are catching up."},
        {'q': 'substation', 'photo': 'pylons', 'near': 'Osney', 'big': f'Britain plans {len(subs)} new substations',
         'line': "Substations are where big lines meet local ones. When one is full, new solar farms and batteries can wait years to connect."},
        {'q': 'map', 'big': "Britain's biggest power lines stop in mid-Cornwall", 'map': {'paths': grid, 'osm': True, 'pins': [END_OF_LINE, PENZANCE], 'name': ''},
         'line': f"{gap} Britain's biggest power lines stop at Indian Queens, halfway into Cornwall."},
        {'q': 'Seabank', 'place': 'Seabank', 'big': 'Gas filled the gap after Hinkley Point B closed', 'tone': 'gas',
         'line': f"Since the Hinkley Point B nuclear plant closed in {HINKLEY_B_SHUT}, gas plants at Langage, near Plymouth, and Seabank, near Bristol, have done much of the work."},
        {'q': 'map', 'big': f"Hinkley Point C is due in {HINKLEY_C['due']}", 'map': {'paths': still + somerset, 'osm': True, 'still': True, 'pins': [{k: v for k, v in HINKLEY_C.items() if k != 'due'}], 'name': ''},
         'line': f"The South West's big new power comes in the 2030s, and its grid is being built to match. New pylons now cross Somerset, ready for Hinkley Point C in {HINKLEY_C['due']}."},
        {'q': 'map', 'big': 'Floating wind is coming to the Celtic Sea', 'tone': 'wind', 'map': {'paths': still, 'osm': True, 'still': True, 'pins': CELTIC_SEA, 'name': ''},
         'line': "Next, floating wind farms in the Celtic Sea, planned to come ashore in North Devon. The grid is catching up, one region at a time."},
    ]
    return {'id': 'story-south-west', 'format': 'story', 'story': 'south-west', 'cover': 'Why does the South West still run on gas?',
            'kicker_full': 'Deep dive', 'colour': 'gas', 'mapfuel': 'none', 'ask': "Where should Britain's next big power line go?", 'scenes': scenes,
            'caption': f"Over the past year, about {share_words(sw)} of the South West's electricity came from gas, against under 1% in the North of Scotland. "
                       f"Britain is building: we track {len(lines)} new power lines and undersea cables and {len(subs)} new substations, and {len(building)} of the lines are being built now. "
                       f"They start where the wind is, because a big line takes {LINE_YEARS} years and a wind farm about half that. "
                       f"{gap.replace('But n', 'N').replace('But o', 'O')} The big power lines stop at Indian Queens, halfway into Cornwall. "
                       f"The South West's turn is coming: new pylons across Somerset for Hinkley Point C in {HINKLEY_C['due']}, then floating wind in the Celtic Sea, planned to come ashore in North Devon."}


SOUTH_WALES = {'lat': 51.66, 'lon': -3.6, 'name': 'South Wales', 'fuel': 'gas'}
SOUTH_HOOK = 'a quarter'  # South Hook LNG at Milford Haven can take in the "equivalent to around 25% of the current UK natural gas demand" (South Hook LNG)
PEMBROKE_OPENED = 2012  # RWE's Pembroke: 2,181 MW, "one of the largest and most efficient plants of its kind in Europe", working since Sep 2012 (RWE)
EREBUS = {'lat': 51.42, 'lon': -5.5, 'name': 'Erebus', 'fuel': 'wind'}  # Blue Gem Wind's "100MW Test & Demonstration project": seven floating turbines off Pembrokeshire, a contract for its power in Jan 2026 (allocation round 7), due in 2030; the "stepping stone" to "larger commercial scale projects in the 2030s"
EREBUS_WON, EREBUS_DUE = 'January 2026', 2030
CELTIC_WALES = [{'lat': 51.0, 'lon': -5.9, 'name': 'Celtic Sea', 'fuel': 'wind'}, {'lat': 51.7, 'lon': -4.2, 'name': 'South Wales', 'fuel': 'none'}]  # three 1.5 GW floating wind farms, all three now being developed (the Crown Estate, 19 Nov 2025); the grid operator's design connects "up to 3GW into two locations in South Wales" (16 Sep 2024)
GREENLINK = [{'lat': 51.683, 'lon': -4.998, 'name': 'Pembroke', 'fuel': 'none'}, {'lat': 52.316, 'lon': -6.987, 'name': 'County Wexford', 'fuel': 'none'}]  # the ends of the cable's route in routes.json
GREENLINK_OPENED = 2025  # 504 MW, Pembroke to Great Island, County Wexford, about 160 km of it under the sea; working since early 2025 (National Grid)
ABERTHAW_SHUT = 2020  # Aberthaw B, 1,560 MW of coal in the Vale of Glamorgan, closed 31 Mar 2020; two new substations are proposed there (Gileston) for solar farms, batteries and data centres (National Grid, 22 Sep 2026)


def south_wales():
    """Deep dive (Max, 27 Dec 2026: "can you look into more areas like that", after the South West; his card: South Wales,
    then Suffolk, then Anglesey, one a week). One thread: South Wales runs on gas because gas lands there; its offshore
    wind is still to come, and floats; the grid is getting ready. Every title a full sentence (Max's readability rule)."""
    sw, south_west = REGION_GAS['South Wales'], REGION_GAS['South West']
    # a floating wind turbine somewhere else, labelled as a typical scene: the WindFloat prototype off Portugal shows its float best
    floating = next((k for k in ('floating wind WindFloat', 'floating wind') if has_photo(k)), None)
    scenes = [
        {'q': 'map', 'big': f'South Wales got {share_words(sw)} of its power from gas', 'map': {'pins': [SOUTH_WALES, {'lat': 50.55, 'lon': -4.0, 'name': 'South West', 'fuel': 'gas'}], 'name': ''},
         'line': f"Over the past year, about {share_words(sw)} of South Wales's electricity came from gas. That's more than anywhere else in Britain{', even the South West' if sw > south_west else ''}."},
        {'q': 'South Hook LNG', 'place': 'South Hook', 'photo': 'gas_import', 'big': f"{SOUTH_HOOK[0].upper()}{SOUTH_HOOK[1:]} of Britain's gas can land at Milford Haven", 'tone': 'gas',
         'line': f"Why? Gas arrives here by sea. Tankers unload at Milford Haven, and one terminal there can bring in about {SOUTH_HOOK} of the gas Britain uses."},
        {'q': 'Pembroke', 'place': 'Pembroke', 'photo': 'gas', 'big': "Pembroke is one of Europe's biggest gas power stations", 'tone': 'gas',
         'line': f"Across the water stands Pembroke, one of the biggest gas power stations in Europe. It opened in {PEMBROKE_OPENED} and can make more than two gigawatts."},
        {'q': 'Gwynt y Mor', 'place': 'Gwynt y Mor', 'photo': 'offshore', 'big': "Wales's offshore wind farms are all off the north coast", 'tone': 'wind',
         'line': "So where's the wind? Wales's offshore wind farms are all off the north coast. South Wales doesn't have one yet."},
        {'q': 'map', 'big': f'A floating wind farm off Pembrokeshire is due in {EREBUS_DUE}', 'tone': 'wind', 'map': {'pins': [EREBUS], 'name': ''},
         'line': f"South Wales's first is on the way. Erebus will be seven floating turbines off Pembrokeshire. It won a government contract in {EREBUS_WON}, and is due in {EREBUS_DUE}."},
        {'q': 'floating wind', 'place': floating, 'typical': True, 'photo': 'offshore', 'big': 'Floating wind starts with small test farms', 'tone': 'wind',
         'line': "Why only seven? Floating turbines are still new, so small test farms prove them first. Bigger farms follow in the 2030s."},
        {'q': 'map', 'big': 'Two big floating wind farms are planned to connect in South Wales', 'tone': 'wind', 'map': {'pins': CELTIC_WALES, 'name': ''},
         'line': "Three big floating wind farms are planned in the Celtic Sea, and two of them are to come ashore in South Wales."},
        {'q': 'map', 'big': f'A cable from Pembroke to Ireland opened in {GREENLINK_OPENED}', 'map': {'cables': ['greenlink'], 'named': ['greenlink'], 'pins': GREENLINK, 'name': ''},
         'line': f"The grid here is already changing. In {GREENLINK_OPENED}, a new cable opened from Pembroke to County Wexford in Ireland, so the two can share power both ways."},
        {'q': 'Aberthaw', 'place': 'Aberthaw', 'photo': 'pylons', 'big': 'Two new substations are proposed at the old Aberthaw coal plant',
         'line': f"And at Aberthaw, where a coal plant closed in {ABERTHAW_SHUT}, two new substations are proposed for solar farms, batteries and data centres. Where coal once burned, the grid is making room for what comes next."},
    ]
    return {'id': 'story-south-wales', 'format': 'story', 'story': 'south-wales', 'cover': 'Why does South Wales run on gas?',
            'kicker_full': 'Deep dive', 'colour': 'gas', 'mapfuel': 'none', 'ask': 'What should South Wales build next?', 'scenes': scenes,
            'caption': f"Over the past year, about {share_words(sw)} of South Wales's electricity came from gas, more than anywhere else in Britain. "
                       f"Gas arrives by sea at Milford Haven, where one terminal can bring in about {SOUTH_HOOK} of the gas Britain uses, and across the water Pembroke is one of Europe's biggest gas power stations. "
                       f"Wales's offshore wind farms are all off the north coast, but South Wales's first is on the way: Erebus, seven floating turbines off Pembrokeshire, due in {EREBUS_DUE}. "
                       "Floating wind is new, so small test farms come first; three big Celtic Sea farms follow in the 2030s, and two are planned to come ashore in South Wales. "
                       f"The grid is getting ready: a cable from Pembroke to Ireland opened in {GREENLINK_OPENED}, and two new substations are proposed at the old Aberthaw coal plant."}


EA3 = {'lat': 52.6, 'lon': 2.75, 'name': 'East Anglia Three', 'fuel': 'wind'}  # 1.4 GW, 95 turbines about 69 km out; first power reported 15 Dec 2026, "more than 1.3 million homes" once finished; ashore at Bawdsey, into the grid at Bramford (offshorewind.biz; Wikipedia "East Anglia Array")
EA3_FIRST = 'December 2026'
EA2 = {'lat': 52.22, 'lon': 2.15, 'name': 'East Anglia Two', 'fuel': 'wind'}  # 960 MW about 37 km off Lowestoft, cable landfall done Oct 2026, "commercial operation targeted for late 2028" (offshorewind.biz, 15 Oct 2026)
EA2_DUE = 2028
SIZEWELL = {'lat': 52.213, 'lon': 1.62, 'name': 'Sizewell', 'fuel': 'nuclear'}
SIZEWELL_B_UNTIL, SIZEWELL_B_SHARE = 2055, '3%'  # "approximately 3% of the UK's total electricity needs", now to run "until 2055" instead of 2035 (the government, 8 Jul 2026)
SIZEWELL_C_FROM, SIZEWELL_C_HOMES = 2038, 'six million'  # "expected to start producing electricity from 2038", "the equivalent of six million homes" (National Audit Office, 20 May 2026)
SEA_LINK = {'gw': 2, 'approved': 'October 2026', 'due': 2031}  # 2 GW, 138 km "most of it offshore"; consented 30 Oct 2026, complete "by 2031"; needed because "more power is set to come into the network than it can transport", and it "must connect in the Sizewell area to transport power from generators like Sizewell and new offshore wind farms"; going by sea overcomes "some of the main pinch points in the network" (National Grid)
SEA_LINK_ENDS = [{'lat': 52.2, 'lon': 1.495, 'name': 'Suffolk', 'fuel': 'none'}, {'lat': 51.329, 'lon': 1.33, 'name': 'Kent', 'fuel': 'none'}]  # its converter stations, near Saxmundham and Minster: the ends of its route in routes.json


def suffolk():
    """Deep dive (Max's card, 27 Dec 2026: South Wales, then Suffolk, then Anglesey). Max took from the South West dive that
    a region with Hinkley Point C "doesn't need undersea cables"; Suffolk shows the opposite: wind now, nuclear next, and a
    new cable under the sea to carry both. Every title a full sentence (Max's readability rule)."""
    scenes = [
        {'q': 'map', 'big': 'A new wind farm off Suffolk sent its first power', 'tone': 'wind', 'map': {'pins': [EA3], 'name': ''},
         'line': f"In {EA3_FIRST.split()[0]}, a new wind farm off Suffolk sent its first power. When it's finished, East Anglia Three's 95 turbines will make enough for over a million homes."},
        {'q': 'Sizewell B', 'place': 'Sizewell B', 'photo': 'nuclear', 'big': f'Sizewell B will keep making power until {SIZEWELL_B_UNTIL}', 'tone': 'nuclear',
         'line': f"On the same coast, the Sizewell B nuclear plant makes about {SIZEWELL_B_SHARE} of Britain's electricity. It will now keep running until {SIZEWELL_B_UNTIL}."},
        {'q': 'Sizewell C', 'place': 'Sizewell C', 'photo': 'nuclear', 'big': f'Sizewell C is due to make power from {SIZEWELL_C_FROM}', 'tone': 'nuclear',
         'line': f"Next door, Sizewell C is being built. It's due to start making power from {SIZEWELL_C_FROM}, enough for the equivalent of {SIZEWELL_C_HOMES} homes."},
        {'q': 'map', 'big': 'More power is coming to Suffolk than its lines can carry', 'map': {'pins': [EA3, EA2, SIZEWELL], 'span': 3.2, 'name': ''},
         'line': f"And another wind farm, East Anglia Two, is due in {EA2_DUE}. That's more power coming ashore than Suffolk's lines can carry."},
        {'q': 'map', 'big': f"A cable from Suffolk to Kent is due by {SEA_LINK['due']}", 'map': {'cables': ['sealink'], 'named': ['sealink'], 'pins': SEA_LINK_ENDS, 'name': ''},
         'line': f"So the grid is building Sea Link: a {SEA_LINK['gw']} gigawatt cable from Suffolk to Kent, mostly under the sea. It got the go-ahead in {SEA_LINK['approved']}, and is due by {SEA_LINK['due']}."},
        {'q': 'Galloper', 'place': 'Galloper', 'photo': 'offshore', 'big': "A cable under the sea skips some of the grid's pinch points", 'tone': 'wind',
         'line': "Why under the sea? A cable offshore gets round some of the grid's main pinch points."},
        {'q': 'Sizewell', 'place': 'Sizewell Nuclear Power Station', 'photo': 'nuclear', 'big': "The cable to Kent will help carry Sizewell's power", 'tone': 'nuclear',
         'line': "Why build it now, years before Sizewell C? Because the wind is arriving first. And when Sizewell C opens, the same cable will help carry its power too."},
        {'q': 'map', 'big': 'Suffolk is getting wind now, nuclear next, and a cable for both', 'map': {'cables': ['sealink'], 'pins': [EA3, SIZEWELL], 'name': ''},
         'line': "A big new power station needs big new cables. Suffolk is getting wind now, nuclear next, and a cable to carry both."},
    ]
    return {'id': 'story-suffolk', 'format': 'story', 'story': 'suffolk', 'cover': 'Why does Suffolk need a cable to Kent?',
            'kicker_full': 'Deep dive', 'colour': 'wind', 'mapfuel': 'none', 'ask': 'Did you know this much power comes ashore in Suffolk?', 'scenes': scenes,
            'caption': f"In {EA3_FIRST}, East Anglia Three, a new wind farm off Suffolk, sent its first power; its 95 turbines will make enough for over a million homes. "
                       f"On the same coast, Sizewell B makes about {SIZEWELL_B_SHARE} of Britain's electricity and will now run until {SIZEWELL_B_UNTIL}, and Sizewell C is due to start making power from {SIZEWELL_C_FROM}. "
                       f"With East Anglia Two due in {EA2_DUE}, more power is coming ashore than Suffolk's lines can carry. "
                       f"So the grid is building Sea Link, a {SEA_LINK['gw']} GW cable from Suffolk to Kent, mostly under the sea, which gets round some of the grid's main pinch points. "
                       f"It got the go-ahead in {SEA_LINK['approved']} and is due by {SEA_LINK['due']}. The wind is arriving first, and when Sizewell C opens, the same cable will help carry its power too."}


WYLFA = {'lat': 53.415, 'lon': -4.478, 'name': 'Wylfa', 'fuel': 'none'}  # the end of its 400 kV line in data/lines.json (OpenStreetMap ref 4ZA, to Pentir)
WYLFA_YEARS = (1971, 2015)  # "The original Wylfa nuclear power station generated electricity from 1971 until its closure in 2015" (Senedd Research)
PENTIR = {'lat': 53.189, 'lon': -4.157, 'name': 'Pentir', 'fuel': 'none'}  # the line's mainland end, a substation near Bangor
NEWYDD_DROPPED = 2020  # Hitachi "scrapped these plans in 2020" for Wylfa Newydd, a big new plant (Senedd Research)
SMR_CHOSEN, SMR_SIGNED = 'November 2025', 'April 2026'  # Wylfa chosen for the UK's first SMRs, "3 SMR units" at first (the government, 13 Nov 2025); Rolls-Royce SMR and Great British Energy - Nuclear signed the contract for three 470 MW units (World Nuclear News, 13 Apr 2026)
SMR_HOMES = 'around 3 million'  # "power for the equivalent of around 3 million homes", "supplying power to the grid from the mid-2030s"; SMRs are "smaller and quicker to build than some traditional nuclear power stations", with "a high level of factory build" (the government, 13 Nov 2025)
SMR_MW, HINKLEY_C_MW = 470, 3260  # one Rolls-Royce SMR unit, "three 470 MW units" (World Nuclear News, 13 Apr 2026); Hinkley Point C,
# two EPR units of 1,630 MW, "3.2GW" (EDF). No free photo shows a working small reactor, so the dive draws this instead.
NORTH_WALES_WIND = .543  # wind's share of North Wales and Merseyside's electricity over the 52 weeks to 27 Dec 2026 (gas 17.3%), from the regional mix our area pages show


def anglesey():
    """Deep dive (Max's card, 27 Dec 2026: South Wales, then Suffolk, then Anglesey). Wylfa closed in 2015; wind does most of
    the work now; the big power line is still there; a giant plant fell through, so Britain's first small reactors go there,
    small because they're meant to be quicker to build. Every title a full sentence (Max's readability rule)."""
    line = [dict(q, drawn=True) for q in osm_lines(lambda w: (w.get('tags') or {}).get('ref') == '4ZA')]
    nuclear = dict(WYLFA, fuel='nuclear')
    scenes = [
        {'q': 'Wylfa', 'place': 'Wylfa', 'photo': 'nuclear', 'big': f'Wylfa made nuclear power on Anglesey for {WYLFA_YEARS[1] - WYLFA_YEARS[0]} years', 'tone': 'nuclear',
         'line': f"From {WYLFA_YEARS[0]} to {WYLFA_YEARS[1]}, the Wylfa nuclear plant made power on Anglesey. Then it closed."},
        {'q': 'Burbo Bank', 'place': 'Burbo Bank', 'photo': 'offshore', 'big': 'North Wales and Merseyside got over half their power from wind', 'tone': 'wind',
         'line': f"Today, wind does most of the work. Over the past year, North Wales and Merseyside got {'more than half' if NORTH_WALES_WIND > .5 else 'much'} of their electricity from wind."},
        {'q': 'map', 'big': "Wylfa's big power line to the mainland is still there", 'map': {'paths': [dict(q, drawn=False) for q in line], 'osm': True, 'pins': [WYLFA, PENTIR], 'name': ''},
         'line': f"But Wylfa's big power line, across to Pentir near Bangor, is still standing. A plan for a giant new nuclear plant there was dropped in {NEWYDD_DROPPED}."},
        {'q': 'map', 'big': f"Wylfa was chosen for Britain's first small reactors in {SMR_CHOSEN.split()[-1]}", 'tone': 'nuclear', 'map': {'paths': line, 'osm': True, 'still': True, 'pins': [nuclear], 'name': ''},
         'line': f"Then, in {SMR_CHOSEN}, Wylfa was chosen for Britain's first small modular reactors. In {SMR_SIGNED}, Rolls-Royce signed up to build three of them."},
        {'q': 'chart', 'big': 'Small reactors are meant to be quicker to build', 'tone': 'nuclear',
         'bars': {'items': [['Hinkley Point C', HINKLEY_C_MW], ['One small reactor at Wylfa', SMR_MW]], 'unit': 'MW', 'note': 'Megawatts of power each one can make'},
         'line': "Why small? Giant plants like Hinkley Point C take many years to build. Small reactors are made largely in factories, so they're meant to be quicker."},
        {'q': 'map', 'big': "Wylfa's small reactors are due in the mid-2030s", 'tone': 'nuclear', 'map': {'pins': [nuclear], 'name': ''},
         'line': f"The first three are due to send power to the grid from the mid 2030s, enough for the equivalent of {SMR_HOMES} homes. Anglesey's nuclear story is starting again."},
    ]
    return {'id': 'story-anglesey', 'format': 'story', 'story': 'anglesey', 'cover': "What comes next for Anglesey's old nuclear site?",
            'kicker_full': 'Deep dive', 'colour': 'nuclear', 'mapfuel': 'none', 'ask': 'What do you think of small nuclear reactors?', 'scenes': scenes,
            'caption': f"From {WYLFA_YEARS[0]} to {WYLFA_YEARS[1]}, the Wylfa nuclear plant made power on Anglesey. Today wind does most of the work: over the past year, North Wales and Merseyside got more than half their electricity from wind. "
                       f"Wylfa's big power line to the mainland is still standing, and after a plan for a giant new plant was dropped in {NEWYDD_DROPPED}, Wylfa was chosen in {SMR_CHOSEN} for Britain's first small modular reactors; Rolls-Royce signed up to build three in {SMR_SIGNED}. "
                       f"Small reactors are made largely in factories, so they're meant to be quicker to build than giant plants. The first three are due to send power to the grid from the mid-2030s, enough for the equivalent of {SMR_HOMES} homes."}


DIGS = {'coal-to-ai': coal_to_ai, 'gas-backup': gas_backup, 'south-west': south_west, 'south-wales': south_wales, 'suffolk': suffolk, 'anglesey': anglesey}  # researched deep dives: each told once, at most one a week (the plan's "once a week" investigations)
DIG_EVERY_DAYS = 6


def dig(history):
    """The next deep dive not yet told, or None (told them all, or one went out this week)."""
    if any(told(history, k, DIG_EVERY_DAYS) for k in DIGS):
        return None
    return next((make() for k, make in DIGS.items() if not told(history, k, 3650)), None)


# Answers: the questions people keep asking in the comments (the review of all 279 comments on 1 Jan 2027; Max the same day:
# "we may need to include some of those in future reels"). One question each, answered first and in one thread, ending on
# what's coming. Max, 2 Jan 2027: plain explainers, so no comment is shown, quoted or mentioned.
GAS_SETS_PRICE = 'around half the time or more'  # "around 60%" (the government, 21 Apr 2026); "about half the time" (UCL, 9 Dec 2026)
GAS_HOURS_PENCE = (6, 13)  # wholesale price of a unit (kWh) in 2025: £60/MWh on average in hours when gas made under 20% of the power, £130/MWh when it made over 50% (Ember, 13 May 2026)
FIXED_PRICE = (15, 36)  # percent of British power priced independently of gas through fixed-price contracts: now, and by 2030 (Ember, 13 May 2026)
GAS_TRIPLED = 'roughly tripled'  # wholesale gas since the Middle East conflict began (Ofgem, on the January 2027 price cap)
BILL_ENERGY = 56  # percent of a typical gas and electricity bill that is the wholesale cost of the energy, January to March 2027 (Ofgem)


def bills():
    """"Why are bills so high when gas makes so little?" (18 comments). Gas's share is our own 12-month average (year.json)."""
    y = json.loads((HERE.parent / 'year.json').read_text(encoding='utf8'))
    gas = y['regions']['18'][y['fuels'].index('gas')] / 100
    low, high = GAS_HOURS_PENCE
    now, then = FIXED_PRICE
    milk = [['Shop 1', None], ['Shop 2', None], ['Shop 3', None], ['Shop 4', None], ['Shop 5', None]]
    power = [['Wind', 'wind'], ['Solar', 'solar'], ['Nuclear', 'nuclear'], ['Hydro', 'hydro'], ['Gas', 'gas']]
    cheap, dear = ['50p'] * 4 + ['£2'], ['£2'] * 5
    scenes = [  # the milk prices are made up, to picture the rule; every figure about power is real
        {'q': 'shops', 'big': 'Why are bills so high if gas makes so little?', 'tone': 'gas', 'shops': {'shops': milk, 'was': cheap, 'dear': 4, 'open': True},
         'line': "Imagine five shops selling milk. Four charge 50p. One charges 2 pounds."},
        {'q': 'shops', 'big': 'Now every shop charges the dearest price', 'tone': 'gas', 'shops': {'shops': milk, 'was': cheap, 'now': dear, 'dear': 4, 'at': .45},
         'line': "Now here's the rule: everyone gets paid the dearest price. So every shop charges 2 pounds."},
        {'q': 'shops', 'big': 'Gas often sets the price for all our power', 'tone': 'gas', 'shops': {'shops': power, 'was': dear, 'dear': 4},
         'line': f"That's roughly how electricity is sold. And {GAS_SETS_PRICE}, the dear one is gas."},
        {'q': 'chart', 'big': 'Power cost half as much when we used less gas',
         'bars': {'items': [['When gas made over half our power', high, 'gas'], ['When gas made under a fifth', low, 'wind']], 'unit': 'p', 'note': 'Wholesale price of a unit, 2025'},
         'line': f"Need less gas, and the price drops. In 2025, it went from about {high}p a unit wholesale to about {low}p."},
        {'q': 'shops', 'big': 'Some wind and solar farms now have fixed prices', 'tone': 'wind',
         'shops': {'shops': power, 'was': dear, 'now': ['Fixed', 'Fixed', '£2', '£2', '£2'], 'dear': 4, 'at': .2},
         'line': f"And newer wind and solar farms are on fixed prices, so they don't follow gas. That's {now}% of our power today, and {then}% expected by 2030."},
    ]
    return {'id': 'story-bills', 'format': 'story', 'story': 'bills', 'trial': False, 'cover_photo': ('home', 'East Street'), 'cover': 'Why are bills so high if gas makes so little?',
            'kicker_full': 'Explained', 'colour': 'gas', 'mapfuel': 'none', 'ask': 'What should Britain build more of to bring bills down?', 'scenes': scenes,
            'caption': f"Gas made only about {share_words(gas)} of Britain's electricity over the past year, so why are bills still so high? "
                       f"The last power station needed usually sets the price for all of them, and {GAS_SETS_PRICE}, that's a gas plant. "
                       f"The wholesale price of gas has {GAS_TRIPLED} since the Middle East conflict began, and buying the energy is now {BILL_ENERGY}% of a typical gas and electricity bill. "
                       f"The rest pays for things like the grid and running costs.\n\n"
                       f"Less gas means cheaper power: in 2025, a unit cost about {high}p wholesale when gas made over half our power, and about {low}p when it made under a fifth. "
                       f"The link is loosening too. About {now}% of our power is now on fixed prices that don't follow gas, and that's expected to reach {then}% by 2030."}


STILL = {  # each day's average share of Britain's electricity, percent, 26 Oct to 18 Nov 2026 (the half-hourly mix our pages and daily Reels use)
    'from': '2026-10-26', 'days': (11, 15),  # 6 to 10 November, the still spell a commenter asked about, as positions in the list
    'wind': [51.2, 51.6, 34.6, 13.7, 20.5, 10.9, 16.6, 30.5, 26.8, 28.1, 26.8, 8.8, 3.5, 2.2, 3.5, 10.5, 15.1, 37.9, 26.2, 34.7, 30.2, 28.1, 41.7, 25.3],
    'spell': {'gas': [55.2, 60.5, 61.4, 60.5, 57.3], 'nuclear': [14.1, 15.1, 15.3, 13.6, 13.3], 'biomass': [9.0, 9.1, 8.9, 8.6, 8.4]}}


def still_days():
    """"What keeps the lights on when the wind drops for days?" (18 comments) and "why not store it, and for how long?" (13).
    The gas-backup dive (30 Dec 2026) covered the gas fleet over a year; this one goes through the five days themselves."""
    a, b = STILL['days']
    mean = lambda v: sum(v) / len(v)
    wind = mean(STILL['wind'][a:b + 1])
    got = {f: round(mean(v)) for f, v in STILL['spell'].items()}
    mix = json.loads((HERE / 'annual_mix.json').read_text(encoding='utf8'))['years']
    first, last = min(mix), max(mix)
    was, now = round(mix[first]['mix']['gas']), round(mix[last]['mix']['gas'])
    spell = json.loads((DATA / 'still_spell.json').read_text(encoding='utf8'))
    peak = round(spell['gas'][-1] + spell['nuclear'][-1])
    windows = {k: spell[k] for k in ('at', 'wind', 'gas', 'nuclear')}
    scenes = [
        {'q': 'windows', 'big': "Picture Britain's power as 100 lit windows", 'tone': 'wind', 'windows': dict(windows, **{'from': 0, 'to': .12}),
         'line': "Picture Britain's power as a hundred lit windows. Blue is wind, and on a good day it lights more than half."},
        {'q': 'windows', 'big': 'When the wind drops, gas takes over', 'tone': 'gas', 'windows': dict(windows, **{'from': .12, 'to': 1, 'done': .42}),
         'line': f"Now watch the wind drop, like it did in November. Wind's down to 2%, and gas and nuclear are making {peak}%."},
        {'q': 'battery', 'photo': 'battery', 'near': 'Camilla', 'big': "Today's batteries last hours, not days", 'tone': 'wind',
         'line': "Could batteries cover that? Not yet. They last hours. This went on for five days."},
        # the answer has to last as long as the problem: Max, 2 Jan 2027, on a draft that went from "not days" to stores that run for 8 hours
        {'q': 'map', 'big': 'Nuclear runs for days, whatever the weather', 'tone': 'nuclear', 'map': {'pins': [{k: v for k, v in HINKLEY_C.items() if k != 'due'}], 'name': ''},
         'line': f"So what does last for days? Nuclear. It ran right through the calm, and Hinkley Point C is due to add more in {HINKLEY_C['due']}."},
        {'q': 'offshore wind', 'photo': 'offshore', 'near': 'Aberdeen', 'big': f'Gas fell from {was}% of our power to {now}% in {int(last) - int(first)} years', 'tone': 'gas',
         'line': f"Gas lasts for days too, so it's still the backup. But we need it less: it's down from {was}% of our power in {first} to {now}% in {last}."},
    ]
    return {'id': 'story-still-days', 'format': 'story', 'story': 'still-days', 'trial': False, 'cover_photo': ('onshore', 'Lammermuir'), 'cover': 'What keeps the lights on when the wind drops?',
            'kicker_full': 'Explained', 'colour': 'wind', 'mapfuel': 'none', 'ask': 'What should cover the calm days: more nuclear, or gas?', 'scenes': scenes,
            'caption': f"What keeps the lights on when the wind drops for days? For now, mostly gas. From 6 to 10 November 2026, wind made just {wind:.0f}% of Britain's electricity. "
                       f"Gas made {got['gas']}%, nuclear {got['nuclear']}% and biomass {got['biomass']}%.\n\n"
                       f"Today's batteries run for hours, not days. Nuclear and gas can both keep going for days. Nuclear ran right through the calm, and Hinkley Point C in Somerset is due to add more in {HINKLEY_C['due']}. "
                       f"Gas is still the backup, but we need it less: it made {was}% of our power in {first} and {now}% in {last}."}


LINE_YEARS, FARM_YEARS = 14, 7  # building a new power line takes "12 to 14 years", and "large wind farms are built in half this time" (Electricity Networks Commissioner's report, 2023)


def cables():
    """"Why build wind farms before the cables?" (52 comments on the cables, the most of any theme). YEAR_SHARE is the same
    one in eight as the switch-off story. Power can't queue like cars do, so the turbines stop instead."""
    scenes = [
        {'q': 'road', 'big': 'Why build wind farms before the cables?', 'tone': 'wind', 'road': {'from': 'homes', 'busy': (.1, .1), 'names': ('New town', 'City')},
         'line': "Picture a new town with just one road out. Most days, the traffic flows fine."},
        {'q': 'road', 'big': 'On the windiest days, the cables fill up', 'tone': 'wind', 'road': {'from': 'wind', 'busy': (.3, 1), 'names': ('Scotland', 'England')},
         'line': "Scotland's wind is like that. On the windiest days, the cables south fill up, so some turbines have to stop."},
        {'q': 'chart', 'big': 'Power lines take twice as long to build as wind farms', 'tone': 'wind',
         'bars': {'items': [['A new power line', LINE_YEARS, 'other'], ['A large wind farm', FARM_YEARS, 'wind']], 'unit': 'years', 'note': 'Up to this long to plan and build', 'bright': True},
         'line': f"So why not build the road first? A new power line can take {LINE_YEARS} years. A large wind farm takes about half that."},
        {'q': 'turbines', 'big': "Most of Britain's wind still gets used", 'tone': 'wind', 'turbines': {'of': 8, 'stop': 1},
         'line': "So wind farms start early. About one in every eight units gets turned off, but the other seven get used."},
        {'q': 'road', 'big': 'The road south is getting wider', 'tone': 'wind', 'road': {'from': 'wind', 'busy': (1, .35), 'lanes': (1, 3), 'names': ('Scotland', 'England')},
         'line': "And the road is getting wider. Two new cables under the sea are being built now, and both are due in 2029."},
    ]
    return {'id': 'story-cables', 'format': 'story', 'story': 'cables', 'trial': False, 'cover_photo': ('onshore', 'Lammermuir'), 'cover': 'Why build wind farms before the cables?',
            'kicker_full': 'Explained', 'colour': 'wind', 'mapfuel': 'none', 'ask': 'Would you build the wind farms first, or wait for the cables?', 'scenes': scenes,
            'caption': f"Why build wind farms before the cables? Mostly because of time. A new power line can take 12 to {LINE_YEARS} years to plan and build, and a large wind farm takes about half that.\n\n"
                       f"So wind farms connect early. On the windiest days the cables south from Scotland fill up, and some turbines have to stop. About {YEAR_SHARE} units of Britain's wind was turned off in the year to March 2026, and the other seven were used.\n\n"
                       "Two new cables under the sea, from Torness and Peterhead, are being built now. Both are due in 2029."}


FRANCE = {'nuclear': (373.0, 547.5), 'used': 451,  # TWh France made from nuclear, made in all and used in 2025 (RTE annual review 2025)
          2025: (22.62, .69), 2026: (20.17, 1.71),  # TWh to Britain and to France over the three links (IFA, IFA2 and ElecLink), each link's half-hourly flow added up (Elexon FUELHH)
          'calm': 2.55, 'windy': 1.68}  # GW, what Britain took on average over 2026's 73 calmest and 73 windiest days, net


def france():
    """"Why are we buying power from France?" (17 comments). The 13 loaves are 2026's real split: 92% came to Britain."""
    back = {y: round(100 * FRANCE[y][1] / sum(FRANCE[y])) for y in (2025, 2026)}
    scenes = [
        {'q': 'swap', 'big': 'Why does Britain buy power from France?', 'tone': 'nuclear', 'swap': {'names': ('You', 'Next door'), 'have': (2, 3), 'bake': (0, 7)},
         'line': "Picture two neighbours who share bread. One of them always bakes more than they need."},
        {'q': 'swap', 'big': 'France makes more power than it uses', 'tone': 'nuclear', 'swap': {'names': ('Britain', 'France'), 'have': (2, 10), 'bake': (0, 4), 'sea': True},
         'line': "That's France. About two thirds of its power is nuclear, and it makes far more than it uses."},
        {'q': 'swap', 'big': 'Most of the shared power came to Britain', 'tone': 'nuclear', 'swap': {'names': ('Britain', 'France'), 'have': (1, 14), 'come': 12, 'go': 1, 'sea': True},
         'line': "So in 2026, out of every 13 loaves that crossed the Channel, 12 came to Britain. One went to France."},
        {'q': 'chart', 'big': 'Britain is sending more power to France', 'tone': 'wind',
         'bars': {'items': [['In 2025', back[2025], 'wind'], ['In 2026', back[2026], 'wind']], 'unit': '%', 'note': 'Share of the power crossing that went to France', 'bright': True},
         'line': f"But that's changing. The share going to France rose from {back[2025]}% in 2025 to {back[2026]}% in 2026."},
        {'q': 'swap', 'big': 'Britain buys less when the wind blows', 'tone': 'wind', 'swap': {'names': ('Britain', 'France'), 'have': (2, 10), 'sea': True, 'wind': True, 'bake': (10, 0)},
         'line': "And on our windiest days, we took about a third less than on the calmest. More wind means more bread of our own."},
    ]
    return {'id': 'story-france', 'format': 'story', 'story': 'france', 'trial': False, 'cover_photo': ('pylons', 'Pylons in England'), 'cover': 'Why does Britain buy power from France?',
            'kicker_full': 'Explained', 'colour': 'nuclear', 'mapfuel': 'none', 'ask': 'Should Britain sell more of its own power?', 'scenes': scenes,
            'caption': "Why does Britain buy power from France? Because France has plenty to spare. About two thirds of its electricity is nuclear, and it makes far more than it uses.\n\n"
                       f"In 2026, {100 - back[2026]}% of the power that crossed the Channel between us came to Britain and {back[2026]}% went to France, up from {back[2025]}% in 2025. "
                       "On our windiest days, we took about a third less from France than on the calmest. The more wind Britain builds, the less it needs to buy."}


ANSWER_DRAFTS = {}  # not posted until Max has passed a draft; REEL_TOPIC can still draw them
ANSWERS = {'bills': bills, 'still-days': still_days, 'cables': cables, 'france': france}  # each told once, up to two a week, and never within two days of a deep dive
ANSWER_EVERY_DAYS, ANSWER_GAP_DAYS = 3, 2  # Max, 2 Jan 2027: "I want more explainer videos like that", "Add it into my content strategy"


def answer(history):
    """The next answer to our commenters not yet told, or None."""
    if any(told(history, k, ANSWER_EVERY_DAYS) for k in ANSWERS) or any(told(history, k, ANSWER_GAP_DAYS) for k in DIGS):
        return None
    return next((make() for k, make in ANSWERS.items() if not told(history, k, 3650)), None)


def pick(history, day=None):
    """Yesterday's story; else a deep dive; else an answer to our commenters; else None (then the slot takes its usual Reel). REEL_TOPIC names one in a test
    (switchoff, coal-to-ai), told or not; freepower is only ever made when asked for."""
    day = day or dt.date.today() - dt.timedelta(days=1)
    want = os.environ.get('REEL_TOPIC', '')
    made = {**DIGS, **ANSWERS, **ANSWER_DRAFTS}
    if want in made:
        return made[want]()
    if want == 'freepower':  # an answer to the comments, made on request (Max, 23 Dec)
        return free_power(day, 'Yesterday' if day == dt.date.today() - dt.timedelta(days=1) else f'On {day:%A}')
    if want == 'switchoff':
        history = ()
    if not told(history, 'switchoff', SWITCH_OFF_EVERY_DAYS):
        when = 'Yesterday' if day == dt.date.today() - dt.timedelta(days=1) else f'On {day:%A}'
        t = topic(switch_off(day), when)
        if t:
            return t
    return dig(history) or answer(history)


if __name__ == '__main__':
    d = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today() - dt.timedelta(days=1)
    f = switch_off(d)
    print(json.dumps({k: (v if not isinstance(v, list) else v[:5]) for k, v in f.items() if k != 'day'}, default=str, indent=1))
    t = topic(f, f'On {d:%A}')
    for s in (t or {}).get('scenes', []):
        print('-', s['big'], '|', s['line'], '|', s.get('map', {}).get('pins') or s.get('clips'))
