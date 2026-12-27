"""Make data/water.json for the /water/ page: who supplies each postcode district, what the water comes from, and the
reservoirs and big pipes on the map. Run by hand when the sources change (the companies report once a year, in July):

    pip install shapely pyproj pyarrow requests
    python tools/make_water.py WORK_FOLDER      (downloads are kept in WORK_FOLDER, so a second run is quick)

Sources, all free to reuse with credit (the page carries the credits):
- supply areas, England and the Welsh borders: Environment Agency, Water Resource Zones, Open Government Licence
- the rest of Wales: Water Company Boundaries on Stream (streamwaterdata.co.uk), CC BY 4.0
- where each company's water comes from: table 6B of its annual performance report, on Stream, CC BY 4.0
- reservoirs: the companies' own reservoir level files on Stream, CC BY 4.0, and for companies that don't publish one,
  the UKCEH Inventory of UK reservoirs (doi.org/10.5285/f5a7d56c-cea0-4f00-b159-c3788a3b2b38), Open Government Licence
- pipes, and the names of reservoirs: OpenStreetMap, Open Database Licence, read from Overture Maps' monthly copy
"""
import collections, concurrent.futures as cf, csv, io, json, math, pathlib, re, sys, urllib.parse, zipfile

import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq, requests, shapely
from pyproj import Transformer
from shapely.geometry import LineString, Point, shape
from shapely.ops import linemerge

ROOT = pathlib.Path(__file__).resolve().parent.parent
STREAM = 'https://services-eu1.arcgis.com/XxS6FebPX29TRGDJ/arcgis/rest/services'
WRZ = 'https://environment.data.gov.uk/api/file/download?fileDataSetId=b2749107-47fa-43dd-ba77-313740089156&fileName=Water_Resource_Zones.geojson.zip'
CEH = 'https://data-package.ceh.ac.uk/data/f5a7d56c-cea0-4f00-b159-c3788a3b2b38.zip'
OVERTURE = 'https://overturemaps-us-west-2.s3.amazonaws.com/'
KM = 111.32 * math.cos(math.radians(53.5)), 110.57  # km in a degree of longitude and latitude, near enough for lengths here
web = requests.Session()

# our code: (name people know, the company's code in the annual reports)
COMPANY = {
    'AFW': ('Affinity Water', 'AFW'), 'AWS': ('Anglian Water', 'ANH'), 'BWX': ('Bristol Water', 'BRL'), 'CAM': ('Cambridge Water', 'SSC'),
    'DCW': ('Welsh Water', 'DCWW'), 'ESW': ('Essex & Suffolk Water', 'NES'), 'HDD': ('Hafren Dyfrdwy', 'HDD'), 'NWL': ('Northumbrian Water', 'NES'),
    'PWS': ('Portsmouth Water', 'PRT'), 'SCO': ('Scottish Water', None), 'SES': ('SES Water', 'SES'), 'SEW': ('South East Water', 'SEW'),
    'SSW': ('South Staffs Water', 'SSC'), 'SVT': ('Severn Trent', 'SVE'), 'SWS': ('Southern Water', 'SRN'), 'SWW': ('South West Water', 'SWB'),
    'TWS': ('Thames Water', None), 'UUX': ('United Utilities', 'UUW'), 'VWP': ('Veolia Water', None), 'WXW': ('Wessex Water', 'WSX'), 'YWS': ('Yorkshire Water', None)}
# two companies whose annual report isn't on Stream, from their own words
OWN_WORDS = {
    'TWS': {'river': .70, 'ground': .30, 'reservoir': 0, 'other': 0, 'year': '2026', 'note': 'London stores its river water in big reservoirs before treating it.',
            'url': 'https://www.thameswater.co.uk/about-us/performance/reservoir-levels-and-rainfall-figures'},
    'YWS': {'river': .30, 'ground': .25, 'reservoir': .45, 'other': 0, 'year': 'most years',
            'url': 'https://www.yorkshirewater.com/media/d4hlq32q/yorkshire-water-final-wrmp24-non-technical-summary-public.pdf'}}
TOGETHER = {'CAM': 'South Staffs and Cambridge Water', 'SSW': 'South Staffs and Cambridge Water', 'ESW': 'Northumbrian and Essex & Suffolk Water', 'NWL': 'Northumbrian and Essex & Suffolk Water'}  # one report for both
LEVELS = {'2022_Northumbrian_Water_Reservoir_Level_Data': 'NWL', 'DCWW_RESERVOIR_LEVELS': 'DCW', 'Dwr_Cymru_Welsh_Water_Raw_Water_Storage_Reservoir_Levels_2024': 'DCW',
          'Hafren_Dyfrdwy_Raw_Water_Storage_-_Reservoir_Levels_2025': 'HDD', 'Severn_Trent_Water_Raw_Water_Storage_-_Reservoir_Levels_2025': 'SVT',
          'Southern_Water_Monthly_Reservoir_Levels_2026': 'SWS', 'SES_Water_Reservoir_Levels': 'SES', 'South_West_Water_(SWB)_Reservoir_Levels': 'SWW',
          'Stream_Open_Data___Raw_Water_Storage_Res_Levels': 'SSW', 'United_Utilities_Reservoir_Levels_2025': 'UUX', 'Anglian_Water_Reservoir_Levels_November_2026': 'AWS'}
FROM_CEH = {'TWS', 'YWS', 'WXW', 'BWX', 'SEW', 'AFW', 'SCO'}  # these don't publish a list
NOT_SUPPLY = {'Loch Venachar', 'Loch Drunkie', 'Glen Finglas',  # keep rivers topped up in place of Loch Katrine's water, rather than going to taps
              'Gouthwaite', 'Scaling',  # the first keeps a river topped up; the second is another company's, inside Yorkshire Water's area
              'Bewl', 'Darwell', 'Weirwood',  # taken from the UKCEH list instead, which has their sizes
              'Lluest Wen', 'Rhymney Bridge 1', 'Rhymney Bridge 2', 'Big Five Agg.', 'Aled Combined', 'Taf Fechan', 'Taf Fawr'}  # totals and second names for reservoirs already listed
OWNER = {**dict.fromkeys(['Queen Mary', 'Wraysbury', 'King George VI', 'Queen Elizabeth II', 'Staines North', 'Staines South', 'Walton - Bessborough', 'Walton - Knight'], ['TWS']),  # in another company's area
         'Vyrnwy': ['UUX'],  # in Wales, but its aqueduct goes to Merseyside and Cheshire
         'Bewl Bridge': ['SWS', 'SEW'], 'Weirwood': ['SWS', 'SEW'], 'Darwell': ['SWS'], 'Wimbleball': ['SWW', 'WXW'],  # shared by two companies
         'Elan Valley reservoirs': ['SVT', 'DCW']}  # in Wales, and the water goes to Birmingham
CALLED = {'Bewl Bridge': 'Bewl Water', 'Weirwood': 'Weir Wood Reservoir', 'Blagdon (Bristol)': 'Blagdon Lake', 'Fernilee Goyt Valley': 'Fernilee Reservoir', 'Errwood Goyt Valley': 'Errwood Reservoir',
          'Swineshaw Glossop': 'Swineshaw Reservoir, Glossop', 'Bottoms Macclesfield': 'Bottoms Reservoir, Macclesfield', 'Lluest Wenn': 'Lluest-wen Reservoir', 'Sutton Bingham': 'Sutton Bingham Reservoir',
          'Walton - Bessborough': 'Bessborough Reservoir', 'Walton - Knight': 'Knight Reservoir', 'Barrow 3': 'Barrow Gurney Reservoir'}
APART = {'SWWBNM', 'SWWIOS', 'AWSHPL', 'SVTCHS', 'SWSIOW'}  # Bournemouth, Scilly, Hartlepool, Chester, Isle of Wight: cut off from the company's reservoirs
SCOTLAND = set('AB DD DG EH FK G HS IV KA KW KY ML PA PH TD ZE'.split())
WALES = set('CF SA LL LD NP SY HR CH'.split())
PIPE_OWNER = [('UUX', 'thirlmere|vyrnwy|haweswater|rivington|west east|brennand|united utilities'), ('SVT', 'elan|derwent|severn trent'), ('YWS', 'nidd|barden|rivelin|yorkshire'),
              ('TWS', 'thames'), ('ESW', 'abberton|ely-ouse|essex'), ('AWS', 'anglian|covenham'), ('NWL', 'northumbrian'), ('BWX', 'bristol'), ('SCO', 'scottish water'),
              ('CAM', 'cambridge'), ('SWS', 'southern water'), ('SWW', 'south west water'), ('SES', 'outwood'), ('SEW', 'south east water'), ('AFW', 'affinity'), ('WXW', 'wessex'), ('PWS', 'portsmouth')]


def cached(work, name, url):
    f = work / name
    if not f.exists():
        r = web.get(url, timeout=120); r.raise_for_status(); f.write_bytes(r.content)
    return f.read_bytes()


def query(work, service, **params):
    base = f'{STREAM}/{urllib.parse.quote(service)}/FeatureServer'
    meta = json.loads(cached(work, service + '.meta.json', base + '?f=json'))
    layer = ((meta.get('layers') or []) + (meta.get('tables') or []))[0]['id']
    fields = [f['name'] for f in json.loads(cached(work, service + '.layer.json', f'{base}/{layer}?f=json'))['fields']]
    params = {k: v(fields) if callable(v) else v for k, v in params.items()}
    q = urllib.parse.urlencode({'where': '1=1', 'returnGeometry': 'false', 'f': 'json', **params})
    return json.loads(cached(work, service + '.json', f'{base}/{layer}/query?{q}')), fields


class Remote(io.RawIOBase):
    """A file on the web, read a piece at a time, so a 10 GB Overture file costs only the rows over Britain."""
    def __init__(self, url):
        self.url, self.at, self.size = url, 0, int(web.head(url, timeout=60).headers['Content-Length'])
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.at
    def seek(self, to, whence=0):
        self.at = (0, self.at, self.size)[whence] + to
        return self.at
    def read(self, n=-1):
        n = self.size - self.at if n < 0 else min(n, self.size - self.at)
        if n <= 0:
            return b''
        r = web.get(self.url, headers={'Range': f'bytes={self.at}-{self.at + n - 1}'}, timeout=120); r.raise_for_status()
        self.at += n
        return r.content


def overture(work, kind, classes):
    """The OpenStreetMap features of some classes over Britain."""
    out = work / f'overture-{kind}.parquet'
    if not out.exists():
        release = sorted(re.findall(r'<Prefix>(release/[^<]+)</Prefix>', web.get(OVERTURE + '?list-type=2&prefix=release/&delimiter=/', timeout=60).text))[-1]
        keys = re.findall('<Key>([^<]*)', web.get(f'{OVERTURE}?list-type=2&prefix={release}theme=base/type={kind}/', timeout=60).text)

        def one(key):
            f = pq.ParquetFile(Remote(OVERTURE + key), pre_buffer=True)
            col = {f.metadata.schema.column(i).path: i for i in range(f.metadata.num_columns)}
            got = []
            for i in range(f.metadata.num_row_groups):
                s = lambda c: f.metadata.row_group(i).column(col['bbox.' + c]).statistics
                if s('xmin').min > 2 or s('xmax').max < -8 or s('ymin').min > 61 or s('ymax').max < 49.8:
                    continue
                t = f.read_row_group(i, columns=['bbox', 'class', 'names', 'source_tags', 'geometry'])
                b = t['bbox'].combine_chunks()
                here = pc.and_(pc.and_(pc.less(b.field('xmin'), 2), pc.greater(b.field('xmax'), -8)), pc.and_(pc.less(b.field('ymin'), 61), pc.greater(b.field('ymax'), 49.8)))
                got.append(t.filter(pc.and_(here, pc.is_in(t['class'], pa.array(classes)))))
            return got
        with cf.ThreadPoolExecutor(8) as ex:
            pq.write_table(pa.concat_tables([t for ts in ex.map(one, keys) for t in ts]), out)
    return [{'name': (r['names'] or {}).get('primary') or '', 'tags': dict(r['source_tags'] or []), 'geo': shapely.from_wkb(r['geometry'])} for r in pq.read_table(out).to_pylist()]


def km(line):
    return shapely.transform(line, lambda a: a * KM).length


def coords(ring, places=3):
    """[lat, lon] pairs, about 100 m apart at the closest."""
    out = []
    for x, y in ring.coords:
        p = [round(y, places), round(x, places)]
        if not out or out[-1] != p:
            out.append(p)
    return out


def shares(work):
    """Each company's latest yearly split between reservoirs, rivers and underground water."""
    names = [s['name'] for s in json.loads(cached(work, 'services.json', STREAM + '?f=json'))['services']]
    kinds = (('impounding', 'reservoir'), ('pumped storage', 'reservoir'), ('river', 'river'), ('groundwater works', 'ground'), ('artificial recharge', 'ground'),
             ('aquifer storage', 'ground'), ('saline', 'other'), ('reuse', 'other'))
    got = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for n in (n for n in names if re.search(r'(^|_)APR|Annual_Performance', n, re.I) and 'ODI' not in n and 'EDM' not in n.upper()):
        try:
            d, _ = query(work, n, outFields='*', where=lambda fs: next(f for f in fs if f.lower() == 'line_description') + " LIKE '%istribution input derived%'")
        except StopIteration:
            continue
        for r in ({k.lower(): v for k, v in f['attributes'].items()} for f in d.get('features', [])):
            try:
                got[r['company']][r['year'].replace('/', '-')][next(k for w, k in kinds if w in r['line_description'].lower())] += float(r['value'])
            except (ValueError, TypeError):  # 'n/a'
                pass
    out = {}
    for c, years in got.items():
        good = {y: v for y, v in years.items() if abs(sum(v.values()) - 1) < .02}
        if good:
            y = max(good)
            out[c] = {**{k: round(good[y][k], 3) for k in ('reservoir', 'river', 'ground', 'other')}, 'year': y}
    return out


def zones(work):
    """Supply areas in latitude and longitude, neighbours still sharing their edges after simplifying."""
    z = zipfile.ZipFile(io.BytesIO(cached(work, 'wrz.zip', WRZ)))
    fs = [f for f in json.loads(z.read(next(n for n in z.namelist() if n.endswith('json'))))['features'] if not f['properties'].get('non_pot')]
    geos = shapely.coverage_simplify([shapely.make_valid(shape(f['geometry'])) for f in fs], 1300)
    to_ll = Transformer.from_crs(27700, 4326, always_xy=True)
    ll = lambda g: shapely.transform(g, lambda a: __import__('numpy').column_stack(to_ll.transform(a[:, 0], a[:, 1])))
    out = [{'co': f['properties']['wccode'].strip(), 'apart': f['properties']['rzcode'].strip() in APART, 'geo': ll(g)} for f, g in zip(fs, geos)]
    d, _ = query(work, 'UC2', where='ID=7', outFields='ID', returnGeometry='true', outSR='4326', maxAllowableOffset='0.008', f='geojson')
    wales = shapely.make_valid(shape(d['features'][0]['geometry']))
    rest = wales.difference(shapely.union_all([z['geo'] for z in out]).buffer(.004)).buffer(-.004).buffer(.004)
    out.append({'co': 'DCW', 'apart': False, 'geo': rest})
    return out


def districts(zs):
    """{district: [lat, lon, supply area or -1, company, other companies close by]}"""
    ds = {k: v for k, v in json.loads((ROOT / 'data' / 'outcodes.json').read_text(encoding='utf8')).items() if not k.startswith('BT')}
    pts = {k: (lon * KM[0], lat * KM[1]) for k, (lat, lon) in ds.items()}
    tree = shapely.STRtree([z['geo'] for z in zs])
    out, guessed = {}, []

    def find(lat, lon):
        hit = [i for i in tree.query(Point(lon, lat)) if zs[i]['geo'].covers(Point(lon, lat))]
        return int(hit[0]) if hit else None
    for k, (lat, lon) in sorted(ds.items()):
        area = re.match('[A-Z]+', k).group()
        near = sorted(math.dist(pts[k], p) for p in pts.values())[1]
        r = min(6, max(1, near * .6))
        i = find(lat, lon)
        if i is None and area in SCOTLAND:
            co = 'SCO'
        elif i is None:
            i = int(tree.nearest(Point(lon, lat)))
            co = zs[i]['co']; guessed.append(f'{k}>{co}')
        else:
            co = zs[i]['co']
        others = collections.Counter()
        for a in range(0, 360, 30):
            for part in (.5, 1):
                j = find(lat + part * r * math.sin(math.radians(a)) / KM[1], lon + part * r * math.cos(math.radians(a)) / KM[0])
                if j is not None and zs[j]['co'] != co:
                    others[zs[j]['co']] += 1
        out[k] = [round(lat, 3), round(lon, 3), -1 if i is None else i, co, [c for c, n in others.most_common(2) if n >= 3]]
    print('no area at the centre, nearest used:', ' '.join(guessed))
    return out


def tidy(name):
    n = re.sub(r'\s*\((DIR|WTW)\)', '', name).strip()
    n = re.sub(r'\s+', ' ', n)
    n = re.sub(r'\bRES\b|\bRes\b|\bRESERVOIR\b', 'Reservoir', n)
    if n.isupper() or n.replace('Reservoir', '').isupper():
        n = ' '.join(w if w == 'Reservoir' else w.capitalize() for w in n.split())
    if n.lower().startswith('elan valley'):
        return 'Elan Valley reservoirs'
    n = n.replace('Lune & Balder - ', '').replace('Honey Hill - ', '').replace(' Dam', '').replace('Reservoirs', 'reservoirs').replace('RESERVOIRS', 'reservoirs').replace(' And ', ' and ')
    return n


GENERIC = {'reservoir', 'reservoirs', 'loch', 'llyn', 'lake', 'water', 'res', 'the', 'lower', 'upper', 'no', 'cronfa', 'ddwr', 'north', 'south', 'east', 'west', 'valley'}
WORDS = lambda s: {w for w in re.findall(r"[a-z]+|\d+", s.lower().replace("'", '')) if w not in GENERIC}


def reservoirs(work, zs, water):
    raw = []
    for service, co in LEVELS.items():
        pick = lambda fs: ','.join(next(f for f in fs if f.lower().startswith(w)) for w in ('reservoir_name', 'lat', 'lon', 'capacity', 'capacity_units'))
        d, _ = query(work, service, outFields=pick, returnDistinctValues='true')
        for f in d['features']:
            a = {k.lower().split('_')[0] if not k.lower().startswith('capacity_u') else 'unit': v for k, v in f['attributes'].items()}
            name, cap = tidy(a['reservoir']), float(a['capacity'] or 0)
            lat, lon = float(a.get('latitude') or 0), float(a.get('longitude') or a.get('longtitude') or 0)
            if name in NOT_SUPPLY or not lat:
                continue
            raw.append({'name': name, 'lat': lat, 'lon': lon, 'ml': cap / 1000 if (a['unit'] or '').upper() == 'M3' else cap, 'co': 'ESW' if name in ('Abberton', 'Hanningfield', 'Ormesby') else co})
    text = zipfile.ZipFile(io.BytesIO(cached(work, 'ceh.zip', CEH))).read('data/HD_Inventory_of_UK_reservoirs_datafile.csv').decode('latin1')
    to_ll = Transformer.from_crs(27700, 4326, always_xy=True)
    for r in csv.DictReader(io.StringIO(text)):
        if not r['Inception_use'].startswith('WR') or r['Reservoir'].strip() in NOT_SUPPLY and r['Reservoir'].strip() not in OWNER:
            continue
        lon, lat = to_ll.transform(float(r['Easting']), float(r['Northing']))
        own = OWNER.get(r['Reservoir'].strip())
        co = own[0] if own else 'SCO' if lat > 55.05 and not any(z['geo'].covers(Point(lon, lat)) for z in zs) else next((z['co'] for z in zs if z['geo'].covers(Point(lon, lat))), None)
        if not own and (co not in FROM_CEH or lon < -6.5 and lat < 55.4):
            continue
        ml = float(r['Storage_vol']) if r['Storage_vol'] != 'NA' and not r['Reservoir'].startswith('Loch') else 0  # for lochs this is the whole loch, not what can be used
        if ml and ml < 500:
            continue
        raw.append({'name': tidy(r['Reservoir']), 'lat': lat, 'lon': lon, 'ml': ml, 'co': co})
    # one entry per reservoir, named as on OpenStreetMap when a reservoir there is close by and shares a word with it
    named = [w for w in water if w['name']]
    tree = shapely.STRtree([w['geo'] for w in named])
    out = {}
    for r in raw:
        p = Point(r['lon'], r['lat'])
        near = [named[i] for i in tree.query(p.buffer(.03)) if WORDS(named[i]['name']) & WORDS(r['name'])]
        near.sort(key=lambda w: (len(WORDS(r['name']) ^ WORDS(w['name'])), w['geo'].distance(p)))
        name = r['name']
        if name in CALLED:
            name = CALLED[name]
        elif near and near[0]['geo'].distance(p) < .02 and WORDS(near[0]['name']) == WORDS(name) and not re.search(r'\d|upper|lower|north|south|east|west', name, re.I):
            name = near[0]['name']
        elif not re.search(r'\b(reservoirs?|loch|llyn|lake|water|tarn|pit)\b', name, re.I):
            name += ' Reservoir'
        e = out.setdefault((name.lower(), round(r['lat'], 1)), {**r, 'name': name, 'cos': OWNER.get(r['name'].split(' Lake')[0]) or [r['co']]})
        e['ml'] = max(e['ml'], r['ml'])
    rs = [e for e in out.values() if e['ml'] >= 100 or not e['ml']]
    seen, keep = set(), []
    for e in sorted(rs, key=lambda e: -e['ml']):
        key = (e['name'], round(e['lat'] * 5), round(e['lon'] * 5))
        if key not in seen:
            seen.add(key); keep.append([round(e['lat'], 4), round(e['lon'], 4), e['name'], round(e['ml']), e['cos']])
    return keep


def pipes(found):
    """Water company aqueducts and mains. Hydro power, factories and Northern Ireland are left out."""
    groups = collections.defaultdict(list)
    for w in found:
        name, op, sub = w['name'], w['tags'].get('operator', ''), w['tags'].get('substance')
        text = (name + ' ' + op).lower()
        c = w['geo'].centroid
        if w['geo'].geom_type != 'LineString' or (sub or 'water') != 'water' or re.search('sse|hydro|energy|alcan|northern ireland|effluent|sewage|sewer', text) or (c.x < -5.45 and c.y > 53.9 and c.y < 55.4):
            continue
        co = next((k for k, pat in PIPE_OWNER if re.search(pat, text)), None)
        if not co or (sub is None and 'aqueduct' not in text):
            continue
        label = re.sub(r'\s*\(.*?\)|\s+diversion', '', name).replace('Aquaduct', 'Aqueduct').strip()
        if 'Elan Aqueduct' in name or 'Elan Aquaduct' in name:
            label = 'Elan Aqueduct'
        if label.startswith('Derwent'):
            label = 'Derwent Aqueduct'
        if label.startswith('Ely-Ouse'):
            label = 'Ely Ouse to Essex transfer'
        groups[(label[:1].upper() + label[1:], co)].append(w['geo'])
    out = []
    for (label, co), lines in groups.items():
        m = linemerge(shapely.union_all(lines)) if len(lines) > 1 else lines[0]
        parts = [g.simplify(.001) for g in (m.geoms if hasattr(m, 'geoms') else [m]) if g.geom_type == 'LineString']
        total = sum(km(g) for g in parts)
        parts = [g for g in parts if km(g) >= (.15 if label else 1)]
        if parts and total >= 3:
            out.append([label, co, round(total * .6214, 1), [coords(g) for g in sorted(parts, key=km, reverse=True)]])
    return sorted(out, key=lambda p: (not p[0], -p[2]))


def main(work):
    work.mkdir(parents=True, exist_ok=True)
    zs = zones(work)
    ds = districts(zs)
    split = shares(work)
    rs = reservoirs(work, zs, overture(work, 'water', ['reservoir', 'lake', 'water_storage']))
    ps = pipes(overture(work, 'infrastructure', ['pipeline']))
    cos = {}
    for k, (name, code) in COMPANY.items():
        s = OWN_WORDS.get(k) or split.get(code)
        cos[k] = {'name': name, 'split': s and {**s, **({'with': TOGETHER[k]} if k in TOGETHER else {})}}
    areas = []
    for z in zs:
        polys = [g for g in (z['geo'].geoms if hasattr(z['geo'], 'geoms') else [z['geo']]) if g.geom_type == 'Polygon' and (g.area > .0008 or len(getattr(z['geo'], 'geoms', [1])) == 1)]
        areas.append([z['co'], int(z['apart']), [[coords(r) for r in (g.exterior, *(i for i in g.interiors if shapely.Polygon(i).area > .002))] for g in polys]])
    out = {'companies': cos, 'reservoirs': rs, 'pipes': ps, 'districts': ds, 'areas': areas}
    f = ROOT / 'data' / 'water.json'
    f.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf8')
    print(f'{f.stat().st_size / 1e3:.0f} kB:', {k: len(v) for k, v in out.items()}, {k: round(len(json.dumps(v, separators=(",", ":"))) / 1e3) for k, v in out.items()})


if __name__ == '__main__':
    main(pathlib.Path(sys.argv[1]))
