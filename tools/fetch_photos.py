"""Fetch free-licence photos of the places the journey Reel visits, from Wikimedia Commons, into social/photos/reel/.
Runs on GitHub (photos.yml): the Claude sandbox can't reach Commons. Keeps social/photos/reel/reel.json as
key -> {file, credit, licence, page}. Keys: st:<station short name>, term:<gas terminal>, or a kind (pylons, substation ...).
Only photos we may use with a credit are kept (public domain, CC0, CC BY, CC BY-SA); nothing non-commercial or no-derivatives.
Usage: python tools/fetch_photos.py [--redo key ...]   Files listed in social/photos/reel/blocked.txt are never used; keys in skip.txt are never fetched.
Kinds the picture-post library already covers (pylons, gas, offshore, onshore, LNG) come from there, not from here.
Every photo found is looked at before it joins a library (Max, 27 Dec 2026: "searching for a catalog, if anything isn't
suitable then investigating and downloading then adding to the stack"): Claude checks it shows the right place, is a
real clear photo, and where its subject sits for the crop. A photo that fails is blocked; with no check possible (no
Claude plan token) it waits in social/photos/pending, unused, until it's looked at by eye:
    python tools/fetch_photos.py --approve 'reel|pl:Aberthaw' [fx]   or   --reject 'reel|pl:Aberthaw'"""
import base64, datetime as dt, html, io, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'social' / 'photos' / 'reel'  # the picture posts' own library (social/photos.json) lives one level up
PENDING = ROOT / 'social' / 'photos' / 'pending'  # found but not looked at yet: no Reel or page uses these
PENDING_FILE = ROOT / 'social' / 'photos' / 'pending.json'  # '<library>|<key>' -> its entry and what it must show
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
    'pl:Hinkley Point C': ('Hinkley Point C', ['Hinkley Point C', 'Hinkley C']),  # not Hinkley Point A or B, nor the fences around it (27 Dec)
    'pl:Pembroke': ('Pembroke Power Station', ['Pembroke']),  # the station list's own photo of it is from 2011, cranes and all (blocked)
    'kind:floating wind Kincardine': ('Kincardine Offshore Wind', ['Kincardine']),
    'kind:floating wind Hywind': ('Hywind', ['Hywind']),
    'kind:floating wind WindFloat': ('WindFloat', ['WindFloat']),
}
FREE = re.compile(r'^(cc0|public domain|pd\b|cc[ -]by(-sa)?( \d(\.\d)?)?$|cc[ -]by(-sa)? \d(\.\d)?( [a-z]+)?$)', re.I)


WHAT = {  # what a hand-listed photo must show, for the look before it goes in (others use their search words)
    'pl:Aberthaw': 'Aberthaw power station, a closed coal power station in South Wales (not the cement works)',
    'pl:Wylfa': 'Wylfa nuclear power station on Anglesey',
    'pl:Hinkley Point C': 'Hinkley Point C, a nuclear power station being built in Somerset',
    'pl:Pembroke': 'Pembroke Power Station, a gas power station in Pembrokeshire',
    'kind:floating wind Kincardine': 'a floating offshore wind turbine at sea',
    'kind:floating wind Hywind': 'a floating offshore wind turbine at sea',
    'kind:floating wind WindFloat': 'a floating offshore wind turbine at sea',
}
LOOKER = ("You check photos for the Instagram videos of a small British website about where electricity comes from. "
          "Be strict: when unsure, answer no. The photo's title is only a hint: judge what you can see.")
LOOK = """This photo was found on Wikimedia Commons, titled "{title}". It should show: {what}.
Answer:
- shows: true only if the photo clearly shows that (the right place, or that kind of thing), not somewhere or something else
- real_photo: true if it is an ordinary photograph, not a drawing, render, diagram, map, model or screenshot
- clear: true if it is sharp and light enough to see on a phone, its subject is easy to make out, and it isn't mainly people, a sign or a document
- subject_x: how far across the photo its subject sits, from 0 (left edge) to 1 (right edge), so a tall phone-shaped frame can be cut around it
- why: one short sentence saying what the photo shows"""
VERDICT = {'type': 'object', 'additionalProperties': False, 'required': ['shows', 'real_photo', 'clear', 'subject_x', 'why'],
           'properties': {'shows': {'type': 'boolean'}, 'real_photo': {'type': 'boolean'}, 'clear': {'type': 'boolean'},
                          'subject_x': {'type': 'number'}, 'why': {'type': 'string'}}}


def check(path, what, title):
    """Claude looks at a found photo before it joins a library, on Max's Claude plan through Claude Code. The photo goes in
    with the question, and Claude Code gets no tools at all, so words hidden in a stranger's photo title can't make it open
    anything. {'ok', 'why', 'fx'}, or None when no look can happen (no plan token, no Claude Code, or no answer): then the
    photo waits in pending for a look by eye, and is never blocked for it."""
    if not can_look():
        return None
    title = re.sub(r'[^\w .,()&\'-]+', ' ', title)[:150]
    ask = {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(pathlib.Path(path).read_bytes()).decode()}},
        {'type': 'text', 'text': LOOK.format(title=title, what=what)}]}}
    cmd = ['claude', '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose', '--json-schema', json.dumps(VERDICT),
           '--system-prompt', LOOKER, '--model', 'opus', '--effort', 'medium', '--tools', '', '--no-session-persistence']
    env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'} | {'DISABLE_AUTOUPDATER': '1'}  # always the plan, never paid credits
    try:
        with tempfile.TemporaryDirectory() as here:  # an empty folder, so no CLAUDE.md is read
            done = subprocess.run(cmd, input=json.dumps(ask) + '\n', capture_output=True, text=True, timeout=600, cwd=here, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        print('photo check failed:', str(e)[:120])
        return None
    said = {}
    for line in done.stdout.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get('type') == 'result':
            said = row
    answer = said.get('structured_output')
    if said.get('is_error') or not isinstance(answer, dict):
        print('photo check gave no answer:', str(said.get('result') or done.stderr.strip() or f'exit {done.returncode}')[-160:])
        return None
    try:
        fx = round(min(max(float(answer.get('subject_x', .5)), 0.), 1.), 2)
    except (TypeError, ValueError):
        fx = .5
    return {'ok': bool(answer.get('shows') and answer.get('real_photo') and answer.get('clear')), 'why': str(answer.get('why', ''))[:200], 'fx': fx}


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def write_json(path, data):
    path.write_text(json.dumps(dict(sorted(data.items())), indent=1, ensure_ascii=False) + '\n', encoding='utf-8')


def can_look():
    return bool(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN')) and shutil.which('claude') is not None


def take(key, query, need, what, folder, name, lib, blocked, pending, quality=82):
    """One photo for one job, looked at before it goes in: the first of up to 3 candidates that passes joins lib (with
    where its subject sits); each that fails is blocked, so it's never fetched again. With no plan token, the first waits
    in pending for a look by eye; if a look on the plan fails, the job is tried again next run. Returns 'ok', 'pending',
    'later', or None when nothing usable was found."""
    for pick in [c for c in candidates(query, need) if c['title'] not in blocked][:3]:
        try:
            with urllib.request.urlopen(urllib.request.Request(pick['url'], headers=UA), timeout=60) as r:
                im = Image.open(io.BytesIO(r.read())).convert('RGB')
        except Exception as e:
            print('download failed:', key, str(e)[:80])
            continue
        im.thumbnail((1100, 1100))
        PENDING.mkdir(parents=True, exist_ok=True)
        waiting = PENDING / f'{folder.name}-{name}'
        im.save(waiting, quality=quality, optimize=True)
        entry = {'file': name, 'credit': pick['credit'], 'licence': pick['licence'], 'page': pick['page'], 'title': pick['title']}
        verdict = check(waiting, what, pick['title'])
        if verdict is None and can_look():
            waiting.unlink()
            print('look failed, trying again next run:', key)
            return 'later'
        if verdict is None:
            pending[f'{folder.name}|{key}'] = {**entry, 'what': what}
            print('waiting for a look:', key, '<-', pick['title'])
            return 'pending'
        if verdict['ok']:
            shutil.move(str(waiting), str(folder / name))
            lib[key] = {**entry, 'fx': verdict['fx'], 'checked': f"Claude {dt.date.today()}: {verdict['why']}"}
            print('ok:', key, '<-', pick['title'], '|', verdict['why'])
            return 'ok'
        waiting.unlink()
        blocked.add(pick['title'])
        print('turned down:', key, '<-', pick['title'], '|', verdict['why'])
        time.sleep(.5)
    return None


def block(titles):
    """Add titles to blocked.txt, so they're never fetched again and never used."""
    path = OUT / 'blocked.txt'
    have = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    new = [t for t in sorted(titles) if t not in have]
    if new:
        path.write_text('\n'.join(have + new) + '\n', encoding='utf-8')


def ahead_jobs():
    """Places the deep dives show that have no photo of their own yet, so one is found and looked at before posting day.
    Typical scenes, and our own maps and figures, need none."""
    if str(ROOT / 'social') not in sys.path:
        sys.path.insert(0, str(ROOT / 'social'))
    try:
        import footage, story
    except Exception as e:
        print('dives not read:', str(e)[:80])
        return []
    jobs = {}
    for name, make in {**story.DIGS, **story.ANSWERS}.items():
        try:
            scenes = make()['scenes']
        except Exception as e:
            print('dive not read:', name, str(e)[:80])
            continue
        for s in scenes:
            place = s.get('place')
            if not place or s.get('typical') or footage.place_photo(place)[0] is not None:
                continue
            words = sorted(re.findall(r"[A-Za-z']{4,}", place), key=len, reverse=True)[:1]
            jobs[f'pl:{place}'] = (f'pl:{place}', place, words or None, f"{place}, as in this line of the video: {s.get('big', '')}")
    return list(jobs.values())


def approve(ref, fx=None):
    """A pending photo looked at by eye goes into its library ('reel|pl:Aberthaw', fx 0 to 1 across, else 0.5)."""
    pending = read_json(PENDING_FILE)
    entry = pending.pop(ref)
    where, key = ref.split('|', 1)
    folder = OUT if where == 'reel' else ROOT / 'social' / 'photos' / where
    lib_file = folder / f'{where}.json'
    lib = read_json(lib_file)
    shutil.move(str(PENDING / f"{where}-{entry['file']}"), str(folder / entry['file']))
    lib[key] = {k: v for k, v in entry.items() if k != 'what'} | {'fx': float(fx) if fx is not None else .5, 'checked': f'by eye {dt.date.today()}'}
    write_json(lib_file, lib)
    write_json(PENDING_FILE, pending)


def reject(ref):
    """A pending photo looked at by eye and turned down: blocked, so it's never fetched again."""
    pending = read_json(PENDING_FILE)
    entry = pending.pop(ref)
    (PENDING / f"{ref.split('|', 1)[0]}-{entry['file']}").unlink(missing_ok=True)
    block({entry['title']})
    write_json(PENDING_FILE, pending)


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
        building = s['type'] == 'project' and s['stage'] == 'building'
        query = s['name'] + (' construction' if building else '')
        what = f"{s['name']} in {s.get('county') or 'Britain'} ({s.get('kind') or s.get('tech')}{', being built, so a building site is right' if building else ''})"
        jobs.append((s['slug'], query, sorted(words, key=len, reverse=True)[:1] or None, what))  # the longest word must be in the file name, so a search can't hand back somewhere else
    return jobs


def main(redo):
    pending = read_json(PENDING_FILE)
    blocked = set((OUT / 'blocked.txt').read_text(encoding='utf-8').splitlines()) if (OUT / 'blocked.txt').exists() else set()
    turned_down = set(blocked)
    try:
        reel_main(redo, pending, blocked)
        try:
            fetch_stations(redo, pending, blocked)
        except Exception as e:
            print('station photos skipped:', e)
    finally:  # what was turned down and what waits for a look are kept even if a later step fails
        block(blocked - turned_down)
        write_json(PENDING_FILE, pending)
    waiting = sorted(pending)
    if waiting:
        print(len(waiting), 'photos waiting for a look:', ', '.join(waiting))


def reel_main(redo, pending, blocked):
    OUT.mkdir(parents=True, exist_ok=True)
    lib_file = OUT / 'reel.json'
    lib = read_json(lib_file)
    skip = set((OUT / 'skip.txt').read_text(encoding='utf-8').splitlines()) if (OUT / 'skip.txt').exists() else set()  # places with no usable photo: the Reel uses a typical one
    jobs = [(k, q, None, WHAT.get(k, q)) for k, q in KINDS.items()]
    jobs += [(f'term:{t}', q, [t.split()[-1], q.split()[0]], f'{t}, a gas import terminal ({q})') for t, q in TERMINALS.items()]
    jobs += [(k, q, need, WHAT.get(k, q)) for k, (q, need) in PLACES.items()]
    try:
        for name, short, f in stations():
            words = [w for w in re.findall(r'[A-Za-z]{4,}', short) if w.lower() not in ('wind', 'farm', 'power', 'station', 'energy', 'offshore', 'park')]
            kind = 'wind farm' if f == 'wind' else 'power station'
            jobs.append((f'st:{short}', f"{name} {kind}" if not re.search(r'(?i)wind farm|power station', name) else name, words or None, f'{name}, a British {f} {kind}'))
    except Exception as e:
        print('stations not read:', e)
    listed = {j[0] for j in jobs}
    jobs += [j for j in ahead_jobs() if j[0] not in listed]  # the deep dives' places, found before the dive is due
    got = 0
    for key, query, need, what in jobs:
        if key in skip or f'reel|{key}' in pending or (key in lib and key not in redo and lib[key].get('title') not in blocked):
            continue
        if lib.get(key, {}).get('title') in blocked:
            lib.pop(key)  # a photo taken out by hand is never used, even while its replacement waits for a look
        done = take(key, query, need, what, OUT, slug(key) + '.jpg', lib, blocked, pending)
        if done is None:
            print('none:', key)
            lib.pop(key, None)
        got += done == 'ok'
        time.sleep(.5)
    write_json(lib_file, lib)
    print(got, 'new photos,', len(lib), 'in the library')


def fetch_stations(redo, pending, blocked):
    folder = ROOT / 'social' / 'photos' / 'stations'
    folder.mkdir(parents=True, exist_ok=True)
    lib_file = folder / 'stations.json'
    lib = read_json(lib_file)
    tried = set((folder / "none.txt").read_text(encoding="utf-8").splitlines()) if (folder / "none.txt").exists() else set()  # searched before with nothing usable, or a wrong photo taken out by hand: never fetched again
    got = 0
    for key, query, need, what in station_jobs():
        if f'stations|{key}' in pending or ((key in lib or key in tried) and key not in redo and lib.get(key, {}).get('title') not in blocked):
            continue
        if lib.get(key, {}).get('title') in blocked:
            lib.pop(key)
        done = take(key, query, need, what, folder, f'{key}.jpg', lib, blocked, pending, quality=80)
        if done is None:
            print('none:', key)
            tried.add(key)
            lib.pop(key, None)
        got += done == 'ok'
        time.sleep(.5)
    write_json(lib_file, lib)
    (folder / 'none.txt').write_text('\n'.join(sorted(tried)) + '\n', encoding='utf-8')
    print(got, 'new station-page photos,', len(lib), 'in total')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--approve']:
        approve(sys.argv[2], *sys.argv[3:4])
    elif sys.argv[1:2] == ['--reject']:
        reject(sys.argv[2])
    else:
        main(set(sys.argv[2:]) if sys.argv[1:2] == ['--redo'] else set())
