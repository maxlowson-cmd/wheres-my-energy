"""A page for every postcode area ("Where does Leeds get its electricity from?"), written as plain HTML so search engines can read
the answer without running the app. Rebuilt with the site every 30 minutes. Called from build.py: places.build(snapshot, geo, lookup, site_dir)."""
import collections, csv, datetime as dt, heapq, html, json, math, pathlib, re, zoneinfo

HERE = pathlib.Path(__file__).resolve().parent
SITE = 'https://www.wheresmyenergyfrom.co.uk/'
LONDON = zoneinfo.ZoneInfo('Europe/London')
SLOT = 30 * 60

# postcode areas in Great Britain, by the name people know them by
AREAS = {
    'AB': 'Aberdeen', 'AL': 'St Albans', 'B': 'Birmingham', 'BA': 'Bath', 'BB': 'Blackburn', 'BD': 'Bradford', 'BH': 'Bournemouth', 'BL': 'Bolton',
    'BN': 'Brighton', 'BR': 'Bromley', 'BS': 'Bristol', 'CA': 'Carlisle', 'CB': 'Cambridge', 'CF': 'Cardiff', 'CH': 'Chester', 'CM': 'Chelmsford',
    'CO': 'Colchester', 'CR': 'Croydon', 'CT': 'Canterbury', 'CV': 'Coventry', 'CW': 'Crewe', 'DA': 'Dartford', 'DD': 'Dundee', 'DE': 'Derby',
    'DG': 'Dumfries and Galloway', 'DH': 'Durham', 'DL': 'Darlington', 'DN': 'Doncaster', 'DT': 'Dorchester', 'DY': 'Dudley', 'E': 'East London',
    'EC': 'the City of London', 'EH': 'Edinburgh', 'EN': 'Enfield', 'EX': 'Exeter', 'FK': 'Falkirk', 'FY': 'Blackpool', 'G': 'Glasgow',
    'GL': 'Gloucester', 'GU': 'Guildford', 'HA': 'Harrow', 'HD': 'Huddersfield', 'HG': 'Harrogate', 'HP': 'Hemel Hempstead', 'HR': 'Hereford',
    'HS': 'the Outer Hebrides', 'HU': 'Hull', 'HX': 'Halifax', 'IG': 'Ilford', 'IP': 'Ipswich', 'IV': 'Inverness', 'KA': 'Kilmarnock',
    'KT': 'Kingston upon Thames', 'KW': 'Caithness and Orkney', 'KY': 'Kirkcaldy', 'L': 'Liverpool', 'LA': 'Lancaster', 'LD': 'Llandrindod Wells',
    'LE': 'Leicester', 'LL': 'Llandudno', 'LN': 'Lincoln', 'LS': 'Leeds', 'LU': 'Luton', 'M': 'Manchester', 'ME': 'Medway', 'MK': 'Milton Keynes',
    'ML': 'Motherwell', 'N': 'North London', 'NE': 'Newcastle', 'NG': 'Nottingham', 'NN': 'Northampton', 'NP': 'Newport', 'NR': 'Norwich',
    'NW': 'North West London', 'OL': 'Oldham', 'OX': 'Oxford', 'PA': 'Paisley', 'PE': 'Peterborough', 'PH': 'Perth', 'PL': 'Plymouth',
    'PO': 'Portsmouth', 'PR': 'Preston', 'RG': 'Reading', 'RH': 'Redhill', 'RM': 'Romford', 'S': 'Sheffield', 'SA': 'Swansea',
    'SE': 'South East London', 'SG': 'Stevenage', 'SK': 'Stockport', 'SL': 'Slough', 'SM': 'Sutton', 'SN': 'Swindon', 'SO': 'Southampton',
    'SP': 'Salisbury', 'SR': 'Sunderland', 'SS': 'Southend-on-Sea', 'ST': 'Stoke-on-Trent', 'SW': 'South West London', 'SY': 'Shrewsbury',
    'TA': 'Taunton', 'TD': 'the Scottish Borders', 'TF': 'Telford', 'TN': 'Tonbridge', 'TQ': 'Torquay', 'TR': 'Truro', 'TS': 'Teesside',
    'TW': 'Twickenham', 'UB': 'Uxbridge and Southall', 'W': 'West London', 'WA': 'Warrington', 'WC': 'the West End of London', 'WD': 'Watford',
    'WF': 'Wakefield', 'WN': 'Wigan', 'WR': 'Worcester', 'WS': 'Walsall', 'WV': 'Wolverhampton', 'YO': 'York', 'ZE': 'Shetland'}
REGION = {1: 'North Scotland', 2: 'South Scotland', 3: 'North West England', 4: 'North East England', 5: 'Yorkshire', 6: 'North Wales & Merseyside',
          7: 'South Wales', 8: 'West Midlands', 9: 'East Midlands', 10: 'East of England', 11: 'South West England', 12: 'South England', 13: 'London',
          14: 'South East England'}
FUEL = {'gas': 'gas', 'wind': 'wind', 'nuclear': 'nuclear', 'imports': 'imports', 'biomass': 'biomass', 'solar': 'solar', 'hydro': 'hydro', 'coal': 'coal', 'other': 'other sources'}
COLOUR = {'gas': '#c8553d', 'wind': '#2f7fb5', 'nuclear': '#6a4fa3', 'imports': '#b0719a', 'biomass': '#6f8f3a', 'solar': '#d9a21b', 'hydro': '#2aa198', 'coal': '#2f2d2b', 'other': '#8d8577'}
RENEW = ('wind', 'solar', 'hydro', 'biomass')
TECH = {'Wind Onshore': 'onshore wind farm', 'Wind Offshore': 'offshore wind farm', 'Solar Photovoltaics': 'solar farm', 'Battery': 'battery',
        'Pumped Storage Hydroelectricity': 'pumped hydro station', 'Large Hydro': 'hydro station', 'Small Hydro': 'hydro scheme',
        'Biomass (dedicated)': 'biomass plant', 'Anaerobic Digestion': 'biogas plant', 'Tidal Stream': 'tidal power site', 'Shoreline Wave': 'wave power site'}
NEAR_KM = 25
esc = html.escape


def slug(name):
    return re.sub(r'[^a-z0-9]+', '-', name.lower().removeprefix('the ')).strip('-')


def bng_to_ll(E, N):
    """British National Grid to approximate lat/lon, close enough to measure a few kilometres."""
    a, b, F0, lat0, lon0, N0, E0 = 6377563.396, 6356256.909, 0.9996012717, math.radians(49), math.radians(-2), -100000, 400000
    e2 = 1 - b * b / (a * a); n = (a - b) / (a + b)
    lat, M = lat0, 0
    while True:
        lat = (N - N0 - M) / (a * F0) + lat
        Ma = (1 + n + 5 / 4 * n ** 2 + 5 / 4 * n ** 3) * (lat - lat0)
        Mb = (3 * n + 3 * n ** 2 + 21 / 8 * n ** 3) * math.sin(lat - lat0) * math.cos(lat + lat0)
        Mc = (15 / 8 * n ** 2 + 15 / 8 * n ** 3) * math.sin(2 * (lat - lat0)) * math.cos(2 * (lat + lat0))
        Md = 35 / 24 * n ** 3 * math.sin(3 * (lat - lat0)) * math.cos(3 * (lat + lat0))
        M = b * F0 * (Ma - Mb + Mc - Md)
        if abs(N - N0 - M) < 0.01:
            break
    s, c, t = math.sin(lat), math.cos(lat), math.tan(lat)
    nu = a * F0 / math.sqrt(1 - e2 * s * s); rho = a * F0 * (1 - e2) / (1 - e2 * s * s) ** 1.5; eta2 = nu / rho - 1
    d = E - E0
    VII = t / (2 * rho * nu); VIII = t / (24 * rho * nu ** 3) * (5 + 3 * t * t + eta2 - 9 * t * t * eta2)
    X = 1 / (c * nu); XI = 1 / (c * 6 * nu ** 3) * (nu / rho + 2 * t * t)
    return math.degrees(lat - VII * d * d + VIII * d ** 4), math.degrees(lon0 + X * d - XI * d ** 3)


def miles(lat1, lon1, lat2, lon2):
    p = math.radians
    h = math.sin(p(lat2 - lat1) / 2) ** 2 + math.cos(p(lat1)) * math.cos(p(lat2)) * math.sin(p(lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


class Grid:
    """The same likely-sources model as the page: each fuel's share of the region is split between its stations by MW / km², along the real lines."""
    def __init__(self, geo):
        g = geo
        self.nodes = [(g['nodes'][i], g['nodes'][i + 1]) for i in range(0, len(g['nodes']), 2)]
        self.adj = [[] for _ in self.nodes]
        for a, b, L, _ in g['edges']:
            self.adj[a].append((b, L)); self.adj[b].append((a, L))
        self.stations = []
        for name, short, f, fuel, mw, x, y in g['stations']:
            node, gap = self.nearest((x, y))
            self.stations.append({'name': name, 'f': f, 'mw': mw, 'node': node, 'gap': gap})

    def nearest(self, p):
        best = min(range(len(self.nodes)), key=lambda i: math.hypot(p[0] - self.nodes[i][0], p[1] - self.nodes[i][1]))
        return best, math.hypot(p[0] - self.nodes[best][0], p[1] - self.nodes[best][1])

    def likely(self, p, mix):
        start, gap0 = self.nearest(p)
        dist = [math.inf] * len(self.nodes); dist[start] = 0
        heap = [(0, start)]
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist[u]:
                continue
            for v, L in self.adj[u]:
                if d + L < dist[v]:
                    dist[v] = d + L; heapq.heappush(heap, (d + L, v))
        rows = []
        for s in self.stations:
            if s['gap'] <= 200 and math.isfinite(dist[s['node']]):
                k = dist[s['node']] + s['gap'] + gap0
                rows.append({**s, 'km': k, 'score': s['mw'] / max(k, 15) ** 2})
        total = collections.Counter()
        for s in rows:
            total[s['f']] += s['score']
        for s in rows:
            s['share'] = mix.get(s['f'], 0) * s['score'] / total[s['f']] if total[s['f']] else 0  # a fuel whose stations all score 0 (no MW listed) shares nothing
        merged = {}  # several cables to one country share a name ("France by cable"): one line, their shares added, the nearest distance
        for s in rows:
            m = merged.setdefault(s['name'], {**s, 'share': 0})
            m['share'] += s['share']
            m['km'] = min(m['km'], s['km'])
        return sorted(merged.values(), key=lambda s: -s['share'])


def projects(facts):
    """Large-scale renewable and battery projects: being built, approved, or switched on in the last two years."""
    seen, today = {}, dt.date.today()
    lf, per_home = facts['homes']['load_factors'], facts['homes']['kwh_per_home']
    for r in csv.DictReader(open(HERE / 'data' / 'repd.csv', encoding='latin-1')):
        status, tech = (r.get('Development Status (short)') or '').strip(), r.get('Technology Type') or ''
        if r.get('Country') == 'Northern Ireland' or tech not in TECH:
            continue
        try:
            mw = float((r.get('Installed Capacity (MWelec)') or '0').replace(',', ''))
            lat, lon = bng_to_ll(float(r['X-coordinate']), float(r['Y-coordinate']))
        except (ValueError, KeyError):
            continue
        if mw < 1:
            continue
        if status == 'Operational':
            try:
                when = dt.datetime.strptime((r.get('Operational') or '')[:10], '%d/%m/%Y').date()
            except ValueError:
                continue
            if (today - when).days > 730:
                continue
            stage = 'opened'
        elif status == 'Under Construction':
            stage, when = 'building', None
        elif status == 'Awaiting Construction':
            try:  # approvals from long ago often never get built, so only recent ones count
                granted = dt.datetime.strptime((r.get('Planning Permission  Granted') or '')[:10], '%d/%m/%Y').date()
            except ValueError:
                continue
            if (today - granted).days > 5 * 365:
                continue
            stage, when = 'approved', None
        else:
            continue
        homes = mw * 8760 * lf[tech] * 1000 / per_home if tech in lf else 0
        place = (r.get('Site Name') or '').strip()
        if not place:
            continue
        key = (place.lower(), tech, status)
        if key in seen and seen[key]['mw'] >= mw:  # phases of one site share a name: keep the biggest, never add them up
            continue
        seen[key] = row = {'name': place, 'tech': TECH[tech], 'mw': mw, 'lat': lat, 'lon': lon, 'stage': stage, 'when': when, 'homes': homes,
                    'county': (r.get('County') or '').strip(), 'operator': (r.get('Operator (or Applicant)') or '').strip(),
                    'turbines': (r.get('No. of Turbines') or '').strip(), 'height': (r.get('Height of Turbines (m)') or '').strip(),
                    'granted': day((r.get('Planning Permission  Granted') or '')[:10]), 'started': day((r.get('Under Construction') or '')[:10]),
                    'authority': (r.get('Planning Authority') or '').strip(), 'area_sqm': (r.get('Solar Site Area (sqm)') or '').strip()}
    return list(seen.values())


def day(text):
    try:
        return dt.datetime.strptime(text, '%d/%m/%Y').date()
    except ValueError:
        return None


def homes_words(n):
    if n < 500:
        return ''
    n = round(n, -3) if n >= 10000 else round(n, -2)
    return f', enough for about {n:,.0f} homes'


def a_an(words):
    """'an 18 MW', 'an 8 MW', 'an 80 MW', 'an 11 MW', but 'a 50 MW'."""
    whole = words.split()[0].split('.')[0]
    groups = whole.split(',')  # spoken by its first group: 18 ('eighteen'), 11,000 ('eleven thousand'), 800 ('eight hundred')
    return 'an' if groups[0].startswith('8') or groups[0] in ('11', '18') else 'a'


def mw_words(mw):
    return f'{mw:,.0f} MW' if mw >= 10 else f'{mw:.1f} MW'.replace('.0 MW', ' MW')


def mix_bar(mix):
    parts = [(f, p) for f, p in sorted(mix.items(), key=lambda x: -x[1]) if p >= 1]
    bar = ''.join(f'<i style="flex:{p} 1 0;background:{COLOUR[f]}" title="{esc(FUEL[f])} {p:.0f}%"></i>' for f, p in parts)
    key = ''.join(f'<li><i style="background:{COLOUR[f]}"></i>{esc(FUEL[f].capitalize())} {p:.0f}%</li>' for f, p in parts)
    return f'<div class="bar" role="img" aria-label="{esc(mix_words(mix))}">{bar}</div><ul class="key">{key}</ul>'


def strip(mix):
    """The bar on its own, for where the colours are already explained."""
    return mix_bar(mix).split('<ul class="key">')[0]


def more(title, html, attrs=''):
    """A line that opens to show the detail. The text is still in the page, so search engines read it."""
    return f'<details class="more"{attrs}><summary>{title}</summary>{html}</details>'


def rows(items, tag='ul'):
    """One short line per place: (colour, name, link or '', value, bar width in % or None)."""
    return f'<{tag} class="rows">' + ''.join(row(*x) for x in items) + f'</{tag}>'


def row(colour, name, href, value, width=None, attrs=''):
    label = f'<a href="{href}">{esc(name)}</a>' if href else f'<span class="n">{esc(name)}</span>'
    return (f'<li{attrs}><i class="d" style="background:{colour}"></i>{label}<b>{esc(value)}</b>'
            + (f'<div class="t" aria-hidden="true"><i style="width:{max(width, 1):.0f}%;background:{colour}"></i></div>' if width is not None else '') + '</li>')


def mix_words(mix):
    top = [(f, p) for f, p in sorted(mix.items(), key=lambda x: -x[1]) if p >= 5][:3]
    words = [f'{p:.0f}% {FUEL[f]}' for f, p in top]
    return words[0] if len(words) == 1 else ', '.join(words[:-1]) + ' and ' + words[-1]


def clock(t):
    return t.astimezone(LONDON).strftime('%H:%M')


def day_word(t, now):
    d = t.astimezone(LONDON).date()
    return 'today' if d == now.astimezone(LONDON).date() else 'tomorrow' if d == now.astimezone(LONDON).date() + dt.timedelta(days=1) else t.astimezone(LONDON).strftime('%A')


STYLE = """
  :root { --bg: #dfeae6; --panel: #f4f8f6; --ink: #10302a; --muted: #4c6a62; --line: #bfd2cb; --brand: #06704b; --on-brand: #f2fbf7; color-scheme: light dark; }
  /* the colours choice on the main page carries over here */
  @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg: #0f211d; --panel: #18302a; --ink: #e6f2ee; --muted: #9db8b0; --line: #2d4a42; --brand: #3fbf8f; --on-brand: #0f211d; color-scheme: dark; } }
  :root[data-theme="dark"] { --bg: #0f211d; --panel: #18302a; --ink: #e6f2ee; --muted: #9db8b0; --line: #2d4a42; --brand: #3fbf8f; --on-brand: #0f211d; color-scheme: dark; }
  :root[data-theme="light"] { color-scheme: light; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink); font: 17px/1.6 "Segoe UI", system-ui, -apple-system, sans-serif; }
  main { max-width: 42rem; margin: 0 auto; padding: 1.6rem 16px 4rem; }
  .brandbar { display: inline-flex; align-items: center; gap: .5rem; text-decoration: none; font-weight: 800; font-size: 1.05rem; margin-bottom: .9rem; } .brandbar .logo { width: 34px; height: 34px; flex: none; }
  nav.crumbs { font-size: .92rem; color: var(--muted); } nav.crumbs a { color: inherit; }
  h1 { font-size: clamp(2rem, 7vw, 2.9rem); line-height: 1.08; margin: .6rem 0 .7rem; letter-spacing: -.01em; }
  h2 { font-size: 1.3rem; margin: 2.2rem 0 .4rem; line-height: 1.25; }
  .lead { font-size: 1.15rem; }
  .card { background: var(--panel); border: 1px solid var(--line); border-radius: 18px; padding: 16px 18px; margin: 1rem 0; }
  .bar { display: flex; gap: 2px; height: 18px; border-radius: 9px; overflow: hidden; margin: .6rem 0 .5rem; }
  .bar i { display: block; }
  ul.key { list-style: none; padding: 0; margin: 0; display: flex; flex-wrap: wrap; gap: .2rem 1rem; font-size: .95rem; }
  ul.key i { display: inline-block; width: .8em; height: .8em; border-radius: 3px; margin-right: .35em; vertical-align: -.05em; }
  ol.list, ul.list { padding-left: 1.3rem; margin: .4rem 0; } ol.list li, ul.list li { margin: .35rem 0; }
  .small { color: var(--muted); font-size: .92rem; }
  a { color: inherit; }
  .go { display: inline-block; background: var(--brand); color: var(--on-brand); text-decoration: none; font-weight: 700; border-radius: 999px; padding: 13px 22px; margin: .4rem 0; }
  form.pc { display: flex; gap: 8px; flex-wrap: wrap; margin: .6rem 0 0; }
  form.pc input { flex: 1 1 10rem; min-width: 0; font: inherit; padding: 11px 14px; border-radius: 999px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); }
  a.live { display: inline-block; font-weight: 700; text-decoration: none; border-radius: 999px; padding: 11px 20px; background: var(--brand); color: var(--on-brand); }
  form.pc button { font: inherit; font-weight: 700; border: 0; border-radius: 999px; padding: 11px 20px; background: var(--brand); color: var(--on-brand); cursor: pointer; }
  .districts { display: flex; flex-wrap: wrap; gap: 6px; padding: 0; list-style: none; }
  .districts a { display: inline-block; padding: 4px 10px; border: 1px solid var(--line); border-radius: 999px; text-decoration: none; font-size: .95rem; }
  .cols { columns: 2 12rem; padding-left: 1.2rem; } .cols li { break-inside: avoid; }
  footer { margin-top: 3rem; font-size: .92rem; color: var(--muted); }
  /* the headline number on the explore pages: one big figure and three facts, instead of paragraphs */
  .stat { margin: .2rem 0 1rem; } .stat .big { font-size: clamp(2.6rem, 12vw, 3.6rem); font-weight: 800; line-height: 1; margin: 0; color: var(--brand); letter-spacing: -.02em; }
  .stat .sub { margin: .3rem 0 .8rem; font-size: 1.05rem; color: var(--muted); }
  .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .stats > * { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: .6rem .55rem; text-decoration: none; color: var(--ink); min-width: 0; }
  .stats b { display: block; font-size: 1.15rem; line-height: 1.15; overflow-wrap: anywhere; } .stats span { display: block; font-size: .8rem; color: var(--muted); line-height: 1.25; margin-top: .15rem; }
  /* pages lead with pictures: one short line per place, and anything longer waits behind a tap */
  .stats.solo { margin: 1rem 0; } .card > strong + .bar { margin-top: .5rem; } .card ul.key + strong { display: block; margin-top: 1.1rem; }
  ul.rows, ol.rows { list-style: none; padding: 0; margin: .6rem 0; }
  .rows li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; column-gap: .55rem; padding: .5rem 0; border-top: 1px solid var(--line); } .rows li:first-child { border-top: 0; } .rows li[hidden] { display: none; }
  .rows .d { width: .7em; height: .7em; border-radius: 50%; } .rows a { font-weight: 600; text-decoration: none; padding: .15rem 0; } .rows a, .rows .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .rows .n { font-weight: 600; }
  .rows b { font-weight: 600; font-size: .92rem; color: var(--muted); white-space: nowrap; }
  .rows .t { grid-column: 2 / -1; height: 7px; border-radius: 4px; background: var(--line); overflow: hidden; margin-top: .2rem; } .rows .t i { display: block; height: 100%; border-radius: 4px; }
  [data-top]:not(.open) > .far { display: none; }
  details.region { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: .7rem .9rem; margin: .5rem 0; }
  details.region summary { cursor: pointer; list-style: none; } details.region summary::-webkit-details-marker { display: none; }
  details.region h2 { margin: 0; font-size: 1.05rem; display: flex; justify-content: space-between; gap: .6rem; } details.region h2 span { font-weight: 400; font-size: .92rem; color: var(--muted); }
  details.region .bar { height: 12px; margin: .45rem 0 .1rem; } details.region .districts { margin: .7rem 0 .2rem; }
  details.more + details.more { margin-top: .8rem; } details.more { margin: 1.6rem 0 0; border-top: 1px solid var(--line); padding-top: .8rem; } details.more > summary { cursor: pointer; font-weight: 700; color: var(--brand); padding: .3rem 0; }
"""


FLOAT_SEARCH = """<div class="findme away"><span>Where does <b>your</b> power come from?</span><a href="/#address"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 5 5"/></svg>Search your area</a></div>
<style>.findme { position: fixed; left: 0; right: 0; bottom: 0; z-index: 1100; display: flex; align-items: center; justify-content: center; gap: .8rem;
  padding: 10px 16px calc(10px + env(safe-area-inset-bottom, 0px)); background: var(--panel, #f4f8f6); border-top: 1px solid var(--line, #bfd2cb);
  box-shadow: 0 -6px 16px rgba(0,0,0,.08); font: .95rem/1.25 system-ui, sans-serif; color: var(--ink, #10302a); transition: transform .25s; }
.findme a { display: flex; align-items: center; gap: .4rem; flex: none; background: #06704b; color: #f2fbf7 !important; text-decoration: none !important; font-weight: 700; padding: 10px 16px; border-radius: 999px; }
.findme svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 2.4; stroke-linecap: round; }
.findme.away { transform: translateY(110%); } body { padding-bottom: 76px; }</style>
<script>(function () { var b = document.querySelector('.findme'); if (!b) return;
  var f = document.querySelectorAll('form.pc'), seen = 0, tick = false;
  if ('IntersectionObserver' in window) { var io = new IntersectionObserver(function (es) { es.forEach(function (e) { seen += e.isIntersecting ? 1 : -1; }); go(); }); f.forEach(function (x) { io.observe(x); }); }
  function go() { tick = false; b.classList.toggle('away', scrollY < 350 || seen > 0); }
  addEventListener('scroll', function () { if (!tick) { tick = true; requestAnimationFrame(go); } }, { passive: true }); go(); })();</script>
"""


def page(title, description, path, body, crumbs, modified, icons):
    url = SITE + path
    schema = json.dumps({'@context': 'https://schema.org', '@graph': [
        {'@type': 'WebPage', 'name': title, 'url': url, 'description': description, 'dateModified': modified, 'inLanguage': 'en-GB',
         'isPartOf': {'@id': SITE + '#website'}},
        {'@type': 'BreadcrumbList', 'itemListElement': [{'@type': 'ListItem', 'position': i + 1, 'name': n, 'item': SITE + p} for i, (n, p) in enumerate(crumbs)]}]},
        ensure_ascii=False).replace('</', '<\\/')
    trail = ' &rsaquo; '.join(f'<a href="/{p}">{esc(n)}</a>' for n, p in crumbs[:-1]) + f' &rsaquo; {esc(crumbs[-1][0])}'
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{url}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Where's My Energy From?">
<meta property="og:locale" content="en_GB">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}share.png">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#06704b">
{icons}
<script type="application/ld+json">{schema}</script>
<script>try {{ var t = localStorage.getItem('wme-theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; }} catch (e) {{}}</script>
<style>{STYLE}</style>
</head>
<body>
<main>
<a class="brandbar" href="/"><svg class="logo" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="16" fill="#06704b"/><path d="M18 5 9 18h6l-1 9 9-13h-6z" fill="#f2fbf7"/></svg><span>Where's My Energy From?</span></a>
<nav class="crumbs" aria-label="Breadcrumb">{trail}</nav>
{body}
<footer><p><a href="/">Where's My Energy From?</a> &middot; <a href="/area/">All areas</a> &middot; <a href="/station/">Power stations</a> &middot; <a href="/future/">Future energy</a> &middot; <a href="/data-centres/">Data centres</a> &middot; <a href="/water/">Water</a> &middot; <a href="/method.html">How the estimates work</a> &middot; <a href="/privacy.html">Privacy</a></p></footer>
</main>
{FLOAT_SEARCH}<script defer src="/hit.js" data-page="area"></script>
</body>
</html>
"""


def tech_colour(tech):
    return COLOUR['solar'] if 'solar' in tech else COLOUR['wind'] if 'wind' in tech else '#8d8577'


def named(name, href):
    return f'<a href="{href}">{esc(name)}</a>' if href else esc(name)


def postcode_form(example):
    return f"""<form class="pc" action="/" method="get"><label class="small" for="pc" style="flex-basis:100%">See what's powering your area now</label>
<input id="pc" name="pc" placeholder="Town or postcode, e.g. {esc(example)}" autocomplete="address-level2" data-suggest required><button type="submit">Show me</button></form><script defer src="/suggest.js"></script>"""


def build(snapshot, geo, lookup, site, icons, facts, links=None):
    links = links or {}
    supply = collections.defaultdict(list)  # station name -> (share of an area's power, area), for the station pages
    outcodes = json.loads((HERE / 'data' / 'outcodes.json').read_text(encoding='utf8'))
    taken = dt.datetime.fromisoformat(snapshot['taken'].replace('Z', '+00:00'))
    start = dt.datetime.fromisoformat(snapshot['start'].replace('Z', '+00:00'))
    now_i = max(0, int((taken - start).total_seconds() // SLOT))
    fuels = snapshot['fuels']
    as_mix = lambda row: {f: row[i] for i, f in enumerate(fuels) if row[i]}
    now_mix = {int(i): as_mix(rows[min(now_i, len(rows) - 1)]) for i, rows in snapshot['mix'].items()}
    year_mix = {int(i): as_mix(row) for i, row in snapshot['year']['regions'].items()}
    intensity = {int(i): v for i, v in snapshot['regions'].items()}
    ranked = sorted(range(1, 15), key=lambda i: intensity[i][min(now_i, len(intensity[i]) - 1)])
    grid, found = Grid(geo), projects(facts)
    modified = taken.isoformat().replace('+00:00', 'Z')
    local = taken.astimezone(LONDON)
    stamp = f"{clock(taken)} on {local:%A} {local.day} {local:%B}"

    def region_of(district):
        return lookup['exceptions'].get(district) or lookup['areas'].get(re.match(r'[A-Z]+', district)[0])

    areas = {}
    for code, name in AREAS.items():
        districts = sorted((d for d in geo['out'] if re.match(r'[A-Z]+', d)[0] == code), key=lambda d: (int(re.search(r'\d+', d)[0]), d))
        if not districts:
            continue
        regions = collections.Counter(region_of(d) for d in districts if region_of(d))
        if not regions:
            continue
        pts = [geo['out'][d] for d in districts]
        ll = [outcodes[d] for d in districts if d in outcodes]
        areas[code] = {'code': code, 'name': name, 'slug': slug(name), 'districts': districts, 'region': regions.most_common(1)[0][0], 'regions': regions,
                       'xy': (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)),
                       'll': (sum(p[0] for p in ll) / len(ll), sum(p[1] for p in ll) / len(ll)) if ll else None}
    assert len({a['slug'] for a in areas.values()}) == len(areas), 'two areas share a web address'

    out_dir = site / 'area'
    out_dir.mkdir(exist_ok=True)
    paths = []
    for a in areas.values():
        rid, name = a['region'], a['name']
        Name = name[0].upper() + name[1:]
        mix = now_mix[rid]
        renew = sum(mix.get(f, 0) for f in RENEW)
        low = renew + mix.get('nuclear', 0)
        place = ranked.index(rid) + 1
        rank = f"{place}{'th' if 10 <= place % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(place % 10, 'th')}"
        series = intensity[rid][now_i:now_i + 48]
        best = min(range(len(series) - 3), key=lambda i: sum(series[i:i + 4])) if len(series) >= 4 else None
        rows_ = [s for s in grid.likely(a['xy'], mix) if s['share'] >= 0.5]
        for s in rows_:
            supply[s['name']].append((s['share'], a))
        first = a['districts'][0]
        # people search for London as a whole, and the City's page is the one Google shows them (Search Console, Dec 2026). The mix is the
        # whole London region's either way
        asked = 'London' if a['code'] == 'EC' else name
        lead = f"Right now {asked}'s electricity is most likely {mix_words(mix)}."
        cells = [(f'{renew:.0f}%', 'renewable right now'), (rank, 'cleanest of 14 regions')]
        if best is not None:
            t0 = start + dt.timedelta(seconds=SLOT * (now_i + best))
            cells.append((clock(t0), f"{day_word(t0, taken)}: start of the cleanest two hours"))
        body = [f'<h1>Where does {esc(asked)} get its electricity from?</h1>',
                f'<p class="lead">{esc(lead)}</p>',
                f'<div class="card"><strong>Right now, {esc(clock(taken))}</strong>{mix_bar(mix)}<strong>Last 12 months</strong>{mix_bar(year_mix[rid])}</div>',
                '<div class="stats solo">' + ''.join(f'<div><b>{esc(v)}</b><span>{esc(k)}</span></div>' for v, k in cells) + '</div>',
                f'<p><a class="live" href="/?pc={esc(first)}">See {esc(name)} live, with the map</a></p>']
        if rows_:
            body.append(f'<h2>Power stations most likely supplying {esc(name)}</h2>'
                        + rows([(COLOUR[s['f']], s['name'], links.get(s['name']), f"about {s['share']:.0f}%", 100 * s['share'] / rows_[0]['share']) for s in rows_[:5]], 'ol')
                        + more('How we estimate this', '<p>Electricity mixes once it\'s on the grid, so nobody can trace it exactly. This is our best estimate: each fuel\'s share of the region is split between the stations running now, '
                               'with bigger and closer ones along the real high-voltage lines counting for more.</p>'
                               f'<p>{esc(Name)} ({a["code"]} postcodes) is in the grid\'s {esc(REGION[rid])} region, and the mix is the whole region\'s, updated every 30 minutes. {low:.0f}% of its power is low-carbon right now: renewables plus nuclear. '
                               f'The 12 months run from {esc(snapshot["year"]["from"][:7])} to {esc(snapshot["year"]["to"][:7])}. The cleanest two hours are the best time for the washing machine, the dishwasher or charging a car.</p>'))
        if a['ll']:
            near = sorted(((miles(*a['ll'], p['lat'], p['lon']), p) for p in found), key=lambda x: x[0])
            near = [(d, p) for d, p in near if d <= NEAR_KM]
            groups = [('building', 'Being built now'), ('approved', 'Approved, not built yet'), ('opened', 'Switched on in the last two years')]
            parts, top3 = [], sorted((x for x in near if x[1]['stage'] in ('building', 'approved')), key=lambda x: -x[1]['mw'])
            top3 = [p for i, (d, p) in enumerate(top3) if p['name'].lower() not in {q['name'].lower() for _, q in top3[:i]}][:3]
            for stage, label in groups:
                sites = {}  # a site with solar and a battery is one place: one line, both parts
                for d, p in sorted((x for x in near if x[1]['stage'] == stage), key=lambda x: -x[1]['mw']):
                    sites.setdefault(p['name'].lower(), (d, p, []))[2].append(f"{a_an(mw_words(p['mw']))} {mw_words(p['mw'])} {esc(p['tech'])}{homes_words(p['homes'])}")
                mine = list(sites.values())[:6]
                if mine:
                    li = ''.join(f"<li><strong>{named(p['name'], links.get(p['name'].lower()))}</strong>, {' and '.join(what)}. {d:.0f} miles away"
                                 + (f", opened {p['when']:%B %Y}" if p['when'] else '') + '.</li>' for d, p, what in mine)
                    parts.append(f'<h3 style="margin:1.2rem 0 .2rem;font-size:1.05rem">{label}</h3><ul class="list">{li}</ul>')
            if parts:
                total = sum(p['mw'] for d, p in near if p['stage'] in ('building', 'approved'))
                intro = (f"{sum(1 for d, p in near if p['stage'] in ('building', 'approved'))} big projects being built or approved within {NEAR_KM} miles, {mw_words(total)} between them. The biggest:" if total else f"New renewable and battery sites within {NEAR_KM} miles of {esc(name)}.")
                body.append(f'<h2>What\'s being built near {esc(name)}</h2><p>{intro}</p>'
                            + rows([(tech_colour(p['tech']), p['name'], links.get(p['name'].lower()), mw_words(p['mw']), 100 * p['mw'] / top3[0]['mw']) for p in top3])
                            + more('More projects nearby', ''.join(parts) + '<p class="small">Large-scale sites only. Homes figures use how often each kind of site actually runs over a year.</p>'))
        differ, others = '', [d for d in a['districts'] if region_of(d) != rid]
        if others:
            split = collections.Counter(region_of(d) for d in others)
            differ = ('<p class="small">' + '; '.join(f"{', '.join(d for d in others if region_of(d) == r)} {'is' if n == 1 else 'are'} in the {esc(REGION[r])} region" for r, n in split.items()) + ', so their mix differs. Your postcode page shows the right one.</p>')
        body.append(f'<h2>Your own postcode</h2><div class="card">{postcode_form(first + " 1AA")}'
                    + more('Or pick your district', '<ul class="districts">' + ''.join(f'<li><a href="/?pc={d}">{d}</a></li>' for d in a['districts']) + '</ul>' + differ) + '</div>')
        neighbours = sorted((b for b in areas.values() if b['code'] != a['code']), key=lambda b: math.hypot(b['xy'][0] - a['xy'][0], b['xy'][1] - a['xy'][1]))[:6]
        body.append('<h2>Nearby areas</h2><ul class="districts">' + ''.join(f'<li><a href="/area/{b["slug"]}/">{esc(b["name"][0].upper() + b["name"][1:])}</a></li>' for b in neighbours) + '</ul>')
        # Google keeps an old copy of the description, so it holds no live figures; words match what people search for (Search Console, Dec 2026)
        title = f"{Name} electricity: where it comes from now and power stations nearby"
        description = f"Where {name}'s electricity is coming from right now: the power stations, wind farms and batteries most likely supplying {a['code']} postcodes, the cleanest time to use power today and what's being built nearby."
        if a['code'] == 'EC':
            title = 'Where does London get its electricity from? Live answer'
            description = "Where London's electricity is coming from right now: the power stations and wind farms most likely supplying it, the cleanest time to use power today and what's being built nearby."
        path = f"area/{a['slug']}/"
        (out_dir / a['slug']).mkdir(exist_ok=True)
        (out_dir / a['slug'] / 'index.html').write_text(page(title, description, path, '\n'.join(body), [('Home', ''), ('Areas', 'area/'), (Name, path)], modified, icons), encoding='utf8')
        paths.append(path)

    by_region = collections.defaultdict(list)
    for a in areas.values():
        by_region[a['region']].append(a)
    sections = ''.join(f'<details class="region"><summary><h2>{esc(REGION[r])}<span>{esc(mix_words(dict([max(now_mix[r].items(), key=lambda x: x[1])])))}</span></h2>{strip(now_mix[r])}</summary><ul class="districts">'
                       + ''.join(f'<li><a href="/area/{a["slug"]}/">{esc(a["name"][0].upper() + a["name"][1:])}</a></li>' for a in sorted(by_region[r], key=lambda a: a['name'].removeprefix('the ')))
                       + '</ul></details>' for r in sorted(by_region, key=lambda r: REGION[r]))
    seen = sorted({f for r in by_region for f, p in now_mix[r].items() if p >= 1}, key=lambda f: -sum(now_mix[r].get(f, 0) for r in by_region))
    index = (f'<h1>Where does your area get its electricity from?</h1><div class="card">{postcode_form("Leeds")}</div>'
             f'<p>Or tap your region. Each bar is its power right now, {esc(clock(taken))}.</p>'
             '<ul class="key">' + ''.join(f'<li><i style="background:{COLOUR[f]}"></i>{esc(FUEL[f].capitalize())}</li>' for f in seen) + f'</ul>{sections}'
             + more('About the regions', '<p>These are the grid\'s 14 electricity regions, which follow the local power networks rather than county lines. Updated every 30 minutes.</p>'))
    (out_dir / 'index.html').write_text(page("Where does your area get its electricity from? Every part of Great Britain | Where's My Energy From?",
                                             "Live electricity for every postcode area in Great Britain: what's powering it now, the likely power stations, the cleanest time today and what's being built nearby.",
                                             'area/', index, [('Home', ''), ('Areas', 'area/')], modified, icons), encoding='utf8')
    return ['area/'] + paths, areas, supply
