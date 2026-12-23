"""New cables, overhead lines and substations: the grid being built to move power from where it's made to where it's used.

They sit on /future/ beside the new power stations (a "Cables and substations" button, lines on the map and a list),
and each cable or line has its own page at /future/grid/<name>/. The list is curated in data/future_grid.json.
"""
import datetime as dt, json, pathlib

import stations
from places import esc, miles, mw_words, postcode_form, slug

HERE = pathlib.Path(__file__).resolve().parent
COLOUR = '#c2257a'  # no fuel uses it, so a line on the map can't be mistaken for a wind farm or gas station
STAGES = ('building', 'approved', 'planning', 'proposed')
LONG = {'building': 'Being built now', 'approved': 'Approved, not built yet', 'planning': 'Waiting for a planning decision', 'proposed': 'Proposed, planning application still to come'}
KIND = {'undersea': 'undersea cable', 'overhead': 'overhead line', 'upgrade': 'upgrade to existing lines'}
ICON = '<path d="M12 2 5 22M12 2l7 20M8.5 12h7M4 7h16M7 16l8.5-4M17 16l-8.5-4"/>'  # a pylon
WHY = ("When the cables are full, wind turbines have to be turned down, because there's nowhere for their power to go. "
       "These new cables, lines and substations open up more room, so more of Britain's own power can reach the homes that need it.")


def load():
    return json.loads((HERE / 'data' / 'future_grid.json').read_text(encoding='utf8'))


def path(g):
    return f'future/grid/{slug(g["name"])}/'


def points(g):
    return [p for _, pts in g['parts'] for p in pts]


def length(g):
    return f"{g['km'] / 1.609344:,.0f} miles" if g['km'] else None


def name_of(t):
    """'Fanellan substation', but 'Lewis Hub' as it is."""
    return t['name'] if t['name'].endswith(('Hub', 'Node')) else t['name'] + ' substation'


def line_words(g, stage=True):
    bits = [KIND[g['kind']], g['size'], length(g), LONG[g['stage']].lower() if stage else None, f"due {g['due'][0].lower() + g['due'][1:]}" if g['due'] else None]
    return ', '.join(b for b in bits if b)


def map_data(lines, subs):
    """What the map script draws: [points, name, page, solid?, pop-up line] and [lat, lon, name, page, solid?, pop-up line]."""
    by_name = {g['name']: g for g in lines}
    ls = [[points(g), g['name'], '/' + path(g), g['stage'] == 'building',
           esc(f"{g['from']} to {g['to']}") + '<br>' + esc(line_words(g)) + f'<br><a href="/{path(g)}">Read more &rsaquo;</a>'] for g in lines]
    ss = []
    for t in subs:
        g = by_name.get(t['line'])
        ss.append([t['lat'], t['lon'], name_of(t), '/' + path(g) if g else '', t['stage'] == 'building',
                   'New substation ' + esc(t['where']) + '<br>' + LONG[t['stage']] + (f'<br>For: {esc(t["serves"])}' if t['serves'] else '')
                   + (f'<br>Part of <a href="/{path(g)}">{esc(g["name"])} &rsaquo;</a>' if g else '')])
    return esc(json.dumps({'c': COLOUR, 'lines': ls, 'subs': ss}, ensure_ascii=False, separators=(',', ':')))


def button(d):
    label = 'Cables and substations'
    return (f'<button type="button" class="gridbtn" data-f="grid" title="{label}" aria-pressed="false">'
            f'<svg viewBox="0 0 24 24" aria-hidden="true" style="color:{COLOUR}">{ICON}</svg><b>{label}</b><span>{len(d["lines"])} routes, {len(d["substations"])} substations</span></button>')


def sub_item(t, data_f=''):
    return (f'<li{data_f}><b>{esc(name_of(t))}</b> <span class="small">{esc(t["where"])}, {LONG[t["stage"]].lower()}'
            + (f'. For: {esc(t["serves"][0].lower() + t["serves"][1:])}' if t['serves'] else '') + f' <a href="{esc(t["source"])}" rel="nofollow">source</a></span></li>')


def section(d):
    """The list for /future/: every line and cable by stage, then the substations."""
    f = ' data-f="grid"'
    out = [f'<section id="cables"><h2>New cables and substations</h2><p>{WHY}</p>']
    for s in STAGES:
        gs = [g for g in d['lines'] if g['stage'] == s]
        if gs:
            out.append(f'<h3>{LONG[s]}</h3><ul class="list">' + ''.join(
                f'<li{f}><b><a href="/{path(g)}">{esc(g["name"])}</a></b> <span class="small">{esc(line_words(g, stage=False))}. {esc(g["from"])} to {esc(g["to"])}</span></li>' for g in gs) + '</ul>')
    order = sorted(d['substations'], key=lambda t: STAGES.index(t['stage']))
    out.append(f'<h3>New substations</h3><p class="small">Substations are the junctions of the grid. They join new lines, wind farms and big users to the network.</p><ul class="list">'
               + ''.join(sub_item(t, f) for t in order) + '</ul>'
               f'<p class="small">The bigger high-voltage projects we could find, from the grid companies\' own pages and planning records, last checked {dt.date.fromisoformat(d["checked"]):%B %Y}. Dates are the companies\' targets and can move.</p></section>')
    return ''.join(out)


MAPNOTE = ('<i style="display:inline-block;width:1.4em;border-top:3px solid {c};vertical-align:.25em"></i> new cable or line (dashed = not being built yet), '
           '<i style="display:inline-block;width:.65em;height:.65em;background:{c}"></i> new substation. Routes are approximate.').replace('{c}', COLOUR)


def near_route(g, projects, within=15):
    """The biggest new power projects within a few miles of the route."""
    pts = []
    for a, b in zip(points(g), points(g)[1:]):  # the route's points can be far apart, so measure from points a couple of miles apart along it
        n = max(1, int(miles(*a, *b) / 2))
        pts += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    pts.append(points(g)[-1])
    near = [(min(miles(p['lat'], p['lon'], *q) for q in pts), p) for p in projects if p['stage'] in ('building', 'approved', 'planned')]
    return sorted((p for m, p in near if m <= within), key=lambda p: -p['mw'])[:8]


def line_page(g, d, projects):
    subs = [t for t in d['substations'] if t['line'] == g['name']]
    what = {'undersea': 'a new undersea power cable', 'overhead': 'a new high-voltage line', 'upgrade': 'an upgrade to existing high-voltage lines'}[g['kind']]
    lead = f"{g['name']} is {what} between {g['from']} and {g['to']}. {g['note']}"
    tiles = [('Stage', *{'building': ('Being built', 'now'), 'approved': ('Approved', 'not built yet'), 'planning': ('In planning', 'waiting for a decision'),
                         'proposed': ('Proposed', 'application still to come')}[g['stage']], ''),
             ('Due to finish', g['due'] or 'Unknown', "the companies' target" if g['due'] else 'not published yet', ''),
             ('Length', length(g) or 'Unknown', f"{g['km']:,} km" if g['km'] else 'no single figure published', ''),
             ('Carries' if g['gw'] and 'volts' not in g['size'] else 'Voltage', g['size'], '', ''),
             ('From', *(g['from'].split(', ', 1) + [''])[:2], ''), ('To', *(g['to'].split(', ', 1) + [''])[:2], ''),
             ('Who is building it' if g['stage'] == 'building' else 'Who is planning it', g['who'], '', '')]
    body = [f'<h1>{esc(g["name"])}</h1>', f'<p class="lead">{esc(lead)}</p>', stations.tile_grid(tiles),
            f'<p class="more"><b>Read more:</b> <a href="{esc(g["source"])}" rel="nofollow">the source for these facts</a></p>',
            f'<div id="allmap" class="allmap" data-fit="1" data-map="[]" data-grid="{map_data([g], subs)}"><p>Loading the map&hellip;</p></div>'
            f'<p class="mapnote">{MAPNOTE} Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>' + stations.ALL_MAP_JS,
            f'<h2>Why it matters</h2><p>{WHY}</p>']
    if subs:
        body.append('<h2>New substations on this route</h2><ul class="list">' + ''.join(sub_item(t) for t in subs) + '</ul>')
    near = near_route(g, projects)
    if near:
        body.append('<h2>New power projects near the route</h2><p class="small">The biggest within about 15 miles.</p><ul class="list">' + ''.join(
            f'<li><a href="/station/{p["slug"]}/">{esc(p["name"])}</a>, {esc(mw_words(p["mw"]))} {esc(p["tech"])}, {stations.STAGE[p["stage"]]}</li>' for p in near) + '</ul>')
    body.append(f'<div class="card">{postcode_form("SW9 8AA")}<p class="small" style="margin:.6rem 0 0">See what\'s powering your postcode today.</p></div>')
    body.append('<p class="small"><a href="/future/#grid">Every new cable and substation</a> &middot; <a href="/future/">Future energy in Britain</a> &middot; <a href="/station/">Every power station, live</a></p>')
    return '\n'.join(body)


def build_pages(d, site, projects, modified, icons):
    """Writes a page for each cable and line. Returns their paths for the sitemap."""
    paths = []
    for g in d['lines']:
        p = path(g)
        (site / p).mkdir(parents=True, exist_ok=True)
        start = f"{g['name']}: {'new undersea cable' if g['kind'] == 'undersea' else 'high-voltage line upgrade' if g['kind'] == 'upgrade' else 'new high-voltage line'} from {g['from'].split(',')[0]} to {g['to'].split(',')[0]}, {LONG[g['stage']].lower()}."
        desc = start + ' Route map, dates and new substations.'
        title = next((g['name'] + t for t in (': route map, dates and substations', ': route map and dates', ': route map', '') if len(g['name'] + t) <= 60), g['name'])
        (site / p / 'index.html').write_text(stations.page(title, desc, p, line_page(g, d, projects),
                                                          [('Home', ''), ('Future energy', 'future/'), (g['name'], p)], modified, icons), encoding='utf8')
        paths.append(p)
    return paths
