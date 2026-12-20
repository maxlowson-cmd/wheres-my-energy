"""/data-centres/: Britain's planned and being-built data centres on a map, and how much power they'd need.

The list is curated in data/data_centres.json (no official database names them). tools/find_data_centres.py
finds new candidates each month from planning records and permits; the two-monthly check adds the real ones.
"""
import collections, datetime as dt, json, pathlib

import stations
from places import esc, mw_words, postcode_form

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


def buttons(projects):
    mw = collections.Counter()
    for p in projects:
        mw[p['stage']] += p['mw'] or 0
    def btn(f, label, total):
        return (f'<button type="button" data-f="{f}" title="{label}" aria-pressed="{"true" if f == "all" else "false"}">'
                f'<svg viewBox="0 0 24 24" aria-hidden="true" style="color:{"currentColor" if f == "all" else COLOURS[f]}">{ICONS[f]}</svg><b>{label}</b><span>{stations.gw(total)}</span></button>')
    return ('<div class="filters" role="group" aria-label="Show one stage">' + btn('all', 'All', sum(mw.values()))
            + ''.join(btn(f, NAMES[f], mw[f]) for f in STAGES if any(p['stage'] == f for p in projects)) + '</div>')


def build(site, icons, facts, grid_total, modified):
    """Writes site/data-centres/index.html. Returns its path for the sitemap."""
    data = json.loads((HERE / 'data' / 'data_centres.json').read_text(encoding='utf8'))
    per_home = facts['homes']['kwh_per_home']
    ps = [p for p in data['projects'] if p['stage'] in STAGES]
    by_size = sorted(ps, key=lambda p: -(p['mw'] or 0))
    total = sum(p['mw'] or 0 for p in ps)
    built = sum(p['mw'] or 0 for p in ps if p['stage'] == 'building')
    unknown = sum(1 for p in ps if not p['mw'])
    top = by_size[0]['mw'] or 1

    def size(p):
        return mw_words(p['mw']) if p['mw'] else 'Size not published'

    def line(p):
        bits = [size(p), LONG[p['stage']].lower() if p['stage'] != 'building' else 'being built', f"{p['place']}, {p['county']}" if p['place'] != p['county'] else p['county']]
        if p['who']:
            bits.append(p['who'])
        return ', '.join(bits)

    pts = [[p['lat'], p['lon'], p['name'], '', COLOURS[p['stage']], p['mw'] or 0, 0, p['stage'],
            esc(line(p)) + f"<br>{esc(p['address'])}" + (f"<br>Would use as much power as {homes(p['mw'], per_home)} homes, running flat out" if p['mw'] else '<br>How much power it needs: Unknown')]
           for p in by_size]
    dmap = (f'<div id="allmap" class="allmap" data-top="{top:.0f}" data-map="{esc(json.dumps(pts, ensure_ascii=False))}"><p>Loading the map&hellip;</p></div>'
            '<p class="mapnote">' + ' '.join(f'<span style="white-space:nowrap"><i style="display:inline-block;width:.7em;height:.7em;border-radius:50%;background:{COLOURS[s]};vertical-align:-.05em"></i> {NAMES[s]}</span>' for s in STAGES)
            + '. Bigger dot = more power. Pins sit on each site. Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>')
    share = 100 * total / grid_total if grid_total else 0
    lead = (f'Data centres being built or planned in Britain would need about <b>{stations.gw(total)}</b> of power: as much as {homes(total, per_home)} homes'
            + (f', or {share:.0f}% of the {stations.gw(grid_total)} Britain is using right now' if share >= 1 else '') + '.')
    sections = ''.join(
        f'<section><h2>{LONG[s]}</h2><ul class="list">'
        + ''.join(f'<li data-f="{s}"><b>{esc(p["name"])}</b> <span class="small">{esc(line(p))}. {esc(p["address"])}'
                  + (f'. {esc(p["note"])}' if p['note'] else '') + f' <a href="{esc(p["source"])}" rel="nofollow">source</a></span></li>'
                  for p in by_size if p['stage'] == s)
        + '</ul></section>' for s in STAGES if any(p['stage'] == s for p in ps))
    body = (f'<h1>Britain\'s planned data centres: where AI will need power</h1>'
            f'<p class="lead">{lead}</p>'
            f'<p>{stations.gw(built)} of that is being built now. The rest is approved, in planning or proposed, and not all of it will get built.'
            + (f' {unknown} sites haven\'t said how much power they need, so the real total is higher.' if unknown else '')
            + f' And these are only the projects made public: the energy regulator counts <a href="{QUEUE["url"]}" rel="nofollow">{QUEUE["projects"]} data centre projects asking for {QUEUE["gw"]:g} GW</a>'
            f' in the queue to connect to the grid ({QUEUE["when"]}), but keeps their names private.</p>'
            + '<div class="rankwrap"><i id="fsent"></i>' + buttons(ps) + dmap
            + '<div class="fl" id="flist"><h2>The biggest planned data centres</h2><ol class="list">'
            + ''.join(f'<li data-f="{p["stage"]}"><b>{esc(p["name"])}</b>, {esc(size(p))} <span class="small">{esc(p["place"])}</span></li>' for p in by_size[:10] if p['mw']) + '</ol>'
            + f'<div class="card">{postcode_form("SW9 8AA")}<p class="small" style="margin:.6rem 0 0">See what\'s powering your postcode today.</p></div>'
            + sections + '</div></div>' + stations.FILTER_JS + stations.ALL_MAP_JS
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
    return ['data-centres/']
