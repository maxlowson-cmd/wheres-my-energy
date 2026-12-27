"""/water/: where your tap water comes from. One page: search a town or postcode to see who supplies it, how much comes from
reservoirs, rivers and underground, the company's nearest reservoirs, and all of it on a map with the big pipes.

The data is data/water.json, made by hand with tools/make_water.py (sources and licences are listed there). The page loads it
only when someone searches or reaches the map. It stands alone, so it can move to its own site later (Max, 27 Dec 2026).
"""
import json, pathlib, shutil

import stations
from places import esc

HERE = pathlib.Path(__file__).resolve().parent
COLOURS = {'reservoir': '#2f7fb5', 'river': '#2aa198', 'ground': '#9a6b3f', 'other': '#8d8577'}
NAMES = {'reservoir': 'Reservoirs', 'river': 'Rivers', 'ground': 'Underground', 'other': 'Other'}
PIPE = '#c2257a'

CSS = """<style>
  .wres { margin: 1rem 0; } .wres h2 { margin-top: 0; } .wres h3 { font-size: 1.02rem; margin: 1.1rem 0 0; } .wres .bar { height: 22px; } .wres[hidden] { display: none; }
  .wlist { list-style: none; padding: 0; margin: .5rem 0 0; } .wlist li { display: flex; gap: .6rem; justify-content: space-between; border-top: 1px solid var(--line); padding: .45rem 0; }
  .wlist span { color: var(--muted); white-space: nowrap; font-size: .92rem; }
  .werr { color: #b3261e; margin: .5rem 0 0; } :root[data-theme="dark"] .werr { color: #ffb4ab; } @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .werr { color: #ffb4ab; } }
  .wkey i { display: inline-block; width: .75em; height: .75em; border-radius: 50%; vertical-align: -.05em; margin-right: .3em; } .wkey i.l { width: 1.4em; height: 0; border-radius: 0; border-top: 3px solid; vertical-align: .25em; }
  .wkey span { white-space: nowrap; margin-right: .8em; }
  .wco { border-top: 1px solid var(--line); padding: .7rem 0; } .wco h3 { margin: 0; font-size: 1.05rem; } .wco .bar { height: 10px; margin: .4rem 0; } .wco p { margin: .2rem 0; }
  @media (prefers-reduced-motion: no-preference) { .wres.in { animation: wres .35s ease-out; } @keyframes wres { from { opacity: 0; transform: translateY(10px); } } }
</style>"""

JS = """<script>""" + stations.WHEEL_JS + """
(function () {
  var COL = __COL__, NAME = __NAME__, PIPE = '__PIPE__', form = document.getElementById('wform'), input = document.getElementById('pc'), err = document.getElementById('werr'), res = document.getElementById('wres');
  var box = document.getElementById('wmap'), data, map, ready, shown, turn = 0;
  function make(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function get() { return data || (data = fetch('/water/water.json').then(function (r) { if (!r.ok) throw 0; return r.json(); }).catch(function (e) { data = null; throw e; })); }
  function miles(a, b, c, d) { var p = Math.PI / 180, h = Math.pow(Math.sin((c - a) * p / 2), 2) + Math.cos(a * p) * Math.cos(c * p) * Math.pow(Math.sin((d - b) * p / 2), 2); return 7917.5 * Math.asin(Math.sqrt(h)); }
  function size(ml) { return ml >= 1000 ? Math.round(ml / 1000).toLocaleString('en-GB') + ' billion litres' : ml ? ml + ' million litres' : ''; }

  /* the map: every reservoir and big pipe, and the searched supply area on top */
  function lib() {
    return ready || (ready = new Promise(function (ok, no) {
      var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/vendor/leaflet/leaflet.css'; document.head.appendChild(css);
      var js = document.createElement('script'); js.src = '/vendor/leaflet/leaflet.js'; js.onload = ok; js.onerror = no; document.head.appendChild(js);
    }));
  }
  function draw() {
    return Promise.all([get(), lib()]).then(function (x) {
      var d = x[0]; if (map) return d;
      var el = make('div', 'leaf big'); box.innerHTML = ''; box.appendChild(el);
      map = L.map(el, { scrollWheelZoom: false, tap: true, zoomSnap: .5 }).fitBounds([[50.0, -6.2], [57.6, 1.8]]);
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }).addTo(map);
      wmeWheel(map, el);
      d.pipes.forEach(function (p) {
        var pop = make('div'); pop.appendChild(make('b', '', p[0] || 'Water main')); pop.appendChild(make('br')); pop.appendChild(document.createTextNode(d.companies[p[1]].name + (p[0] ? ', about ' + Math.round(p[2]) + ' miles mapped' : '')));
        L.polyline(p[3], { color: PIPE, weight: 3, opacity: .9 }).addTo(map).bindPopup(pop);
        L.polyline(p[3], { color: PIPE, weight: 16, opacity: 0 }).addTo(map).bindPopup(pop);
      });
      d.reservoirs.forEach(function (r) {
        var pop = make('div'); pop.appendChild(make('b', '', r[2])); pop.appendChild(make('br'));
        pop.appendChild(document.createTextNode(r[4].map(function (c) { return d.companies[c].name; }).join(' and ') + (r[3] ? ', holds ' + size(r[3]) : '')));
        L.circleMarker([r[0], r[1]], { radius: 4 + 12 * Math.sqrt(r[3] / 199180), color: '#fff', weight: 1.5, fillColor: COL.reservoir, fillOpacity: .9 }).addTo(map).bindPopup(pop);
      });
      return d;
    });
  }
  function mark(d, x, near) {
    if (shown) shown.remove();
    shown = L.featureGroup();
    var b = L.latLngBounds([[x[0], x[1]]]);
    if (x[2] >= 0) { var a = L.polygon(d.areas[x[2]][2], { color: '#06704b', weight: 2.5, fillColor: '#06704b', fillOpacity: .15, interactive: false }); shown.addLayer(a); b.extend(a.getBounds()); }
    shown.addLayer(L.circleMarker([x[0], x[1]], { radius: 8, color: '#fff', weight: 3, fillColor: '#e4572e', fillOpacity: 1 }).bindPopup('Your search'));
    near.slice(0, 3).concat(near.slice().sort(function (p, q) { return q[1][3] - p[1][3]; }).slice(0, 1)).forEach(function (r) { b.extend([r[1][0], r[1][1]]); });
    shown.addTo(map); map.fitBounds(b, { padding: [24, 24], maxZoom: 11 });
  }

  function answer(d, x, label) {
    var co = d.companies[x[3]], s = co.split, apart = x[2] >= 0 && d.areas[x[2]][1];
    var near = apart ? [] : d.reservoirs.filter(function (r) { return r[4].indexOf(x[3]) >= 0; }).map(function (r) { return [miles(x[0], x[1], r[0], r[1]), r]; }).sort(function (a, b) { return a[0] - b[0]; });
    res.innerHTML = ''; res.appendChild(make('h2', '', 'Tap water in ' + label + ' comes from ' + co.name));
    if (x[4].length) res.appendChild(make('p', 'small', 'Some homes nearby are with ' + x[4].map(function (c) { return d.companies[c].name; }).join(' or ') + '. Your water bill says which.'));
    if (s) {
      var bar = make('div', 'bar'), key = make('ul', 'key'); bar.setAttribute('aria-hidden', 'true');
      Object.keys(NAME).filter(function (k) { return s[k] >= .005; }).sort(function (a, b) { return s[b] - s[a]; }).forEach(function (k) {
        var i = make('i'); i.style.cssText = 'width:' + 100 * s[k] + '%;background:' + COL[k]; bar.appendChild(i);
        var li = make('li'), dot = make('i'); dot.style.background = COL[k]; li.appendChild(dot); li.appendChild(document.createTextNode(NAME[k] + ' ')); li.appendChild(make('b', '', Math.round(100 * s[k]) + '%')); key.appendChild(li);
      });
      res.appendChild(bar); res.appendChild(key);
      res.appendChild(make('p', 'small', 'Across everywhere ' + (s.with || co.name) + (s.with ? ' supply' : ' supplies') + ', not just your area.' + (s.note ? ' ' + s.note : '')));
    } else res.appendChild(make('p', 'small', co.name + "'s split between reservoirs, rivers and underground water: Unknown."));
    if (near.length) {
      var list = function (title, rs) {
        res.appendChild(make('h3', '', title)); var ul = make('ul', 'wlist');
        rs.forEach(function (r) { var li = make('li'), m = Math.max(1, Math.round(r[0])); li.appendChild(make('b', '', r[1][2])); li.appendChild(make('span', '', m + (m > 1 ? ' miles away' : ' mile away'))); ul.appendChild(li); });
        res.appendChild(ul);
      };
      var close = near.slice(0, 3), rest = near.slice(3);
      list(rest.length ? 'Its reservoirs closest to you' : near.length > 1 ? 'Its reservoirs' : 'Its reservoir', close);
      if (rest.length && x[3] !== 'SCO') {  // the size of Scotland's lochs isn't published in a way we can rank
        var big = near.slice().sort(function (a, b) { return b[1][3] - a[1][3]; }).slice(0, 3);
        list('Its biggest reservoirs', big);
      }
      res.appendChild(make('p', 'small', 'Companies mix water from several places, so yours could come from any of their reservoirs, a river or a borehole.'));
    } else if (apart) res.appendChild(make('p', 'small', "Your area isn't joined to the company's big reservoirs, so none are listed."));
    var pipe = null;  // the closest big named pipe of theirs, if one runs nearby
    d.pipes.forEach(function (p) { if (p[0] && p[1] === x[3]) p[3].forEach(function (l) { l.forEach(function (q) { var m = miles(x[0], x[1], q[0], q[1]); if (m < 12 && (!pipe || m < pipe[0])) pipe = [m, p[0]]; }); }); });
    if (pipe) { var pm = Math.max(1, Math.round(pipe[0])); res.appendChild(make('p', '', 'A big pipe runs about ' + pm + (pm > 1 ? ' miles' : ' mile') + ' away: ' + pipe[1] + '.')); }
    var go = make('a', 'go', 'See it on the map'); go.href = '#wmap'; res.appendChild(go);
    res.hidden = false; res.classList.remove('in'); void res.offsetWidth; res.classList.add('in');
    draw().then(function () { mark(d, x, near); }).catch(function () {});
  }

  /* the district is all that's needed, and it's looked up in our own file; only a town's name goes to postcodes.io */
  function district(raw) {
    var t = raw.toUpperCase().trim(), m = t.match(/\\b([A-Z]{1,2}\\d[A-Z\\d]?)\\s*\\d[A-Z]{2}$/) || t.match(/^([A-Z]{1,2}\\d[A-Z\\d]?)(\\s*\\d[A-Z]?)?$/);
    return m && m[1];
  }
  function find(d, code) { return d.districts[code] || d.districts[code.replace(/[A-Z]$/, '')]; }
  function town(raw) {
    var name = raw.split(',')[0].trim(), norm = function (x) { return (x || '').toLowerCase().replace(/[^a-z]/g, ''); }, rank = { City: 0, Town: 1, 'Suburban Area': 2, Village: 3, Hamlet: 4 };
    return fetch('https://api.postcodes.io/places?q=' + encodeURIComponent(name) + '&limit=30').then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (j) {
      var exact = function (p) { return norm(p.name_1) === norm(name) || norm(p.name_2) === norm(name); };
      var all = (j.result || []).filter(function (p) { return p.outcode && p.country !== 'Northern Ireland'; });
      all.sort(function (a, b) { return exact(b) - exact(a) || (rank[a.local_type] == null ? 9 : rank[a.local_type]) - (rank[b.local_type] == null ? 9 : rank[b.local_type]); });
      return all[0] && { code: all[0].outcode.toUpperCase(), label: all[0].name_1 };
    });
  }
  function fail(text) { err.textContent = text; err.hidden = false; }
  function search(raw) {
    err.hidden = true; if (raw.replace(/[^a-z0-9]/gi, '').length < 2) return fail('Type a town or a postcode, like Leeds or LS1.');
    var me = ++turn, code = district(raw), btn = form.querySelector('button'); btn.disabled = true;
    Promise.all([get(), code ? { code: code, label: code } : town(raw)]).then(function (v) {
      if (me !== turn) return;
      var x = v[1] && find(v[0], v[1].code);
      if (x) answer(v[0], x, v[1].label); else fail(/^BT/.test(code || '') ? 'This only covers England, Scotland and Wales for now.' : "We couldn't find that place. Try the first half of a postcode, like LS1.");
    }).catch(function () { if (me === turn) fail("The search isn't working right now. Please try again in a minute."); }).then(function () { if (me === turn) btn.disabled = false; });
  }
  form.addEventListener('submit', function (e) { e.preventDefault(); search(input.value); });
  document.getElementById('wex').addEventListener('click', function () { input.value = 'SW1A'; search('SW1A'); });
  if ('IntersectionObserver' in window) { var io = new IntersectionObserver(function (e) { if (e[0].isIntersecting) { io.disconnect(); draw().catch(function () { box.innerHTML = '<p>The map could not load. Please try again in a minute.</p>'; }); } }, { rootMargin: '300px' }); io.observe(box); }
  else draw();
})();
</script>"""


def pct(v):
    return f'{100 * v:.0f}%'


def bar(split):
    return '<div class="bar" aria-hidden="true">' + ''.join(f'<i style="width:{100 * split[k]:.1f}%;background:{COLOURS[k]}"></i>' for k in sorted(NAMES, key=lambda k: -split[k]) if split[k] >= .005) + '</div>'


def company(code, c, d):
    """One supplier in the list: its split, its biggest reservoirs and its named pipes, as plain text that search engines can read."""
    s, rs = c['split'], sorted((r for r in d['reservoirs'] if code in r[4]), key=lambda r: -r[3])
    out = [f'<div class="wco"><h3>{esc(c["name"])}</h3>']
    if s:
        parts = [f'{NAMES[k].lower()} {pct(s[k])}' for k in sorted(NAMES, key=lambda k: -s[k]) if s[k] >= .005]
        when = {'most years': 'in most years'}.get(s['year'], s['year'])
        out.append(bar(s) + f'<p>{esc(", ".join(parts).capitalize())} <span class="small">({esc(when)}{", " + esc(s["with"]) + " together" if "with" in s else ""}'
                   + (f', <a href="{esc(s["url"])}" rel="nofollow">source</a>' if 'url' in s else '') + ')</span></p>')
    else:
        out.append('<p>Split between reservoirs, rivers and underground water: Unknown</p>')
    if rs:
        out.append(f'<p class="small">Reservoirs: {esc(", ".join(r[2] for r in rs[:6]))}{f" and {len(rs) - 6} more" if len(rs) > 6 else ""}</p>')
    ps = [p[0] for p in d['pipes'] if p[1] == code and p[0]]
    if ps:
        out.append(f'<p class="small">Big pipes: {esc(", ".join(ps[:6]))}</p>')
    return ''.join(out) + '</div>'


def build(site, icons, modified):
    """Writes site/water/index.html and the data file it reads. Returns the page's path for the sitemap."""
    d = json.loads((HERE / 'data' / 'water.json').read_text(encoding='utf8'))
    cos = sorted(((k, c) for k, c in d['companies'].items() if k != 'VWP'), key=lambda kc: kc[1]['name'])  # Veolia supplies one garrison town
    big = max(d['reservoirs'], key=lambda r: r[3])
    pipe_miles = sum(p[2] for p in d['pipes'])
    form = ('<form class="pc card" id="wform"><label for="pc" style="flex-basis:100%;font-weight:700">Search your town or postcode</label>'
            '<input id="pc" name="pc" placeholder="e.g. Leeds or LS1" autocomplete="address-level2" enterkeyhint="search"><button type="submit">Show me</button>'
            '<p class="werr" id="werr" role="alert" style="flex-basis:100%" hidden></p>'
            '<button type="button" id="wex" style="background:none;color:var(--brand);padding:4px 0">Or try Buckingham Palace</button></form>')
    key = (f'<p class="mapnote wkey"><span><i style="background:{COLOURS["reservoir"]}"></i>Reservoir or lake</span> <span><i class="l" style="color:{PIPE}"></i>Big pipe</span> '
           '<span><i style="background:#06704b"></i>Your supply area</span> Bigger dot = holds more water. Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>')
    js = JS.replace('__COL__', json.dumps(COLOURS)).replace('__NAME__', json.dumps(NAMES)).replace('__PIPE__', PIPE)
    body = (CSS + "<h1>Where does your water come from?</h1>" + form + '<div class="card wres" id="wres" aria-live="polite" hidden></div>'
            + f'<div class="stats"><div><b>{len(d["reservoirs"])}</b><span>reservoirs and lakes mapped</span></div><div><b>{round(pipe_miles, -1):,.0f} miles</b><span>of big pipes mapped</span></div>'
              f'<div><b>{esc(big[2])}</b><span>holds the most, {big[3] / 1000:.0f} billion litres</span></div></div>'
            + '<div id="wmap" class="allmap" style="margin-top:1rem;scroll-margin-top:12px"><p>Loading the map&hellip;</p></div>' + key
            + '<h2>Who supplies the water</h2><details class="more" style="margin-top:.4rem"><summary>Every big water company, and where its water comes from</summary>'
            + ''.join(company(k, c, d) for k, c in cos) + '</details>'
            + '<details class="more"><summary>About these figures</summary>'
              '<p>We find your supplier from the first half of your postcode, so homes near a border can be with a neighbouring company, and some new estates have a smaller one. Your water bill has the final word.</p>'
              '<p>The reservoirs, rivers and underground split covers each company\'s whole area for a year. Underground water comes from wells and boreholes, which aren\'t on the map. '
              'The map leaves out small reservoirs, and most pipes, because companies don\'t publish where those run.</p>'
              '<p class="small">Supply areas: contains Environment Agency information &copy; Environment Agency and/or database rights; some information used is &copy; water companies; &copy; Crown copyright and database rights 2025 AC0000807064, '
              '<a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/">Open Government Licence</a>. '
              'Welsh supply area, company reports and reservoir lists: the water companies, through <a href="https://www.streamwaterdata.co.uk/">Stream</a>, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>, simplified by us. '
              'Other reservoirs: Durant and Counsell (2018), <a href="https://doi.org/10.5285/f5a7d56c-cea0-4f00-b159-c3788a3b2b38">Inventory of reservoirs</a>, UK Centre for Ecology &amp; Hydrology, Open Government Licence. '
              'Pipes and some names: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, Open Database Licence. '
              'The combined <a href="/water/water.json">map data</a> is shared under the same Open Database Licence.</p></details>'
            + '<p>What about your electricity? <a href="/">See what\'s powering your area right now</a>.</p>' + js)
    out = site / 'water'
    out.mkdir(exist_ok=True)
    shutil.copy(HERE / 'data' / 'water.json', out / 'water.json')
    html = stations.page("Where does my water come from? Search by postcode",
                         'Type your town or postcode to see which company supplies your tap water, how much comes from reservoirs, rivers and underground, and where it is on a map.',
                         'water/', body, [('Home', ''), ('Water', 'water/')], modified, icons)
    (out / 'index.html').write_text(html.replace('data-page="station"', 'data-page="water"', 1), encoding='utf8')
    return ['water/']
