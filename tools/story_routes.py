"""Write social/routes.json: the real routes that Reels draw on their maps (Max, 23 Dec: "when you talk about an undersea
cable you showed one under land, not the actual location ... cables from Scotland to the UK it would be great if they
could be the real ones").

- lines: the two 400 kV pylon routes that cross the Scotland-England border, from our OpenStreetMap power line export
  (data/lines.json), joined north to south and simplified. They're OpenStreetMap data, so a Reel that draws them credits it.
- cables: undersea cables from one converter station to the other, through the beaches where each comes ashore, with the
  seabed part ("sea": first and last index) kept off land (tests/test_footage.py checks). The stations and beaches are
  from each project's own pages, each beach put on our map's own (simplified) coastline; the path across the seabed
  between the beaches is drawn by us and approximate.
  label_at is where the cable's name goes on the map, out at sea.

Run: python tools/story_routes.py   (only when a route changes; the Reels read the JSON)"""
import json, math, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
LINES = {  # the two routes that cross the border at 400 kV, north to south (every other cross-border line is 132 kV or less)
    'west': ['SP Transmission Coalburn-Strathaven', 'SP Transmission Elvanfoot-Coalburn', 'SP Transmission Moffat-Elvanfoot',
             'SP Transmission Gretna-Moffat', 'SP Transmission Harker-Gretna', 'National Grid Harker-Gretna'],
    'east': ['Eccles-Branxton', 'National Grid Eccles-Heddon Tee', 'National Grid Heddon Tee-Stella West'],
}
CABLES = {
    # Torness, East Lothian to Hawthorn Pit, County Durham: 2 GW, 176 km under the sea, ashore at Thorntonloch beach and
    # Seaham Hall beach; due 2029 (easterngreenlink1.co.uk marine newsletter, June 2025)
    'egl1': {'name': 'Eastern Green Link 1', 'sea': [1, 8], 'label_at': [56.05, -0.9],
             'points': [[55.968, -2.408], [55.958, -2.350], [56.00, -2.20], [55.85, -1.85], [55.60, -1.45], [55.30, -1.30],
                        [55.00, -1.22], [54.86, -1.22], [54.852, -1.338], [54.80, -1.36]]},
    # Peterhead, Aberdeenshire to Drax, North Yorkshire: 2 GW, about 436 km under the sea (150 km in Scottish waters),
    # ashore at Sandford Bay and at Fraisthorpe Sands south of Bridlington, then 67 km underground to Drax; due 2029
    # (National Grid's EGL2 page; power-technology.com Eastern Green Link 2 project page). It goes round Flamborough Head.
    'egl2': {'name': 'Eastern Green Link 2', 'sea': [1, 11], 'label_at': [56.0, 0.4],
             'points': [[57.462, -1.808], [57.472, -1.782], [57.40, -1.45], [57.00, -1.15], [56.50, -1.00], [56.00, -0.85],
                        [55.50, -0.75], [55.00, -0.55], [54.50, -0.20], [54.20, 0.05], [54.07, -0.08], [54.031, -0.198],
                        [53.90, -0.45], [53.80, -0.75], [53.736, -0.995]]},
    # Hunterston, Ayrshire to Flintshire Bridge, Deeside: 2.2 GW since 2018, 385 km under the sea, ashore at Ardneil Bay and
    # Leasowe on the Wirral, passing west of the Isle of Man (SP Energy Networks; Wikipedia "Western HVDC Link")
    'western': {'name': 'Western Link', 'sea': [1, 10], 'label_at': [54.15, -6.15],
                'points': [[55.721, -4.885], [55.707, -4.893], [55.50, -4.95], [55.20, -5.02], [54.95, -5.30], [54.60, -5.05],
                           [54.30, -5.05], [54.00, -5.00], [53.75, -4.40], [53.55, -3.60], [53.418, -3.120], [53.33, -3.06], [53.232, -3.033]]},
    # Bicker Fen, Lincolnshire to Revsing, Denmark: 1.4 GW since 2023, ashore at Boygrift and at Houstrup beach near
    # Blåbjerg, through British, Dutch, German and Danish waters (power-technology.com Viking Link project page)
    'viking': {'name': 'Viking Link', 'sea': [1, 6], 'label_at': [55.1, 2.4],
               'points': [[52.93, -0.22], [53.265, 0.325], [53.60, 2.40], [54.30, 5.00], [55.00, 7.00], [55.55, 7.80],
                          [55.73, 8.155], [55.52, 9.13]]},
    # Pembroke, Pembrokeshire to Great Island, County Wexford: 504 MW since 29 Jan 2025, about 200 km (160 km under the
    # sea), ashore at Freshwater West and at Baginbun Beach near Fethard-on-Sea (National Grid's Greenlink release;
    # Wikipedia "Greenlink"). Pembroke substation is where our 400 kV lines end (data/lines.json). The seabed path keeps
    # south of Skokholm and Skomer and of the Saltee Islands.
    'greenlink': {'name': 'Greenlink', 'sea': [1, 7], 'label_at': [51.70, -6.05],
                  'points': [[51.683, -4.998], [51.653, -5.065], [51.630, -5.250], [51.680, -5.600], [51.850, -6.100],
                             [52.050, -6.550], [52.140, -6.750], [52.178, -6.829], [52.316, -6.987]]},
    # Saxmundham, Suffolk to Minster, Kent: 2 GW, 138 km "most of it offshore", ashore between Aldeburgh and Thorpeness and
    # at Pegwell Bay; consented 30 Oct 2026, building from early 2027, complete by 2031 (National Grid's Sea Link pages).
    # The seabed path keeps east of Orford Ness and the Naze, and goes round North Foreland; Pegwell Bay sits on our map's
    # simplified coast, which leaves the bay out.
    'sealink': {'name': 'Sea Link', 'sea': [1, 9], 'label_at': [51.80, 2.05],
                'points': [[52.200, 1.495], [52.172, 1.614], [52.13, 1.72], [51.98, 1.78], [51.80, 1.72], [51.62, 1.66],
                           [51.47, 1.60], [51.37, 1.53], [51.325, 1.47], [51.318, 1.426], [51.329, 1.330]]},
    # Blyth, Northumberland to Kvilldal, Norway: 1.4 GW since 2021, ashore at Bucca headland by Cambois, then up the Suldal
    # fjords, through a tunnel to Lake Suldalsvatnet and across it to Kvilldal (Wikipedia "North Sea Link")
    'nsl': {'name': 'North Sea Link', 'sea': [1, 7], 'label_at': [56.4, 4.6],
            'points': [[55.14, -1.52], [55.162, -1.505], [56.00, 0.50], [57.50, 3.00], [58.70, 4.90], [59.15, 5.55],
                       [59.36, 6.10], [59.52, 6.42], [59.50, 6.63]]},
}


def rdp(pts, tol):
    """Fewer points along the same line (Ramer-Douglas-Peucker), tol in degrees."""
    if len(pts) < 3:
        return pts
    (ay, ax), (by, bx) = pts[0], pts[-1]
    k = math.cos(math.radians(55))
    far, at = -1, 0
    for i, (y, x) in enumerate(pts[1:-1], 1):
        dx, dy = (bx - ax) * k, by - ay
        d = abs(dy * (x - ax) * k - dx * (y - ay)) / (math.hypot(dx, dy) or 1)
        if d > far:
            far, at = d, i
    if far <= tol:
        return [pts[0], pts[-1]]
    return rdp(pts[:at + 1], tol)[:-1] + rdp(pts[at:], tol)


def main():
    osm = json.loads((ROOT / 'data' / 'lines.json').read_text(encoding='utf8'))['elements']
    lines = {}
    for key, names in LINES.items():
        path = []
        for name in names:
            ways = [e for e in osm if (e.get('tags') or {}).get('name') == name]
            if len(ways) != 1:
                raise SystemExit(f'expected one way called {name} in data/lines.json, found {len(ways)}')
            seg = [[p['lat'], p['lon']] for p in ways[0]['geometry']]
            ref = path[-1] if path else [90, 0]  # the first section starts at its northern end
            if math.dist(seg[-1], ref) < math.dist(seg[0], ref):
                seg.reverse()
            path += seg[1:] if path and math.dist(seg[0], path[-1]) < .01 else seg
        lines[key] = [[round(a, 4), round(b, 4)] for a, b in rdp(path, .004)]
    out = {'credit': 'Power lines: © OpenStreetMap contributors', 'lines': lines, 'cables': CABLES}
    (ROOT / 'social' / 'routes.json').write_text(json.dumps(out, indent=1) + '\n', encoding='utf8', newline='\n')
    print('routes.json:', {k: len(v) for k, v in lines.items()}, 'points;', list(CABLES))


if __name__ == '__main__':
    main()
