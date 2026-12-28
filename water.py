"""/water/: where your tap water comes from. One page: search a town or postcode to see who supplies it, how much comes from
reservoirs, rivers and underground, the company's nearest reservoirs, and all of it on a map with the big pipes.

The data is data/water.json, made by hand with tools/make_water.py (sources and licences are listed there). The page loads it
only when someone searches or reaches the map. How full the reservoirs are comes from data/levels.json, which tools/fetch_levels.py
updates every day. It stands alone, so it can move to its own site later (Max, 27 Dec 2026).
"""
import collections, datetime as dt, json, pathlib

import stations
from places import esc, miles, more, postcode_form, rows, slug

HERE = pathlib.Path(__file__).resolve().parent
COLOURS = {'reservoir': '#2f7fb5', 'river': '#2aa198', 'ground': '#9a6b3f', 'other': '#8d8577'}
NAMES = {'reservoir': 'Reservoirs', 'river': 'Rivers', 'ground': 'Underground', 'other': 'Other'}
PIPE = '#c2257a'
LEVELS = [(80, '#1b5f94', '80% full or more'), (60, '#4ba3d9', '60 to 79%'), (0, '#e39a26', 'Under 60%')]
DEEP = [('much lower than normal for the time of year', '#b4530a', 'much lower'), ('lower than normal for the time of year', '#e39a26', 'lower'), ('normal for the time of year', '#4ba3d9', 'normal'),
        ('higher than normal for the time of year', '#1b5f94', 'higher'), ('much higher than normal for the time of year', '#0f3a5f', 'much higher')]
NO_LEVEL = '#8b979e'
# the Met Office's three-month outlook, in our words. It gives a lean, not numbers we can use, so it sits beside the odds. Not shown after "until"
OUTLOOK = {'until': '2027-01-31', 'text': 'The Met Office outlook for January to March leans dry, mostly in the north and west, so reservoirs there could fill later than this.',
           'url': 'https://www.metoffice.gov.uk/services/government/contingency-planners'}

CSS = """<style>
  .wres { margin: 1rem 0; } .wres h2 { margin-top: 0; } .wres h3 { font-size: 1.02rem; margin: 1.1rem 0 0; } .wres .bar { height: 22px; } .wres[hidden] { display: none; }
  .wlist { list-style: none; padding: 0; margin: .5rem 0 0; } .wlist li { display: flex; flex-wrap: wrap; gap: .1rem .6rem; justify-content: space-between; border-top: 1px solid var(--line); padding: .45rem 0; }
  .wlist span { color: var(--muted); white-space: nowrap; font-size: .92rem; }
  .wlist li > a { flex: 1 1 0; } .wres .wlist .bar { flex: 0 0 100%; height: 10px; margin: .3rem 0 .15rem; background: var(--line); }
  .werr { color: #b3261e; margin: .5rem 0 0; } :root[data-theme="dark"] .werr { color: #ffb4ab; } @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .werr { color: #ffb4ab; } }
  .wkey i { display: inline-block; width: .75em; height: .75em; border-radius: 50%; vertical-align: -.05em; margin-right: .3em; } .wkey i.l { width: 1.4em; height: 0; border-radius: 0; border-top: 3px solid; vertical-align: .25em; }
  .wkey span { white-space: nowrap; margin-right: .8em; }
  .wco { border-top: 1px solid var(--line); padding: .7rem 0; } .wco h3 { margin: 0; font-size: 1.05rem; } .wco .bar { height: 10px; margin: .4rem 0; } .wco p { margin: .2rem 0; }
  .wlev { border-top: 1px solid var(--line); padding: .7rem 0; } .wlev h3 { margin: 0; font-size: 1.05rem; display: flex; justify-content: space-between; gap: .6rem; } .wlev .bar { height: 12px; margin: .4rem 0; background: var(--line); } .wlev p { margin: .2rem 0; }
  .wlev { padding: .55rem 0; } .wlev h3 { font-size: 1rem; }
  /* blue is what's there, hatched is what's missing up to the normal level for now */
  .wfull { position: relative; } .wfull i { background: #2f7fb5; } .wfull i + i { background: repeating-linear-gradient(135deg, var(--muted) 0 2px, transparent 2px 6px); } .wfull s { position: absolute; top: 0; bottom: 0; width: 2px; background: #fff; }
  .wlev .wnorm, .wres .wnorm { position: relative; flex: 0 0 100%; height: 1.25em; margin: 0; font-size: .85rem; line-height: 1.25; color: var(--muted); } .wnorm span { position: absolute; transform: translateX(-100%); white-space: nowrap; }
  .wpop p { margin: .35rem 0 0; }
  @media (prefers-reduced-motion: no-preference) { .wres.in { animation: wres .35s ease-out; } @keyframes wres { from { opacity: 0; transform: translateY(10px); } } }
</style>"""

JS = """<script>""" + stations.WHEEL_JS + """
(function () {
  var COL = __COL__, NAME = __NAME__, PIPE = '__PIPE__', LEV = __LEV__, DEEP = __DEEP__, form = document.getElementById('wform'), input = document.getElementById('pc'), err = document.getElementById('werr'), res = document.getElementById('wres');
  var box = document.getElementById('wmap'), data, map, ready, shown, turn = 0;
  function make(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function link(to, text) { var a = make('a'); a.href = '/water/' + to + '/'; a.appendChild(make('b', '', text)); return a; }
  function more(to) { var p = make('p'), a = make('a', '', 'Read more \u203a'); a.href = '/water/' + to + '/'; p.appendChild(a); return p; }
  function load(u) { return fetch(u).then(function (r) { if (!r.ok) throw 0; return r.json(); }); }
  function get() {  /* the map still works if the levels can't be loaded */
    return data || (data = Promise.all([load('/water/water.json'), load('/water/levels.json').catch(function () { return []; }), load('/water/ground.json').catch(function () { return []; })]).then(function (x) {
      x[1].forEach(function (p) { p.reservoirs.forEach(function (n) { x[0].reservoirs.forEach(function (r) { if (r[2] === n[0] && Math.abs(r[0] - n[1]) < .2) r.level = p; }); }); });
      x[0].ground = x[2]; return x[0];
    }).catch(function (e) { data = null; throw e; }));
  }
  function shade(r) { for (var i = 0; r.level && i < LEV.length; i++) if (r.level.full >= LEV[i][0]) return LEV[i][1]; return '__NO__'; }
  function full(r) { return r.level ? (r.level.reservoirs.length > 1 ? r.level.name + ': ' : '') + (r.level.est ? 'about ' : '') + r.level.full + '% full' : ''; }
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
        var pop = make('div'); pop.appendChild(p[4] ? link(p[4], p[0]) : make('b', '', 'Water main')); pop.appendChild(make('br')); pop.appendChild(document.createTextNode(d.companies[p[1]].name + (p[0] ? ', about ' + Math.round(p[2]) + ' miles mapped' : '')));
        if (p[4]) pop.appendChild(more(p[4]));
        L.polyline(p[3], { color: PIPE, weight: 3, opacity: .9 }).addTo(map).bindPopup(pop);
        L.polyline(p[3], { color: PIPE, weight: 16, opacity: 0 }).addTo(map).bindPopup(pop);
      });
      d.reservoirs.forEach(function (r) {
        var pop = make('div'); pop.appendChild(link(r[5], r[2])); pop.appendChild(make('br'));
        pop.appendChild(document.createTextNode(r[4].map(function (c) { return d.companies[c].name; }).join(' and ') + (r[3] ? ', holds ' + size(r[3]) : '')));
        pop.className = 'wpop'; pop.appendChild(make('p', '', r.level ? full(r).replace(/^a/, 'A') + ' on ' + r.level.on : 'How full: Unknown'));
        if (r.level) r.level.say.slice(0, 2).forEach(function (t) { pop.appendChild(make('p', '', t)); });
        pop.appendChild(more(r[5]));
        L.circleMarker([r[0], r[1]], { radius: 4 + 12 * Math.sqrt(r[3] / 199180), color: '#fff', weight: 1.5, fillColor: shade(r), fillOpacity: .95 }).addTo(map).bindPopup(pop, { maxWidth: 230, autoPanPaddingTopLeft: [52, 10] });
      });
      return d;
    });
  }
  /* boreholes near the search: [latitude, longitude, name, -2 (much lower than normal) to 2, day] */
  function wells(d, x) { return d.ground.map(function (g) { return [miles(x[0], x[1], g[0], g[1]), g]; }).filter(function (g) { return g[0] <= 20; }).sort(function (a, b) { return a[0] - b[0]; }).slice(0, 3); }
  function mark(d, x, near) {
    if (shown) shown.remove();
    shown = L.featureGroup();
    var b = L.latLngBounds([[x[0], x[1]]]);
    if (x[2] >= 0) { var a = L.polygon(d.areas[x[2]][2], { color: '#06704b', weight: 2.5, fillColor: '#06704b', fillOpacity: .15, interactive: false }); shown.addLayer(a); b.extend(a.getBounds()); }
    shown.addLayer(L.circleMarker([x[0], x[1]], { radius: 8, color: '#fff', weight: 3, fillColor: '#e4572e', fillOpacity: 1 }).bindPopup('Your search'));
    wells(d, x).forEach(function (g) {
      var pop = make('div', 'wpop'); pop.appendChild(make('b', '', g[1][2] + ' borehole')); pop.appendChild(make('p', '', 'Underground water: ' + DEEP[g[1][3] + 2][0] + ' on ' + g[1][4])); b.extend([g[1][0], g[1][1]]);
      shown.addLayer(L.marker([g[1][0], g[1][1]], { icon: L.divIcon({ className: '', iconSize: [16, 16], html: '<i style="display:block;width:12px;height:12px;border:2px solid #fff;transform:rotate(45deg);background:' + DEEP[g[1][3] + 2][1] + '"></i>' }), title: g[1][2] + ' borehole', alt: g[1][2] + ' borehole' }).bindPopup(pop));
    });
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
        rs.forEach(function (r) { var li = make('li'), m = Math.max(1, Math.round(r[0])); li.appendChild(link(r[1][5], r[1][2])); li.appendChild(make('span', '', (r[1].level ? (r[1].level.est ? 'about ' : '') + r[1].level.full + '% full, ' : 'level unknown, ') + m + (m > 1 ? ' miles away' : ' mile away')));
          if (r[1].level) { var v = r[1].level, b = make('div', 'bar wfull'), f = make('i'); b.setAttribute('aria-hidden', 'true'); f.style.width = v.full + '%'; b.appendChild(f); li.appendChild(b);
            if (v.normal != null) { var up = v.normal > v.full, g = make(up ? 'i' : 's'), w = make('span', '', 'Usually ' + v.normal + '% by now'), wn = make('p', 'wnorm'); g.style[up ? 'width' : 'left'] = (up ? v.normal - v.full : v.normal) + '%'; b.appendChild(g); w.style.left = 'max(9rem,' + v.normal + '%)'; wn.appendChild(w); li.appendChild(wn); } } ul.appendChild(li); });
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
    var deep = wells(d, x);
    if (deep.length && !(s && s.ground < .005)) {
      var all = deep.map(function (g) { return g[1][3]; }).sort(function (a, b) { return a - b; }), half = all.length / 2, mid = Math.trunc((all[Math.ceil(half) - 1] + all[Math.floor(half)]) / 2), dl = make('ul', 'wlist');
      res.appendChild(make('h3', '', 'Is the water under you high or low?'));
      res.appendChild(make('p', '', all[0] < 0 && all[all.length - 1] > 0 ? 'It depends where you measure: near you, some underground water is higher than normal for the time of year and some is lower.' : 'Underground water near you is ' + DEEP[mid + 2][0] + '.'));
      deep.forEach(function (g) { var li = make('li'), n = make('b', '', g[1][2]), dot = make('i'), m = Math.max(1, Math.round(g[0])); dot.style.cssText = 'display:inline-block;width:.6em;height:.6em;margin-right:.55em;transform:rotate(45deg);background:' + DEEP[g[1][3] + 2][1]; n.insertBefore(dot, n.firstChild); n.style.flex = '1 1 0'; li.appendChild(n); li.appendChild(make('span', '', DEEP[g[1][3] + 2][2] + ', ' + m + (m > 1 ? ' miles away' : ' mile away'))); dl.appendChild(li); });
      res.appendChild(dl); res.appendChild(make('p', 'small', 'Measured in boreholes, and compared with the same time in past years.'));
    } else if (s && s.ground >= .005) res.appendChild(make('p', 'small', 'Underground water level near you: Unknown. ' + (d.ground.length ? 'We have no borehole within 20 miles with enough history.' : '')));
    var pipe = null;  // the closest big named pipe of theirs, if one runs nearby
    d.pipes.forEach(function (p) { if (p[0] && p[1] === x[3]) p[3].forEach(function (l) { l.forEach(function (q) { var m = miles(x[0], x[1], q[0], q[1]); if (m < 12 && (!pipe || m < pipe[0])) pipe = [m, p[0]]; }); }); });
    if (pipe) { var pm = Math.max(1, Math.round(pipe[0])); res.appendChild(make('p', '', 'A big pipe runs about ' + pm + (pm > 1 ? ' miles' : ' mile') + ' away: ' + pipe[1] + '.')); }
    var go = make('a', 'go', 'See it on the map'); go.href = '#wmap'; res.appendChild(go);
    res.hidden = false; res.classList.remove('in'); void res.offsetWidth; res.classList.add('in');
    draw().then(function () { mark(d, x, near); }).catch(function () {});
  }

  /* the district is all that's needed, and it's looked up in our own file; only a town's name goes to postcodes.io */
  function district(raw) {  /* a full postcode anywhere, even inside an address, gives its first half; no need to shorten it */
    var t = raw.toUpperCase().trim(), all = t.match(/\\b[A-Z]{1,2}\\d[A-Z\\d]?\\s*\\d[A-Z]{2}\\b/g), m = all && all[all.length - 1].match(/^([A-Z]{1,2}\\d[A-Z\\d]?)\\s*\\d[A-Z]{2}$/);
    return (m || t.match(/^([A-Z]{1,2}\\d[A-Z\\d]?)(\\s*\\d[A-Z]?)?$/) || [])[1];
  }
  function find(d, code) { return d.districts[code] || d.districts[code.replace(/[A-Z]$/, '')]; }
  /* a town, with its county if typed (Melbourne, Derbyshire). Towns that share a name are labelled with their county, so people can see which one we found */
  function town(raw) {
    var parts = raw.split(','), name = parts[0].trim(), norm = function (x) { return (x || '').toLowerCase().replace(/[^a-z]/g, ''); }, hint = norm(parts.slice(1).join(' ')), rank = { City: 0, Town: 1, 'Suburban Area': 2, Village: 3, Hamlet: 4 };
    var called = function (p) { return norm(p.name_2) === norm(name) && norm(p.name_1) !== norm(name) ? p.name_2 : p.name_1; };
    var county = function (p) { return [p.county_unitary, p.district_borough, p.region].filter(function (w) { return w && norm(w).indexOf(norm(called(p))) < 0; })[0] || ''; };
    var fits = function (p) { return !!hint && [p.county_unitary, p.district_borough, p.region, p.name_2].some(function (w) { w = norm(w); return !!w && (w.indexOf(hint) >= 0 || hint.indexOf(w) >= 0); }); };
    return fetch('https://api.postcodes.io/places?q=' + encodeURIComponent(name) + '&limit=30').then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (j) {
      var exact = function (p) { return norm(p.name_1) === norm(name) || norm(p.name_2) === norm(name); };
      var all = (j.result || []).filter(function (p) { return p.outcode && p.country !== 'Northern Ireland'; });
      all.sort(function (a, b) { return fits(b) - fits(a) || exact(b) - exact(a) || (rank[a.local_type] == null ? 9 : rank[a.local_type]) - (rank[b.local_type] == null ? 9 : rank[b.local_type]); });
      var r = function (q) { return rank[q.local_type] == null ? 9 : rank[q.local_type]; };
      var p = all[0], twins = p && all.filter(function (q) { return q !== p && exact(q) && r(q) <= r(p) && county(q) !== county(p); }).length;
      return p && { code: p.outcode.toUpperCase(), label: called(p) + ((twins || fits(p)) && county(p) ? ', ' + county(p) : '') };
    });
  }
  function fail(text) { err.textContent = text; err.hidden = false; res.hidden = true; }
  /* our district list misses some real districts, so ask postcodes.io where the district is and use the nearest one we have. Only the district is sent */
  function nearest(d, code) {
    return fetch('https://api.postcodes.io/outcodes/' + encodeURIComponent(code)).then(function (r) { return r.ok ? r.json() : {}; }).then(function (j) {
      var p = j.result, best = null, gap = Infinity;
      if (!p || p.latitude == null) return null;
      Object.keys(d.districts).forEach(function (k) {
        var x = d.districts[k], dy = x[0] - p.latitude, dx = (x[1] - p.longitude) * Math.cos(p.latitude * Math.PI / 180), g = dx * dx + dy * dy;
        if (g < gap) { gap = g; best = x; }
      });
      return gap < 0.04 ? best : null;  /* within about 20 km */
    }).catch(function () { return null; });
  }
  function search(raw) {
    err.hidden = true; if (raw.replace(/[^a-z0-9]/gi, '').length < 2) return fail('Type a town or a postcode, like Leeds or LS1.');
    var me = ++turn, code = district(raw), btn = form.querySelector('button'); btn.disabled = true;
    Promise.all([get(), input.dataset.label === raw && input.dataset.outcode ? { code: input.dataset.outcode, label: raw } : code ? { code: code, label: code } : town(raw)]).then(function (v) {
      if (me !== turn) return;
      var x = v[1] && find(v[0], v[1].code);
      return (x || !v[1] || /^BT/.test(v[1].code) ? Promise.resolve(x) : nearest(v[0], v[1].code)).then(function (x) {
        if (me !== turn) return;
        if (x) answer(v[0], x, v[1].label); else fail(/^BT/.test(code || '') ? 'This only covers England, Scotland and Wales for now.' : "We couldn't find that place. Try a nearby town, or your postcode.");
      });
    }).catch(function () { if (me === turn) fail("The search isn't working right now. Please try again in a minute."); }).then(function () { if (me === turn) btn.disabled = false; });
  }
  form.addEventListener('submit', function (e) { e.preventDefault(); search(input.value); });
  document.getElementById('wex').addEventListener('click', function () { input.value = 'SW1A'; search('SW1A'); });
  if ('IntersectionObserver' in window) { var io = new IntersectionObserver(function (e) { if (e[0].isIntersecting) { io.disconnect(); draw().catch(function () { box.innerHTML = '<p>The map could not load. Please try again in a minute.</p>'; }); } }, { rootMargin: '300px' }); io.observe(box); }
  else draw();
})();
</script>"""


def say(p, today):
    """What to tell people about one reservoir: when it's likely to fill, the rain that takes, and what's forecast. Plain sentences, each making sense alone."""
    out = []
    if p.get('normal') is not None:
        out.append(f"Normal for this time of year is {p['normal']}%." + (f" This time last year it was {p['year_ago']}%." if p.get('year_ago') is not None else ''))
    if p['full'] >= 97:
        return ['Full now.' if p['full'] >= 99.5 else 'As good as full.'] + out
    if p.get('held'):
        return out + ['Kept a little below full in winter, to leave room for flood water.']
    if not p.get('odds'):
        return out
    e = next((e for e in p['odds'] if e['chance'] >= .6), p['odds'][-1])
    month, n = f"{dt.date.fromisoformat(e['by']):%B}", min(9, max(1, round(10 * e['chance'])))
    out.append(f'Likely to be full by the end of {month}, with about {"an" if n == 8 else "a"} {n} in 10 chance.' if e['chance'] >= .6 else f'Could be full by the end of {month}, with roughly even odds.' if e['chance'] >= .4
           else f'Unlikely to fill by the end of {month}, with about a {n} in 10 chance.')
    if p['mm']:
        out.append(f"It needs about {max(10, round(e['need'] * e['normal'], -1)):.0f} mm of rain by then. Normal is {round(e['normal'], -1):.0f} mm.")
    else:
        share = e['need']
        out.append('It needs ' + ('about a quarter of' if share < .375 else 'about half' if share < .625 else 'about three quarters of' if share < .875 else 'about' if share < 1.125 else f'about {share:.1f} times') + ' the normal rain by then.')
    if 'next' in p and p['mm']:
        out.append(f"About {p['next']} mm is forecast in the next two weeks.")
    return out


def day(iso):
    d = dt.date.fromisoformat(iso)
    return f'{d.day} {d:%B}'


def levels(today):
    """Every reservoir we have a level for, emptiest first, ready for the page and the map."""
    f = HERE / 'data' / 'levels.json'
    if not f.exists():
        return []
    d = json.loads(f.read_text(encoding='utf8'))
    late = (today - dt.date.fromisoformat(d['made'])).days > 2  # the daily update has stopped, so its forecast is out of date
    out = []
    for key, p in d['places'].items():
        if late:
            p.pop('next', None)
        if (today - dt.date.fromisoformat(p['on'])).days <= 45:
            out.append({'key': key, 'seen': d['seen'].get(key, {}), 'raw': p, 'name': p['name'], 'reservoirs': p['reservoirs'], 'full': p['full'], 'on': day(p['on']), 'was': p.get('was'), 'say': say(p, today)})
    return sorted(out + estimates(today), key=lambda p: (p['full'], p['name']))


def estimates(today):
    """Reservoirs with no published level, from how high a satellite sees the water. To the nearest 5%, and always shown as "about"."""
    f, g = HERE / 'data' / 'heights.json', HERE / 'data' / 'heights_list.json'
    if not f.exists() or not g.exists():
        return []
    listed = {f"{p['name']}|{p['lat']}": p for p in json.loads(g.read_text(encoding='utf8'))['places']}
    out = []
    for key, p in json.loads(f.read_text(encoding='utf8'))['places'].items():
        name, lat = key.rsplit('|', 1)
        if key in listed and (today - dt.date.fromisoformat(p['on'])).days <= 45:
            out.append({'key': key, 'est': True, 'checked': listed[key]['checked'], 'gauge': 'gauge' in listed[key], 'seen': {}, 'raw': p, 'name': name, 'reservoirs': [[name, float(lat)]], 'full': p['full'], 'on': day(p['on']), 'was': p['was'],
                        'say': ['Our estimate, from ' + ("the reservoir's own height gauge." if 'gauge' in listed[key] else 'satellite readings of the water height.')] + ([f"This time last year it was about {p['year_ago']}%."] if p['year_ago'] is not None else [])})
    return out


def ground(today):
    """Boreholes with a reading in the last 45 days, for the page: [latitude, longitude, name, -2 (much lower than normal) to 2, day]."""
    f, g = HERE / 'data' / 'ground.json', HERE / 'data' / 'ground_list.json'
    if not f.exists() or not g.exists():
        return []
    now, out = json.loads(f.read_text(encoding='utf8'))['levels'], []
    for p in json.loads(g.read_text(encoding='utf8'))['places']:
        on, _, rank = now.get(p['measure'], (None, None, None))
        if rank is not None and (today - dt.date.fromisoformat(on)).days <= 45:
            out.append([p['lat'], p['lon'], p['name'], rank, day(on)])
    return out


def satellite():
    f = HERE / 'data' / 'heights_list.json'
    if not f.exists():
        return ''
    c = json.loads(f.read_text(encoding='utf8'))['check']
    return (f'<p>Levels marked "about" are our own estimates. The SWOT satellite measures how high the water is, and we compare that with the highest it has usually reached since July 2023 and the reservoir\'s size. '
            f'At {c["reservoirs"]} reservoirs where levels are published, the estimates were typically {round(c["typical"])} points out, and {round(100 * c["within10"])}% were within 10 points. '
            'Satellite data: NASA and CNES SWOT, through PO.DAAC. Lake list: <a href="https://zenodo.org/records/23718039">Global Lake Storage Phenology</a>, CC BY 4.0.</p>')


def about(p):
    return ('about ' if p.get('est') else '') + f"{p['full']}%"


def level(p, to=None):
    """One bar: blue for how full, hatched for what's missing up to normal for now. The words are on the reservoir's own page; a group has none, so it keeps them here."""
    normal, full = p['raw'].get('normal'), p['full']
    rest = '' if normal is None else f'<i style="width:{normal - full}%"></i>' if normal > full else f'<s style="left:{normal}%"></s>'
    return (f'<div class="wlev"><h3><span>{f'<a href="/water/{to}/">{esc(p["name"])}</a>' if to else esc(p["name"])}</span><span>{about(p)} full</span></h3><div class="bar wfull" aria-hidden="true"><i style="width:{full}%"></i>{rest}</div>'
            + (f'<p class="wnorm"><span style="left:max(9rem,{normal}%)">Usually {normal}% by now</span></p>' if normal is not None else '') + '</div>')


def how_full(ls, today, d):
    """The levels section: the six emptiest, then all of them. People want to know which are low (Max, 28 Dec 2026)."""
    if not ls:
        return '', ''
    at = {(r[2], r[0]): r[5] for r in d['reservoirs']}
    to = {p['name']: at[tuple(p['reservoirs'][0])] for p in ls if len(p['reservoirs']) == 1}  # a group has no one page to go to
    odds = any('by the end of' in t for p in ls for t in p['say'])
    ahead = any('forecast' in t for p in ls for t in p['say'])
    out = ['<h2>Which reservoirs are emptiest?</h2>', ''.join(level(p, to.get(p['name'])) for p in [q for q in ls if not q.get('est') or q['checked']][:6]),
           f'<details class="more"><summary>All {len(ls)} we have levels for, emptiest first</summary>' + ''.join(level(p, to.get(p['name'])) + ('' if to.get(p['name']) else f'<p class="small">{esc(" ".join(p["say"]))}</p>') for p in ls) + '</details>']
    notes = []
    if odds and today <= dt.date.fromisoformat(OUTLOOK['until']):
        notes.append(f'<p>{esc(OUTLOOK["text"])} <a href="{esc(OUTLOOK["url"])}" rel="nofollow">Met Office</a></p>')
    ours = [p for p in ls if not p.get('est')] or ls
    newest = max(ours, key=lambda p: sum(q['on'] == p['on'] for q in ours))['on']
    notes.append(f'<p>Most published levels are from {newest} and are updated weekly.' + (' Levels marked "about" are our estimates from satellite readings, updated every week or two.' if len(ours) < len(ls) else '') + (' The chances are our estimates, from the level now, how fast it is rising' + (', the local forecast' if ahead else '') + ' and the rain in past winters.' if odds else ' Reservoirs usually fill up between October and April.') + '</p>')
    return ''.join(out), ''.join(notes)


def pct(v):
    return f'{100 * v:.0f}%'


def bar(split):
    return '<div class="bar" aria-hidden="true">' + ''.join(f'<i style="width:{100 * split[k]:.1f}%;background:{COLOURS[k]}"></i>' for k in sorted(NAMES, key=lambda k: -split[k]) if split[k] >= .005) + '</div>'


def company(code, c, d):
    """One supplier in the list: its split, its reservoirs, biggest first, and its named pipes, each linked to its own page."""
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
        out.append(f'<p class="small">Reservoirs: {", ".join(f'<a href="/water/{r[5]}/">{esc(r[2])}</a>' for r in rs)}</p>')
    ps = [p for p in d['pipes'] if p[1] == code and p[0]]
    if ps:
        out.append(f'<p class="small">Big pipes: {", ".join(f'<a href="/water/{p[4]}/">{esc(p[0])}</a>' for p in ps)}</p>')
    return ''.join(out) + '</div>'


def name_pages(d):
    """Give every reservoir, and every pipe with a name, the address of its own page: r[5] and p[4]. Two with the same name get their company's name too."""
    things = d['reservoirs'] + [p for p in d['pipes'] if p[0]]
    name, co = (lambda t: slug(t[2] if len(t) == 5 else t[0])), (lambda t: t[4][0] if len(t) == 5 else t[1])
    count = collections.Counter(map(name, things))
    for t, s in [(t, name(t) + ('-' + slug(d['companies'][co(t)]['name']) if count[name(t)] > 1 else '')) for t in things]:
        t.append(s)
    assert len({t[-1] for t in things}) == len(things)


def holds(ml):
    return 'Unknown' if not ml else f'{ml / 1000:,.0f} billion litres' if ml >= 1000 else f'{ml} million litres'


LIST_FROM_CEH = {'TWS', 'YWS', 'WXW', 'BWX', 'SEW', 'AFW', 'SCO', 'SWS'}  # as in tools/make_water.py: these companies' sizes come from the national inventory
STREAM = ('The water companies, through Stream', 'https://www.streamwaterdata.co.uk/')
CEH = ('UK Centre for Ecology & Hydrology, Inventory of reservoirs', 'https://doi.org/10.5285/f5a7d56c-cea0-4f00-b159-c3788a3b2b38')
EA = ('Environment Agency weekly reports', 'https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports')
GAUGE = ('Environment Agency river and sea levels', 'https://environment.data.gov.uk/flood-monitoring/doc/reference')
SWOT = ('SWOT satellite heights, NASA and CNES', 'https://podaac.github.io/hydrocron/')
MONTHLY = ('Environment Agency monthly water situation reports', 'https://www.gov.uk/government/collections/water-situation-reports-for-england')
OSM = ('OpenStreetMap contributors', 'https://www.openstreetmap.org/copyright')


def sources(used, note=''):
    """Where each figure on a page comes from, with a link to it."""
    return more('Where these figures come from', '<ul class="list">' + ''.join(f'<li>{esc(what)}: <a href="{esc(url)}" rel="nofollow">{esc(name)}</a></li>' for what, (name, url) in used) + '</ul>' + note)


def ending():
    return (f'<div class="card">{postcode_form("Leeds")}</div>'
            '<p class="small"><a href="/water/">Find out where your water comes from</a></p>')


def map_box(data, note):
    return (f'<div class="maps osm" data-map="{esc(json.dumps(data, ensure_ascii=False))}"><p class="small">Loading the map&hellip;</p></div>'
            f'<p class="mapnote">{note} Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>' + stations.OSM_JS)


def reservoir_page(r, p, d):
    """One reservoir: how full it is, when it's likely to fill, the levels so far, who it supplies, where it is and where the figures come from."""
    names = [d['companies'][c]['name'] for c in r[4]]
    who, group = ' and '.join(names), p and len(p['reservoirs']) > 1
    what = f'{r[2]} is ' + (f'shared by {who}.' if len(names) > 1 else f'one of the reservoirs {who} uses.')
    lead = what + (f' It holds {holds(r[3])} when full.' if r[3] else '')
    e = p and next((e for e in p['raw'].get('odds', []) if e['chance'] >= .6), (p['raw'].get('odds') or [None])[-1])
    est = p and p.get('est')
    tiles = [('How full', about(p).capitalize() if p else 'Unknown', (f"across the {p['name']}, " if group else '') + f"on {p['on']}" + (', our estimate' if est else '') if p else 'no current level is published', '')]
    if p and p['raw'].get('normal') is not None:
        gap = p['full'] - p['raw']['normal']
        tiles.append(('Normal for now', f"{p['raw']['normal']}%", (f"it's {abs(gap)} points {'above' if gap > 0 else 'below'} that" if abs(gap) > 1 else f"it's {abs(gap)} point {'above' if gap > 0 else 'below'} that" if gap else "it's spot on"), ''))
    if p and p['raw'].get('year_ago') is not None:
        gap = p['full'] - p['raw']['year_ago']
        tiles.append(('This time last year', ('About ' if est else '') + f"{p['raw']['year_ago']}%", f"it's {'about ' if est else ''}{abs(gap)} point{'s' if abs(gap) > 1 else ''} {'higher' if gap > 0 else 'lower'} now" if gap else 'the same as now', ''))
    if p and p['was'] is not None:
        tiles.append(('Six weeks earlier', ('About ' if est else '') + f"{p['was']}%", f"{'up' if p['full'] > p['was'] else 'down'} {abs(p['full'] - p['was'])} points" if p['full'] != p['was'] else 'no change', ''))
    if e:
        month = f"{dt.date.fromisoformat(e['by']):%B}"
        tiles.append((f'Full by the end of {month}', f"{min(9, max(1, round(10 * e['chance'])))} in 10", 'chance, our estimate', ''))
        if p['raw']['mm']:
            tiles.append(('Rain it needs', f"{max(10, round(e['need'] * e['normal'], -1)):.0f} mm", f"by the end of {month}. Normal is {round(e['normal'], -1):.0f} mm", ''))
            if 'next' in p['raw']:
                tiles.append(('Rain forecast', f"{p['raw']['next']} mm", 'in the next two weeks', ''))
    tiles.append(('Holds', holds(r[3]), 'when full' if r[3] else 'not published', ''))
    body = [f'<h1>{esc(r[2])}</h1>', f'<p class="lead">{esc(lead)}</p>', stations.fact_cards(tiles)]
    how = ''
    if p:
        if est:
            how = ('<p>No level is published for this reservoir, so we estimate it from ' + ('the Environment Agency\'s water height gauge there. ' if p['gauge'] else 'satellite readings of the water height. ')
                        + ('We checked it here against the company\'s own past levels.' if p['checked'] else 'It hasn\'t been checked here against the company\'s own levels.') + '</p>')
        elif not e and p['say']:
            body.append(f'<p>{esc(next((t for t in p["say"] if "Normal" not in t), ""))}</p>')
        line = [x for x in p['raw'].get('line', []) if x[1] is not None]
        if len(line) >= 6:
            body.append(f'<h2>{"The past year" if est else "The past year and what&#39;s next"}</h2>' + (f'<p class="small">These levels are for the {esc(p["name"])}, {len(p["reservoirs"])} reservoirs counted together.</p>' if group else '')
                        + chart(p['raw'], r[2])
                        + (f'<p class="small">Rain is measured at {esc(p["raw"]["gauge"][0])}, {stations.distance(miles(r[0], r[1], *p["raw"]["gauge"][1:]))}.</p>' if p['raw'].get('rain') else ''))
    near = sorted(((miles(r[0], r[1], o[0], o[1]), o) for o in d['reservoirs'] if o is not r), key=lambda t: t[0])[:6]
    colour = lambda o: next((c for least, c, _ in LEVELS if o[6] and o[6]['full'] >= least), NO_LEVEL)
    line = lambda o: f"{about(o[6])} full" if o[6] else 'level unknown'
    pts = [[o[0], o[1], o[2], f'/water/{o[5]}/', colour(o), line(o)] for _, o in near]
    body.append(map_box({'lat': r[0], 'lon': r[1], 'name': r[2], 'c': colour(r), 'pts': pts}, 'Dots are the nearest reservoirs.'))
    body.append('<h2>The nearest reservoirs</h2>' + rows([(colour(o), o[2], f'/water/{o[5]}/', line(o) if o[6] else stations.distance(m).removesuffix(' away'), o[6]['full'] if o[6] else None) for m, o in near]))
    used = []
    if p:
        used.append(('How full it is', GAUGE if est and p['gauge'] else SWOT if est else STREAM if p['key'] in ('darwell', 'powdermill', 'weirwood') else EA))
    if p and p['raw'].get('normal') is not None:
        used.append(("Last year and normal levels", STREAM if p['key'] in ('darwell', 'powdermill', 'weirwood') else MONTHLY))
    if e or p and p['raw'].get('rain'):
        used += [('Past rain', ('Environment Agency rain gauges', 'https://environment.data.gov.uk/hydrology/')), ('Rain forecast', ('Open-Meteo', 'https://open-meteo.com/'))][:2 if 'next' in p['raw'] else 1]
    if r[3]:
        used.append(('How much it holds', CEH if r[4][0] in LIST_FROM_CEH else STREAM))
    if e or p and p['raw'].get('path'):
        how += ('<p class="small">The likely range and the chance of filling are our own estimates, from the level now, how fast it is changing, the rain forecast and past years. <a href="/water/">How we tested it</a> is on the water page.</p>')
    body.append(sources(used + [('Where it is', CEH if r[4][0] in LIST_FROM_CEH else STREAM), ('The map', OSM)], how))
    body.append(ending())
    desc = what + ' ' + (f"It was {about(p)} full on {p['on']}. " + ("See how that compares with last year, and where it is." if est else "See how much rain it needs, and where it is.") if p and not group else 'See how much it holds, where it is and what is nearby.')
    return r[5], f'{r[2]}: ' + ('how full it is, and map' if p else 'size, supplier and map'), desc, '\n'.join(body)


RAIN = '#2aa39a'


def chart(p, name):
    """The past year and the next four months. On top, how full it was, what's normal for the date and the likely range ahead; below, the rain in each month."""
    line, path, rain = [x for x in p['line'] if x[1] is not None], p.get('path') or [], p.get('rain') or []
    date = dt.date.fromisoformat
    first = date(rain[0][0] + '-01') if rain else date(line[0][0])
    first, now = min(first, date(line[0][0])), date(line[-1][0])
    last = max([now] + [date(x[0]) for x in path] + [month_end(x[0]) for x in rain])
    x = lambda d: 40 + 294 * (d - first).days / max(1, (last - first).days)
    at = lambda pairs: ' '.join(f'{x(date(d)):.1f},{118 - v}' for d, v in pairs)
    usual = [(d, n) for d, _, n in line if n is not None] + [(q[0], q[4]) for q in path]
    out = [f'<path d="M40 {118 - v}H334" stroke="var(--line)"/><text x="35" y="{121 - v}" text-anchor="end">{v}%</text>' for v in (0, 50, 100)]
    if path:
        here = (line[-1][0], line[-1][1])
        out.append(f'<polygon points="{at([here] + [(q[0], q[3]) for q in path])} {at([(q[0], q[1]) for q in reversed(path)])}" fill="{LEVELS[1][1]}" opacity=".28"/>'
                   f'<polyline points="{at([here] + [(q[0], q[2]) for q in path])}" fill="none" stroke="{LEVELS[1][1]}" stroke-width="2" stroke-dasharray="1 4" stroke-linecap="round"/>')
    out.append(f'<polyline points="{at(usual)}" fill="none" stroke="var(--muted)" stroke-width="1.3" stroke-dasharray="4 3"/>'
               f'<polyline points="{at((d, v) for d, v, _ in line)}" fill="none" stroke="{LEVELS[1][1]}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>'
               f'<circle cx="{x(now):.1f}" cy="{118 - line[-1][1]}" r="3.5" fill="{LEVELS[1][1]}"/>')
    foot = 118
    if rain:
        foot = 196
        top = max(50, max((r[1] or 0) + r[2] for r in rain), max(r[3] for r in rain))
        out.append(f'<path d="M40 {foot}H334" stroke="var(--line)"/><text x="35" y="{foot + 3}" text-anchor="end">0</text><text x="35" y="{foot - 52}" text-anchor="end">{top} mm</text>')
        for m, fell, soon, normal in rain:
            left, wide = x(date(m + '-01')) + 1, x(month_end(m)) - x(date(m + '-01')) - 1
            tall, more = 55 * (fell or 0) / top, 55 * soon / top
            out.append((f'<text x="{left + wide / 2:.1f}" y="{foot - 4}" text-anchor="middle">?</text>' if fell is None else '')
                       + (f'<rect x="{left:.1f}" y="{foot - tall:.1f}" width="{wide:.1f}" height="{tall:.1f}" fill="{RAIN}"/>' if fell else '')
                       + (f'<rect x="{left:.1f}" y="{foot - tall - more:.1f}" width="{wide:.1f}" height="{more:.1f}" fill="{RAIN}" opacity=".4"/>' if soon else '')
                       + f'<path d="M{left:.1f} {foot - 55 * normal / top:.1f}h{wide:.1f}" stroke="var(--muted)" stroke-width="1.3" stroke-dasharray="4 3"/>')
    d = first.replace(day=1)
    while d <= last:  # a label every three months, with the year where it changes
        if d >= first and x(d) < 315:
            out.append(f'<text x="{x(d):.1f}" y="{foot + 13}">{d:%b}{f" {d.year}" if d == first or d.month <= 3 and d.year > first.year and (d - first).days < 460 and d.month + 12 * (d.year - first.year) - first.month <= 3 else ""}</text>')
        d = (d.replace(day=28) + dt.timedelta(days=80)).replace(day=1)
    if path:
        out.append(f'<path d="M{x(now):.1f} 14V{foot}" stroke="var(--muted)" stroke-width=".8"/><text x="{x(now) - 3:.1f}" y="10" text-anchor="end">{day(line[-1][0])}</text><text x="{x(now) + 3:.1f}" y="10">Forecast</text>')
    told = f'{name} went from {line[0][1]}% full on {day(line[0][0])} {date(line[0][0]).year} to {line[-1][1]}% on {day(line[-1][0])} {now.year}.' + (f' It is likely to be {path[-1][1]}% to {path[-1][3]}% full by {day(path[-1][0])}.' if path else '')
    key = [(f'background:{LEVELS[1][1]}', 'How full')] + ([(f'background:{LEVELS[1][1]};opacity:.4', 'Likely range')] if path else [])
    key += [(f'background:{RAIN}', 'Rain each month')] * bool(rain) + [(f'background:{RAIN};opacity:.4', 'Rain forecast')] * any(r[2] for r in rain) + [('height:0;border-top:2px dashed var(--muted);border-radius:0;vertical-align:.25em', 'Normal')] * bool(usual)
    return (f'<svg viewBox="0 0 346 {foot + 18}" role="img" aria-label="{esc(told)}" style="width:100%;max-width:640px;height:auto;font-size:9px;fill:var(--muted)">' + ''.join(out) + '</svg>'
            '<p class="mapnote">' + ' '.join(f'<span style="white-space:nowrap;margin-right:.6rem"><i style="display:inline-block;width:.8rem;height:.6rem;border-radius:2px;margin-right:.3rem;{c}"></i>{t}</span>' for c, t in key) + '</p>'
            + (f'<p>Likely to be between {path[-1][1]}% and {path[-1][3]}% full by {day(path[-1][0])}. Normal is {path[-1][4]}%.</p>' if path else ''))


def month_end(month):
    return (dt.date.fromisoformat(month + '-28') + dt.timedelta(days=4)).replace(day=1)


def pipe_page(p, d):
    """One named pipe: whose it is, how much of it is mapped, its route, and the reservoirs close to it."""
    who = d['companies'][p[1]]['name']
    far = lambda r: min(miles(r[0], r[1], q[0], q[1]) for l in p[3] for q in l)
    near = [(m, r) for m, r in sorted(((far(r), r) for r in d['reservoirs']), key=lambda t: t[0]) if m <= 5][:8]
    body = [f'<h1>{esc(p[0])}</h1>', f'<p class="lead">{esc(p[0])} is one of the big pipes in the {esc(who)} network.</p>',
            stations.tile_grid([('Mapped', f'{max(1, round(p[2]))} mile' + ('s' if round(p[2]) > 1 else ''), 'the full pipe may be longer', ''), ('Company', who, '', '')]),
            map_box({'lat': p[3][0][0][0], 'lon': p[3][0][0][1], 'name': p[0], 'c': PIPE, 'pts': [], 'lines': p[3]}, 'The line is the part of the route that has been mapped.')]
    if near:
        body.append('<h2>Reservoirs close to the pipe</h2>' + rows([(COLOURS['reservoir'], r[2], f'/water/{r[5]}/', stations.distance(m).removesuffix(' away')) for m, r in near[:5]]))
    body.append(sources([('The route and name', OSM)]))
    body.append(ending())
    return p[4], f'{p[0]}: water pipe route and map', f'{p[0]} is a big water pipe in the {who} network. See its route on a map, and the reservoirs close to it.', '\n'.join(body)


def pages(d, ls):
    """(address, title, description, body) for every reservoir and every named pipe."""
    known = {(n, lat): p for p in ls for n, lat in p['reservoirs']}
    for r in d['reservoirs']:
        r.append(known.get((r[2], r[0])))
    return [reservoir_page(r, r[6], d) for r in d['reservoirs']] + [pipe_page(p, d) for p in d['pipes'] if p[0]]


def build(site, icons, modified):
    """Writes site/water/index.html and the data file it reads. Returns the page's path for the sitemap."""
    d = json.loads((HERE / 'data' / 'water.json').read_text(encoding='utf8'))
    name_pages(d)
    cos = sorted(((k, c) for k, c in d['companies'].items() if k != 'VWP'), key=lambda kc: kc[1]['name'])  # Veolia supplies one garrison town
    big = max(d['reservoirs'], key=lambda r: r[3])
    pipe_miles = sum(p[2] for p in d['pipes'])
    today = dt.date.today()
    ls = levels(today)
    risen = [p for p in ls if p['was'] is not None and not p.get('est')]
    up = sum(p['full'] > p['was'] for p in risen)
    emptiest, notes = how_full(ls, today, d)
    form = ('<form class="pc card" id="wform"><label for="pc" style="flex-basis:100%;font-weight:700">Search your town or postcode</label>'
            '<input id="pc" name="pc" placeholder="e.g. Leeds or LS1" autocomplete="address-level2" enterkeyhint="search" data-suggest><button type="submit">Show me</button>'
            '<p class="werr" id="werr" role="alert" style="flex-basis:100%" hidden></p>'
            '<button type="button" id="wex" style="background:none;color:var(--brand);padding:4px 0">Or try Buckingham Palace</button></form>' + '<script defer src="/suggest.js"></script>')
    key = (f'<p class="mapnote wkey">' + ' '.join(f'<span><i style="background:{c}"></i>{t}</span>' for _, c, t in LEVELS) + f' <span><i style="background:{NO_LEVEL}"></i>Level unknown</span> ' + f'<span><i class="l" style="color:{PIPE}"></i>Big pipe</span> '
           '<span><i style="background:#06704b"></i>Your supply area</span> Diamond = borehole near your search. Bigger dot = holds more water. Map &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors.</p>')
    js = JS.replace('__COL__', json.dumps(COLOURS)).replace('__NAME__', json.dumps(NAMES)).replace('__PIPE__', PIPE).replace('__LEV__', json.dumps([[a, c] for a, c, _ in LEVELS])).replace('__NO__', NO_LEVEL).replace('__DEEP__', json.dumps(DEEP))
    body = (CSS + "<h1>Where does your water come from?</h1>" + form + '<div class="card wres" id="wres" aria-live="polite" hidden></div>'
            + f'<div class="stats"><div><b>{len(d["reservoirs"])}</b><span>reservoirs and lakes mapped</span></div><div><b>{round(pipe_miles, -1):,.0f} miles</b><span>of big pipes mapped</span></div>'
            + (f'<div><b>{up} of {len(risen)}</b><span>fuller than six weeks ago</span></div></div>' if risen and up * 2 > len(risen) else
               f'<div><b>{esc(big[2])}</b><span>holds the most, {big[3] / 1000:.0f} billion litres</span></div></div>')
            + '<div id="wmap" class="allmap" style="margin-top:1rem;scroll-margin-top:12px"><p>Loading the map&hellip;</p></div>' + key
            + emptiest
            + '<details class="more"><summary>Every water company, and where its water comes from</summary>'
            + ''.join(company(k, c, d) for k, c in cos) + '</details>'
            + '<details class="more"><summary>About these figures</summary>' + notes +
              '<p>We find your supplier from the first half of your postcode, so homes near a border can be with a neighbouring company, and some new estates have a smaller one. Your water bill has the final word.</p>'
              '<p>The reservoirs, rivers and underground split covers each company\'s whole area for a year. Underground water comes from wells and boreholes, which aren\'t on the map. '
              'The map leaves out small reservoirs, and most pipes, because companies don\'t publish where those run.</p>'
              '<p>Most published levels come from the Environment Agency\'s weekly map, and some are for a group of reservoirs together. Normal is the average level on the same date in each year since 2018, from the agency\'s monthly reports. "Needs about 200 mm of rain" means that much would make the reservoir as likely as not to be full by then. '
              'We tested the chances on 24 past winters at 45 reservoirs: when we gave about a 7 in 10 chance, the reservoir filled 65% of the time. The likely range on each reservoir\'s graph was tested on every month since 2018: about 8 in 10 levels landed inside it. Neither can see repairs or pumping plans.</p>'
              + satellite() +
              '<p>Underground levels are measured in Environment Agency boreholes across England. Each is compared with the same month in at least ten past years since 1990: "normal" is the middle 44%, and "much lower" or "much higher" is the outer 13% at each end. The boreholes show the area, and aren\'t the ones your tap water comes from.</p>'
              '<p class="small">Reservoir levels: contains Environment Agency information &copy; Environment Agency and database rights, source: water companies, <a href="https://www.gov.uk/government/publications/dry-weather-and-drought-in-england-2026-summary-reports">weekly reports</a>, Open Government Licence; '
              'and Southern Water, through Stream, CC BY 4.0. Past rain and underground levels: Environment Agency hydrology data, Open Government Licence. Forecast: <a href="https://open-meteo.com/">Open-Meteo</a>, CC BY 4.0.</p>'
              '<p class="small">Supply areas: contains Environment Agency information &copy; Environment Agency and/or database rights; some information used is &copy; water companies; &copy; Crown copyright and database rights 2025 AC0000807064, '
              '<a href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/">Open Government Licence</a>. '
              'Welsh supply area, company reports and reservoir lists: the water companies, through <a href="https://www.streamwaterdata.co.uk/">Stream</a>, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>, simplified by us. '
              'Other reservoirs: Durant and Counsell (2018), <a href="https://doi.org/10.5285/f5a7d56c-cea0-4f00-b159-c3788a3b2b38">Inventory of reservoirs</a>, UK Centre for Ecology &amp; Hydrology, Open Government Licence. '
              'Pipes and some names: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, Open Database Licence. '
              'The combined <a href="/water/water.json">map data</a> is shared under the same Open Database Licence.</p></details>'
            + '<p>What about your electricity? <a href="/">See what\'s powering your area right now</a>.</p>' + js)
    out = site / 'water'
    out.mkdir(exist_ok=True)
    (out / 'water.json').write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    (out / 'levels.json').write_text(json.dumps([{**{k: p[k] for k in ('name', 'reservoirs', 'full', 'on', 'say')}, **({'est': 1} if p.get('est') else {}), **({'normal': p['raw']['normal']} if p['raw'].get('normal') is not None else {})} for p in ls], ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    (out / 'ground.json').write_text(json.dumps(ground(today), ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    html = stations.page("Where does my water come from? Search by postcode",
                         'Type your town or postcode to see which company supplies your tap water, how much comes from reservoirs, rivers and underground, and where it is on a map.',
                         'water/', body, [('Home', ''), ('Water', 'water/')], modified, icons)
    (out / 'index.html').write_text(html.replace('data-page="station"', 'data-page="water"', 1), encoding='utf8')
    paths = ['water/']
    for to, title, desc, body in pages(d, ls):
        html = stations.page(title, desc, f'water/{to}/', body, [('Home', ''), ('Water', 'water/'), (title.split(':')[0], f'water/{to}/')], modified, icons)
        (out / to).mkdir(exist_ok=True)
        (out / to / 'index.html').write_text(html.replace('data-page="station"', 'data-page="water"', 1), encoding='utf8')
        paths.append(f'water/{to}/')
    return paths
