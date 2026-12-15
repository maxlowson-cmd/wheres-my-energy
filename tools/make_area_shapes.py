"""Rough outlines of Britain's postcode areas (LS, M, DN ...), for the shaded 'where its power goes' maps on the station pages.
There's no free official boundary file, so each postcode district's centre (data/outcodes.json) gets the land nearest to it
(a Voronoi cell), clipped to the coast (data/land.json), and the districts are merged by area. Good for shading, not for borders.
Run once by hand when outcodes.json changes: pip install shapely scipy; python tools/make_area_shapes.py -> data/area_shapes.json"""
import json, math, pathlib, re
import numpy as np
from scipy.spatial import Voronoi
from shapely.geometry import Polygon, MultiPolygon, shape, box
from shapely.ops import unary_union

ROOT = pathlib.Path(__file__).resolve().parent.parent
LAT0 = 54.0


def xy(lat, lon):
    return (lon + 2.0) * 111.32 * math.cos(math.radians(LAT0)), (lat - 54.0) * 110.57


def main():
    oc = json.loads((ROOT / 'data' / 'outcodes.json').read_text())
    codes = sorted(oc)
    pts = np.array([xy(*oc[c]) for c in codes])
    far = np.array([[-3000, -3000], [3000, -3000], [-3000, 3000], [3000, 3000]])
    vor = Voronoi(np.vstack([pts, far]))
    land = []
    for f in json.loads((ROOT / 'data' / 'land.json').read_text())['features']:
        g = f['geometry']
        for poly in (g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]):
            land.append(Polygon([xy(lat, lon) for lon, lat in poly[0]]).buffer(0))
    land = unary_union(land)
    cells = {}
    for i, c in enumerate(codes):
        reg = vor.regions[vor.point_region[i]]
        if -1 in reg or not reg:
            continue
        cell = Polygon([vor.vertices[j] for j in reg]).buffer(0).intersection(land)
        area = re.match(r'[A-Z]+', c)[0]
        cells.setdefault(area, []).append(cell)
    out = {}
    for area, parts in cells.items():
        g = unary_union(parts).simplify(1.2)
        polys = [g] if isinstance(g, Polygon) else [p for p in getattr(g, 'geoms', []) if isinstance(p, Polygon)]
        out[area] = [[[round(x, 1), round(y, 1)] for x, y in p.exterior.coords] for p in polys if p.area > 4]
    (ROOT / 'data' / 'area_shapes.json').write_text(json.dumps({'note': 'Rough postcode area outlines in km (station_maps.xy), from tools/make_area_shapes.py', 'areas': out}, separators=(',', ':')))
    print(len(out), 'areas')


if __name__ == '__main__':
    main()
