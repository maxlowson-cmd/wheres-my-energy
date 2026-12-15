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
        s = found.setdefault(key, {'raw': raw, 'lat': lat, 'lon': lon, 'cap': 0, 'mw': 0, 'fuels': collections.Counter(), 'company': collections.Counter(), 'pumped': False})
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
            t['cap'] += s['cap']; t['mw'] = min(t['mw'] + s['mw'], t['cap'])
            continue
        if s['cap'] < MIN_MW:
            continue
        sl = unique(slug(title), used)
        by_title[title] = row = {'type': 'station', 'name': title, 'short': name, 'geo_name': model_tidy(s['raw']), 'slug': sl, 'lat': s['lat'], 'lon': s['lon'],
                    'cap': s['cap'], 'mw': min(s['mw'], s['cap']), 'fuel': fuel, 'reel_key': 'st:' + model_tidy(s['raw']).replace(' Energy', '').replace(' Power Station', ''), 'kind': kind(fuel, s['pumped'], s['raw']),
                    'company': clean_company(s['company'].most_common(1)[0][0])}
        out.append(row)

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
        out.append({'type': 'project', 'name': title, 'short': clean, 'link_name': g['name'], 'slug': sl, 'lat': g['lat'], 'lon': g['lon'], 'mw': g['mw'], 'stage': g['stage'],
                    'when': g.get('when'), 'tech': g['tech'], 'county': g['county'], 'parts': g['parts'], 'curated': g.get('curated', False),
                    'summary': g.get('summary'), 'source': g.get('source'), 'url': g.get('url'), 'homes': g.get('homes') or sum(x.get('homes', 0) for x in g['parts'])})
    return out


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
    projects = [s for s in cat if s['type'] == 'project']
    out_dir = site / 'station'
    out_dir.mkdir(exist_ok=True)
    paths = []
    maps = station_maps.Maps()
    (out_dir / 'gb.svg').write_text(maps.gb_svg(), encoding='utf8')
    towns = [(a['name'][0].upper() + a['name'][1:], *a['ll']) for a in area_list if not a['name'].startswith('the ') and 'London' not in a['name'][1:]]
    photos = load_photos()

    def picture(s):
        """The map pair, and a photo of the place when there's a free-licence one."""
        px, py = maps.pin_pos(s['lat'], s['lon'])
        html = (f'<div class="maps">{maps.close_up(s, cat, towns)}<div class="gb"><img src="/station/gb.svg" alt="" width="220" height="387" loading="lazy">'
                f'<i style="left:{px:.1f}%;top:{py:.1f}%;background:{station_maps.colour_of(s)}" title="{esc(s["name"])}"></i></div></div>'
                '<p class="mapnote">High-voltage lines &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors. Tap a dot to open that site.</p>')
        ph = photos.get(s['slug']) or photos.get(s.get('reel_key', ''))
        if ph:
            shutil.copy(ph['path'], out_dir / s['slug'] / 'photo.jpg')
            html = (f'<figure class="photo"><img src="/station/{s["slug"]}/photo.jpg" alt="{esc(s["name"])}" loading="lazy" width="1100" height="733">'
                    f'<figcaption>{esc(ph["credit"])} (<a href="{esc(ph["page"])}">source</a>). The photo shows the site, which may have changed since.</figcaption></figure>') + html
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
                       f'<p class="small" style="margin:.6rem 0 0">What\'s powering homes in the region around {esc(s["short"])} at {esc(stamp)}: {esc(mix_words(now_mix[rid]))}.</p></div>')
        cta = (f'<h2>Where does your electricity come from?</h2><div class="card">{postcode_form(area["districts"][0] + " 1AA")}'
               f'<p class="small" style="margin:.6rem 0 0">Type your postcode to see the power stations most likely supplying you right now, on a map, with where your gas came from and the cleanest time to run the washing.</p></div>')
        near_live = nearby(s, live, 5)
        near_new = nearby(s, projects, 6, NEAR_KM)
        if s['type'] == 'station':
            on = s['mw'] > 0
            pct = 100 * s['mw'] / s['cap'] if s['cap'] else 0
            homes = homes_now(s['mw'], per_home)
            if on:
                lead = (f"Yes. At {stamp}, {s['name']} is making about {mw_words(s['mw'])} of electricity, {pct:.0f}% of its {mw_words(s['cap'])} capacity. "
                        f"Kept up all year, that much power would cover about {homes:,.0f} homes.")
            else:
                why = {'gas': 'Gas stations switch on when wind and solar can\'t cover demand, so they often sit idle.',
                       'hydro': 'Hydro stations run in bursts, mostly when demand peaks.', 'wind': 'It may be too calm, or the farm is being held back.',
                       'nuclear': 'Reactors go offline for refuelling and repairs.'}.get(s['fuel'], '')
                lead = f"Not at {stamp}. {s['name']} ({mw_words(s['cap'])}) isn't sending power to the grid right now. {why}"
            facts_rows = [('What it is', f"{a_an(mw_words(s['cap']))} {mw_words(s['cap'])} {s['kind']}"), ('Postcode area', f"{Area} ({area['code']}), {REGION[rid]}")]
            if s['company']:
                facts_rows.append(('Run by', s['company']))
            if on and grid_total:
                facts_rows.append(('Share of Britain\'s power now', f"{100 * s['mw'] / grid_total:.1f}%" + ((', the biggest station running' if rank[s['slug']] == 1 else f", the {ordinal(rank[s['slug']])} biggest station running") if rank.get(s['slug'], 99) <= 30 else '')))
            body = [f'<h1>Is {esc(s["name"])} running right now?</h1>', f'<p class="lead">{esc(lead)}</p>', pic,
                    '<div class="card"><dl class="facts">' + ''.join(f'<dt>{esc(k)}</dt><dd>{esc(v)}</dd>' for k, v in facts_rows) + '</dl>'
                    '<p class="small" style="margin:.6rem 0 0">Output is the station\'s own plan for this half hour, as sent to the grid. This page updates every 30 minutes.</p></div>']
            served = sorted(supply.get(s['geo_name'], []), key=lambda x: -x[0])[:6] if on else []
            if served:
                body.append(f'<h2>Where {esc(s["name"])}\'s power is most likely going</h2>'
                            '<p>Electricity mixes once it\'s on the grid, so nobody can trace it exactly. In our best estimate right now, it makes the biggest share of the power in these areas:</p><ol class="list">'
                            + ''.join(f'<li><a href="/area/{a["slug"]}/">{esc(a["name"][0].upper() + a["name"][1:])}</a>: about {sh:.0f}% of the area\'s electricity</li>' for sh, a in served) + '</ol>')
            body.append(region_card)
            body.append(cta)
            title = f"{s['name']}: is it running? Live output now"
            description = f"Is {s['name']} running? Its live output, updated every 30 minutes, how big it is, and the areas most likely using its power right now."
            crumbs = [('Home', ''), ('Power stations', 'station/'), (s['name'], f"station/{s['slug']}/")]
        else:
            stage = s['stage']
            homes = s['homes']
            what = ' and '.join(f"{a_an(mw_words(p['mw']))} {mw_words(p['mw'])} {p['tech']}" for p in s['parts'][:3])
            where = 'off the coast' if s['county'].lower() == 'offshore' else f"in {s['county']}" if s['county'] else f"near {area['name']}"
            if s['curated']:
                lead = s['summary']
            elif stage == 'opened':
                lead = f"{s['name']} is {what} {where}, switched on in {s['when']:%B %Y}."
            elif stage == 'building':
                lead = f"{s['name']} is {what} being built {where}."
            else:
                lead = f"{s['name']} is {what} {where}. It has planning permission but isn't built yet."
            if homes >= 500 and not s['curated']:
                lead += f" Over a year it {'makes' if stage == 'opened' else 'could make'} enough electricity for about {places.homes_words(homes).split('about ')[1]}."
            facts_rows = [('Size', mw_words(s['mw']) if not s['curated'] else f"{s['mw'] / 1000:.1f} GW"), ('Stage', STAGE[stage].capitalize()), ('Postcode area', f"{Area} ({area['code']}), {REGION[rid]}")]
            if s['curated'] and homes:
                facts_rows.append(('Homes powered', f"about {homes / 1e6:.0f} million"))
            body = [f'<h1>{esc(s["name"])}</h1>', f'<p class="lead">{esc(lead)}</p>', pic,
                    '<div class="card"><dl class="facts">' + ''.join(f'<dt>{esc(k)}</dt><dd>{esc(v)}</dd>' for k, v in facts_rows) + '</dl>'
                    + (f'<p class="small" style="margin:.6rem 0 0">Source: <a href="{esc(s["url"])}">{esc(s["source"])}</a>.</p>' if s['curated'] else
                       '<p class="small" style="margin:.6rem 0 0">From the government\'s renewable energy planning database, updated monthly. Homes figures use how often each kind of site actually runs over a year.</p>')
                    + '</div>']
            body.append(f'<h2>The grid {esc(s["short"])} will feed</h2>' + region_card)
            body.append(cta)
            noun = s['tech'].split()[-1] if s['tech'] != 'battery' else 'battery'
            title = f"{s['name']}: size, status and homes powered" if not s['curated'] else f"{s['name']}: what's planned and when"
            description = (f"{s['name']} {where}: {what}, {STAGE[stage]}. How many homes it could power, and what's running on the grid there right now."
                           if not s['curated'] else f"{s['name']}: size, stage and when it could make power, plus what's powering the grid around it right now.")
            crumbs = [('Home', ''), ('Future energy', 'future/'), (s['name'], f"station/{s['slug']}/")]
        if near_new:
            body.append(f'<h2>Other new projects near {esc(s["short"])}</h2>' + link_list(near_new, proj_words))
        if near_live:
            body.append('<h2>Power stations nearby</h2>' + link_list(near_live, live_words))
        body.append(f'<p class="small"><a href="/area/{area["slug"]}/">Where {esc(area["name"])} gets its electricity</a> &middot; <a href="/station/">Every power station, live</a> &middot; <a href="/future/">Future energy in Britain</a></p>')
        path = f"station/{s['slug']}/"
        html = page(title, description, path, '\n'.join(body), crumbs, modified, icons)
        if has_photo:  # shares of this page show the station, not the site's general picture
            html = html.replace(f'content="{places.SITE}share.png"', f'content="{places.SITE}station/{s["slug"]}/photo.jpg"')
        (out_dir / s['slug'] / 'index.html').write_text(html, encoding='utf8')
        paths.append(path)

    # every running station, biggest output first
    by_fuel = collections.defaultdict(list)
    for s in live:
        by_fuel[s['fuel']].append(s)
    running = [s for s in live if s['mw'] > 0]
    sections = ''.join(f'<h2>{esc(FUEL[f].capitalize())}</h2><ul class="cols">'
                       + ''.join(f'<li><a href="/station/{s["slug"]}/">{esc(s["name"])}</a> <span class="small">{mw_words(s["mw"]) if s["mw"] > 0 else "off"}</span></li>' for s in by_fuel[f])
                       + '</ul>' for f in ('nuclear', 'wind', 'gas', 'biomass', 'hydro') if by_fuel[f])
    index = (f'<h1>Britain\'s power stations, live</h1>'
             f'<p class="lead">{len(running)} of these {len(live)} big stations are sending power to the grid at {esc(stamp)}. Pick one to see what it\'s making and where its power is most likely going.</p>'
             f'<div class="card">{postcode_form("SW9 8AA")}</div>{sections}'
             f'<p class="small">Stations that sell power straight to the national grid, {MIN_MW} MW and up. Rooftop solar and small local sites don\'t show here. <a href="/future/">See what\'s being built</a>.</p>')
    (out_dir / 'index.html').write_text(page("Britain's power stations live: which are running now? | Where's My Energy From?",
                                             "Every big power station and wind farm in Great Britain with its live output, updated every 30 minutes: nuclear, wind, gas, biomass and hydro.",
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
    by_region = collections.defaultdict(list)
    for p in projects:
        by_region[nearest_area(p['lat'], p['lon'])['region']].append(p)
    order = {'building': 0, 'planned': 1, 'approved': 2, 'opened': 3}
    regions = ''.join(f'<h2>{esc(REGION[r])}</h2><ul class="list">'
                      + ''.join(f'<li><a href="/station/{p["slug"]}/">{esc(p["name"])}</a> <span class="small">{mw_words(p["mw"])}, {STAGE[p["stage"]]}</span></li>'
                                for p in sorted(by_region[r], key=lambda p: (order[p['stage']], -p['mw'])))
                      + '</ul>' for r in sorted(by_region, key=lambda r: REGION[r]))
    body = (f'<h1>Britain\'s future energy: what\'s being built</h1>'
            f'<p class="lead">Being built right now: {esc(total_line("building"))}.</p>'
            f'<p>Approved or planned and waiting to be built: {esc(total_line("approved"))}.</p>'
            '<h2>The biggest projects</h2><ol class="list">'
            + ''.join(f'<li><a href="/station/{p["slug"]}/">{esc(p["name"])}</a>, {proj_words(p)}</li>' for p in big) + '</ol>'
            f'<div class="card">{postcode_form("SW9 8AA")}<p class="small" style="margin:.6rem 0 0">See what\'s powering your postcode today, and what\'s being built near you.</p></div>'
            + regions +
            f'<p class="small">Large-scale wind, solar, hydro, tidal and biomass sites from {PROJECT_MIN_DEFAULT} MW and batteries from {PROJECT_MIN["battery"]} MW, from the government\'s renewable energy planning database (updated monthly), '
            'plus new nuclear. Approvals more than five years old are left out, as many of those never get built. Sites switched on in the last two years are listed too.</p>')
    (fut / 'index.html').write_text(page("Future energy in Britain: every wind, solar and nuclear project being built | Where's My Energy From?",
                                         "Every big wind farm, solar farm, battery and nuclear power station being built or approved in Great Britain, by region, with size and homes powered.",
                                         'future/', body, [('Home', ''), ('Future energy', 'future/')], modified, icons), encoding='utf8')
    return ['station/', 'future/'] + paths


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
    return html.replace('</style>', station_maps.STYLE + '  dl.facts { display: grid; grid-template-columns: minmax(7rem, 35%) 1fr; gap: .2rem 1rem; margin: 0; } dl.facts dt { color: var(--muted); } dl.facts dd { margin: 0; font-weight: 600; }\n</style>', 1)
