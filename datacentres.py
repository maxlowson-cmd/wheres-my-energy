"""/data-centres/: Britain's planned and being-built data centres on a map, and how much power they'd need,
plus a page for each one (/data-centres/<name>/) that the map's pop-ups and the list link to.

The list is curated in data/data_centres.json (no official database names them). tools/find_data_centres.py
finds new candidates each month from planning records and permits; the two-monthly check adds the real ones.
"""
import collections, datetime as dt, json, pathlib, urllib.parse

import stations
from places import esc, miles, mw_words, postcode_form, slug

HERE = pathlib.Path(__file__).resolve().parent
COLOURS = {'building': '#e4572e', 'approved': '#2aa952', 'planning': '#e0a91b', 'proposed': '#8a8fa3'}  # one colour per stage, so the map reads at a glance
STAGES = ('building', 'approved', 'planning', 'proposed')
NAMES = {'building': 'Building', 'approved': 'Agreed', 'planning': 'Planning', 'proposed': 'Proposed'}
LONG = {'building': 'Being built now', 'approved': 'Approved, not built yet', 'planning': 'Waiting for a planning decision', 'proposed': 'Proposed, no planning decision yet'}
ICONS = {  # line drawings for the filter buttons
    'all': '<rect x="4" y="3" width="16" height="7" rx="1.5"/><rect x="4" y="14" width="16" height="7" rx="1.5"/><path d="M8 6.5h.01M8 17.5h.01"/>',
    'building': '<path d="M3 21h18M6 21V9l6-5 6 5v12M10 21v-6h4v6"/>',
    'approved': '<path d="M4 12.5 9 17.5 20 6.5"/>',
    'planning': '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    'proposed': '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5v.7M12 17h.01"/>',
}
# Ofgem's count of data centres waiting for a grid connection. Names are confidential, so this is the size of what we can't map.
QUEUE = {'projects': 373, 'gw': 75.8, 'when': 'December 2026',
         'url': 'https://www.ofgem.gov.uk/sites/default/files/2026-12/Queue-analysis-publication.pdf'}


def homes(mw, per_home):
    """Homes whose yearly use matches a site running flat out all year."""
    n = mw * 1000 * 8760 / per_home
    return f'{n / 1e6:.1f} million' if n >= 1e6 else f'{round(n, -3):,.0f}'


def source_name(url):
    """What a source link leads to, in words."""
    u = urllib.parse.urlparse(url)
    if u.netloc.endswith('datacentrewatch.uk'):
        return "Data Centre Watch's record"
    if u.netloc == 'www.gov.uk':
        return 'the government notice'
    if 'applicationDetails' in u.path or 'planning' in u.netloc or u.netloc.startswith(('pa.', 'publicaccess.')):
        return "the council's planning application"
    return u.netloc.removeprefix('www.')


def size(p):
    return mw_words(p['mw']) if p['mw'] else 'Size not published'


def where(p):
    return f"{p['place']}, {p['county']}" if p['place'] != p['county'] else p['county']


def what(p):
    """'a data centre being built' and the like, to start a sentence about one."""
    return 'a proposed data centre' if p['stage'] == 'proposed' else 'a data centre ' + {
        'building': 'being built', 'approved': 'with planning approval', 'planning': 'waiting for a planning decision'}[p['stage']]


def at(p):
    """Where the site is, to follow "is a data centre": "at land off Leckwith Road", "next to the substation", "near Auchtertool"."""
    a = p['address']
    w = a.split(' ') + ['']
    low = a[0].lower() + a[1:]
    if w[0] in ('Next', 'Near', 'Beside') or (w[0] in ('North', 'South', 'East', 'West') and w[1] == 'of'):
        return low
    if w[0] in ('North', 'South', 'East', 'West') and w[1] in ('corner', 'side', 'end', 'part') or w[0] in ('Eastern', 'Western', 'Northern', 'Southern'):
        return 'at the ' + low
    if a.startswith('Green Belt'):
        return 'at green belt' + a[len('Green Belt'):]
    return 'at ' + (low if w[0] in ('Former', 'Land', 'Farmland', 'Site', 'Plot', 'Part', 'The', 'Unit', 'Zone') else a)


def site_page(p, ps, per_home, grid_total, cat):
    """The body of one data centre's own page: fact cards, the link to read more, a map and what's nearby."""
    mw, stage = p['mw'], p['stage']
    lead = f"{p['name']} is {what(p)} {at(p)}" + {'approved': ', not built yet.', 'proposed': ', with no planning decision yet.'}.get(stage, '.')
    lead += (f" It's planned to use up to {mw_words(mw)} of power: as much electricity as {homes(mw, per_home)} homes, if it ran flat out all year."
             if mw else " Its developer hasn't said how much power it will need.")
    share = 100 * mw / grid_total if mw and grid_total else None
    tiles = [('Stage', *{'building': ('Being built', 'now'), 'approved': ('Approved', 'not built yet'), 'planning': ('In planning', 'waiting for a decision'),
                         'proposed': ('Proposed', 'no planning decision yet')}[stage], ''),
             ('Power planned', mw_words(mw) if mw else 'Unknown', 'the most it is planned for' if mw else 'not published yet', ''),
             ('Homes', homes(mw, per_home) if mw else 'Unknown', 'using as much electricity in a year' if mw else '', ''),
             ("Of Britain's power", f'{share:.1f}%' if share is not None else 'Unknown', f'of the {stations.gw(grid_total)} in use right now' if share is not None else '', ''),
             ('Developer', p['who'] or 'Unknown', '', ''),
             ('Where', p['place'], p['county'] if p['county'] != p['place'] else '', '')]
    note = p['note'].rstrip('.') + '.' if p['note'] else ''
    near = sorted(((miles(p['lat'], p['lon'], o['lat'], o['lon']), o) for o in ps if o is not p), key=lambda t: t[0])
    near = [(m, o) for m, o in near if m <= 30][:8]
    pts = [[round(o['lat'], 4), round(o['lon'], 4), o['name'], f"/data-centres/{slug(o['name'])}/", COLOURS[o['stage']], esc(f"{size(o)}, {LONG[o['stage']].lower()}")] for m, o in near]
    data = esc(json.dumps({'lat': p['lat'], 'lon': p['lon'], 'name': p['name'], 'c': COLOURS[stage], 'pts': pts}, ensure_ascii=False))
    body = [f'<h1>{esc(p["name"])}</h1>', f'<p class="lead">{esc(lead)}</p>', stations.tile_grid(tiles),
            (f'<p>{esc(note)}</p>' if note else '') + f'<p class="more"><b>Read more:</b> <a href="{esc(p["source"])}" rel="nofollow">{esc(source_name(p["source"]))}</a></p>',
            f'<div class="maps osm" data-map="{data}"><p class="small">Loading the map&hellip;</p></div>'
            '<p class="mapnote">The pin is the site. Dots are other data centres nearby; tap one to see it. Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>' + stations.OSM_JS]
    if near:
        body.append('<h2>Other data centres nearby</h2><ul class="list">' + ''.join(
            f'<li><a href="/data-centres/{slug(o["name"])}/">{esc(o["name"])}</a> <span class="small">{esc(size(o))}, {LONG[o["stage"]].lower()}, {stations.distance(m)}</span></li>'
            for m, o in near) + '</ul>')
    live = [(m, x) for m, x in sorted(((miles(p['lat'], p['lon'], x['lat'], x['lon']), x) for x in cat or [] if x['type'] == 'station'), key=lambda t: t[0]) if m <= 30][:5]
    if live:
        body.append('<h2>The nearest power stations</h2><ul class="list">' + ''.join(
            f'<li><a href="/station/{x["slug"]}/">{esc(x["name"])}</a> <span class="small">{esc(stations.FUEL[x["fuel"]])}, {x["cap"]:,.0f} MW, {stations.distance(m)}</span></li>'
            for m, x in live) + '</ul>')
    body.append(f'<div class="card">{postcode_form("Leeds")}<p class="small" style="margin:.6rem 0 0">See what\'s powering your area today.</p></div>')
    body.append('<p class="small"><a href="/data-centres/">Every planned data centre in Britain</a> &middot; <a href="/future/">Future energy in Britain</a> &middot; <a href="/station/">Every power station, live</a></p>')
    body.append('<p class="small">Power is the most the site is planned for, so real use is often lower, and many sites are built in phases over years. '
                '"Homes" uses the typical home\'s yearly electricity use. Contains data from <a href="https://datacentrewatch.uk/">Data Centre Watch</a>, '
                '<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>; this page is shared under the same licence.</p>')
    return '\n'.join(body)


def buttons(projects):
    mw = collections.Counter()
    for p in projects:
        mw[p['stage']] += p['mw'] or 0
    def btn(f, label, total):
        return (f'<button type="button" data-f="{f}" title="{label}" aria-pressed="{"true" if f == "all" else "false"}">'
                f'<svg viewBox="0 0 24 24" aria-hidden="true" style="color:{"currentColor" if f == "all" else COLOURS[f]}">{ICONS[f]}</svg><b>{label}</b><span>{stations.gw(total)}</span></button>')
    return ('<div class="filters" role="group" aria-label="Show one stage">' + btn('all', 'All', sum(mw.values()))
            + ''.join(btn(f, NAMES[f], mw[f]) for f in STAGES if any(p['stage'] == f for p in projects)) + '</div>')


CARD = ''  # the home page card, made by build()


def card(ps, by_size):
    """A card for the home page showcase: every planned data centre on a map of Britain, the biggest, and a link to the page."""
    import station_maps
    big = by_size[0]['mw'] or 1
    dmap = station_maps.Maps().gb_dots([(p['lat'], p['lon'], COLOURS[p['stage']], 1.4 + 7 * (max(p['mw'] or 0, 0) / big) ** .5, .9 if p['stage'] in ('building', 'approved') else .45)
                                        for p in reversed(by_size)], 'Map of Britain with a dot for each planned data centre')
    mw = collections.Counter()
    for p in ps:
        mw[p['stage']] += p['mw'] or 0
    chips = ''.join(f'<span><i style="background:{COLOURS[s]}"></i>{stations.gw(mw[s])} {NAMES[s].lower()}</span>' for s in STAGES if mw[s] >= 100)
    rows = ''.join(f'<li><i style="background:{COLOURS[p["stage"]]}"></i><a href="/data-centres/{slug(p["name"])}/">{esc(p["place"])}</a><b>{stations.gw(p["mw"])}</b></li>'
                   for p in by_size[:3] if p['mw'])
    return f"""<div class="sc dc">
    <p class="eyebrow">Data centres, planned</p>
    <h2>{len(ps)} data centres planned, needing {stations.gw(sum(mw.values()))}</h2>
    <div class="scbody"><div class="scmap">{dmap}</div><p class="chips">{chips}</p></div><p class="eyebrow small">Biggest</p><ol class="sclist">{rows}</ol>
    <p class="note">Each dot sits on the real site. Not all of them will get built.</p>
    <a class="scgo" href="/data-centres/">See where AI will need power &rarr;</a>
  </div>
<style>@media (min-width: 760px) {{ .sc.dc {{ grid-column: 1 / -1; }} .sc.dc .scbody {{ grid-template-columns: 24% 1fr; }} }}</style>"""


def build(site, icons, facts, grid_total, modified, cat=None):
    """Writes site/data-centres/index.html and a page for each data centre. Returns their paths for the sitemap.
    cat is the power station catalogue, so each page can list the stations nearest to it."""
    data = json.loads((HERE / 'data' / 'data_centres.json').read_text(encoding='utf8'))
    per_home = facts['homes']['kwh_per_home']
    ps = [p for p in data['projects'] if p['stage'] in STAGES]
    by_size = sorted(ps, key=lambda p: -(p['mw'] or 0))
    total = sum(p['mw'] or 0 for p in ps)
    built = sum(p['mw'] or 0 for p in ps if p['stage'] == 'building')
    unknown = sum(1 for p in ps if not p['mw'])
    global CARD
    try:
        CARD = card(ps, by_size)
    except Exception as e:  # the page still builds without its home card
        print('data centre home card skipped:', repr(e))
    top = by_size[0]['mw'] or 1

    def line(p):
        bits = [size(p), LONG[p['stage']].lower() if p['stage'] != 'building' else 'being built', where(p)]
        if p['who']:
            bits.append(p['who'])
        return ', '.join(bits)

    pts = [[p['lat'], p['lon'], p['name'], f"/data-centres/{slug(p['name'])}/", COLOURS[p['stage']], p['mw'] or 0, 0, p['stage'],
            esc(line(p)) + f"<br>{esc(p['address'])}" + (f"<br>Would use as much power as {homes(p['mw'], per_home)} homes, running flat out" if p['mw'] else '<br>How much power it needs: Unknown')
            + f'<br><a href="/data-centres/{slug(p["name"])}/">Read more &rsaquo;</a>']
           for p in by_size]
    dmap = (f'<div id="allmap" class="allmap" data-top="{top:.0f}" data-map="{esc(json.dumps(pts, ensure_ascii=False))}"><p>Loading the map&hellip;</p></div>'
            '<p class="mapnote">' + ' '.join(f'<span style="white-space:nowrap"><i style="display:inline-block;width:.7em;height:.7em;border-radius:50%;background:{COLOURS[s]};vertical-align:-.05em"></i> {NAMES[s]}</span>' for s in STAGES)
            + '. Bigger dot = more power. Pins sit on each site. Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>')
    share = 100 * total / grid_total if grid_total else 0
    lead = (f'Data centres being built or planned in Britain would need about <b>{stations.gw(total)}</b> of power: as much as {homes(total, per_home)} homes'
            + (f', or {share:.0f}% of the {stations.gw(grid_total)} Britain is using right now' if share >= 1 else '') + '.')
    sections = ''.join(
        f'<section><h2>{LONG[s]}</h2><ul class="list">'
        + ''.join(f'<li data-f="{s}"><b><a href="/data-centres/{slug(p["name"])}/">{esc(p["name"])}</a></b> <span class="small">{esc(line(p))}. {esc(p["address"])}'
                  + (f'. {esc(p["note"])}' if p['note'] else '') + f' <a href="{esc(p["source"])}" rel="nofollow">source</a></span></li>'
                  for p in by_size if p['stage'] == s)
        + '</ul></section>' for s in STAGES if any(p['stage'] == s for p in ps))
    body = (f'<h1>Britain\'s planned data centres</h1>'
            + stations.headline(stations.gw(total), 'of power that planned data centres would need' + (f': {share:.0f}% of what Britain uses right now' if share >= 1 else ''),
                                [(f'{len(ps)}', 'sites made public'), (stations.gw(built), 'being built now'), (f'{QUEUE["projects"]}', 'in the queue to join the grid')])
            + '<div class="rankwrap"><i id="fsent"></i>' + buttons(ps) + dmap
            + '<div class="fl" id="flist"><h2>The biggest planned data centres</h2><ol class="list">'
            + ''.join(f'<li data-f="{p["stage"]}"><b><a href="/data-centres/{slug(p["name"])}/">{esc(p["name"])}</a></b>, {esc(size(p))} <span class="small">{esc(p["place"])}</span></li>' for p in by_size[:10] if p['mw']) + '</ol>'
            + f'<div class="card">{postcode_form("Leeds")}</div>'
            + '<details class="more"><summary>Every site, by stage</summary>' + sections + '</details></div></div>' + stations.FILTER_JS + stations.ALL_MAP_JS
            + f'<details class="more" id="about"><summary>About these figures</summary><p>{stations.gw(built)} is being built now. The rest is approved, in planning or proposed, and not all of it will get built.'
            + (f' {unknown} sites haven\'t said how much power they need, so the real total is higher.' if unknown else '')
            + f' And these are only the projects made public: the energy regulator counts <a href="{QUEUE["url"]}" rel="nofollow">{QUEUE["projects"]} data centre projects asking for {QUEUE["gw"]:g} GW</a>'
            f' in the queue to connect to the grid ({QUEUE["when"]}), but keeps their names private. {lead}</p></details>'
            + '<p>Where will the power come from? <a href="/future/">See the wind, solar and nuclear being built</a>, or <a href="/station/">every power station, live</a>.</p>'
            f'<p class="small">Data centre projects in England, Scotland and Wales, from council and national planning records, environmental permits and company news, last checked {dt.date.fromisoformat(data["checked"]):%B %Y}. '
            'Power is the most each site is planned for (its total power where known, otherwise its computer load or grid connection), so real use is often lower, and many sites are built in phases over years. '
            '"Homes" uses the typical home\'s yearly electricity use. '
            'Contains data from <a href="https://datacentrewatch.uk/">Data Centre Watch</a>, <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>; '
            'each "source" link goes to the record used, and this list is shared under the same licence.</p>')
    out = site / 'data-centres'
    out.mkdir(exist_ok=True)
    html = stations.page("Planned data centres in Britain: map of every big AI data centre | Where's My Energy From?",
                         f"Map of {len(ps)} data centres being built or planned in Great Britain, and how much electricity they'd need: about {stations.gw(total)}, as much as {homes(total, per_home)} homes.",
                         'data-centres/', body, [('Home', ''), ('Data centres', 'data-centres/')], modified, icons)
    (out / 'index.html').write_text(html.replace('data-page="station"', 'data-page="future"', 1), encoding='utf8')
    paths = ['data-centres/']
    for p in ps:
        sl = slug(p['name'])
        name = p['name'] if any(w in p['name'].lower() for w in ('data cent', 'campus', 'ai ')) else p['name'] + ' data centre'
        loc = p['county'] if p['place'].lower() in p['name'].lower() else where(p)
        start = f"{p['name']} is {what(p)} in {loc}. "
        descs = ([f"Planned for up to {mw_words(p['mw'])}, as much as {homes(p['mw'], per_home)} homes.", f"Planned for up to {mw_words(p['mw'])}."] if p['mw']
                 else ['Its power use is not published yet.'])
        desc = next((start + d + m for d in descs for m in (" See it on a map, with what's nearby.", '') if len(start + d + m) <= 155), start + descs[-1])
        title = next((name + t for t in (': power use, stage and map', ': power use and map', '') if len(name + t) <= 60), name)  # search results cut titles at about 60
        html = stations.page(title, desc,
                             f'data-centres/{sl}/', site_page(p, ps, per_home, grid_total, cat),
                             [('Home', ''), ('Data centres', 'data-centres/'), (p['name'], f'data-centres/{sl}/')], modified, icons)
        (out / sl).mkdir(exist_ok=True)
        (out / sl / 'index.html').write_text(html.replace('data-page="station"', 'data-page="future"', 1), encoding='utf8')
        paths.append(f'data-centres/{sl}/')
    return paths
