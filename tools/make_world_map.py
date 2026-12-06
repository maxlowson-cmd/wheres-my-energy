"""Draws the outlines for the 'UK and the world' map on the site: a world map plus a Europe close-up, as SVG paths in data/world_map.json.
Only needs re-running if the countries in social/world.json change: python tools/make_world_map.py
Outlines: Natural Earth (public domain), 1:110m for the world and 1:50m for Europe."""
import json, math, pathlib, urllib.request

HERE = pathlib.Path(__file__).resolve().parent.parent
NE = 'https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_{}_admin_0_countries.geojson'
OURS = list(json.loads((HERE / 'social' / 'world.json').read_text(encoding='utf8'))['countries'])
RENAME = {'United States of America': 'United States'}
W, H = 1000, 440                      # the world view, Equal Earth projection cropped to 56S..78N
# where each country's figure sits, by hand so that Norway's isn't in Sweden and Japan's isn't in the sea of Japan
LABEL = {'United Kingdom': (-1.9, 52.6), 'Ireland': (-8.1, 53.2), 'France': (2.4, 46.7), 'Spain': (-3.7, 40.0), 'Portugal': (-8.2, 39.7),
         'Belgium': (4.5, 50.55), 'Netherlands': (5.7, 52.4), 'Germany': (10.3, 51.0), 'Denmark': (9.1, 56.1), 'Norway': (8.6, 61.3),
         'Sweden': (15.6, 62.6), 'Poland': (19.3, 52.1), 'Italy': (12.7, 42.9), 'United States': (-99, 39), 'Canada': (-106, 59),
         'Brazil': (-52, -10), 'China': (103, 35), 'India': (79, 22), 'Japan': (150, 37), 'Australia': (134, -25)}
EU = dict(lon=(-12.5, 33), lat=(35, 71.5), w=330, h=300)  # Europe close-up box


def load(res):
    raw = urllib.request.urlopen(urllib.request.Request(NE.format(res), headers={'User-Agent': 'wheresmyenergyfrom/1.0'}), timeout=120).read()
    for f in json.loads(raw)['features']:
        p = f['properties']
        name = RENAME.get(p['ADMIN'], p['ADMIN'])
        g = f['geometry']
        polys = [g['coordinates']] if g['type'] == 'Polygon' else g['coordinates']
        yield name, [poly[0] for poly in polys]  # outer rings only; lakes don't show at this size


def equal_earth(lon, lat):
    a1, a2, a3, a4 = 1.340264, -0.081106, 0.000893, 0.003796
    t = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(lat)))
    t2 = t * t; t6 = t2 * t2 * t2
    x = 2 * math.sqrt(3) * math.radians(lon) * math.cos(t) / (3 * (9 * a4 * t6 * t2 + 7 * a3 * t6 + 3 * a2 * t2 + a1))
    y = a4 * t6 * t2 * t + a3 * t6 * t + a2 * t2 * t + a1 * t
    return x, y


X0, _ = equal_earth(-180, 0); X1, _ = equal_earth(180, 0)
_, YT = equal_earth(0, 78); _, YB = equal_earth(0, -56)
def world_xy(lon, lat):
    x, y = equal_earth(lon, max(-56, min(78, lat)))
    return (x - X0) / (X1 - X0) * W, (YT - y) / (YT - YB) * H


def eu_xy(lon, lat):  # a simple conic-ish squash that keeps Scandinavia from looking huge
    k = math.cos(math.radians(53))
    x0 = EU['lon'][0] * k
    sx = EU['w'] / ((EU['lon'][1] - EU['lon'][0]) * k)
    sy = EU['h'] / (EU['lat'][1] - EU['lat'][0])
    return (lon * k - x0) * sx, (EU['lat'][1] - lat) * sy


def clip(ring, x0, y0, x1, y1):  # Sutherland-Hodgman against a box, in projected units
    def cut(pts, inside, meet):
        out = []
        for i, p in enumerate(pts):
            q = pts[i - 1]
            if inside(p):
                if not inside(q): out.append(meet(q, p))
                out.append(p)
            elif inside(q): out.append(meet(q, p))
        return out
    def at_x(x): return lambda a, b: (x, a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))
    def at_y(y): return lambda a, b: (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)
    for inside, meet in ((lambda p: p[0] >= x0, at_x(x0)), (lambda p: p[0] <= x1, at_x(x1)), (lambda p: p[1] >= y0, at_y(y0)), (lambda p: p[1] <= y1, at_y(y1))):
        ring = cut(ring, inside, meet)
        if not ring: break
    return ring


def simplify(pts, tol):  # Douglas-Peucker
    if len(pts) < 3: return pts
    (ax, ay), (bx, by) = pts[0], pts[-1]
    dx, dy = bx - ax, by - ay; n = math.hypot(dx, dy) or 1e-9
    far, at = 0, 0
    for i in range(1, len(pts) - 1):
        d = abs(dy * (pts[i][0] - ax) - dx * (pts[i][1] - ay)) / n
        if d > far: far, at = d, i
    if far <= tol: return [pts[0], pts[-1]]
    return simplify(pts[:at + 1], tol)[:-1] + simplify(pts[at:], tol)


def path(rings, proj, tol, box=None, min_area=0.0):
    out = []
    for ring in rings:
        pts = [proj(lon, lat) for lon, lat in ring]
        if box: pts = clip(pts, *box)
        if len(pts) < 3: continue
        area = abs(sum(pts[i - 1][0] * p[1] - p[0] * pts[i - 1][1] for i, p in enumerate(pts))) / 2
        if area < min_area: continue
        m = len(pts) // 2  # a closed ring starts and ends at the same point, so simplify it as two halves
        pts = simplify(pts[:m + 1], tol)[:-1] + simplify(pts[m:] + [pts[0]], tol)[:-1]
        if len(pts) < 3: continue
        s, last = [], None
        for x, y in pts:
            r = (round(x, 1), round(y, 1))
            if r != last: s.append(r); last = r
        out.append('M' + 'L'.join(f'{x:g} {y:g}' for x, y in s) + 'Z')
    return ''.join(out)


world, rest = {}, []
for name, rings in load('110m'):
    if name == 'Antarctica': continue
    if name in OURS: world[name] = path(rings, world_xy, .6)
    else: rest.append(path(rings, world_xy, .9, min_area=4))
europe, eu_rest = {}, []
box = (0, 0, EU['w'], EU['h'])
for name, rings in load('50m'):
    near = [r for r in rings if any(EU['lon'][0] - 25 < lon < EU['lon'][1] + 25 and EU['lat'][0] - 10 < lat < EU['lat'][1] + 10 for lon, lat in r)]
    if not near: continue
    d = path(near, eu_xy, .45, box, min_area=1.5)
    if not d: continue
    if name in OURS: europe[name] = d
    else: eu_rest.append(d)
# where the Europe box sits on the world map, so the page can draw a little frame round it
corners = [world_xy(lon, lat) for lon in EU['lon'] for lat in EU['lat']]
frame = [round(min(c[0] for c in corners), 1), round(min(c[1] for c in corners), 1), round(max(c[0] for c in corners), 1), round(max(c[1] for c in corners), 1)]
pt = lambda xy: [round(xy[0], 1), round(xy[1], 1)]
out = {'source': 'Natural Earth', 'world': {'w': W, 'h': H, 'countries': world, 'rest': ''.join(rest), 'frame': frame, 'labels': {k: pt(world_xy(*v)) for k, v in LABEL.items()}},
       'europe': {'w': EU['w'], 'h': EU['h'], 'countries': europe, 'rest': ''.join(eu_rest), 'labels': {k: pt(eu_xy(*v)) for k, v in LABEL.items() if k in europe}}}
(HERE / 'data' / 'world_map.json').write_text(json.dumps(out, separators=(',', ':')), encoding='utf8')
print(f"{len(world)} countries on the world map, {len(europe)} in Europe, {(HERE / 'data' / 'world_map.json').stat().st_size // 1024} KB")
