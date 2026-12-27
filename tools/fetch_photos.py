"""Fetch free-licence photos of the places the journey Reel visits, from Wikimedia Commons, into social/photos/reel/.
Runs on GitHub (photos.yml): the Claude sandbox can't reach Commons. Keeps social/photos/reel/reel.json as
key -> {file, credit, licence, page}. Keys: st:<station short name>, term:<gas terminal>, or a kind (pylons, substation ...).
Only photos we may use with a credit are kept (public domain, CC0, CC BY, CC BY-SA); nothing non-commercial or no-derivatives.
Usage: python tools/fetch_photos.py [--redo key ...]   Files listed in social/photos/reel/blocked.txt are never used; keys in skip.txt are never fetched.
Kinds the picture-post library already covers (pylons, gas, offshore, onshore, LNG) come from there, not from here."""
import html, io, json, pathlib, re, sys, time, urllib.parse, urllib.request
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'social' / 'photos' / 'reel'  # the picture posts' own library (social/photos.json) lives one level up
SITE = 'https://www.wheresmyenergyfrom.co.uk/'
API = 'https://commons.wikimedia.org/w/api.php'
UA = {'User-Agent': 'wheresmyenergy-reels/1.0 (https://www.wheresmyenergyfrom.co.uk; photo library for our own videos)'}
KINDS = {
    'platform': 'North Sea gas production platform',
    'terminal': 'gas terminal United Kingdom',
    'substation': '400kV substation National Grid England',
}
TERMINALS = {'St Fergus': 'St Fergus gas terminal', 'Easington': 'Easington gas terminal', 'Bacton': 'Bacton gas terminal',
             'Teesside': 'Teesside gas terminal Seal Sands', 'Isle of Grain': 'Grain LNG terminal'}
PLACES = {  # places the deep dives show that the live station list lacks (closed, or not built yet), and kinds of thing shown
    # as a typical scene (footage.scene_photo labels those): key: (search, words of which one must be in the file's name)
    # Short searches: the first run (27 Dec) found nothing big enough for the long ones, only Wylfa
    'pl:Aberthaw': ('Aberthaw power station', ['Aberthaw Power', 'Aberthaw A', 'Aberthaw B']),  # 'Aberthaw' alone found the cement works (blocked)
    'pl:Wylfa': ('Wylfa nuclear power station', ['Wylfa']),
    'pl:Hinkley Point C': ('Hinkley Point C', ['Hinkley']),
    'pl:Pembroke': ('Pembroke Power Station', ['Pembroke']),  # the station list's own photo of it is from 2011, cranes and all (blocked)
    'kind:floating wind Kincardine': ('Kincardine Offshore Wind', ['Kincardine']),
    'kind:floating wind Hywind': ('Hywind', ['Hywind']),
    'kind:floating wind WindFloat': ('WindFloat', ['WindFloat']),
}
FREE = re.compile(r'^(cc0|public domain|pd\b|cc[ -]by(-sa)?( \d(\.\d)?)?$|cc[ -]by(-sa)? \d(\.\d)?( [a-z]+)?$)', re.I)


def get(params):
    url = API + '?' + urllib.parse.urlencode({**params, 'format': 'json', 'formatversion': 2})
    for n in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return json.load(r)
        except Exception as e:
            print('retry', n, str(e)[:80]); time.sleep(3 * (n + 1))
    return {}


def plain(text):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', text or ''))).strip()


def candidates(query, need=None):
    """Files matching the search, best first, that we may use: jpeg, big enough, landscape-ish, free licence. need: words
    of which one must be in the file's title, so a search for a small place doesn't hand back something else."""
    hits = get({'action': 'query', 'list': 'search', 'srsearch': f'{query} filetype:bitmap', 'srnamespace': 6, 'srlimit': 12}).get('query', {}).get('search', [])
    titles = [h['title'] for h in hits]
    if need:
        titles = [t for t in titles if any(w.lower() in t.lower() for w in need)]
    if not titles:
        return []
    info = get({'action': 'query', 'titles': '|'.join(titles), 'prop': 'imageinfo', 'iiprop': 'url|mime|size|extmetadata', 'iiurlwidth': 1280})
    pages = {p['title']: p for p in info.get('query', {}).get('pages', [])}
    out = []
    for t in titles:
        ii = (pages.get(t, {}).get('imageinfo') or [None])[0]
        if not ii or ii.get('mime') != 'image/jpeg' or ii.get('width', 0) < 1200 or not 1.0 <= ii['width'] / max(ii['height'], 1) <= 2.2:
            continue
        meta = ii.get('extmetadata', {})
        lic = plain(meta.get('LicenseShortName', {}).get('value'))
        if not FREE.match(lic) or re.search(r'\b(nc|nd)\b', lic, re.I):
            continue
        artist = plain(meta.get('Artist', {}).get('value')) or 'Wikimedia Commons'
        artist = re.sub(r'\s*\(talk\)|^User:', '', artist)[:40]
        out.append({'title': t, 'url': ii.get('thumburl') or ii['url'], 'page': ii.get('descriptionurl', ''), 'licence': lic,
                    'credit': f'Photo: {artist}' + ('' if re.match(r'(?i)cc0|public domain|pd', lic) else f', {lic}')})
    return out


def slug(key):
    return re.sub(r'[^a-z0-9]+', '-', key.lower()).strip('-')


def stations():
    """Gas and wind stations the site knows, read from the live page's built-in data."""
    with urllib.request.urlopen(urllib.request.Request(SITE, headers=UA), timeout=60) as r:
        page = r.read().decode('utf-8')
    m = re.search(r'const GEO = (\{.*?\});\s*\n', page, re.S)
    geo = json.loads(m[1]) if m else {}
    return [(name, short, f) for name, short, f, *_ in geo.get('stations', []) if f in ('gas', 'wind')]


def station_jobs():
    """Photos for the station pages (/station/<slug>/): big running stations, new nuclear and big sites switched on lately.
    Needs the live unit list, so refresh.py runs first (photos.yml). Stations the Reel library already has a photo of are left out."""
    sys.path.insert(0, str(ROOT))
    import stations
    reel = json.loads((OUT / 'reel.json').read_text(encoding='utf-8')) if (OUT / 'reel.json').exists() else {}
    cat = stations.catalogue(json.loads((ROOT / 'social' / 'facts.json').read_text(encoding='utf-8')))
    jobs = []
    for s in cat:
        if s['type'] == 'station' and (s['cap'] < 50 or s['reel_key'] in reel):
            continue
        if s['type'] == 'project' and not s['curated'] and not (s['stage'] in ('opened', 'building') and s['mw'] >= 100 and 'battery' not in s['tech']):
            continue
        words = [w for w in re.findall(r"[A-Za-z']{4,}", s['short']) if w.lower() not in ('wind', 'farm', 'power', 'station', 'energy', 'offshore', 'park', 'solar', 'project')]
        query = s['name'] + (' construction' if s['type'] == 'project' and s['stage'] == 'building' else '')
        jobs.append((s['slug'], query, sorted(words, key=len, reverse=True)[:1] or None))  # the longest word must be in the file name, so a search can't hand back somewhere else
    return jobs


def main(redo):
    reel_main(redo)
    try:
        fetch_stations(redo)
    except Exception as e:
        print('station photos skipped:', e)


def reel_main(redo):
    OUT.mkdir(parents=True, exist_ok=True)
    lib_file = OUT / 'reel.json'
    lib = json.loads(lib_file.read_text(encoding='utf-8')) if lib_file.exists() else {}
    blocked = set((OUT / 'blocked.txt').read_text(encoding='utf-8').splitlines()) if (OUT / 'blocked.txt').exists() else set()
    skip = set((OUT / 'skip.txt').read_text(encoding='utf-8').splitlines()) if (OUT / 'skip.txt').exists() else set()  # places with no usable photo: the Reel uses a typical one
    jobs = [(k, q, None) for k, q in KINDS.items()]
    jobs += [(f'term:{t}', q, [t.split()[-1], q.split()[0]]) for t, q in TERMINALS.items()]
    jobs += [(k, q, need) for k, (q, need) in PLACES.items()]
    try:
        for name, short, f in stations():
            words = [w for w in re.findall(r'[A-Za-z]{4,}', short) if w.lower() not in ('wind', 'farm', 'power', 'station', 'energy', 'offshore', 'park')]
            jobs.append((f'st:{short}', f"{name} {'wind farm' if f == 'wind' else 'power station'}" if not re.search(r'(?i)wind farm|power station', name) else name, words or None))
    except Exception as e:
        print('stations not read:', e)
    got = 0
    for key, query, need in jobs:
        if key in skip or (key in lib and key not in redo and lib[key].get('title') not in blocked):
            continue
        pick = next((c for c in candidates(query, need) if c['title'] not in blocked), None)
        if not pick:
            print('none:', key); lib.pop(key, None); continue
        try:
            with urllib.request.urlopen(urllib.request.Request(pick['url'], headers=UA), timeout=60) as r:
                im = Image.open(io.BytesIO(r.read())).convert('RGB')
        except Exception as e:
            print('download failed:', key, str(e)[:80]); continue
        im.thumbnail((1100, 1100))
        name = slug(key) + '.jpg'
        im.save(OUT / name, quality=82, optimize=True)
        lib[key] = {'file': name, 'credit': pick['credit'], 'licence': pick['licence'], 'page': pick['page'], 'title': pick['title']}
        got += 1
        print('ok:', key, '<-', pick['title'])
        time.sleep(.5)
    lib_file.write_text(json.dumps(dict(sorted(lib.items())), indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(got, 'new photos,', len(lib), 'in the library')


def fetch_stations(redo):
    folder = ROOT / 'social' / 'photos' / 'stations'
    folder.mkdir(parents=True, exist_ok=True)
    lib_file = folder / 'stations.json'
    lib = json.loads(lib_file.read_text(encoding='utf-8')) if lib_file.exists() else {}
    blocked = set((OUT / 'blocked.txt').read_text(encoding='utf-8').splitlines()) if (OUT / 'blocked.txt').exists() else set()
    tried = set((folder / "none.txt").read_text(encoding="utf-8").splitlines()) if (folder / "none.txt").exists() else set()  # searched before with nothing usable, or a wrong photo taken out by hand: never fetched again
    got = 0
    for key, query, need in station_jobs():
        if (key in lib or key in tried) and key not in redo and lib.get(key, {}).get('title') not in blocked:
            continue
        pick = next((c for c in candidates(query, need) if c['title'] not in blocked), None)
        if not pick:
            print('none:', key); tried.add(key); lib.pop(key, None); continue
        try:
            with urllib.request.urlopen(urllib.request.Request(pick['url'], headers=UA), timeout=60) as r:
                im = Image.open(io.BytesIO(r.read())).convert('RGB')
        except Exception as e:
            print('download failed:', key, str(e)[:80]); continue
        im.thumbnail((1100, 1100))
        im.save(folder / f'{key}.jpg', quality=80, optimize=True)
        lib[key] = {'file': f'{key}.jpg', 'credit': pick['credit'], 'licence': pick['licence'], 'page': pick['page'], 'title': pick['title']}
        got += 1
        print('ok:', key, '<-', pick['title'])
        time.sleep(.5)
    lib_file.write_text(json.dumps(dict(sorted(lib.items())), indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    (folder / 'none.txt').write_text('\n'.join(sorted(tried)) + '\n', encoding='utf-8')
    print(got, 'new station-page photos,', len(lib), 'in total')


if __name__ == '__main__':
    main(set(sys.argv[2:]) if sys.argv[1:2] == ['--redo'] else set())
