"""Maps for the station pages, drawn by us as SVG so they load instantly and need no map service:
a small Britain map with a pin (one shared file, /station/gb.svg, with the pin placed over it) and a close-up of the
area around the site: coast, high-voltage lines, nearby stations and projects, and the nearest towns.
Coastline from data/land.json; lines from data/lines.json (OpenStreetMap, ODbL, credited under the map)."""
import json, math, pathlib

HERE = pathlib.Path(__file__).resolve().parent
D = HERE / 'data'
LAT0 = 54.0
GB = (-8.7, 49.8, 2.0, 60.95)  # lon/lat box that fits Great Britain, Shetland included
W, H = 600, 400                 # close-up size in SVG units
SPAN_KM = 90                    # close-up width
COLOUR = {'gas': '#c8553d', 'wind': '#2f7fb5', 'nuclear': '#6a4fa3', 'biomass': '#6f8f3a', 'solar': '#d9a21b', 'hydro': '#2aa198', 'battery': '#8d8577', 'other': '#8d8577'}


def xy(lat, lon):
    return (lon + 2.0) * 111.32 * math.cos(math.radians(LAT0)), (lat - 54.0) * 110.57


def colour_of(s):
    if s['type'] == 'station':
        return COLOUR.get(s['fuel'], COLOUR['other'])
    t = s['tech']
    return COLOUR['solar'] if 'solar' in t else COLOUR['wind'] if 'wind' in t else COLOUR['battery'] if 'battery' in t else COLOUR['nuclear'] if 'nuclear' in t or 'reactor' in t \
        else COLOUR['hydro'] if any(w in t for w in ('hydro', 'tidal', 'wave')) else COLOUR['biomass'] if any(w in t for w in ('biomass', 'biogas')) else COLOUR['other']


def rdp(pts, tol):
    if len(pts) < 3:
        return pts
    if pts[0] == pts[-1] and len(pts) > 4:  # a closed ring: simplify each half, or every point measures against a zero-length line
        m = len(pts) // 2
        return rdp(pts[:m + 1], tol)[:-1] + rdp(pts[m:], tol)
    keep, stack = [0, len(pts) - 1], [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy) or 1e-9
        best, at = 0, None
        for i in range(a + 1, b):
            d = abs(dy * (pts[i][0] - x1) - dx * (pts[i][1] - y1)) / L
            if d > best:
                best, at = d, i
        if at is not None and best > tol:
            keep.append(at); stack += [(a, at), (at, b)]
    return [pts[i] for i in sorted(set(keep))]


def clip(ring, box):
    """Sutherland-Hodgman: the part of a closed ring inside an axis-aligned box."""
    x0, y0, x1, y1 = box
    edges = [(lambda p: p[0] >= x0, lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[0] <= x1, lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[1] >= y0, lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0)),
             (lambda p: p[1] <= y1, lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1))]
    out = ring
    for inside, cut in edges:
        if not out:
            break
        pts, out = out, []
        for i, cur in enumerate(pts):
            prev = pts[i - 1]
            if inside(cur):
                if not inside(prev):
                    out.append(cut(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cut(prev, cur))
    return out


class Maps:
    def __init__(self):
        self.rings = []
        for f in json.load(open(D / 'land.json', encoding='utf8'))['features']:
            g = f['geometry']
            for poly in (g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]):
                ring = [xy(lat, lon) for lon, lat in poly[0]]
                xs, ys = [p[0] for p in ring], [p[1] for p in ring]
                self.rings.append((ring, (min(xs), min(ys), max(xs), max(ys))))
        self.lines = []
        for w in json.load(open(D / 'lines.json', encoding='utf8'))['elements']:
            if w.get('geometry'):
                g = [xy(p['lat'], p['lon']) for p in w['geometry']]
                xs, ys = [p[0] for p in g], [p[1] for p in g]
                self.lines.append((g, (min(xs), min(ys), max(xs), max(ys))))

    def gb_svg(self):
        """Britain on its own, for /station/gb.svg. The pin is placed over it with pin_pos()."""
        x0, y0 = xy(GB[1], GB[0]); x1, y1 = xy(GB[3], GB[2])
        k = 220 / (x1 - x0)
        P = lambda p: f'{(p[0] - x0) * k:.1f},{(y1 - p[1]) * k:.1f}'
        land = ''.join('M' + 'L'.join(P(p) for p in rdp(r, 2.5)) + 'Z' for r, b in self.rings if b[2] > x0 and b[0] < x1 and b[3] > y0 and b[1] < y1 and (b[2] - b[0]) * (b[3] - b[1]) > 15)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 {(y1 - y0) * k:.0f}"><path d="{land}" fill="#9fbfb4" stroke="#6f9789" stroke-width=".6" stroke-linejoin="round"/></svg>')

    def gb_dots(self, pts, label):
        """Britain with a dot for each place: pts = (lat, lon, colour, radius, opacity). Inline, for the home page showcase."""
        x0, y0 = xy(GB[1], GB[0]); x1, y1 = xy(GB[3], GB[2])
        k = 220 / (x1 - x0)
        P = lambda p: f'{(p[0] - x0) * k:.1f},{(y1 - p[1]) * k:.1f}'
        land = ''.join('M' + 'L'.join(P(p) for p in rdp(r, 2.5)) + 'Z' for r, b in self.rings if b[2] > x0 and b[0] < x1 and b[3] > y0 and b[1] < y1 and (b[2] - b[0]) * (b[3] - b[1]) > 15)
        dots = ''
        for lat, lon, colour, r, op in sorted(pts, key=lambda q: -q[3]):
            x, y = xy(lat, lon)
            dots += f'<circle cx="{(x - x0) * k:.1f}" cy="{(y1 - y) * k:.1f}" r="{r:.1f}" fill="{colour}" fill-opacity="{op}" stroke="#fff" stroke-width=".6"/>'
        return (f'<svg viewBox="0 0 220 {(y1 - y0) * k:.0f}" role="img" aria-label="{label}"><path d="{land}" class="gbland" stroke-linejoin="round"/>{dots}</svg>')

    @staticmethod
    def pin_pos(lat, lon):
        x0, y0 = xy(GB[1], GB[0]); x1, y1 = xy(GB[3], GB[2])
        x, y = xy(lat, lon)
        return 100 * (x - x0) / (x1 - x0), 100 * (y1 - y) / (y1 - y0)

    def close_up(self, s, others, towns):
        cx, cy = xy(s['lat'], s['lon'])
        k = W / SPAN_KM
        half_w, half_h = SPAN_KM / 2, SPAN_KM / 2 * H / W
        box = (cx - half_w, cy - half_h, cx + half_w, cy + half_h)
        pad = (box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2)
        P = lambda p: f'{(p[0] - box[0]) * k:.0f},{(box[3] - p[1]) * k:.0f}'
        hit = lambda b: b[2] > pad[0] and b[0] < pad[2] and b[3] > pad[1] and b[1] < pad[3]
        land = []
        for r, b in self.rings:
            if hit(b):
                c = clip(rdp(r, .25), pad)
                if len(c) > 2:
                    land.append('M' + 'L'.join(P(p) for p in c) + 'Z')
        lines = []
        for g, b in self.lines:
            if not hit(b):
                continue
            run = []
            for p in g + [None]:
                if p and pad[0] < p[0] < pad[2] and pad[1] < p[1] < pad[3]:
                    run.append(p)
                elif run:
                    if len(run) > 1:
                        lines.append('M' + 'L'.join(P(q) for q in rdp(run, .2)))
                    run = []
        out = [f'<svg class="closeup" viewBox="0 0 {W} {H}" role="img" aria-label="Map of the area around {esc(s["name"])}, with nearby power stations, projects and towns">',
               f'<rect width="{W}" height="{H}" class="sea"/>', f'<path class="land" d="{"".join(land)}"/>']
        if lines:
            out.append(f'<path class="hv" d="{"".join(lines)}"/>')
        inbox = lambda p: box[0] < p[0] < box[2] and box[1] < p[1] < box[3]
        for o in others:
            p = xy(o['lat'], o['lon'])
            if inbox(p) and o['slug'] != s['slug']:
                r = 4 + min(6, math.sqrt(o.get('cap') or o.get('mw') or 0) / 6)
                out.append(f'<a href="/station/{o["slug"]}/"><circle cx="{P(p).split(",")[0]}" cy="{P(p).split(",")[1]}" r="{r:.0f}" fill="{colour_of(o)}" stroke="#fff" stroke-width="1.5"><title>{esc(o["name"])}</title></circle></a>')
        placed = []
        for name, lat, lon in towns:
            p = xy(lat, lon)
            if box[0] + 4 < p[0] < box[2] - 4 and box[1] + 4 < p[1] < box[3] - 4 and math.hypot(p[0] - cx, p[1] - cy) > 6:
                x, y = map(float, P(p).split(','))
                if x > W * .8 and y < H * .5:
                    continue  # under the little Britain map
                if all(abs(x - a) > 130 or abs(y - b) > 30 for a, b in placed):
                    placed.append((x, y))
                    right = x > W * .7
                    out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="3" class="town"/><text x="{x - 7 if right else x + 7:.0f}" y="{y + 6:.0f}" class="tl"{" text-anchor=\"end\"" if right else ""}>{esc(name)}</text>')
        x, y = W / 2, H / 2
        out.append(f'<path d="M{x},{y} c-6,-12 -16,-18 -16,-30 a16,16 0 1 1 32,0 c0,12 -10,18 -16,30z" fill="{colour_of(s)}" stroke="#fff" stroke-width="2.5"/>'
                   f'<circle cx="{x}" cy="{y - 30}" r="6" fill="#fff"/>')
        out.append(f'<text x="{x}" y="{y + 28}" class="pl" text-anchor="middle">{esc(s["short"])}</text>')
        bar = 10 * k  # a 10 km scale bar, bottom right
        out.append(f'<path d="M{W - 14 - bar:.0f},{H - 22}h{bar:.0f}" stroke="#4c6a62" stroke-width="3"/><text x="{W - 14 - bar / 2:.0f}" y="{H - 8}" class="sc" text-anchor="middle">10 km</text></svg>')
        return ''.join(out)


    def heat_svg(self, s, points):
        """Britain with a circle on each postcode area this station is most likely supplying: darker and bigger for a bigger share."""
        x0, y0 = xy(GB[1], GB[0]); x1, y1 = xy(GB[3], GB[2])
        k = 360 / (x1 - x0)
        h = (y1 - y0) * k
        P = lambda p: ((p[0] - x0) * k, (y1 - p[1]) * k)
        if not hasattr(self, '_gb_land'):
            self._gb_land = ''.join('M' + 'L'.join(f'{a:.0f},{b:.0f}' for a, b in map(P, rdp(r, 2.5))) + 'Z' for r, bb in self.rings
                                    if bb[2] > x0 and bb[0] < x1 and bb[3] > y0 and bb[1] < y1 and (bb[2] - bb[0]) * (bb[3] - bb[1]) > 15)
        col = colour_of(s)
        top = max((p[0] for p in points), default=1) or 1
        # zoom to where most of its power goes, with the station in view
        keep = [P(xy(lat, lon)) for share, lat, lon, *_ in points if share >= top * .2] + [P(xy(s['lat'], s['lon']))]
        bx0, by0 = min(p[0] for p in keep) - 25, min(p[1] for p in keep) - 25
        bx1, by1 = max(p[0] for p in keep) + 25, max(p[1] for p in keep) + 25
        w = max(bx1 - bx0, 120); hh = max(by1 - by0, w * .75)
        if hh > w * 1.4:
            w = hh / 1.4
        cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
        bx0, by0 = cx - w / 2, cy - hh / 2
        u = w / 360  # one screen unit at this zoom
        out = [f'<svg class="heat" viewBox="{bx0:.0f} {by0:.0f} {w:.0f} {hh:.0f}" role="img" aria-label="Map of where {esc(s["name"])}\'s power is most likely going">',
               f'<rect x="{bx0:.0f}" y="{by0:.0f}" width="{w:.0f}" height="{hh:.0f}" class="sea"/>',
               f'<path d="{self._gb_land}" class="land" stroke-width="{u:.2f}"/>']
        if not hasattr(self, '_areas'):
            self._areas = json.load(open(D / 'area_shapes.json', encoding='utf8'))['areas']
        shade = []
        for share, lat, lon, name, code in sorted(points, key=lambda p: p[0]):
            if share < .5:
                continue
            t = share / top
            d = ''.join('M' + 'L'.join(f'{a:.1f},{b:.1f}' for a, b in map(P, ring)) + 'Z' for ring in self._areas.get(code, []))
            if d:
                shade.append(f'<path d="{d}" fill="{col}" fill-opacity="{.08 + .8 * t:.2f}" stroke="#fff" stroke-opacity=".7" stroke-width="{.8 * u:.2f}"><title>{esc(name)}: about {share:.0f}%</title></path>')
        out += shade
        placed = []
        for share, lat, lon, name, code in sorted(points, key=lambda p: -p[0])[:4]:
            x, y = P(xy(lat, lon))
            if all(abs(y - b) > 22 * u or abs(x - a) > 120 * u for a, b in placed):
                placed.append((x, y))
                right = x > bx0 + w * .6
                out.append(f'<text x="{x - 15 * u if right else x + 15 * u:.1f}" y="{y + 5 * u:.1f}" font-size="{15 * u:.1f}" class="tl"{" text-anchor=\"end\"" if right else ""}>{esc(name)} {share:.0f}%</text>')
        x, y = P(xy(s['lat'], s['lon']))
        lx, ly = bx0 + 10 * u, by0 + hh - 16 * u  # key: light to dark
        out.append(''.join(f'<rect x="{lx + i * 22 * u:.1f}" y="{ly:.1f}" width="{22 * u:.1f}" height="{8 * u:.1f}" fill="{col}" fill-opacity="{.08 + .8 * i / 4:.2f}"/>' for i in range(5))
                   + f'<text x="{lx:.1f}" y="{ly - 4 * u:.1f}" font-size="{11 * u:.1f}" class="tl">less</text><text x="{lx + 110 * u:.1f}" y="{ly - 4 * u:.1f}" font-size="{11 * u:.1f}" class="tl" text-anchor="end">more</text>')
        out.append(f'<path d="M{x:.1f},{y:.1f} c{-5*u:.1f},{-10*u:.1f} {-14*u:.1f},{-15*u:.1f} {-14*u:.1f},{-25*u:.1f} a{14*u:.1f},{14*u:.1f} 0 1 1 {28*u:.1f},0 c0,{10*u:.1f} {-9*u:.1f},{15*u:.1f} {-14*u:.1f},{25*u:.1f}z" fill="{col}" stroke="#fff" stroke-width="{2*u:.1f}"/></svg>')
        return ''.join(out)

def esc(t):
    return str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


STYLE = """
  .maps { position: relative; margin: 1rem 0 .3rem; }
  .closeup { width: 100%; height: auto; display: block; border-radius: 14px; border: 1px solid var(--line); }
  .closeup .sea, .heat .sea { fill: #cfe3ea; } .heat .land { fill: #eef3ef; stroke: #9db4ab; } .heat .tl { font-family: system-ui, sans-serif; font-weight: 700; fill: #10302a; paint-order: stroke; stroke: #fff; stroke-width: .25em; } .closeup .land { fill: #eef3ef; stroke: #9db4ab; stroke-width: 1; }
  .closeup .hv { fill: none; stroke: #b08fb8; stroke-width: 1.4; stroke-opacity: .75; }
  .closeup .town { fill: #4c6a62; } .closeup .tl { font: 600 21px system-ui, sans-serif; fill: #2b4740; paint-order: stroke; stroke: #eef3ef; stroke-width: 5px; }
  .closeup .pl { font: 800 24px system-ui, sans-serif; fill: #10302a; paint-order: stroke; stroke: #fff; stroke-width: 5px; }
  .closeup .sc { font: 16px system-ui, sans-serif; fill: #4c6a62; }
  .gb { position: absolute; top: 8px; right: 8px; width: 16%; max-width: 100px; background: rgba(255,255,255,.55); border-radius: 10px; padding: 4px; } .gb img { width: 100%; height: auto; display: block; }
  .gb i { position: absolute; width: 10px; height: 10px; margin: -5px 0 0 -5px; border-radius: 50%; border: 2.5px solid #fff; box-shadow: 0 0 0 2px rgba(0,0,0,.25); }
  @media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .closeup .sea { fill: #16313a; } :root:not([data-theme="light"]) .closeup .land { fill: #203a33; stroke: #3c5c52; }
    :root:not([data-theme="light"]) .closeup .tl { fill: #d5e6e0; stroke: #203a33; } :root:not([data-theme="light"]) .closeup .pl { fill: #fff; stroke: #10302a; } }
  :root[data-theme="dark"] .closeup .sea { fill: #16313a; } :root[data-theme="dark"] .closeup .land { fill: #203a33; stroke: #3c5c52; }
  :root[data-theme="dark"] .closeup .tl { fill: #d5e6e0; stroke: #203a33; } :root[data-theme="dark"] .closeup .pl { fill: #fff; stroke: #10302a; }
  figure.photo { margin: 1rem 0; } figure.photo img { width: 100%; height: auto; display: block; border-radius: 14px; aspect-ratio: 3 / 2; object-fit: cover; }
  figure.photo figcaption, .mapnote { font-size: .8rem; color: var(--muted); margin-top: .25rem; }
"""
