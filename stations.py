"""A page for every power station on the grid and every big new energy project, so people searching a station's name
("Drax power station", "Cleve Hill solar farm", "Wylfa SMR") land on us, then check their own postcode.

- /station/<name>/ for running stations: live output, updated with the site every 30 minutes, and the areas it's most likely powering now.
- /station/<name>/ for projects being built or approved, from the government's renewables database (refreshed monthly by
  social/update_repd.py) plus data/future_nuclear.json. New solar and wind farms get a page by themselves when the database lists them.
- /station/ lists the running stations; /future/ is Britain's future energy: everything being built or approved.
Called from build.py: catalogue() first (so area pages can link here), then build()."""
import collections, csv, datetime as dt, json, math, pathlib, re

import places, shutil, station_maps
from places import esc, mw_words, a_an, mix_bar, mix_words, clock, postcode_form, miles, slug, REGION, FUEL, NEAR_KM
from places import more, row, rows

HERE = pathlib.Path(__file__).resolve().parent
D = HERE / 'data'
FUEL_OF = {'CCGT': 'gas', 'OCGT': 'gas', 'NUCLEAR': 'nuclear', 'WIND': 'wind', 'BIOMASS': 'biomass', 'NPSHYD': 'hydro', 'PS': 'hydro'}
MIN_MW = 20  # smaller stations are rarely searched for and would make thin pages
CLOSED = {'Hunterston'}  # shut, but still listed with capacity in the grid's unit list
RENAME = {'Crauchan': 'Cruachan', 'Dunmglass': 'Dunmaglass', 'Connahs Quay': "Connah's Quay", 'AChruach': "A'Chruach",
          'Cottam Development Centre Limited': 'Cottam', 'Clyde Central Windfarm, Clyde North Windfarm, Clyde South Windfarm': 'Clyde'}
# new projects worth a page: wind, solar, hydro, tidal and biomass from 10 MW; batteries only when big
PROJECT_MIN = {'battery': 50}
PROJECT_MIN_DEFAULT = 10
STAGE = {'building': 'being built', 'approved': 'approved, not built yet', 'planned': 'planned', 'opened': 'switched on'}


def base_name(n):
    n = re.sub(r'\s*-\s*$', '', n.strip())
    n = re.sub(r'\s+(Generator|Generating Station|Generation|Ltd|Limited)(\s+\d+)?$', '', n)
    n = re.sub(r'\s+G$', '', n)
    for a, b in RENAME.items():
        n = n.replace(a, b)
    return re.sub(r'\bWindfarm\b', 'Wind Farm', n).strip()


def display(name, fuel, pumped):
    low = name.lower()
    if any(w in low for w in ('wind', 'power station', 'cascade', 'chp', 'energy', 'cogen')):
        return name
    return f'{name} Wind Farm' if fuel == 'wind' else f'{name} Power Station'


# words that only say what a site is: 'Burtree Lane - Solar farm' is searched for as 'Burtree Lane Solar Farm'
SITE_WORDS = set('solar farm farms park array arrays panel panels pv photovoltaic wind windfarm battery batteries energy storage system systems bess '
                 'facility site scheme project electricity generation production and & the'.split())


def tidy_site(n):
    """A planning record's site name as people write and search for it. Only for show: the page's address comes from the record's own name."""
    n = re.sub(r'\s+', ' ', n).strip()
    n = re.sub(r'(?<=\S )(Of|And|On|In|At|To)(?= )', lambda m: m[0].lower(), n)
    head, dash, tail = n.rpartition(' - ')
    words = tail.replace(',', ' ').split()
    if not dash or not words or any(w.lower() not in SITE_WORDS for w in words):
        return n  # what follows the dash is a name of its own: 'Moray Firth - Caledonia North Offshore Wind Farm'
    if head.lower().endswith(tail.lower()):
        return head
    return head + ' ' + ' '.join(w if w.isupper() or w.lower() in ('and', '&', 'the') else w[0].upper() + w[1:] for w in tail.split())


def project_title(name, mw, stage, county):
    """The line a search result shows: the name people search for, then whether it's built and how big it is, kept to about 60 characters."""
    says = {'opened': 'now running', 'building': 'being built', 'approved': 'approved, not built yet', 'planned': 'planned'}[stage]
    where = f' in {county}' if county and county.lower() != 'offshore' else ''
    options = (f'{name}: {says}, {mw_words(mw)}{where}', f'{name}: {says}, {mw_words(mw)}', f'{name}: {says}', f"{name}: {says.split(',')[0]}")
    return next((t for t in options if len(t) <= 60), options[-1])


def kind(fuel, pumped, name):
    if fuel == 'wind':
        return 'offshore wind farm' if 'offshore' in name.lower() else 'wind farm'
    return {'gas': 'gas power station', 'nuclear': 'nuclear power station', 'biomass': 'biomass power station',
            'hydro': 'pumped storage hydro station' if pumped else 'hydro power station'}[fuel]


def model_tidy(n):
    """The name model.py gives the same station on the map, so the area model's shares can be matched to it."""
    n = re.sub(r'\s*-\s*$', '', n.strip())
    n = re.sub(r'\s+(Generator|Generating Station)$', '', n)
    return n.replace('Connahs', "Connah's")


def catalogue(facts):
    """Every running-capable station and every new project, each with a unique web address."""
    ids = list(csv.DictReader(open(D / 'ids.csv', encoding='utf8')))
    loc = {r['dictionary_id']: r for r in csv.DictReader(open(D / 'locs.csv', encoding='utf8')) if r.get('latitude')}
    code2id, stem2id = {}, {}
    for r in ids:
        for c in (r['sett_bmu_id'] or '').split(','):
            c = c.strip()
            if c:
                code2id[c] = r['dictionary_id']
                stem2id.setdefault(re.sub(r'[-\d]+[A-Z]?$', '', c), r['dictionary_id'])
    name_of = {r['dictionary_id']: r['name'] for r in ids}
    ref = json.loads((HERE / 'units_ref.json').read_text(encoding='utf8'))
    running = {u['unit']: u['mw'] for u in json.loads((HERE / 'units_all.json').read_text(encoding='utf8'))}

    found = {}
    for u in ref:
        f = FUEL_OF.get(u['fuel'] or '')
        if not f or u['capacity_mw'] <= 0:  # coal is gone from Britain's grid, and unlabelled units are mostly small local schemes
            continue
        k = code2id.get(u['unit']) or stem2id.get(re.sub(r'[-\d]+[A-Z]?$', '', u['unit']))
        if k in loc:
            key, raw, lat, lon = k, name_of[k], float(loc[k]['latitude']), float(loc[k]['longitude'])
        else:
            hit = repd_place(u)
            if not hit:
                continue
            key, raw, lat, lon = hit
        s = found.setdefault(key, {'raw': raw, 'lat': lat, 'lon': lon, 'cap': 0, 'mw': 0, 'fuels': collections.Counter(), 'company': collections.Counter(), 'pumped': False, 'units': []})
        s['units'].append(u['unit'])
        s['cap'] += u['capacity_mw']; s['mw'] += running.get(u['unit'], 0)
        s['fuels'][f] += u['capacity_mw']; s['company'][u['company']] += u['capacity_mw']
        s['pumped'] |= u['fuel'] == 'PS'
    out, used, by_title = [], set(), {}
    for key, s in sorted(found.items(), key=lambda x: -x[1]['cap']):
        name = base_name(s['raw'])
        if any(name.startswith(c) for c in CLOSED):
            continue
        fuel = s['fuels'].most_common(1)[0][0]
        title = display(name, fuel, s['pumped'])
        if title in by_title:  # one farm listed twice (the dictionary and the renewables database): one page, both parts added
            t = by_title[title]
            t['cap'] += s['cap']; t['mw'] = min(t['mw'] + s['mw'], t['cap']); t['units'] += s['units']
            continue
        if s['cap'] < MIN_MW:
            continue
        sl = unique(slug(title), used)
        by_title[title] = row = {'type': 'station', 'name': title, 'short': name, 'geo_name': model_tidy(s['raw']), 'slug': sl, 'lat': s['lat'], 'lon': s['lon'],
                    'cap': s['cap'], 'mw': min(s['mw'], s['cap']), 'fuel': fuel, 'reel_key': 'st:' + model_tidy(s['raw']).replace(' Energy', '').replace(' Power Station', ''), 'kind': kind(fuel, s['pumped'], s['raw']),
                    'company': clean_company(s['company'].most_common(1)[0][0]), 'units': list(s['units'])}
        out.append(row)

    add_years(out)
    station_words = [set(places_words(x['short'])) for x in out]
    groups = {}
    for p in places.projects(facts):
        if p['mw'] < PROJECT_MIN.get(p['tech'], PROJECT_MIN_DEFAULT):
            continue
        if p['stage'] == 'opened' and any(w and w <= set(places_words(p['name'])) for w in station_words):
            continue  # a new wind farm already on the grid has a live page
        g = groups.setdefault((p['name'].lower(), p['county'].lower()), {**p, 'parts': []})
        g['parts'].append(p)
    for p in json.loads((D / 'future_nuclear.json').read_text(encoding='utf8'))['projects']:
        groups[(p['name'].lower(), '')] = {**p, 'when': None, 'parts': [p], 'curated': True}
    for g in sorted(groups.values(), key=lambda g: -sum(x['mw'] for x in g['parts'])):
        g['parts'].sort(key=lambda x: -x['mw'])
        main = g['parts'][0]
        g['tech'], g['mw'], g['stage'], g['when'] = main['tech'], main['mw'], main['stage'], main.get('when')
        clean = re.sub(r'\s*\(.*?\)', '', g['name']).strip()  # 'Dogger Bank C (was Teesside A)' -> 'Dogger Bank C'
        says = re.search(r'\b(solar|wind|battery|batteries|storage|hydro|tidal|wave|biomass|biogas|energy|power|pv|photovoltaic)\b', clean, re.I)
        title = clean if says or g.get('curated') else f"{clean} {main['tech'].replace('onshore ', '')}"
        title = title[0].upper() + title[1:]
        sl = unique(slug(title), used, g['county'])
        out.append({'type': 'project', 'name': tidy_site(title), 'short': tidy_site(clean), 'link_name': g['name'], 'slug': sl, 'lat': g['lat'], 'lon': g['lon'], 'mw': g['mw'], 'stage': g['stage'],
                    'when': g.get('when'), 'tech': g['tech'], 'county': g['county'], 'parts': g['parts'], 'curated': g.get('curated', False),
                    'summary': g.get('summary'), 'source': g.get('source'), 'url': g.get('url'), 'homes': g.get('homes') or sum(x.get('homes', 0) for x in g['parts'])})
    return out


DUKES_TECH = {'gas': ('Fossil Fuel',), 'nuclear': ('Nuclear',), 'wind': ('Wind',), 'biomass': ('Bioenergy',), 'hydro': ('Hydro', 'Pumped Hydro')}


def add_years(out):
    """Year commissioned, from the government's list of power stations (data/dukes_stations.json, tools/fetch_dukes.py): the sites of the
    same kind within a few km, or further out at sea, that share a word of the name or sit very close."""
    f = D / 'dukes_stations.json'
    if not f.exists():
        return
    sites = []
    for d in json.loads(f.read_text(encoding='utf8'))['stations']:
        lat, lon = places.bng_to_ll(d['x'], d['y'])
        sites.append({**d, 'lat': lat, 'lon': lon, 'words': set(places_words(d['name']))})
    for s in out:
        words = set(places_words(s['short']))  # every telling word of the name must be in the list's: 'Moray East' isn't 'Moray West'
        far = 60 if s['fuel'] == 'wind' else 30  # the list's map points can sit miles from the grid's, offshore most of all
        hits = []
        for d in sites:
            if d['tech'] not in DUKES_TECH.get(s['fuel'], ()) or not d['year']:
                continue
            m = miles(s['lat'], s['lon'], d['lat'], d['lon'])
            if m <= 1 or (words and m <= far and words <= d['words']):
                hits.append(d)
        years = sorted({d['year'] for d in hits})
        s['years'] = years[:3]
        if len(hits) > 1 and len(years) > 1:
            s['years_note'] = '; '.join(f"{d['name']} {d['year']}" for d in sorted(hits, key=lambda d: d['year'])[:3])
        elif hits and s['fuel'] == 'biomass':
            s['years_note'] = 'as a biomass station'


def unique(sl, used, county=''):
    if sl in used and county:
        sl = f'{sl}-{slug(county)}'
    base, n = sl, 2
    while sl in used:
        sl, n = f'{base}-{n}', n + 1
    used.add(sl)
    return sl


def clean_company(c):
    c = re.sub(r'\s+(Ltd\.?|Limited|PLC|plc|LLP)$', '', c.strip())
    return c if c and c.lower() != 'unknown' else ''


NOISE = re.compile(r'\b(offshore|onshore|wind ?farm|windfarm|wf|owf|wind|solar|farm|park|project|phase|extension|ltd|limited|main|unit|gen|generation|plant|power|station|energy|battery|storage|the|of|and|land|at)\b')


def places_words(s):
    s = re.sub(r'\(.*?\)', ' ', s.lower())
    return [w for w in re.sub(r'[^a-z]+', ' ', NOISE.sub(' ', re.sub(r'\d+', ' ', s))).split() if len(w) > 2]


_REPD = None


def repd_place(u):
    """The newest offshore wind farms (Seagreen, Dogger Bank, Moray West) aren't in the station dictionary: find them by name in the
    renewables database, the same way model.py does, and leave out anything that matches more than one place."""
    global _REPD
    if u['fuel'] not in ('WIND', 'NPSHYD', 'BIOMASS'):
        return None
    if _REPD is None:
        _REPD = []
        for r in csv.DictReader(open(D / 'repd.csv', encoding='latin-1')):
            if (r.get('Development Status (short)') or '').strip() != 'Operational':
                continue
            try:
                e_, n_ = float(r['X-coordinate'].replace(',', '')), float(r['Y-coordinate'].replace(',', ''))
            except ValueError:
                continue
            _REPD.append((set(model_words(r['Site Name'] or '')), r['Technology Type'], (e_, n_), (r['Site Name'] or '').strip()))
    techs = {'WIND': ('Wind Offshore', 'Wind Onshore'), 'NPSHYD': ('Large Hydro', 'Small Hydro'), 'BIOMASS': ('Biomass (dedicated)',)}[u['fuel']]
    words = model_words(u['name'])
    if len(''.join(words[:2])) < 6:
        return None
    for want in (words[:3], words[:2]):
        hits = {x[2]: x for x in _REPD if x[1] in techs and set(want) <= x[0]}
        if len(hits) == 1:
            break
    if len(hits) != 1:
        return None
    _, tech, (e_, n_), site = next(iter(hits.values()))
    lat, lon = {'Dogger Bank A & B (was Creyke Beck A & B)': (54.75, 1.917)}.get(site) or places.bng_to_ll(e_, n_)
    label = re.sub(r'\s*\(.*?\)', '', site).replace(' Project', '').strip()
    if tech == 'Wind Offshore' and 'offshore' not in label.lower():
        label += ' Offshore Wind Farm'
    return 'R:' + site, label, lat, lon


MODEL_NOISE = re.compile(r'\b(offshore|onshore|wind ?farm|windfarm|wf|owf|wind|project|phase|extension|ltd|limited|main|unit|gen|generation|plant|power|station)\b')


def model_words(s):
    s = re.sub(r'\(.*?\)', ' ', s.lower())
    return re.sub(r'[^a-z]+', ' ', MODEL_NOISE.sub(' ', re.sub(r'\d+', ' ', s))).split()


def links(cat):
    """Names as the area pages show them, to the station page's address."""
    out = {}
    for s in cat:
        if s['type'] == 'station':
            out[s['geo_name']] = f"/station/{s['slug']}/"
        else:
            out[s['link_name'].lower()] = f"/station/{s['slug']}/"
    return out


def homes_now(mw, per_home):
    n = mw * 1000 * 8760 / per_home
    return round(n, -3) if n >= 10000 else round(n, -2)


def build(cat, areas, supply, snapshot, site, icons, facts, grid_total):
    per_home = facts['homes']['kwh_per_home']
    taken = dt.datetime.fromisoformat(snapshot['taken'].replace('Z', '+00:00'))
    local = taken.astimezone(places.LONDON)
    stamp = f"{clock(taken)} on {local:%A} {local.day} {local:%B}"
    global WHEN
    WHEN = clock(taken) if local.date() == dt.datetime.now(places.LONDON).date() else stamp  # every "live" label says how old it is (Max, 28 Dec)
    modified = taken.isoformat().replace('+00:00', 'Z')
    start = dt.datetime.fromisoformat(snapshot['start'].replace('Z', '+00:00'))
    now_i = max(0, int((taken - start).total_seconds() // places.SLOT))
    fuels = snapshot['fuels']
    now_mix = {int(i): {f: rows[min(now_i, len(rows) - 1)][j] for j, f in enumerate(fuels) if rows[min(now_i, len(rows) - 1)][j]} for i, rows in snapshot['mix'].items()}
    area_list = [a for a in areas.values() if a['ll']]

    def nearest_area(lat, lon):
        return min(area_list, key=lambda a: miles(lat, lon, *a['ll']))

    live = sorted((s for s in cat if s['type'] == 'station'), key=lambda s: -s['mw'])
    rank = {s['slug']: i + 1 for i, s in enumerate(x for x in live if x['mw'] > 0)}
    hist = load_history(live)
    projects = [s for s in cat if s['type'] == 'project']
    out_dir = site / 'station'
    out_dir.mkdir(exist_ok=True)
    paths = []
    maps = station_maps.Maps()
    shutil.copytree(HERE / 'vendor' / 'leaflet', site / 'vendor' / 'leaflet', dirs_exist_ok=True)  # the zoomable map, served from our own site
    (out_dir / 'gb.svg').write_text(maps.gb_svg(), encoding='utf8')
    towns = [(a['name'][0].upper() + a['name'][1:], *a['ll']) for a in area_list if not a['name'].startswith('the ') and 'London' not in a['name'][1:]]
    photos = load_photos()
    station_facts = json.loads((D / 'station_facts.json').read_text(encoding='utf8'))['stations']

    def picture(s):
        """The map pair, and a photo of the place when there's a free-licence one."""
        px, py = maps.pin_pos(s['lat'], s['lon'])
        pts = [[round(o['lat'], 4), round(o['lon'], 4), o['name'], o['slug'], station_maps.colour_of(o),
                (mw_words(o['mw']) + ' now' if o['mw'] > 0 else 'not running now') if o['type'] == 'station' else f"{mw_words(o['mw'])}, {STAGE[o['stage']]}"]
               for m, o in nearby(s, cat, 60, 30)]
        data = esc(json.dumps({'lat': round(s['lat'], 4), 'lon': round(s['lon'], 4), 'name': s['name'], 'c': station_maps.colour_of(s), 'pts': pts}, ensure_ascii=False))
        html = (f'<div class="maps osm" data-map="{data}">{maps.close_up(s, cat, towns)}<div class="gb"><img src="/station/gb.svg" alt="" width="220" height="387" loading="lazy">'
                f'<i style="left:{px:.1f}%;top:{py:.1f}%;background:{station_maps.colour_of(s)}" title="{esc(s["name"])}"></i></div></div>'
                '<p class="mapnote">Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors. Tap a dot to see that site.</p>' + OSM_JS)
        ph = photos.get(s['slug']) or photos.get(s.get('reel_key', ''))
        if ph:
            shutil.copy(ph['path'], out_dir / s['slug'] / 'photo.jpg')
            html = (f'<figure class="photo"><img src="/station/{s["slug"]}/photo.jpg" alt="{esc(s["name"])}" loading="lazy" width="1100" height="733">'
                    f'<figcaption>{esc(ph["credit"])} (<a href="{esc(ph["page"])}">source</a>)</figcaption></figure>') + html
        return html, bool(ph)

    def nearby(s, pool, n, within=None):
        d = sorted(((miles(s['lat'], s['lon'], x['lat'], x['lon']), x) for x in pool if x['slug'] != s['slug']), key=lambda t: t[0])
        return [(m, x) for m, x in d if within is None or m <= within][:n]

    def link_list(rows, what):
        return '<ul class="list">' + ''.join(f'<li><a href="/station/{x["slug"]}/">{esc(x["name"])}</a>, {what(x)}, {distance(m)}</li>' for m, x in rows) + '</ul>'

    def proj_words(x):
        return f"{a_an(mw_words(x['mw']))} {mw_words(x['mw'])} {esc(x['tech'])}, {STAGE[x['stage']]}"

    def live_words(x):
        return f"{esc(x['kind'])}, {'making ' + mw_words(x['mw']) + ' now' if x['mw'] > 0 else 'not running now'}"

    for s in cat:
        (out_dir / s['slug']).mkdir(exist_ok=True)
        pic, has_photo = picture(s)
        area = nearest_area(s['lat'], s['lon'])
        rid = area['region']
        Area = area['name'][0].upper() + area['name'][1:]
        region_card = (f'<div class="card"><strong>The {esc(REGION[rid])} grid right now</strong>{mix_bar(now_mix[rid])}'
                       f'<p class="small" style="margin:.6rem 0 0"><a href="/area/{area["slug"]}/">Where {esc(area["name"])} gets its electricity</a></p></div>')
        cta = (f'<h2>Where does your electricity come from?</h2><div class="card">{postcode_form(area["districts"][0] + " 1AA")}</div>')
        near_live = nearby(s, live, 5)
        near_new = nearby(s, projects, 6, NEAR_KM)
        extra = station_facts.get(s['slug'], {})
        if s['type'] == 'station':
            on = s['mw'] > 0
            pct = 100 * s['mw'] / s['cap'] if s['cap'] else 0
            homes = homes_now(s['mw'], per_home)
            g = CARBON.get(s['fuel'], 0)
            tonnes = s['mw'] * g / 1000  # 1 MW for an hour is 1,000 kWh, so MW x g/kWh is kg an hour
            lead = (f"Yes: {mw_words(s['mw'])} at {stamp}, {pct:.0f}% of its full power." if on else
                    f"No: it isn't sending power to the grid at {stamp}. " + IDLE.get(s['fuel'], ''))
            trends, sheet = trend_sheet(s, hist, per_home, g)
            tiles = [
                ('Live now', mw_words(s['mw']) if on else 'Off', f'Updated {WHEN}', 'live' if on else 'off', trends.get('out')),
                ('Rank now', f"#{rank[s['slug']]}" if on else 'Not running', f"of {len(rank)} stations running" if on else '', '', trends.get('rank')),
                ('Homes it covers now', f"{homes:,.0f}" if on else '0', 'at average use, if kept up all year', '', trends.get('homes')),
                ('Full power', mw_words(s['cap']), s['kind'].capitalize(), ''),
                ('Carbon now', f"{tonnes:,.0f} t CO2/hour" if g else '0 t CO2/hour', f"{s['fuel'].capitalize()} at {g} g per kWh" if g else 'No carbon at the chimney', '', trends.get('co2')),
                ('Year commissioned', ', '.join(str(y) for y in s.get('years', [])) or 'Unknown', s.get('years_note', ''), ''),
                ('Expected closure', extra.get('closure', 'Unknown'), '', ''),
                ('Build cost', extra.get('cost', 'Unknown'), '', ''),
                ('Run by', s['company'] or 'Unknown', '', ''),
                ('Postcode area', f"{Area} ({area['code']})", REGION[rid], ''),
            ]
            note = ('Live output is the station\'s own plan for this half hour, as sent to the grid; updated every 30 minutes. '
                    'Year commissioned from the government\'s list of UK power stations (DUKES 5.11). Carbon uses standard factors per fuel.'
                    + (f' Closure: <a href="{esc(extra["url"])}">{esc(extra["source"])}</a>.' if extra.get('url') else ''))
            body = [f'<h1>Is {esc(s["name"])} running right now?</h1>', f'<p class="lead">{esc(lead)}</p>', gauges(pct, 100 * s['mw'] / grid_total if grid_total else 0, station_maps.colour_of(s), trends) + fact_cards(tiles, f'<p class="small">{note}</p>') + sheet, pic]
            served = sorted(supply.get(s['geo_name'], []), key=lambda x: -x[0]) if on else []
            if served:
                body.append(f'<h2>Where {esc(s["name"])}\'s power is most likely going</h2>'
                            '<p class="small">Darker = a bigger share of that area\'s electricity.</p>'
                            + maps.heat_svg(s, [(sh, a['ll'][0], a['ll'][1], a['name'][0].upper() + a['name'][1:], a['code']) for sh, a in served if a['ll']])
                            + more('Its share in each area', rows([(station_maps.colour_of(s), a['name'][0].upper() + a['name'][1:], f'/area/{a["slug"]}/', f'about {sh:.0f}%', 100 * sh / served[0][0]) for sh, a in served[:6]], 'ol')))
            body.append(region_card)
            body.append(cta)
            title = f"{s['name']}: is it running? Live output now"
            description = f"Is {s['name']} running? Live output, updated every 30 minutes, with its size, year commissioned, carbon now and where its power is most likely going."
            crumbs = [('Home', ''), ('Power stations', 'station/'), (s['name'], f"station/{s['slug']}/")]
        else:
            stage = s['stage']
            homes = s['homes']
            what = ' and '.join(f"{a_an(mw_words(p['mw']))} {mw_words(p['mw'])} {p['tech']}" for p in s['parts'][:3])
            where = 'off the coast' if s['county'].lower() == 'offshore' else f"in {s['county']}" if s['county'] else f"near {area['name']}"
            main = s['parts'][0]
            if s['curated']:
                lead = s['summary']
            else:
                lead = f"{s['name']} is {what} {where}." + {'opened': '', 'building': ' It\'s being built now.', 'approved': ' It has planning permission but isn\'t built yet.'}[stage]
            when = (f"{s['when']:%B %Y}" if stage == 'opened' and s.get('when') else main.get('first_power') or 'Unknown')
            size = f"{s['mw'] / 1000:.1f} GW" if s['mw'] >= 1000 else mw_words(s['mw'])
            tiles = [('Status', STAGE[stage].capitalize(), '', 'live' if stage == 'opened' else ''),
                     ('Full power', size, ' and '.join(p['tech'] for p in s['parts'][:3]).capitalize(), ''),
                     ('Switched on' if stage == 'opened' else 'Expected to make power', when, '', ''),
                     ('Homes it could power', (f"about {homes / 1e6:.0f} million" if homes >= 1e6 else f"{homes:,.0f}") if homes >= 500 else 'Unknown', 'at average use, over a year' if homes >= 500 else '', ''),
                     ('Build cost', main.get('cost') or 'Unknown', '', ''),
                     ('Planning permission', f"{main['granted']:%B %Y}" if main.get('granted') else 'Unknown', main.get('authority', ''), ''),
                     ('Building started', f"{main['started']:%B %Y}" if main.get('started') else ('Not yet' if stage == 'approved' else 'Unknown'), '', '')]
            if 'wind' in main['tech']:
                tiles.append(('Turbines', f"{main['turbines']}" if main.get('turbines') else 'Unknown', f"{float(main['height']):.0f} m tall" if (main.get('height') or '').replace('.', '', 1).isdigit() else '', ''))
            if 'solar' in main['tech'] and (main.get('area_sqm') or '').replace('.', '', 1).replace(',', '').isdigit():
                ha = float(main['area_sqm'].replace(',', '')) / 10000
                tiles.append(('Land', f"{ha:,.0f} hectares", f"about {ha / 0.714:,.0f} football pitches", ''))
            tiles += [('Developer', main.get('operator') or 'Unknown', '', ''), ('Postcode area', f"{Area} ({area['code']})", REGION[rid], '')]
            note = (f'Source: <a href="{esc(s["url"])}">{esc(s["source"])}</a>' + (f'; cost: <a href="{esc(main["cost_url"])}">{esc(main["cost_source"])}</a>' if main.get('cost_url') else '') + '.'
                    if s['curated'] else 'From the government\'s renewable energy planning database, updated monthly. Homes figures use how often each kind of site actually runs over a year.')
            body = [f'<h1>{esc(s["name"])}</h1>', f'<p class="lead">{esc(lead)}</p>', fact_cards(tiles, f'<p class="small">{note}</p>'), pic]
            body.append(region_card)
            body.append(cta)
            title = project_title(s['name'], s['mw'], stage, s['county']) if not s['curated'] else f"{s['name']}: what's planned and when"
            description = (f"{s['name']} {where}: {what}, {STAGE[stage]}. Size, planning, when it makes power, homes it could power, and a map."
                           if not s['curated'] else f"{s['name']}: size, stage, cost and when it could make power, with a map and what's powering the grid around it now.")
            crumbs = [('Home', ''), ('Future energy', 'future/'), (s['name'], f"station/{s['slug']}/")]
        near_row = lambda m, x: (station_maps.colour_of(x), x['name'], f'/station/{x["slug"]}/', distance(m).removesuffix(' away'))
        if near_live:
            body.append('<h2>Power stations nearby</h2>' + rows([near_row(m, x) for m, x in near_live[:3]]))
        if near_new:
            body.append('<h2>New projects nearby</h2>' + rows([near_row(m, x) for m, x in near_new[:3]]))
        rest = (link_list(near_live[3:], live_words) if near_live[3:] else '') + (link_list(near_new[3:], proj_words) if near_new[3:] else '')
        if rest:
            body.append(more('More nearby', rest))
        path = f"station/{s['slug']}/"
        html = page(title, description, path, '\n'.join(body), crumbs, modified, icons)
        if has_photo:  # shares of this page show the station, not the site's general picture
            html = html.replace(f'content="{places.SITE}share.png"', f'content="{places.SITE}station/{s["slug"]}/photo.jpg"')
        (out_dir / s['slug'] / 'index.html').write_text(html, encoding='utf8')
        paths.append(path)

    # every station ranked by what it's making right now
    running = [s for s in live if s['mw'] > 0]
    top = running[0]['mw'] if running else 1
    table = ''.join(f'<tr data-f="{s["fuel"]}"{' class="far"' if i > 10 else ''}><td class="rk">{i}</td><td><i class="dot" style="background:{station_maps.colour_of(s)}" title="{esc(FUEL[s["fuel"]])}"></i><a href="/station/{s["slug"]}/">{esc(rank_name(s))}</a>'
                   f'<div class="rbar"><i style="width:{100 * s["mw"] / top:.1f}%;background:{station_maps.colour_of(s)}"></i></div></td>'
                   f'<td class="n">{s["mw"]:,.0f}</td><td class="n">{100 * s["mw"] / s["cap"]:.0f}%</td><td class="n">{100 * s["mw"] / grid_total:.1f}%</td></tr>' for i, s in enumerate(running, 1))
    rank_of = {x['slug']: i for i, x in enumerate(running, 1)}
    fuel_rank, fuel_n = {}, collections.Counter(x['fuel'] for x in running)
    for x in running:
        fuel_rank[x['slug']] = sum(1 for y in running if y['fuel'] == x['fuel'] and y['mw'] > x['mw']) + 1
    allpts = [[round(x['lat'], 4), round(x['lon'], 4), x['name'], x['slug'], station_maps.colour_of(x), round(max(x['mw'], 0)), 0 if x['slug'] in rank_of else 1, x['fuel'],
               f"<b>Ranked {ordinal(rank_of[x['slug']])} of {len(running)} running, {ordinal(fuel_rank[x['slug']])} of {fuel_n[x['fuel']]} {'wind farms' if x['fuel'] == 'wind' else FUEL[x['fuel']] + ' stations'}</b><br>"
               f"{x['mw']:,.0f} MW now, {100 * x['mw'] / x['cap']:.0f}% of full power" if x['slug'] in rank_of else f"Not running now ({x['cap']:,.0f} MW when full)"]
              for x in live]
    allmap = (f'<div id="allmap" class="allmap" data-top="{top:.0f}" data-map="{esc(json.dumps(allpts, ensure_ascii=False))}"><p>Loading the map&hellip;</p></div>'
              '<p class="mapnote">Bigger dot = more power right now. Faded = not running. Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>')
    idle = ', '.join(f'<a href="/station/{s["slug"]}/">{esc(s["name"])}</a>' for s in sorted((x for x in live if x['mw'] <= 0), key=lambda x: -x['cap']))
    fuel_mw = collections.Counter()
    for x in running:
        fuel_mw[x['fuel']] += x['mw']
    lead_fuel, lead_mw = fuel_mw.most_common(1)[0] if fuel_mw else ('wind', 0)
    made = sum(x['mw'] for x in running)
    index = (f'<h1>Britain\'s power stations, live</h1>'
             + headline(gw(made), f'made by big power stations right now. Updated {esc(stamp.split(" on ")[0])}',
                        [(f'{len(running)}', f'of {len(live)} stations running'),
                         (esc(rank_name(running[0])) if running else '-', 'biggest right now', f'/station/{running[0]["slug"]}/' if running else ''),
                         (f'{100 * lead_mw / made:.0f}%' if made else '-', f'from {esc(FUEL[lead_fuel])}')])
             + '<div class="rankwrap"><i id="fsent"></i>' + filter_buttons(running) + allmap +
             f'<table class="rank" id="rank"><thead><tr><th>#</th><th>Station</th><th class="n">MW now</th><th class="n">% full</th><th class="n">% of GB</th></tr></thead><tbody data-top="10">{table}</tbody></table><button type="button" class="showall" id="showall">Show all <span>{len(running)}</span></button></div>'
             + FILTER_JS + ALL_MAP_JS +
             f'<details class="more"><summary>Not running right now</summary><p class="small">{idle}</p></details>'
             + more('About this list', f'<p>Stations that sell power straight to the national grid, {MIN_MW} MW and up. Rooftop solar and small local sites don\'t show here.</p>')
             + f'<div class="card">{postcode_form("Leeds")}</div>')
    (out_dir / 'index.html').write_text(page("Britain's power stations ranked live: which are running now? | Where's My Energy From?",
                                             "Every big power station and wind farm in Great Britain ranked by live output, updated every 30 minutes: nuclear, wind, gas, biomass and hydro.",
                                             'station/', index, [('Home', ''), ('Power stations', 'station/')], modified, icons), encoding='utf8')

    # future energy: everything being built or approved
    fut = site / 'future'
    fut.mkdir(exist_ok=True)
    groups = collections.defaultdict(lambda: collections.Counter())
    for p in projects:
        if p['stage'] in ('building', 'approved', 'planned'):
            for part in p['parts']:
                groups[p['stage'] if p['stage'] != 'planned' else 'approved'][part['tech']] += part['mw']
    def total_line(stage):
        c = groups[stage]
        top = sorted(c.items(), key=lambda x: -x[1])
        return ', '.join(f"{gw(v)} of {t.replace('farm', 'farms').replace('station', 'stations').replace('battery', 'batteries').replace('plant', 'plants').replace('scheme', 'schemes').replace('site', 'sites')}" for t, v in top if v >= 50)
    building = [p for p in projects if p['stage'] == 'building']
    big = sorted((p for p in projects if p['stage'] in ('building', 'approved', 'planned')), key=lambda p: -p['mw'])[:15]
    coming = [p for p in projects if p['stage'] in ('building', 'approved', 'planned')]
    kinds = ('wind', 'solar', 'battery', 'nuclear', 'other')
    knames = {'wind': 'Wind', 'solar': 'Solar', 'battery': 'Battery', 'nuclear': 'Nuclear', 'other': 'Other'}
    by_size = sorted(coming, key=lambda p: -p['mw'])
    krank, kseen = {}, collections.Counter()
    for i, p in enumerate(by_size, 1):
        kseen[project_kind(p)] += 1
        krank[p['slug']] = (i, kseen[project_kind(p)])
    kcount = collections.Counter(project_kind(p) for p in coming)
    kword = {'wind': 'wind projects', 'solar': 'solar projects', 'battery': 'batteries', 'nuclear': 'nuclear projects', 'other': 'other projects'}
    futpts = [[round(p['lat'], 4), round(p['lon'], 4), p['name'], p['slug'], station_maps.colour_of(p), round(p['mw']), 0 if p['stage'] == 'building' else 1, project_kind(p),
               f"<b>{ordinal(krank[p['slug']][0])} biggest of {len(coming)}, {ordinal(krank[p['slug']][1])} of {kcount[project_kind(p)]} {kword[project_kind(p)]}</b><br>{esc(mw_words(p['mw']))}, {STAGE[p['stage']]}"]
              for p in by_size]
    try:  # the cables, lines and substations being built: extra, so the page still publishes without them
        import futuregrid
        grid = futuregrid.load()
        grid_pages = futuregrid.build_pages(grid, site, projects, modified, icons)
        grid_map, grid_button, grid_list = futuregrid.map_data(grid['lines'], grid['substations']), futuregrid.button(grid), futuregrid.section(grid)
        grid_note = futuregrid.MAPNOTE + ' '
    except Exception as e:
        print('future grid skipped:', repr(e))
        grid_pages, grid_map, grid_button, grid_list, grid_note = [], '', '', '', ''
    grid_attr = f' data-grid="{grid_map}"' if grid_map else ''
    futmap = (f'<div id="allmap" class="allmap" data-top="{by_size[0]["mw"] if by_size else 1:.0f}" data-map="{esc(json.dumps(futpts, ensure_ascii=False))}"{grid_attr}><p>Loading the map&hellip;</p></div>'
              '<p class="mapnote">Bigger dot = bigger project. Solid = being built, faded = approved or planned. ' + grid_note + 'Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>')
    def build_years(p):  # how long a project like this usually takes to build, in years
        t = p['tech']
        return 1 if 'solar' in t else 1.5 if 'battery' in t else 3.5 if 'offshore' in t else 2
    def due(p):
        st = p['parts'][0]['started']
        return st + dt.timedelta(days=365 * build_years(p))
    today = dt.date.today()
    next_on = sorted((p for p in coming if p['stage'] == 'building' and p['parts'][0].get('started')
                      and (due(p) - today).days > -365), key=due)[:15]  # due more than a year ago = probably stalled, or the record is out of date
    by_region = collections.defaultdict(list)
    for p in projects:
        by_region[nearest_area(p['lat'], p['lon'])['region']].append(p)
    order = {'building': 0, 'planned': 1, 'approved': 2, 'opened': 3}
    regions = ''.join(f'<section><h2>{esc(REGION[r])}</h2><ul class="list">'
                      + ''.join(f'<li data-f="{project_kind(p)}"><a href="/station/{p["slug"]}/">{esc(p["name"])}</a> <span class="small">{mw_words(p["mw"])}, {STAGE[p["stage"]]}</span></li>'
                                for p in sorted(by_region[r], key=lambda p: (order[p['stage']], -p['mw'])))
                      + '</ul></section>' for r in sorted(by_region, key=lambda r: REGION[r]))
    built_mw, waiting_mw = sum(groups['building'].values()), sum(groups['approved'].values())
    body = (f'<h1>Britain\'s future energy: what\'s being built</h1>'
            + headline(gw(built_mw), 'of new power being built in Britain right now',
                       [(gw(waiting_mw), 'more approved or planned'),
                        (f'{sum(1 for p in coming if p["stage"] == "building"):,}', 'projects being built'),
                        ((f'{len(grid["lines"])} + {len(grid["substations"])}', 'new cables and substations', '#grid') if grid_map else ('-', 'new cables and substations'))])
            + '<div class="rankwrap"><i id="fsent"></i>' + filter_buttons(coming, project_kind, kinds, knames, what='project', extra=grid_button) + futmap +
            '<div class="fl" id="flist"><section><h2>Likely next to switch on</h2><ol class="rows" data-top="5">'
            + ''.join(row(station_maps.colour_of(p), p['name'], f'/station/{p["slug"]}/', 'due now' if due(p) <= today else format(due(p), 'around %b %Y'),
                          attrs=f' data-f="{project_kind(p)}"' + (' class="far"' if i >= 5 else '')) for i, p in enumerate(next_on)) + '</ol></section>'
            '<section><h2>The biggest projects</h2><ol class="rows" data-top="5">'
            + ''.join(row(station_maps.colour_of(p), p['name'], f'/station/{p["slug"]}/', gw(p['mw']), 100 * p['mw'] / by_size[0]['mw'],
                          f' data-f="{project_kind(p)}"' + (' class="far"' if i >= 5 else '')) for i, p in enumerate(by_size[:10])) + '</ol></section>' + grid_list
            + more('Every project, by region', regions) + '</div></div>' + FILTER_JS + ALL_MAP_JS +
            more('About these figures', f'<p>Large-scale wind, solar, hydro, tidal and biomass sites from {PROJECT_MIN_DEFAULT} MW and batteries from {PROJECT_MIN["battery"]} MW, from the government\'s renewable energy planning database (updated monthly), '
                 'plus new nuclear. Approvals more than five years old are left out, as many of those never get built. Sites switched on in the last two years are listed too. "Likely next" is our estimate, from when building started.</p>')
            + f'<div class="card">{postcode_form("Leeds")}</div>'
            '<p>Who\'ll use all this power? <a href="/data-centres/">See the data centres being planned</a>.</p>')
    (fut / 'index.html').write_text(page("Future energy in Britain: every wind, solar and nuclear project being built | Where's My Energy From?",
                                         "Every big wind farm, solar farm, battery and nuclear station being built or approved in Great Britain, plus the new cables, power lines and substations.",
                                         'future/', body, [('Home', ''), ('Future energy', 'future/')], modified, icons), encoding='utf8')
    global SHOWCASE
    try:
        SHOWCASE = showcase(maps, live, running, top, coming, next_on, due, today, stamp)
    except Exception as e:  # the home page still builds without it
        print('showcase failed:', e)
    return ['station/', 'future/'] + grid_pages + paths


CARBON = {'gas': 394, 'biomass': 120}  # g CO2 per kWh, the standard factors behind Britain's grid carbon figures; nuclear, wind and hydro emit none when running
IDLE = {'gas': 'Gas stations switch on when wind and solar can\'t cover demand, so they often sit idle.', 'hydro': 'Hydro stations run in bursts, mostly when demand peaks.',
        'wind': 'It may be too calm, or the farm is being held back.', 'nuclear': 'Reactors go offline for refuelling and repairs.'}


def rank_name(s):
    """Short enough for one line on a phone: 'Drax', 'Walney Offshore', 'Seagreen'."""
    n = re.sub(r'\s+(Power Station|Wind Farm|Offshore Wind Farm|CHP)$', '', s['name'])
    return re.sub(r'\s+Offshore$', '', n) if len(n) > 18 else n


ICONS = {  # small line drawings for the filter buttons, so they read at a glance and stay narrow
    'all': '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
    'nuclear': '<circle cx="12" cy="12" r="1.8" fill="currentColor"/><ellipse cx="12" cy="12" rx="10" ry="4"/><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(120 12 12)"/>',
    'wind': '<path d="M12 9.5 11.2 22h1.6zM8 22h8M12 9 14.6 2.2M12 9 4.9 10.4M12 9l4.7 5.6"/><circle cx="12" cy="9" r="1.3" fill="currentColor"/>',
    'gas': '<path d="M12 22c4.4 0 7-2.8 7-6.6 0-4.4-4-6.6-4.6-11.4C11 6.4 9.6 9.2 9.8 11.8 8.6 11 8 9.8 8 8.6 6 10.4 5 12.8 5 15.4 5 19.2 7.6 22 12 22z"/>',
    'biomass': '<path d="M5 19C5 10 11 4 20 4c0 9-6 15-15 15zM5 19l8-8"/>',
    'hydro': '<path d="M12 2.5S5 10.5 5 15a7 7 0 0 0 14 0c0-4.5-7-12.5-7-12.5z"/>',
    'solar': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/>',
    'battery': '<rect x="3" y="7" width="16" height="10" rx="2"/><path d="M21 10.5v3M6.5 10v4M9.5 10v4M12.5 10v4"/>',
    'other': '<path d="M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/>',
}


def filter_buttons(items, kind=lambda s: s['fuel'], order=('nuclear', 'wind', 'gas', 'biomass', 'hydro'), names=None, size=lambda s: s['mw'], what='station', extra=''):
    """All / Nuclear / Wind ... : an icon, the name and the GW of each kind. Two rows of three on a phone; one row of icons once it floats."""
    mw = collections.Counter()
    for s in items:
        mw[kind(s)] += size(s)
    names = names or {f: FUEL[f].capitalize() for f in order}
    def btn(f, label, total):
        colour = 'currentColor' if f == 'all' else station_maps.COLOUR.get(f, station_maps.COLOUR['other'])
        return (f'<button type="button" data-f="{f}" title="{label}" aria-pressed="{"true" if f == "all" else "false"}">'
                f'<svg viewBox="0 0 24 24" aria-hidden="true" style="color:{colour}">{ICONS[f]}</svg><b>{label}</b><span>{gw(total)}</span></button>')
    return (f'<div class="filters" role="group" aria-label="Show one kind of {what}">' + btn('all', 'All', sum(mw.values()))
            + ''.join(btn(f, names[f], mw[f]) for f in order if mw[f]) + extra + '</div>')


def project_kind(p):
    t = p['tech']
    return 'solar' if 'solar' in t else 'wind' if 'wind' in t else 'battery' if 'battery' in t else 'nuclear' if 'nuclear' in t or 'reactor' in t else 'other'


FILTER_JS = """<script>
(function () {
  var t = document.getElementById('rank') || document.getElementById('flist'), bs = document.querySelectorAll('.filters button'), all = document.getElementById('showall');
  if (all) all.addEventListener('click', function () { document.querySelector('#rank tbody').classList.add('open'); all.hidden = true; });
  function show(f) {
    document.querySelectorAll('#rank tbody tr, .fl li[data-f]').forEach(function (r) { r.hidden = !(f === 'all' || r.dataset.f === f); });
    // a short list shows its first few that match; the rest wait behind "Show all"
    document.querySelectorAll('[data-top]:not(.allmap)').forEach(function (l) {
      var i = 0; [].forEach.call(l.children, function (r) { if (r.hidden) return; i++; r.classList.toggle('far', i > +l.dataset.top); var k = r.querySelector('.rk'); if (k) k.textContent = i; });
      if (all && l.parentNode.id === 'rank') { all.hidden = i <= +l.dataset.top || l.classList.contains('open'); all.querySelector('span').textContent = i; }
    });
    document.querySelectorAll('.fl details').forEach(function (d) { var any = d.querySelector('li[data-f]:not([hidden])'); d.hidden = !any; if (any && f === 'grid') d.open = true; });
    document.querySelectorAll('.fl section').forEach(function (g) { g.hidden = !g.querySelector('li[data-f]:not([hidden])'); });
    bs.forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.f === f); });
    window.wmeFuel = f; document.dispatchEvent(new CustomEvent('wme-fuel'));
    try { history.replaceState(null, '', f === 'all' ? location.pathname : '#' + f); } catch (e) {}
  }
  var bar = document.querySelector('.filters'), sent = document.getElementById('fsent');
  // the bar floats with position: fixed, and a placeholder keeps its full height in the page, so shrinking it never moves the page (that jittered)
  var wrap = bar && bar.closest('.rankwrap'), hold = document.createElement('div'), ticking = false;
  if (bar && sent && wrap) {
    bar.parentNode.insertBefore(hold, bar);
    var place = function () {
      ticking = false;
      var want = sent.getBoundingClientRect().top < 0 && wrap.getBoundingClientRect().bottom > 90;
      if (want !== bar.classList.contains('stuck')) {
        hold.style.height = want ? bar.offsetHeight + 'px' : '0';
        bar.classList.toggle('stuck', want);
        document.dispatchEvent(new CustomEvent('wme-stuck'));
      }
      if (want) { var r = hold.getBoundingClientRect(); bar.style.left = r.left + 'px'; bar.style.width = r.width + 'px'; }
      else { bar.style.left = bar.style.width = ''; }
    };
    var ask = function () { if (!ticking) { ticking = true; requestAnimationFrame(place); } };
    addEventListener('scroll', ask, { passive: true }); addEventListener('resize', ask); place();
  }
  bs.forEach(function (b) { b.addEventListener('click', function () { var stuck = bar.classList.contains('stuck'); show(b.dataset.f); if (stuck) t.scrollIntoView(); }); });
  document.querySelectorAll('[data-go]').forEach(function (a) { a.addEventListener('click', function (e) { e.preventDefault(); show(a.dataset.go); bar.scrollIntoView(); }); });
  var h = location.hash.slice(1); if (h && document.querySelector('.filters button[data-f="' + h + '"]')) show(h);
  // one coloured pill glides to the button you pick, instead of the colour jumping
  if (bar) {
    var pill = document.createElement('i'); pill.className = 'fpill'; bar.insertBefore(pill, bar.firstChild); bar.classList.add('glide');
    var move = function (now) {
      var b = bar.querySelector('button[aria-pressed=true]'); if (!b) { pill.style.opacity = 0; return; }
      if (now) { pill.style.transition = 'none'; }
      pill.style.opacity = 1; pill.style.left = b.offsetLeft + 'px'; pill.style.top = b.offsetTop + 'px';
      pill.style.width = b.offsetWidth + 'px'; pill.style.height = b.offsetHeight + 'px';
      if (now) { void pill.offsetWidth; pill.style.transition = ''; }
    };
    document.addEventListener('wme-fuel', function () { move(false); });
    addEventListener('resize', function () { move(true); }); document.addEventListener('wme-stuck', function () { requestAnimationFrame(function () { move(true); }); });  // the bar changed shape, so the pill moves with it
    move(true);
  }
})();
</script>"""


def gauges(pct, share, colour, trends=None):
    """Two big rings: how hard the station is running, and how much of Britain's electricity it makes right now. With trends, each opens its 12-month chart."""
    trends = trends or {}
    def ring(v, big, label, key):
        c = 2 * 3.14159 * 42
        tag = (f'<button type="button" class="gauge trend" data-trend="{key}" aria-haspopup="dialog">' if trends.get(key) else '<div class="gauge">')
        return (f'{tag}<svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="42" class="track"/>'
                f'<circle cx="50" cy="50" r="42" class="val" stroke="{colour}" stroke-dasharray="{c * min(v, 100) / 100:.1f} {c:.1f}" transform="rotate(-90 50 50)"/>'
                f'<text x="50" y="50" text-anchor="middle" dominant-baseline="central" class="gt">{big}</text></svg>'
                f'<p><strong>{esc(label)}</strong></p>' + ('<em>12-month trend &rsaquo;</em></button>' if trends.get(key) else '</div>'))
    return ('<div class="gauges">' + ring(pct, f'{pct:.0f}%', 'of full power', 'pct')
            + ring(share, f'{share:.1f}%' if share < 10 else f'{share:.0f}%', "of Britain's electricity", 'share') + '</div>')


WHEEL_JS = """
/* every map stays still until it's tapped or clicked, so scrolling the page never gets caught by a map (Max, 23 Dec).
   Locked: no drag, no pinch, no wheel, so the page scrolls straight past. Tap or click it to use it; touch or click outside, or leave it, to lock it again. */
function wmeWheel(map, el) {
  var touch = matchMedia('(hover: none)').matches;
  var tip = document.createElement('div'); tip.className = 'wheeltip'; tip.textContent = touch ? 'Tap the map to move it' : 'Click the map, then scroll to zoom'; el.appendChild(tip);
  var t, on = false;
  function hint() { if (on) return; tip.classList.add('on'); clearTimeout(t); t = setTimeout(function () { tip.classList.remove('on'); }, 1400); }
  function set(v) {
    on = v; ['dragging', 'touchZoom', 'scrollWheelZoom', 'doubleClickZoom'].forEach(function (h) { if (map[h]) map[h][v ? 'enable' : 'disable'](); });
    el.classList.toggle('locked', !v); if (v) tip.classList.remove('on');
  }
  set(false);
  map.on('click focus', function () { set(true); });
  el.addEventListener('mouseleave', function () { if (!touch) set(false); });
  document.addEventListener('touchstart', function (e) { if (on && !el.contains(e.target)) set(false); }, { passive: true });
  document.addEventListener('mousedown', function (e) { if (on && !el.contains(e.target)) set(false); });
  el.addEventListener('wheel', hint, { passive: true });
  el.addEventListener('touchmove', function (e) { if (e.touches.length === 1) hint(); }, { passive: true });
}
"""


OSM_JS = """<script>
""" + WHEEL_JS + """
(function () {
  var box = document.querySelector('.osm'); if (!box || !('IntersectionObserver' in window)) return;
  function load() {
    var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/vendor/leaflet/leaflet.css'; document.head.appendChild(css);
    var js = document.createElement('script'); js.src = '/vendor/leaflet/leaflet.js'; js.onload = draw; document.head.appendChild(js);
  }
  function draw() {
    var d = JSON.parse(box.dataset.map), el = document.createElement('div');
    el.className = 'leaf'; box.innerHTML = ''; box.appendChild(el);
    var map = L.map(el, { scrollWheelZoom: false, tap: true }).setView([d.lat, d.lon], 10);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map);
    wmeWheel(map, el);
    d.pts.forEach(function (p) {
      L.circleMarker([p[0], p[1]], { radius: 7, color: '#fff', weight: 2, fillColor: p[4], fillOpacity: .95 }).addTo(map)
        .bindPopup('<a href="' + (p[3].charAt(0) == '/' ? p[3] : '/station/' + p[3] + '/') + '"><b>' + p[2].replace(/</g, '&lt;') + '</b></a><br>' + p[5]);  // a slug, or a whole path
    });
    if (d.lines) { var way = L.polyline(d.lines, { color: d.c, weight: 4 }).addTo(map); map.fitBounds(way.getBounds(), { padding: [20, 20] }); return; }  // a pipe: its route, and no pin
    var pin = L.divIcon({ className: 'pinicon', iconSize: [30, 40], iconAnchor: [15, 40],
      html: '<svg viewBox="0 0 30 40" width="30" height="40"><path d="M15 39C10 29 1 24 1 14a14 14 0 1 1 28 0c0 10-9 15-14 25z" fill="' + d.c + '" stroke="#fff" stroke-width="2.5"/><circle cx="15" cy="14" r="5" fill="#fff"/></svg>' });
    L.marker([d.lat, d.lon], { icon: pin, zIndexOffset: 1000 }).addTo(map).bindPopup('<b>' + d.name.replace(/</g, '&lt;') + '</b>');
  }
  var io = new IntersectionObserver(function (e) { if (e[0].isIntersecting) { io.disconnect(); load(); } }, { rootMargin: '300px' });
  io.observe(box);
})();
</script>"""


ALL_MAP_JS = """<script>""" + WHEEL_JS + """
(function () {
  var box = document.getElementById('allmap'); if (!box || !('IntersectionObserver' in window)) return;
  function load() {
    var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/vendor/leaflet/leaflet.css'; document.head.appendChild(css);
    var js = document.createElement('script'); js.src = '/vendor/leaflet/leaflet.js'; js.onload = draw; document.head.appendChild(js);
  }
  function draw() {
    var d = JSON.parse(box.dataset.map), el = document.createElement('div'), dots = []; d.top = +box.dataset.top || 1;
    el.className = 'leaf big'; box.innerHTML = ''; box.appendChild(el);
    var map = L.map(el, { scrollWheelZoom: false, tap: true, zoomSnap: .5 }).fitBounds([[50.0, -6.2], [58.7, 1.8]]);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map);
    wmeWheel(map, el);
    var g = box.dataset.grid ? JSON.parse(box.dataset.grid) : null, all = [];
    if (g) {  // new cables, lines and substations: under the dots, dashed until they're being built
      var pop = function (name, page, text) { return (page ? '<a href="' + page + '"><b>' : '<b>') + name.replace(/</g, '&lt;') + (page ? '</b></a><br>' : '</b><br>') + text; };
      g.lines.forEach(function (l) {
        var m = L.polyline(l[0], { color: g.c, weight: 3.5, opacity: l[3] ? .95 : .7, dashArray: l[3] ? null : '7 7' });
        var wide = L.polyline(l[0], { color: g.c, weight: 18, opacity: 0 });  // easier to tap than a thin line
        [m, wide].forEach(function (x) { x.bindPopup(pop(l[1], l[2], l[4])); x.fuel = 'grid'; dots.push(x); x.addTo(map); });
        all = all.concat(l[0]);
      });
      g.subs.forEach(function (s) {
        var m = L.marker([s[0], s[1]], { title: s[2], icon: L.divIcon({ className: 'subicon', iconSize: [13, 13], html: '<i style="background:' + (s[4] ? g.c : '#fff') + ';border-color:' + (s[4] ? '#fff' : g.c) + '"></i>' }) });
        m.bindPopup(pop(s[2], s[3], s[5])); m.fuel = 'grid'; dots.push(m); m.addTo(map);
      });
      if (box.dataset.fit) map.fitBounds(all, { padding: [24, 24] });
    }
    d.forEach(function (p) {  // lat, lon, name, slug, colour, MW for the dot size, faded?, kind, pop-up line (already escaped)
      var on = !p[6], m = L.circleMarker([p[0], p[1]], { radius: p[5] > 0 ? 4 + 14 * Math.sqrt(p[5] / d.top) : 4, color: on ? '#fff' : p[4], weight: on ? 1.5 : 2,
        fillColor: p[4], fillOpacity: on ? .9 : .2 }).bindPopup((p[3] ? '<a href="' + (p[3].charAt(0) == '/' ? p[3] : '/station/' + p[3] + '/') + '"><b>' : '<b>') + p[2].replace(/</g, '&lt;') + (p[3] ? '</b></a><br>' : '</b><br>') + p[8]);
      m.fuel = p[7]; dots.push(m); m.addTo(map); if (on) m.bringToFront();
    });
    function fuel() { var f = window.wmeFuel || 'all'; dots.forEach(function (m) { var show = f === 'all' || m.fuel === f; if (show && !map.hasLayer(m)) m.addTo(map); if (!show && map.hasLayer(m)) map.removeLayer(m); }); }
    document.addEventListener('wme-fuel', fuel); fuel();
  }
  var io = new IntersectionObserver(function (e) { if (e[0].isIntersecting) { io.disconnect(); load(); } }, { rootMargin: '300px' });
  io.observe(box);
})();
</script>"""


SHOWCASE = ''
WHEN = ''  # when the live station figures were taken: a time today, or the full day if older
SHOWCASE_CSS = '''<style>
  .showcase { display: grid; gap: 12px; margin-top: 1.2rem; }
  @media (min-width: 760px) { .showcase { grid-template-columns: 1fr 1fr; } }
  .sc { display: flex; flex-direction: column; gap: .5rem; background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 1.1rem 1.2rem; color: var(--ink); text-decoration: none; position: relative; cursor: pointer; }
  .sc h2 { font-size: clamp(1.25rem, 4.2vw, 1.55rem); margin: 0; }
  .scbody { display: grid; grid-template-columns: 38% 1fr; gap: 14px; align-items: center; }
  .scmap svg { width: 100%; height: auto; display: block; } .gbland { fill: var(--line); stroke: none; }
  .sclist { list-style: none; margin: 0; padding: 0; display: grid; gap: .45rem; font-size: .95rem; }
  .sclist li { display: flex; align-items: center; gap: .45rem; min-width: 0; } .sclist i, .chips i { flex: none; width: .6em; height: .6em; border-radius: 50%; display: inline-block; }
  .sclist a { color: inherit; text-decoration: none; font-weight: 600; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sclist b { font-weight: 600; color: var(--muted); font-size: .88rem; white-space: nowrap; }
  .chips { display: flex; flex-direction: column; gap: .45rem; margin: 0; font-size: .88rem; font-weight: 600; } .chips span { display: flex; align-items: center; gap: .35rem; }
  .sc .eyebrow.small { margin: 0 0 .3rem; }
  .scgo { display: block; margin-top: auto; text-align: center; color: var(--go-ink) !important; background: var(--go); border-radius: 10px; padding: .8rem 1.1rem; font-weight: 700; text-decoration: none; }
  .scgo::after { content: ''; position: absolute; inset: 0; border-radius: 14px; }
  .sclist a { position: relative; z-index: 1; }
</style>'''


def showcase(maps, live, running, top, coming, next_on, due, today, stamp):
    """Two cards for the home page, under the search: every big power station running now, and what's being built."""
    live_map = maps.gb_dots([(x['lat'], x['lon'], station_maps.colour_of(x), 1.6 + 7 * math.sqrt(max(x['mw'], 0) / top), .9 if x['mw'] > 0 else .25) for x in live],
                            'Map of Britain with a dot for each big power station')
    rows = ''.join(f'<li><i style="background:{station_maps.colour_of(x)}"></i><a href="/station/{x["slug"]}/">{esc(rank_name(x))}</a><b>{x["mw"]:,.0f} MW</b></li>' for x in running[:5])
    big = max((p['mw'] for p in coming), default=1)
    fut_map = maps.gb_dots([(p['lat'], p['lon'], station_maps.colour_of(p), 1.2 + 7 * math.sqrt(p['mw'] / big), .9 if p['stage'] == 'building' else .3) for p in coming],
                           'Map of Britain with a dot for each new energy project')
    building = [p for p in coming if p['stage'] == 'building']
    gw_by = collections.Counter()
    for p in building:
        gw_by[project_kind(p)] += p['mw']
    names = {'wind': 'wind', 'solar': 'solar', 'battery': 'batteries', 'nuclear': 'nuclear', 'other': 'other'}
    chips = ''.join(f'<span><i style="background:{station_maps.COLOUR.get(k, station_maps.COLOUR["other"])}"></i>{gw(v)} {names[k]}</span>' for k, v in gw_by.most_common() if v >= 100)
    soon = ''.join(f'<li><i style="background:{station_maps.colour_of(p)}"></i><a href="/station/{p["slug"]}/">{esc(p["short"])}</a>'
                   f'<b>{"due now" if due(p) <= today else format(due(p), "%b %Y")}</b></li>' for p in next_on[:3])
    return f"""<section class="showcase" aria-label="Power stations and future energy">
  <div class="sc">
    <p class="eyebrow">Power stations, live<span> &middot; updated {esc(WHEN)}</span></p>
    <h2>{len(running)} big stations making {gw(sum(x["mw"] for x in running))} right now</h2>
    <div class="scbody"><div class="scmap">{live_map}</div><ol class="sclist">{rows}</ol></div>
    <a class="scgo" href="/station/">See every station, live &rarr;</a>
  </div>
  <div class="sc">
    <p class="eyebrow">Future energy</p>
    <h2>{gw(sum(gw_by.values()))} being built right now</h2>
    <div class="scbody"><div class="scmap">{fut_map}</div><p class="chips">{chips}</p></div><p class="eyebrow small">Likely next to switch on</p><ol class="sclist">{soon}</ol>
    <p class="note">Faded dots aren't being built yet.</p>
    <a class="scgo" href="/future/">See what's being built &rarr;</a>
  </div>
</section>""" + SHOWCASE_CSS


def headline(big, sub, stats):
    """The top of an explore page: one big number, one line under it, and three short facts (value, label, optional link)."""
    cells = ''.join((f'<a href="{s[2]}"' + (f' data-go="{s[2][1:]}"' if s[2].startswith('#') else '') + '>' if len(s) > 2 and s[2] else '<div>') + f'<b>{s[0]}</b><span>{s[1]}</span>' + ('</a>' if len(s) > 2 and s[2] else '</div>') for s in stats)
    return f'<div class="stat"><p class="big">{big}</p><p class="sub">{sub}</p><div class="stats">{cells}</div></div>'


def fact_cards(tiles, about=''):
    """The four most useful cards, and the rest behind a tap. Cards we have no answer for go last, still shown as Unknown."""
    tiles = sorted(tiles, key=lambda t: t[1] == 'Unknown')
    rest = (tile_grid(tiles[4:]) if tiles[4:] else '') + about
    return tile_grid(tiles[:4]) + (more('More facts', rest) if rest else '')


def tile_grid(tiles):
    """Fact cards. A card with a trend key is a button that opens its 12-month chart."""
    def one(k, v, sub, cls, trend=None):
        inner = f'<span>{esc(k)}</span><b>{esc(v)}</b>' + (f'<small>{esc(sub)}</small>' if sub else '')
        if trend:
            return f'<button type="button" class="tile {cls} trend" data-trend="{trend}" aria-haspopup="dialog">{inner}<em title="12-month trend"><svg viewBox="0 0 24 24" aria-label="12-month trend"><path d="M4 5v14h16M7 15l4-5 3 3 5-7"/></svg></em></button>'
        return f'<div class="tile {cls}">{inner}</div>'
    return '<div class="tiles">' + ''.join(one(*t) for t in tiles) + '</div>'


def load_history(live):
    """Weekly average output for the last 52 weeks per station (data/unit_history.json, from tools/fetch_history.py), and each week's rank."""
    try:
        h = json.loads((D / 'unit_history.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None
    weeks, units = h['weeks'], h['units']
    series = {}
    for s in live:
        rows = [units[u] for u in s.get('units', []) if u in units]
        if rows:
            series[s['slug']] = [min(sum(r[i] for r in rows), s['cap']) for i in range(len(weeks))]
    ranks = {k: [None] * len(weeks) for k in series}
    for i in range(len(weeks)):
        order = sorted((k for k in series if series[k][i] > 0), key=lambda k: -series[k][i])
        for n, k in enumerate(order):
            ranks[k][i] = n + 1
    return {'weeks': [dt.date.fromisoformat(w) for w in weeks], 'out': series, 'rank': ranks, 'gb': h.get('gb') or []}


def line_chart(weeks, vals, colour, fmt, label, invert=False):
    """A 12-month line with a dashed, labelled average, month names along the bottom. invert puts the smallest number at the top (for ranks)."""
    W, H, L, R, T, B = 340, 180, 52, 8, 14, 24
    pts = [(i, v) for i, v in enumerate(vals) if v is not None]
    if len(pts) < 2:
        return ''
    lo, hi = min(v for _, v in pts), max(v for _, v in pts)
    if invert:
        lo, hi = 1, max(hi, 2)
    else:
        lo = 0
        hi = hi or 1
    pad = (hi - lo) * .12 or 1
    top = hi + pad
    x = lambda i: L + (W - L - R) * i / (len(vals) - 1)
    y = (lambda v: T + (H - T - B) * (v - lo) / (top - lo)) if invert else (lambda v: H - B - (H - T - B) * (v - lo) / (top - lo))
    line = ' '.join(f'{x(i):.1f},{y(v):.1f}' for i, v in pts)
    base = T if invert else H - B
    area = f'M{x(pts[0][0]):.1f},{base} L' + ' L'.join(f'{x(i):.1f},{y(v):.1f}' for i, v in pts) + f' L{x(pts[-1][0]):.1f},{base}Z'
    avg = sum(v for _, v in pts) / len(pts)
    ticks = ''.join(f'<text x="{x(i):.1f}" y="{H - 6}" text-anchor="middle">{w:%b}</text>' for i, w in enumerate(weeks)
                    if (i == 0 or weeks[i - 1].month != w.month) and w.month % 3 == 1 and 0 < i < len(weeks) - 2)
    ya = y(avg)
    return (f'<svg class="tchart" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)}">'
            f'<path d="{area}" fill="{colour}" opacity=".14"/><polyline points="{line}" fill="none" stroke="{colour}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<line x1="{L}" x2="{W - R}" y1="{ya:.1f}" y2="{ya:.1f}" class="avg"/>'
            f'<text x="{W - R}" y="{ya - 5:.1f}" text-anchor="end" class="avgl">Average {esc(fmt(avg))}</text>'
            f'<line x1="{L}" x2="{W - R}" y1="{H - B}" y2="{H - B}" class="axis"/>{ticks}'
            f'<text x="{L - 6}" y="{y(hi) + 3:.1f}" text-anchor="end">{esc(fmt(hi))}</text><text x="{L - 6}" y="{y(lo) + 3:.1f}" text-anchor="end">{esc(fmt(lo))}</text></svg>')


def trend_sheet(s, hist, per_home, g):
    """The 12-month charts behind the live fact cards, in one pop-up sheet. Returns ({card: key}, html)."""
    if not hist or s['slug'] not in hist['out']:
        return {}, ''
    weeks, mw, rk = hist['weeks'], hist['out'][s['slug']], hist['rank'][s['slug']]
    if not any(mw):
        return {}, ''
    colour = station_maps.colour_of(s)
    span = f"{weeks[0]:%B %Y} to {(weeks[-1] + dt.timedelta(days=6)):%B %Y}"
    busiest, quietest = max(range(len(mw)), key=lambda i: mw[i]), min(range(len(mw)), key=lambda i: mw[i])
    wk = lambda i: f"week of {weeks[i].day} {weeks[i]:%B}"
    off = sum(1 for v in mw if v == 0)
    charts = {
        'out': ('Output, week by week', line_chart(weeks, mw, colour, lambda v: f'{v / 1000:.1f} GW' if v >= 1000 else f'{v:,.0f} MW', f'{s["short"]} average output each week'),
                f"Busiest: {wk(busiest)}, averaging {mw_words(mw[busiest])}. Quietest: {wk(quietest)}, {mw_words(mw[quietest]) if mw[quietest] else 'off'}."
                + (f" It was off for {off} of the {len(mw)} weeks." if off else '')),
        'rank': ('Rank among Britain\'s big stations, week by week', line_chart(weeks, rk, colour, lambda v: f'#{v:.0f}', f'{s["short"]} rank each week', invert=True),
                 f"Its best week ranked #{min(r for r in rk if r)}. Weeks it didn't run aren't ranked." if any(rk) else ''),
        'homes': ('Homes its output would cover, week by week', line_chart(weeks, [homes_now(v, per_home) for v in mw], colour, lambda v: f'{v:,.0f}', f'{s["short"]} homes covered each week'),
                  'At average home use, if that week\'s output were kept up all year.'),
    }
    charts['pct'] = ('How hard it ran, % of full power, week by week', line_chart(weeks, [100 * v / s['cap'] for v in mw], colour, lambda v: f'{v:.0f}%', f'{s["short"]} % of full power each week'),
                     f"Across the year it ran at {100 * sum(mw) / len(mw) / s['cap']:.0f}% of its full power on average.")
    gb = hist['gb']
    if len(gb) == len(mw) and any(gb):
        share = [100 * v / t if t else None for v, t in zip(mw, gb)]
        charts['share'] = ("Its share of Britain's electricity, week by week", line_chart(weeks, share, colour, lambda v: f'{v:.1f}%' if v < 10 else f'{v:.0f}%', f'{s["short"]} share of Britain each week'),
                           f"About {100 * sum(mw) / sum(t for t in gb if t):.1f}% of all the electricity on Britain's grid over the year.")
    if g:
        charts['co2'] = ('Carbon, tonnes an hour, week by week', line_chart(weeks, [v * g / 1000 for v in mw], '#c0563f', lambda v: f'{v:,.0f} t', f'{s["short"]} carbon each week'),
                         f"About {sum(mw) * g / 1000 * 168 / 1e6:,.1f} million tonnes of CO2 over the year, at {g} g per kWh." if sum(mw) * g / 1000 * 168 >= 1e6 else
                         f"About {sum(mw) * g / 1000 * 168:,.0f} tonnes of CO2 over the year, at {g} g per kWh.")
    keys = {k: k for k, (_, c, _) in charts.items() if c}
    panes = ''.join(f'<section data-pane="{k}" hidden><h2>{esc(t)}</h2>{c}<p class="small">{esc(note)}</p></section>' for k, (t, c, note) in charts.items() if c)
    return keys, (f'<dialog class="tsheet" id="tsheet"><button type="button" class="tclose" aria-label="Close">&times;</button>'
                  f'<p class="eyebrow">{esc(s["name"])} &middot; {esc(span)}</p>{panes}'
                  f'<p class="small">Weekly averages of what the station actually sent to the grid, from the grid\'s settlement data. Dashed line: the 12-month average.</p></dialog>' + TREND_JS)


TREND_JS = """<script>
(function () {
  var d = document.getElementById('tsheet'); if (!d || !d.showModal) return;
  document.querySelectorAll('.tile.trend, .gauge.trend').forEach(function (b) {
    b.addEventListener('click', function () {
      d.querySelectorAll('[data-pane]').forEach(function (p) { p.hidden = p.dataset.pane !== b.dataset.trend; });
      d.showModal();
    });
  });
  d.querySelector('.tclose').addEventListener('click', function () { d.close(); });
  d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
})();
</script>"""


def distance(m):
    return 'under a mile away' if m < 1 else '1 mile away' if round(m) == 1 else f'{m:.0f} miles away'


def load_photos():
    """Free-licence photos from Wikimedia Commons: the station pages' own (social/photos/stations, fetched by tools/fetch_photos.py
    on GitHub, keyed by page address) and the journey Reel's (social/photos/reel, keyed st:<map name>)."""
    out = {}
    for folder, name in ((HERE / 'social' / 'photos' / 'reel', 'reel.json'), (HERE / 'social' / 'photos' / 'stations', 'stations.json')):
        f = folder / name
        if f.exists():
            for k, v in json.loads(f.read_text(encoding='utf8')).items():
                if (folder / v['file']).exists():
                    out[k] = {**v, 'path': folder / v['file']}
    return out


def gw(mw):
    return f'{mw / 1000:.1f} GW' if mw >= 1000 else f'{mw:,.0f} MW'


def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def page(title, description, path, body, crumbs, modified, icons):
    html = places.page(title, description, path, body, crumbs, modified, icons)
    # count views of these pages apart from the area pages, so the numbers dashboard shows them on their own lines
    html = html.replace('data-page="area"', f'data-page="{"future" if path.startswith("future") else "station"}"', 1)
    return html.replace('</style>', station_maps.STYLE + PAGE_CSS + '</style>', 1)


PAGE_CSS = """  .filters { display: grid !important; grid-template-columns: repeat(3, 1fr); gap: 6px !important; z-index: 1001; background: var(--bg); padding: 6px 0; margin: .6rem 0 !important; }
  .filters.stuck { position: fixed; top: 0; margin: 0 !important; grid-template-columns: repeat(6, 1fr); box-shadow: 0 6px 10px -8px rgba(0,0,0,.35); }
  .filters.stuck button { display: flex !important; justify-content: center; padding: 8px 0 !important; } .filters.stuck button b, .filters.stuck button span { display: none; }
  .filters.stuck button[data-f=all] svg { display: none; } .filters.stuck button[data-f=all] b { display: block; align-self: center; }
  .filters .gridbtn { grid-column: 1 / -1; } .filters.stuck .gridbtn { grid-column: auto; } .filters.stuck:has(.gridbtn) { grid-template-columns: repeat(7, 1fr); }
  .subicon { background: none; border: 0; } .subicon i { display: block; box-sizing: border-box; width: 13px; height: 13px; border: 2px solid; }
  table.rank { scroll-margin-top: 60px; }
  .filters button { display: grid !important; grid-template-columns: auto 1fr; grid-template-rows: auto auto; column-gap: 6px; align-items: center; text-align: left;
    padding: 6px 8px !important; border-radius: 12px !important; font-size: .88rem !important; min-width: 0; line-height: 1.15; }
  .filters button svg { grid-row: 1 / 3; width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .filters button b { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .filters button span { font-size: .76rem !important; white-space: nowrap; }
  .filters button[aria-pressed=true] svg { color: inherit !important; }
  .filters.glide { position: relative; } .filters.glide.stuck { position: fixed; }
  .filters .fpill { position: absolute; z-index: 0; border-radius: 12px; background: var(--brand); pointer-events: none; transition: left .32s cubic-bezier(.3,1.3,.5,1), top .32s cubic-bezier(.3,1.3,.5,1), width .32s, height .32s; }
  .filters.glide button { position: relative; z-index: 1; transition: color .2s; } .filters.glide button[aria-pressed=true] { background: transparent !important; border-color: transparent !important; }
  @media (prefers-reduced-motion: reduce) { .filters .fpill { transition: none; } }
  .allmap { height: 460px; margin: .4rem 0 .2rem; } .allmap > p { padding: 1rem; color: var(--muted); } .leaf.big { height: 100%; }
  @media (max-width: 600px) { .allmap { height: 380px; } }
  .leaf { position: relative; } .wheeltip { position: absolute; inset: 0; z-index: 1000; display: flex; align-items: center; justify-content: center; background: rgba(0,0,0,.45);
    color: #fff; font-weight: 700; pointer-events: none; opacity: 0; transition: opacity .2s; } .wheeltip.on { opacity: 1; }
  table.rank td:nth-child(2) { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 0; width: 100%; }
  table.rank .dot { display: inline-block; width: .6em; height: .6em; border-radius: 50%; margin-right: .4em; vertical-align: .05em; }
  table.rank td { vertical-align: middle !important; } table.rank .rbar { margin-left: 1em; }
  table.rank th.n { white-space: nowrap; }
  .leaf { height: 340px; border-radius: 14px; border: 1px solid var(--line); z-index: 0; } .pinicon { background: none; border: 0; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr)); gap: 8px; margin: 1rem 0 .4rem; }
  .tile { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 10px 12px; min-width: 0; }
  .tile span { display: block; font-size: .78rem; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
  .tile b { display: block; font-size: 1.2rem; line-height: 1.25; margin-top: .15rem; overflow-wrap: anywhere; }
  .tile small { display: block; font-size: .82rem; color: var(--muted); line-height: 1.3; margin-top: .15rem; }
  .tile.live { border-color: var(--brand); } .tile.live b::before { content: ''; display: inline-block; width: .55em; height: .55em; border-radius: 50%; background: #2fbf71; margin-right: .35em; vertical-align: .12em; animation: pulse 1.6s infinite; }
  .tile.off b { color: var(--muted); }
  button.gauge.trend { font: inherit; color: inherit; cursor: pointer; width: 100%; transition: transform .15s, border-color .15s; } button.gauge.trend:hover { border-color: var(--brand); } button.gauge.trend:active { transform: scale(.97); }
  .gauge.trend em { display: block; font-style: normal; font-size: .76rem; font-weight: 700; color: var(--brand); margin-top: .35rem; }
  button.tile.trend { font: inherit; color: inherit; text-align: left; cursor: pointer; display: block; width: 100%; transition: transform .15s, border-color .15s; }
  button.tile.trend:hover { border-color: var(--brand); } button.tile.trend:active { transform: scale(.97); }
  .tile.trend { position: relative; padding-right: 32px; } .tile.trend em { position: absolute; top: 8px; right: 9px; line-height: 0; } .tile.trend em svg { width: 19px; height: 19px; fill: none; stroke: var(--brand); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .showall { display: block; width: 100%; margin: .8rem 0 0; font: inherit; font-weight: 700; padding: 11px; border-radius: 999px; border: 1px solid var(--line); background: var(--panel); color: var(--brand); cursor: pointer; } .showall[hidden] { display: none; }
  .tsheet { border: 0; border-radius: 18px; padding: 1.1rem 1.1rem 1rem; width: min(560px, 94vw); background: var(--bg); color: var(--ink); box-shadow: 0 20px 50px rgba(0,0,0,.35); }
  .tsheet::backdrop { background: rgba(0,0,0,.45); }
  .tsheet h2 { margin: .2rem 0 .5rem; font-size: 1.15rem; } .tsheet .eyebrow { margin: 0 2rem 0 0; font-size: .78rem; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
  .tclose { position: absolute; top: .5rem; right: .6rem; font: inherit; font-size: 1.6rem; line-height: 1; background: none; border: 0; color: var(--muted); cursor: pointer; padding: .2rem .45rem; }
  .tchart { width: 100%; height: auto; display: block; } .tchart text { font-size: 10px; fill: var(--muted); } .tchart .avg { stroke: var(--muted); stroke-dasharray: 4 4; stroke-width: 1.2; }
  .tchart .avgl { font-weight: 700; fill: var(--ink); paint-order: stroke; stroke: var(--bg); stroke-width: 4px; stroke-linejoin: round; } .tchart .axis { stroke: var(--line); }
  @media (prefers-reduced-motion: no-preference) { .tsheet[open] { animation: sheetup .28s cubic-bezier(.2,.9,.3,1.1); } @keyframes sheetup { from { opacity: 0; transform: translateY(24px) scale(.97); } } }
  @keyframes pulse { 50% { opacity: .35; } }
  table.rank { width: 100%; border-collapse: collapse; font-size: .95rem; } table.rank th { text-align: left; font-size: .8rem; color: var(--muted); font-weight: 600; padding: 4px; }
  table.rank td { padding: 6px 4px; border-top: 1px solid var(--line); vertical-align: top; } table.rank .n { text-align: right; white-space: nowrap; }
  .rbar { height: 6px; background: var(--line); border-radius: 3px; margin-top: 4px; overflow: hidden; } .rbar i { display: block; height: 100%; }
  .filters { display: flex; flex-wrap: wrap; gap: 6px; margin: 1rem 0; } .filters button { font: inherit; font-weight: 700; font-size: .95rem; border: 1px solid var(--line); background: var(--panel); color: var(--ink); border-radius: 999px; padding: 7px 14px; cursor: pointer; } .filters button span { font-weight: 400; color: var(--muted); font-size: .82rem; } .filters button[aria-pressed=true] { background: var(--brand); color: var(--on-brand); border-color: var(--brand); } .filters button[aria-pressed=true] span { color: inherit; opacity: .85; }
  .gauges { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 1rem 0 .2rem; }
  .gauge { position: relative; background: var(--panel); border: 1px solid var(--line); border-radius: 18px; padding: 14px 12px 12px; text-align: center; }
  .gauge svg { width: 70%; max-width: 150px; display: block; margin: 0 auto; } .gauge .track { fill: none; stroke: var(--line); stroke-width: 10; } .gauge .val { fill: none; stroke-width: 10; stroke-linecap: round; }
  .gauge .gt { font-size: 21px; font-weight: 800; letter-spacing: -.5px; fill: var(--ink); }
  .gauge p { margin: .5rem 0 0; font-size: .95rem; line-height: 1.3; } .gauge p span { color: var(--muted); font-size: .85rem; }
  .heat { width: 100%; display: block; margin: .6rem 0; border-radius: 14px; border: 1px solid var(--line); }
  dl.facts { display: grid; grid-template-columns: minmax(7rem, 35%) 1fr; gap: .2rem 1rem; margin: 0; } dl.facts dt { color: var(--muted); } dl.facts dd { margin: 0; font-weight: 600; }
"""
