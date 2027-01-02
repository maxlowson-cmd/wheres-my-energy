"""The footage explainer Reel: real moving video of a striking thing (a turbine, a tanker, a mountain), one wow fact told in
four short voiced lines, a big number on each scene and word-by-word captions. Max asked for this on 13 Dec 2026 after
pointing at Interesting Engineering: real footage and bold headline covers, not a chart reading itself out.

Footage comes from Pixabay (PIXABAY_API_KEY) or Pexels (PEXELS_API_KEY), both free for commercial use and editing with no
credit needed, when one of those secrets is set.
Without it, or when a search finds nothing, the scene uses a photo from our own library with a slow push-in, so the Reel
always gets made. Topics and their facts live in footage.json, each with where the fact comes from (never said in a post).
"""
import json, os, pathlib, random, re, subprocess, urllib.parse, urllib.request
from PIL import Image, ImageDraw

import cover

HERE = pathlib.Path(__file__).resolve().parent
TOPICS = json.loads((HERE / 'footage.json').read_text(encoding='utf8'))
PHOTOS = json.loads((HERE / 'photos.json').read_text(encoding='utf8'))
W, H, FPS = 1080, 1920, 30
END_SECONDS = 2.6
CTA_LINE = "What's powering your area right now? Search your area now, at the link in bio."  # spoken over the end card: the site is the goal
UA = 'wheresmyenergy-reels/1.0 (+https://www.wheresmyenergyfrom.co.uk)'


def pick(history, topic=None, avoid=()):
    """The topic used longest ago (never used first). REEL_TOPIC picks one in a test. A story Reel passes its own topic."""
    if isinstance(topic, dict):  # social/story.py: made from yesterday's data, not from footage.json
        return topic
    want = topic or os.environ.get('REEL_TOPIC')
    if want:
        return next((t for t in TOPICS if t['id'] == want), TOPICS[0])
    last = {}
    for n, row in enumerate(sorted(history, key=lambda r: (str(r.get('posted', '')).isdigit() or isinstance(r.get('posted'), (int, float)), float(r['posted']) if isinstance(r.get('posted'), (int, float)) else 0, str(r.get('posted', ''))), reverse=True)):
        for part in str(row.get('type', '')).split('|'):
            if part.startswith('topic:'):
                last.setdefault(part[6:], n)
    newest = sorted(last, key=last.get)[:2]
    recent = set(avoid) | {t.get('colour') for t in TOPICS if t['id'] in newest}  # the fuel of the last Reels waits its turn (Max, 14 Dec: too much wind)
    queue = sorted(TOPICS, key=lambda t: (-last.get(t['id'], 10 ** 6), TOPICS.index(t)))
    due = [t for t in queue[:6] if (t['id'] in last) == (queue[0]['id'] in last)]  # a never-used topic is never put off for a used one
    return next((t for t in due if t.get('colour') not in recent), queue[0])  # within the 6 due longest, so every topic still comes round


OFF_TOPIC = {'surf', 'surfer', 'surfers', 'surfing', 'surfboard', 'beach', 'swim', 'swimming', 'swimmer', 'bikini', 'people', 'person',
             'man', 'woman', 'girl', 'boy', 'child', 'children', 'kids', 'couple', 'family', 'tourist', 'tourists', 'dog', 'yoga',
             'hand', 'hands', 'worker', 'workers', 'engineer', 'engineers'}


def people(tags):
    """A clip tagged with people or seaside fun (Max, 13 Dec: a wind farm scene showed surfers) is off topic."""
    return bool({w.strip().lower() for t in str(tags).split(',') for w in t.split()} & OFF_TOPIC)


GENERIC = {'aerial', 'night', 'day', 'sunset', 'sunny', 'cloudy', 'evening', 'close', 'watching', 'tv', 'old', 'giant', 'tall', 'strong',
           'at', 'on', 'over', 'the', 'of', 'in', 'a', 'and', 'rotating', 'turning', 'boiling', 'rushing', 'flowing', 'landscape', 'crowd', 'black', 'white'}


def stem(w):
    w = w.strip().lower()
    return w[:-1] if len(w) > 3 and w.endswith('s') and not w.endswith('ss') else w


# Never in a Reel, whatever the search: disasters and decay (a Chernobyl ruin stood in for a power station, 20 Dec audit)
GRIM = {'chernobyl', 'fukushima', 'pripyat', 'radiation', 'radioactive', 'accident', 'disaster', 'explosion', 'war', 'military',
        'army', 'soldier', 'bomb', 'weapon', 'gun', 'abandoned', 'ruin', 'ruins', 'decay', 'apocalypse', 'zombie', 'horror', 'scary',
        'creepy', 'halloween', 'death', 'skull', 'derelict', 'wreck', 'shipwreck'}
# Drawn, not filmed: the 20 Dec review turned down cartoons, renders and screensavers standing in for real things
FAKE = {'animation', 'animated', 'cartoon', 'illustration', '3d', 'render', 'rendering', 'cgi', 'wallpaper', 'live wallpaper',
        'graphic', 'graphics', 'vector', 'digital art', 'ai generated', 'ai-generated', 'motion graphics'}
# Places abroad, unless the scene is about them (Max, 13 Dec: no footage from around the world for a British story; the
# 20 Dec audit found Seoul standing in for Britain at night)
ABROAD = {'seoul', 'korea', 'tokyo', 'japan', 'china', 'shanghai', 'beijing', 'hong kong', 'taiwan', 'singapore', 'bangkok',
          'thailand', 'vietnam', 'india', 'mumbai', 'dubai', 'qatar', 'new york', 'manhattan', 'usa', 'america', 'chicago',
          'los angeles', 'las vegas', 'san francisco', 'miami', 'texas', 'california', 'canada', 'toronto', 'mexico', 'brazil',
          'australia', 'sydney', 'russia', 'moscow', 'ukraine', 'istanbul', 'turkey', 'egypt', 'africa', 'paris', 'france',
          'germany', 'berlin', 'spain', 'barcelona', 'madrid', 'italy', 'rome', 'venice', 'prague', 'budapest', 'vienna',
          'amsterdam', 'netherlands', 'holland', 'belgium', 'switzerland', 'poland', 'portugal', 'lisbon', 'greece', 'croatia',
          'denmark', 'norway', 'sweden', 'finland', 'iceland', 'austria', 'czech', 'hungary', 'malaysia', 'indonesia', 'bali',
          'philippines'}


def has(text, words, alt):
    """One alternative of a must group: a phrase in the tags (\"power line\"), or a single word, plural or not."""
    alt = alt.strip().lower()
    return alt in text if ' ' in alt else stem(alt) in words


def on_topic(tags, query, need=None, must=None, abroad=()):
    """Whether a clip shows what the scene says. Max, 15 Dec: a football scene showed a peacock, a power-station scene a
    bonfire. The 20 Dec audit found one shared word wasn't enough (a coffee machine for a washing machine, a crocodile
    for heating water, a cathedral tower for cooling towers), so each scene's `must` (footage.json) lists word groups,
    "a|b|two words", and the tags need one from every group ("!a|b": none of these). Without one, every subject word of the search is needed;
    `need` (older scenes) is any one of its words. Grim subjects never pass, nor places abroad the scene doesn't name
    (`abroad`: the places its topic is about, such as Iceland)."""
    text = ', '.join(x.strip().lower() for x in str(tags).split(','))
    words = {stem(w) for w in text.replace(',', ' ').split()}
    named = ' '.join([query.lower()] + [str(g).lower().replace('|', ' ') for g in (must or need or [])] + [str(a).lower() for a in abroad])
    if words & GRIM or any(has(text, words, a) for a in FAKE) or any(has(text, words, a) and a not in named for a in ABROAD):
        return False
    if must:
        return all(any(has(text, words, alt) for alt in str(group).lstrip('!').split('|')) != str(group).startswith('!') for group in must)
    if need:
        return bool(words & {stem(w) for w in need})
    return all(stem(w) in words for w in query.split() if w.lower() not in GENERIC)


USED_BEFORE = HERE / 'clips_used.json'  # clips posted before the Reels logged theirs (20 Dec), found by tools/clip_audit.py


def clips_used(history):
    """Every stock clip a Reel in the history has shown (its |clips: tag), plus the ones posted before the tags existed.
    The relay keeps the last 200 posts, about two months, so a clip can come back after that."""
    used = set(json.loads(USED_BEFORE.read_text(encoding='utf8'))) if USED_BEFORE.exists() else set()
    for r in history:
        for part in str(r.get('type', '')).split('|'):
            if part.startswith('clips:'):
                used |= {c for c in part[6:].split(',') if c}
    return {str(c) for c in used}


def pixabay(query, secs, work, n, need=None, avoid=(), must=None, abroad=()):
    """Pixabay video search (free key; Pexels stopped giving out new keys in Dec 2026). Returns (clip path, clip id) or
    (None, None). Max, 20 Dec: he was seeing repeats, because the most popular match won every time, so a clip any recent
    Reel showed (`avoid`) is skipped, from the first 80 matches rather than 20."""
    key = os.environ.get('PIXABAY_API_KEY')
    if not key:
        return None, None
    try:
        url = 'https://pixabay.com/api/videos/?' + urllib.parse.urlencode({'key': key, 'q': query, 'per_page': 80, 'safesearch': 'true'})
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=30) as r:
            hits = json.loads(r.read()).get('hits', [])
        hits = [h for h in hits if str(h.get('id')) not in avoid and h.get('duration', 0) >= secs + .5 and not people(h.get('tags', '')) and on_topic(h.get('tags', ''), query, need, must, abroad)]
        hits.sort(key=lambda h: -(h.get('likes', 0) + h.get('downloads', 0) / 50))
        for h in hits[:5]:
            vids = h.get('videos', {})
            f = next((vids[k] for k in ('large', 'medium', 'small') if vids.get(k, {}).get('url') and (vids[k].get('height') or 0) >= 720), None)
            if not f:
                continue
            out = work / f'clip{n}.mp4'
            with urllib.request.urlopen(urllib.request.Request(f['url'], headers={'User-Agent': UA}), timeout=90) as r:
                out.write_bytes(r.read())
            if out.stat().st_size > 50_000:
                return out, str(h['id'])
    except Exception as e:
        print('pixabay search failed:', query, str(e)[:120])
    return None, None


def pixabay_id(cid, secs, work, n):
    """One approved clip, by its Pixabay id: (path, id), or (None, None) if it has gone, is too short or won't download."""
    key = os.environ.get('PIXABAY_API_KEY')
    if not key:
        return None, None
    try:
        url = 'https://pixabay.com/api/videos/?' + urllib.parse.urlencode({'key': key, 'id': cid})
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=30) as r:
            hits = json.loads(r.read()).get('hits', [])
        for h in hits:
            vids = h.get('videos', {})
            f = next((vids[k] for k in ('large', 'medium', 'small') if vids.get(k, {}).get('url') and (vids[k].get('height') or 0) >= 720), None)
            if not f or h.get('duration', 0) < min(secs + .5, 3):  # a little short is fine: the last frame holds
                continue
            out = work / f'clip{n}.mp4'
            with urllib.request.urlopen(urllib.request.Request(f['url'], headers={'User-Agent': UA}), timeout=90) as r:
                out.write_bytes(r.read())
            if out.stat().st_size > 50_000:
                return out, str(h['id'])
    except Exception as e:
        print('pixabay clip failed:', cid, str(e)[:120])
    return None, None


def pexels(query, secs, work, n, need=None, must=None):
    """Download a portrait (or any) HD clip for the query at least `secs` long. Returns its path or None."""
    key = os.environ.get('PEXELS_API_KEY')
    if not key:
        return None
    try:
        url = 'https://api.pexels.com/videos/search?' + urllib.parse.urlencode({'query': query, 'per_page': 15, 'size': 'medium'})
        with urllib.request.urlopen(urllib.request.Request(url, headers={'Authorization': key, 'User-Agent': UA}), timeout=30) as r:
            vids = json.loads(r.read()).get('videos', [])
        vids = [v for v in vids if v.get('duration', 0) >= secs + .5 and on_topic(', '.join(str(v.get('url', '')).rstrip('/').split('/')[-1].split('-')[:-1]), query, need, must)]  # Pexels gives no tags; its page name describes the clip
        vids.sort(key=lambda v: (v['height'] < v['width'], -v.get('duration', 0) > -30))  # portrait first
        for v in vids[:5]:
            files = sorted((f for f in v.get('video_files', []) if f.get('file_type') == 'video/mp4' and (f.get('height') or 0) >= 720),
                           key=lambda f: abs(min(f['width'], f['height']) - 1080))
            if not files:
                continue
            out = work / f'clip{n}.mp4'
            with urllib.request.urlopen(urllib.request.Request(files[0]['link'], headers={'User-Agent': UA}), timeout=90) as r:
                out.write_bytes(r.read())
            if out.stat().st_size > 50_000:
                return out
    except Exception as e:
        print('footage search failed:', query, str(e)[:120])
    return None


def credit(p):
    return f"Photo: {p['artist'][:40]}, {p['license']}"


def photo_for(tag, seed, near=''):
    """A stand-in photo of the right kind of thing: (path, on-screen label) or (None, ''). near prefers one taken
    nearby, e.g. a Scottish wind farm for a story about Scottish wind."""
    pool = [p for p in PHOTOS if p['tag'] == tag] or [p for p in PHOTOS if p['tag'] in ('offshore', 'pylons')]
    p = next((p for p in pool if near and near.lower() in p['place'].lower()), None) or pool[seed % len(pool)]
    path = HERE / 'photos' / p['file']
    return (path, f'Typical scene. {credit(p)}') if path.exists() else (None, '')


def place_photo(place):
    """Our own reviewed photo of the real place a scene names (Max, 13 Dec: a scene about Dinorwig shows Dinorwig,
    not stock video from somewhere else). (path, credit) or (None, '')."""
    if not place:
        return None, ''
    want = place.lower()
    for p in PHOTOS:
        if want in p['place'].lower() and (HERE / 'photos' / p['file']).exists():
            return HERE / 'photos' / p['file'], credit(p)
    try:
        lib = json.loads((HERE / 'photos' / 'reel' / 'reel.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        lib = {}
    try:
        blocked = set((HERE / 'photos' / 'reel' / 'blocked.txt').read_text(encoding='utf-8').splitlines())
    except OSError:
        blocked = set()
    for k, v in lib.items():  # a photo taken out by hand stays out, even before a new one is fetched (Pembroke's 2011 cranes, 27 Dec)
        if want in k.lower() and v.get('title') not in blocked and (HERE / 'photos' / 'reel' / v['file']).exists():
            return HERE / 'photos' / 'reel' / v['file'], v.get('credit', '')
    try:  # the station pages' own photos (social/photos/stations), matched on whole words of the station's name
        stations = json.loads((HERE / 'photos' / 'stations' / 'stations.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        stations = {}
    word = re.sub(r'[^a-z0-9]+', '-', want).strip('-')
    for k, v in stations.items():
        if re.search(rf'(^|-){re.escape(word)}(-|$)', k) and (HERE / 'photos' / 'stations' / v['file']).exists():
            return HERE / 'photos' / 'stations' / v['file'], v.get('credit', '')
    return None, ''


def scene_photo(s):
    """A scene's own photo of the real place it names, (path, label), or (None, ''). 'typical' marks a real photo of the
    same kind of thing somewhere else (a floating wind farm off Scotland, for one off Wales): it is labelled like the
    typical photos, so it never passes for the place itself."""
    real, label = place_photo(s.get('place'))
    return (real, f'Typical scene. {label}') if real and s.get('typical') else (real, label)


def clip_frames(ff, clip, secs, into, first):
    """Frames first.. of the clip, filling 9:16, as JPEGs. Returns how many."""
    n = round(secs * FPS)
    subprocess.run([ff, '-y', '-loglevel', 'error', '-ss', '0.5', '-i', str(clip), '-t', f'{secs:.3f}', '-vf',
                    f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}', '-start_number', str(first), '-q:v', '3',
                    str(into / 'f%04d.jpg')], check=True)
    got = sum(1 for i in range(first, first + n + 5) if (into / f'f{i:04d}.jpg').exists())
    last = into / f'f{first + got - 1:04d}.jpg'
    for i in range(first + got, first + n):  # a clip shorter than the line: hold its last frame
        (into / f'f{i:04d}.jpg').write_bytes(last.read_bytes())
    for i in range(first + n, first + got):
        (into / f'f{i:04d}.jpg').unlink(missing_ok=True)
    return n


def focus_x(photo):
    """Where a photo's subject sits across it (0 to 1), when we set 'fx' by eye in its library: a tall frame cut from
    the middle of a wide photo can miss it (27 Dec: both Hywind turbines fell outside, leaving empty sea)."""
    libs = [(HERE / 'photos', PHOTOS)]
    for sub in ('reel', 'stations'):
        try:
            libs.append((HERE / 'photos' / sub, json.loads((HERE / 'photos' / sub / f'{sub}.json').read_text(encoding='utf-8')).values()))
        except (OSError, ValueError):
            pass
    want = pathlib.Path(photo).resolve()
    for folder, lib in libs:
        for p in lib:
            if isinstance(p, dict) and p.get('fx') is not None and (folder / p.get('file', '')).resolve() == want:
                return min(max(float(p['fx']), 0.), 1.)
    return .5


def photo_frames(photo, secs, into, first, seed):
    """A still photo with a slow push-in and drift, so it still moves."""
    n = round(secs * FPS)
    img = cover.fill(Image.open(photo), focus_x(photo)).resize((int(W * 1.18), int(H * 1.18)), Image.LANCZOS)
    rnd = random.Random(seed)
    dx, dy = rnd.choice((-1, 1)), rnd.choice((-1, 1))
    for i in range(n):
        t = i / max(n - 1, 1)
        z = 1.16 - .12 * t if seed % 2 else 1.04 + .12 * t
        cw, ch = int(W * 1.18 / z), int(H * 1.18 / z)
        cx = (img.width - cw) / 2 + dx * 30 * t
        cy = (img.height - ch) / 2 + dy * 40 * t
        img.crop((int(cx), int(cy), int(cx) + cw, int(cy) + ch)).resize((W, H), Image.BILINEAR).save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


LAND = None


EURO = None


def europe_rings(kx):
    """Every country but the UK from data/world_map.json's Europe close-up (SVG paths in its own projection), back in lon/lat."""
    global EURO
    if EURO is None:
        import math, re
        eu = json.loads((HERE.parent / 'data' / 'world_map.json').read_text(encoding='utf8'))['europe']
        k = math.cos(math.radians(53)); lon0, lon1, lat1 = -12.5, 33, 71.5  # tools/make_world_map.py EU box and eu_xy
        sx, sy = eu['w'] / ((lon1 - lon0) * k), eu['h'] / (lat1 - 35)
        paths = [d for n, d in eu['countries'].items() if n != 'United Kingdom'] + [eu['rest']]
        EURO = []
        for d in paths:
            for part in re.split(r'[MZ]', d):
                pts = [tuple(map(float, q.split())) for q in part.split('L') if q.strip()]
                if len(pts) > 2:
                    EURO.append([(x / sx / k + lon0, -(lat1 - y / sy)) for x, y in pts])
    return [[(lo * kx, la) for lo, la in r] for r in EURO]


ROUTES = None
NEUTRAL = (196, 214, 207)  # a place that makes no power, such as either end of a cable
MANX = [(54.416, -4.368), (54.322, -4.383), (54.298, -4.310), (54.230, -4.400), (54.152, -4.486), (54.096, -4.563), (54.053, -4.622),
        (54.074, -4.653), (54.074, -4.738), (54.050, -4.810), (54.093, -4.775), (54.158, -4.763), (54.224, -4.697), (54.284, -4.600),
        (54.350, -4.558), (54.392, -4.462)]  # the Isle of Man (lat, lon): not in data/land.json, which is the UK's outline, but the Western Link goes round it


def routes():
    """The real routes our maps draw: the pylon lines across the border and the undersea cables, through the beaches where
    they come ashore (social/routes.json, made by tools/story_routes.py)."""
    global ROUTES
    if ROUTES is None:
        ROUTES = json.loads((HERE / 'routes.json').read_text(encoding='utf8'))
    return ROUTES


def map_credit(spot):
    """The small corner credit a map needs: the pylon lines are OpenStreetMap data."""
    return routes()['credit'] if spot.get('lines') or spot.get('osm') else ''


def colour_of(thing, accent):
    """A pin or dot's own colour: its fuel's, as on all our maps (Max, 23 Dec: the gas plants down south had blue dots,
    "not red, like usual"), or a colour it carries (a data centre's stage, as on the /data-centres/ map), else the Reel's.
    fuel 'none' is a place that makes no power."""
    if thing.get('colour'):
        h = thing['colour'].lstrip('#')
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    if thing.get('fuel') == 'none':
        return NEUTRAL
    return cover.FUEL.get(thing.get('fuel'), accent)


def cut(pts, upto):
    """The first `upto` pixels of the line through pts."""
    import math
    out, done = pts[:1], 0
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if done + seg >= upto:
            f = (upto - done) / seg if seg else 0
            return out + [(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)]
        out.append(b)
        done += seg
    return out


def dashed(d, pts, fill, width, on=22, off=22):
    """A dashed line through pts, the dashes carrying on round each bend."""
    import math
    phase = 0
    for a, b in zip(pts, pts[1:]):
        seg, pos = math.dist(a, b), 0
        while pos < seg:
            into = phase % (on + off)
            step = max(1e-6, min((on if into < on else on + off) - into, seg - pos))
            if into < on:
                f0, f1 = pos / seg, min(1, (pos + step) / seg)
                d.line((a[0] + (b[0] - a[0]) * f0, a[1] + (b[1] - a[1]) * f0, a[0] + (b[0] - a[0]) * f1, a[1] + (b[1] - a[1]) * f1), fill=fill, width=width)
            pos += step
            phase += step


def locator_frames(spot, secs, into, first, accent):
    """Where it is, on our own map: Britain, then a slow zoom in to a glowing pin with the place's name (Max, 13 Dec:
    "if you're explaining where a wind farm is, show it on a map"). spot = {'lat', 'lon', 'name'}, or 'pins' for several
    places and 'dots' for many unnamed ones, each in its fuel's colour. Real routes come by their keys in routes.json:
    'lines' (pylons, solid) and 'cables' (dashed, along the seabed, named on the map if in 'named'), drawn from their
    northern end as the voice speaks, with power then flowing along them if 'flow'. 'regions' names areas of the map;
    'key' explains the dots' colours: [[label, '#hex'], ...]. 'paths' are routes given in full, [{'pts': [[lat, lon], ...],
    'dash': under the sea, 'colour': '#hex', 'drawn': there from the first frame}], such as the new lines on /future/ or a
    stretch of the real network ('osm': True when they are OpenStreetMap's, for its credit). 'still' starts in close, for a
    map that carries on from the one before."""
    global LAND
    import math
    if LAND is None:
        LAND = json.loads((HERE.parent / 'data' / 'land.json').read_text(encoding='utf8'))['features']
    kx = math.cos(math.radians(54.5))
    rings = []
    for f in LAND:
        polys = f['geometry']['coordinates'] if f['geometry']['type'] == 'MultiPolygon' else [f['geometry']['coordinates']]
        for poly in polys:
            ring = poly[0]
            if any(-12 < lo < 10 and 48 < la < 62 for lo, la in ring):
                rings.append([(lo * kx, -la) for lo, la in ring])
    rings.append([(lo * kx, -la) for la, lo in MANX])
    R = routes() if spot.get('lines') or spot.get('cables') else {}
    paths = [{'pts': [tuple(q) for q in p['pts']], 'dash': bool(p.get('dash')), 'colour': colour_of(p, (240, 248, 245)) if p.get('colour') else None,
              'drawn': bool(p.get('drawn'))} for p in spot.get('paths', ())]
    paths += [{'pts': R['lines'][k], 'dash': False} for k in spot.get('lines', ())]
    paths += [{'pts': R['cables'][k]['points'], 'dash': True, 'name': R['cables'][k]['name'] if k in spot.get('named', ()) else '',
               'at': R['cables'][k].get('label_at')} for k in spot.get('cables', ())]
    for p in paths:
        p['xy'] = [(lo * kx, -la) for la, lo in p['pts']]
    pins = spot.get('pins') or ([spot] if 'lat' in spot else [])  # several places at once, e.g. the two plants that tripped in 2019 (Max, 16 Dec)
    if any(lo > 3 for p in paths for _, lo in p['pts']) or any(q['lon'] > 3 for q in pins):  # a cable's far end abroad (Denmark, Norway) needs their coast too
        rings = rings + europe_rings(kx)
    xy = [(q['lon'] * kx, -q['lat']) for q in pins]
    wide = (-8.6 * kx, -61.2, 2.6 * kx, -49.6)  # all of Britain
    near = wide  # dots alone (every planned data centre) keep the whole of Britain in shot
    if paths:  # a route fills the space between the title and the caption, its pins included
        fit = xy + [q for p in paths for q in p['xy']]
        x0, x1, y0, y1 = min(x for x, _ in fit), max(x for x, _ in fit), min(y for _, y in fit), max(y for _, y in fit)
        top = min((y for _, y in xy), default=y1)  # the highest pin: it and its name need to sit below the title, a full sentence of up
        k = min(880 / max(x1 - x0, .01), 600 / max(y1 - y0, .01), W / (2.4 * kx), 500 / max(y1 - top, .01))  # to three lines (27 Dec renders: Greenlink's Irish end and Sea Link's Suffolk end sat under it)
        mid = max(880, 690 + (y1 - y0) * k / 2 - (top - y0) * k)  # the route's middle at y 880 unless that puts the highest pin above y 690
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2 + (H * .52 - mid) / k
        near = (cx - W / 2 / k, cy - H * .31 / k, cx + W / 2 / k, cy + H * .31 / k)
    elif xy:
        px, py = sum(x for x, _ in xy) / len(xy), sum(y for _, y in xy) / len(xy)
        span = max(spot.get('span', 6.5) * kx, (max(x for x, _ in xy) - min(x for x, _ in xy)) * 1.6, (max(y for _, y in xy) - min(y for _, y in xy)) * 1.6 * W / H / .62)  # the close view: wide enough for every pin, and the coast stays in shot ('span', degrees of longitude, closer for pins near each other)
        near = (px - span / 2, py - span * H / W / 2, px + span / 2, py + span * H / W / 2)
    dots = [((q['lon'] * kx, -q['lat']), colour_of(q, accent)) for q in spot.get('dots', ())]  # many places, unnamed: they light up one by one
    n = round(secs * FPS)
    font, small, region = cover.font(54, 800), cover.font(44, 800), cover.font(46, 800)
    sides = label_sides(pins, xy, near, font, [p['xy'] for p in paths])
    drawn_by = FPS * .5 + n * .55  # each route is drawn in from its start while the map zooms in, then the power flows
    for i in range(n):
        t = 1 if spot.get('still') else min(1, max(0, i - FPS * .5) / max(1, n * .7 - FPS * .5))  # half a second of all Britain first
        e = 1 - (1 - t) ** 3  # ease out
        lw = [a + (b - a) * e for a, b in zip(wide, near)]
        cx, cy = (lw[0] + lw[2]) / 2, (lw[1] + lw[3]) / 2
        k = min(W / (lw[2] - lw[0]), H * .62 / (lw[3] - lw[1]))
        P = lambda x, y: (W / 2 + (x - cx) * k, H * .52 + (y - cy) * k)
        img = Image.new('RGB', (W, H), (9, 26, 23))
        d = ImageDraw.Draw(img)
        for ring in rings:
            pts = [P(x, y) for x, y in ring]
            if len(pts) > 2:
                d.polygon(pts, fill=(34, 68, 59), outline=(74, 118, 104))
        if t > .45:
            for r in spot.get('regions', ()):  # "SCOTLAND", "ENGLAND": which side is which
                d.text(P(r['lon'] * kx, -r['lat']), r['name'].upper(), font=region, fill=(118, 164, 148), anchor='mm')
        grow = min(1, max(0, i - FPS * .5) / max(1, drawn_by - FPS * .5))
        for p in paths:
            pts = [P(*q) for q in p['xy']]
            p['len'] = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
            part = pts if grow >= 1 or p.get('drawn') else cut(pts, grow * p['len'])
            if len(part) > 1:
                ink = p.get('colour') or (240, 248, 245)
                if p['dash']:  # under the sea: dashed, as on the picture posts
                    dashed(d, part, ink, 6)
                else:
                    d.line(part, fill=ink, width=7, joint='curve')
            if spot.get('flow') and grow >= 1:  # power moving south along every route
                for at in range(int((i - drawn_by) * 4) % 70, int(p['len']), 70):
                    x, y = cut(pts, at)[-1]
                    d.ellipse((x - 9, y - 9, x + 9, y + 9), fill=accent, outline=(9, 26, 23), width=2)
        if spot.get('from'):  # a dashed line from the shore, for "89 km out"
            fx, fy = P(spot['from']['lon'] * kx, -spot['from']['lat'])
            dashed(d, [(fx, fy), P(*xy[0])], (240, 248, 245), 5)
        pulse = .5 + .5 * math.sin(i / FPS * 6)
        lit = int(len(dots) * min(1, i / max(1, n * .6)))
        for q, col in dots[:lit]:
            x, y = P(*q)
            d.ellipse((x - 11, y - 11, x + 11, y + 11), fill=col, outline=(240, 248, 245), width=2)
        spots = [(P(*q), pin['name'], colour_of(pin, accent)) for q, pin in zip(xy, pins)]
        for (x, y), _, col in spots:
            for r, a in ((46 + 14 * pulse, 60), (30, 120)):
                glow = Image.new('L', (W, H), 0)
                ImageDraw.Draw(glow).ellipse((x - r, y - r, x + r, y + r), fill=a)
                img = Image.composite(Image.new('RGB', (W, H), col), img, glow)
        d = ImageDraw.Draw(img)
        for ((x, y), name, col), side in zip(spots, sides):
            d.ellipse((x - 16, y - 16, x + 16, y + 16), fill=col, outline=(255, 255, 255), width=4)
            if t > .45:
                box = label_box(side, x, y, d.textlength(name, font=font))
                d.rounded_rectangle(box, 40, fill=(9, 26, 23), outline=col, width=3)
                d.text((box[0] + 24, box[1] + 8), name, font=font, fill=(240, 248, 245))
        if t > .45:
            for p in paths:
                if p.get('name') and p.get('at'):  # the cable's name out at sea, with a line to the cable it names
                    x, y = P(p['at'][1] * kx, -p['at'][0])
                    tw = d.textlength(p['name'], font=small)
                    lx = min(max(40, x - tw / 2), W - 40 - tw)
                    pts = [P(*q) for q in p['xy']]
                    hx, hy = nearest(pts, (lx + tw / 2, y))
                    d.line((lx + tw / 2, y, hx, hy), fill=(240, 248, 245), width=3)
                    d.ellipse((hx - 7, hy - 7, hx + 7, hy + 7), fill=(240, 248, 245))
                    d.rounded_rectangle((lx - 22, y - 38, lx + tw + 22, y + 38), 38, fill=(9, 26, 23), outline=(240, 248, 245), width=3)
                    d.text((lx, y), p['name'], font=small, fill=(240, 248, 245), anchor='lm')
            for m, (label, colour) in enumerate(spot.get('key', ())):  # what the dots' colours mean, out in the North Sea, clear of every dot
                x, y = 772, 650 + m * 58
                d.ellipse((x - 14, y - 14, x + 14, y + 14), fill=colour_of({'colour': colour}, accent), outline=(240, 248, 245), width=2)
                d.text((x + 28, y), label, font=cover.font(38, 700, 'Figtree.ttf'), fill=(230, 242, 238), anchor='lm')
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


KEEP_CLEAR = ((0, 280, W, 620), (0, 1236, W, 1372))  # the big title (a full sentence, up to three lines) and the spoken caption


def chart_frames(spec, secs, into, first, accent):
    """A 12-month line drawn on screen while the voice explains it (Max, 16 Dec: explain graphs out loud), with the dashed,
    labelled average the station pages use. spec = {'values': [...], 'weeks': ['2026-01-05', ...], 'avg': x,
    'mark': [[index, '49%'], ...], 'fmt': '{:.0%}', 'drawn': False}. The marked weeks light up once the line reaches them."""
    import datetime as dt, math
    vals, weeks, fmt = spec['values'], [dt.date.fromisoformat(w) for w in spec['weeks']], spec.get('fmt', '{:.0%}')
    L, R, T, B = 150, 990, 640, 1170
    top = max(vals) * 1.18 or 1
    X = lambda i: L + (R - L) * i / max(1, len(vals) - 1)
    Y = lambda v: B - (B - T) * v / top
    small, label = cover.font(40, 700, 'Figtree.ttf'), cover.font(58, 800)
    base = Image.new('RGB', (W, H), (9, 26, 23))
    d = ImageDraw.Draw(base)
    d.line((L, B, R, B), fill=(74, 118, 104), width=3)
    for i, text in spec.get('ticks', ()):  # a few days, not a year: name the days that matter
        d.text((X(i), B + 18), text, font=small, fill=(170, 196, 186), anchor='mt')
    for i, w in enumerate(weeks):
        if 'ticks' not in spec and (i == 0 or weeks[i - 1].month != w.month) and w.month % 3 == 1 and 0 < i < len(weeks) - 2:
            d.text((X(i), B + 18), f'{w:%b}', font=small, fill=(170, 196, 186), anchor='mt')
    for v in (0, max(vals)):
        d.text((L - 20, Y(v)), fmt.format(v), font=small, fill=(170, 196, 186), anchor='rm')
    n = round(secs * FPS)
    avg = spec.get('avg', sum(vals) / len(vals))
    for i in range(n):
        t = 1 if spec.get('drawn') else min(1, i / max(1, n * .55))  # drawn: the same chart again, already on screen
        img = base.copy()
        d = ImageDraw.Draw(img)
        upto = t * (len(vals) - 1)
        k = int(upto)
        pts = [(X(j), Y(vals[j])) for j in range(k + 1)]
        if k < len(vals) - 1:
            f = upto - k
            pts.append((X(k) + (X(k + 1) - X(k)) * f, Y(vals[k]) + (Y(vals[k + 1]) - Y(vals[k])) * f))
        if len(pts) > 1:
            shade = Image.new('L', (W, H), 0)
            ImageDraw.Draw(shade).polygon(pts + [(pts[-1][0], B), (pts[0][0], B)], fill=48)
            img = Image.composite(Image.new('RGB', (W, H), accent), img, shade)
            d = ImageDraw.Draw(img)
            d.line(pts, fill=accent, width=9, joint='curve')
        if t >= 1:  # the average, dashed and labelled, once the whole year is drawn
            ya = Y(avg)
            for x in range(L, R, 34):
                d.line((x, ya, min(x + 18, R), ya), fill=(240, 248, 245), width=4)
            at, side = (X(spec['avg_at']), 'mb') if 'avg_at' in spec else (R, 'rb')  # avg_at: a point where the line runs clear of the words
            d.text((at, ya - 14), f"{spec.get('avg_label', 'Average')} {fmt.format(avg)}", font=small, fill=(240, 248, 245), anchor=side)
        for j, text in spec.get('mark', ()):
            if upto >= j:
                x, y = X(j), Y(vals[j])
                pulse = .5 + .5 * math.sin(i / FPS * 6)
                d.ellipse((x - 20 - 6 * pulse, y - 20 - 6 * pulse, x + 20 + 6 * pulse, y + 20 + 6 * pulse), outline=accent, width=4)
                d.ellipse((x - 13, y - 13, x + 13, y + 13), fill=accent, outline=(255, 255, 255), width=4)
                tw = d.textlength(text, font=label)
                lx = min(max(40, x - tw / 2), W - 40 - tw)
                ly = y - 130 if y - 130 > 480 else y + 50
                d.rounded_rectangle((lx - 24, ly, lx + tw + 24, ly + 84), 42, fill=(9, 26, 23), outline=accent, width=3)
                d.text((lx, ly + 8), text, font=label, fill=(240, 248, 245))
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


def bars_frames(spec, secs, into, first, accent):
    """A few amounts as bars that grow while the voice explains them: our own figures, for when no photo can show the
    thing (27 Dec: no free photo shows a working small reactor, so the Anglesey dive shows one beside Hinkley Point C).
    spec = {'items': [[label, value, fuel (for its colour, optional)], ...], 'unit': 'MW', 'note': 'what the bars measure', 'drawn': False,
    'bright': the explainers' street colour behind, so they don't cut to black}."""
    items, unit = spec['items'], spec.get('unit', '')
    L, R, T, row = 110, 970, 660, 250 if len(items) < 3 else 190  # three bars stay clear of the spoken words below
    top = max(v for _, v, *_ in items) or 1
    name, big, small = cover.font(50, 700, 'Figtree.ttf'), cover.font(62, 800), cover.font(40, 700, 'Figtree.ttf')
    base = Image.new('RGB', (W, H), GROUND if spec.get('bright') else (9, 26, 23))
    d = ImageDraw.Draw(base)
    for k, (text, *_) in enumerate(items):
        d.text((L, T + k * row), text, font=name, fill=(240, 248, 245))
    if spec.get('note'):
        d.text((L, T + (len(items) - 1) * row + 190), spec['note'], font=small, fill=(214, 232, 225) if spec.get('bright') else (170, 196, 186))
    n = round(secs * FPS)
    for i in range(n):
        t = 1 if spec.get('drawn') else min(1, i / max(1, n * .45))
        grown = 1 - (1 - t) ** 3
        img = base.copy()
        d = ImageDraw.Draw(img)
        for k, (_, v, *fuel) in enumerate(items):
            y, w = T + k * row + 70, max(14, (R - L) * v / top * grown)
            d.rounded_rectangle((L, y, L + w, y + 100), min(18, w / 2), fill=cover.FUEL[fuel[0]] if fuel else accent)
            text = f'{round(v * grown):,}' + (unit if unit in ('%', 'p') else f' {unit}' if unit else '')
            if w > d.textlength(text, font=big) + 60:
                d.text((L + w - 30, y + 50), text, font=big, fill=INK if spec.get('bright') else (255, 255, 255), anchor='rm')
            else:
                d.text((L + w + 26, y + 50), text, font=big, fill=(240, 248, 245), anchor='lm')
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


NIGHT = (9, 26, 23)


def ease(x):
    x = min(1, max(0, x))
    return 1 - (1 - x) ** 3


def windows_frames(spec, secs, into, first, accent):
    """Britain's power as 100 lit windows, one for each percent, changing colour as the mix changes. spec = {'at': times,
    'wind': [...], 'gas': [...], 'nuclear': [...], 'from': 0, 'to': 1 (how much of the spell this scene plays)}."""
    import datetime as dt
    fuels, at = ('wind', 'nuclear', 'gas'), [dt.datetime.strptime(t, '%Y-%m-%dT%H:%MZ') for t in spec['at']]
    order = list(range(100))
    random.Random(7).shuffle(order)
    a, b, last = spec.get('from', 0), spec.get('to', 1), len(at) - 1
    day, key = cover.font(64, 800), cover.font(46, 700, 'Figtree.ttf')
    L, T, cw, ch = 150, 610, 78, 60
    n = round(secs * FPS)
    for i in range(n):
        x = (a + (b - a) * min(1, i / max(1, n * spec.get('done', .85)))) * last  # done: when the replay gets there, so it's on screen as the voice says it
        j = min(int(x), last - 1)
        mix = {f: spec[f][j] + (spec[f][j + 1] - spec[f][j]) * (x - j) for f in fuels}
        count = {f: round(mix[f]) for f in fuels}
        img = Image.new('RGB', (W, H), NIGHT)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((L - 26, T - 26, L + 10 * cw + 12, T + 10 * ch + 16), 18, fill=(23, 48, 43))
        for rank, cell in enumerate(order):  # wind lights from one end and gas from the other, so a window that loses wind turns to gas
            fuel = ('wind' if rank < count['wind'] else 'gas' if rank >= 100 - count['gas'] else
                    'nuclear' if rank >= 100 - count['gas'] - count['nuclear'] else 'other')
            left, top = L + cell % 10 * cw, T + cell // 10 * ch
            d.rounded_rectangle((left, top, left + cw - 14, top + ch - 12), 6, fill=cover.FUEL[fuel])
            d.line((left + (cw - 14) / 2, top, left + (cw - 14) / 2, top + ch - 12), fill=(23, 48, 43), width=3)
        now = at[j] + (at[j + 1] - at[j]) * (x - j)
        d.text((W / 2, 1420), f'{now:%-d %B}', font=day, fill=(240, 248, 245), anchor='mt')
        left = 130
        for fuel in ('wind', 'gas', 'nuclear'):
            d.ellipse((left, 1534, left + 36, 1570), fill=cover.FUEL[fuel])
            d.text((left + 50, 1552), f'{fuel.capitalize()} {count[fuel]}%', font=key, fill=(240, 248, 245), anchor='lm')
            left += 290
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


def shops_frames(spec, secs, into, first, accent):
    """Five little shops, each with its price, that change before your eyes: a picture of how the dearest seller sets the
    price for all. spec = {'shops': [[name, fuel or None], ...], 'was': [price, ...], 'now': [price, ...], 'at': .5 (when
    the prices change), 'dear': index of the dear one}."""
    shops, was, now = spec['shops'], spec['was'], spec.get('now', spec['was'])
    name, tag = cover.font(42, 800), cover.font(66, 800)
    w, h, spots = 290, 285, [(85, 610), (395, 610), (705, 610), (240, 930), (550, 930)]
    n = round(secs * FPS)
    for i in range(n):
        t = i / max(1, n - 1)
        img = Image.new('RGB', (W, H), (52, 128, 120))  # a bright street, not another night scene (Max, 25 Dec: the feed looks dark)
        ImageDraw.Draw(img).rectangle((0, 1225, W, H), fill=(36, 92, 86))
        d = ImageDraw.Draw(img)
        for k, ((text, fuel), (x, y)) in enumerate(zip(shops, spots)):
            grown = ease((i + 6 - k * 3) / 9) if spec.get('open') else 1  # they pop up one by one in the first scene
            if grown <= 0:
                continue
            y += int(60 * (1 - grown))
            colour = cover.FUEL[fuel] if fuel else (accent if k == spec['dear'] else (120, 170, 156))
            d.rounded_rectangle((x, y + 40, x + w, y + h), 14, fill=(232, 238, 232))
            d.rectangle((x + 18, y + 150, x + w - 18, y + h - 16), fill=(44, 74, 67))
            for q in range(5):  # the striped awning
                left = x - 8 + q * (w + 16) / 5
                d.rounded_rectangle((left, y + 82, left + (w + 16) / 5, y + 138), 12, fill=colour if q % 2 == 0 else (250, 252, 251))
            d.rounded_rectangle((x - 8, y + 30, x + w + 8, y + 92), 10, fill=colour)
            d.text((x + w / 2, y + 61), text, font=name, fill=(15, 33, 29), anchor='mm')
            turn = (t - spec.get('at', .5)) * secs * 3 - k * .25  # each tag turns over just after the one before
            changed = was[k] != now[k]
            price = now[k] if turn >= .5 else was[k]
            squash = abs(1 - 2 * min(1, max(0, turn))) if changed else 1
            high = price == was[spec['dear']]  # whoever charges the dear price shows it in the dear shop's colour
            tall = max(3, int(48 * squash))
            mid = y + 210
            d.rounded_rectangle((x + 38, mid - tall, x + w - 38, mid + tall), min(20, tall), fill=cover.FUEL['gas'] if high else (250, 252, 251))
            if squash > .5:
                d.text((x + w / 2, mid), price, font=tag, fill=(15, 33, 29), anchor='mm')
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


STREET, GROUND, INK, PALE = (52, 128, 120), (36, 92, 86), (15, 33, 29), (240, 248, 245)  # the shops' bright street, shared by every drawn explainer


def street(horizon):
    """A bright empty scene to draw on, sky above and ground below."""
    img = Image.new('RGB', (W, H), STREET)
    d = ImageDraw.Draw(img)
    d.rectangle((0, horizon, W, H), fill=GROUND)
    return img, d


def house(d, x, y, w, wall=(232, 238, 232), roof=(224, 115, 92), lit=True):
    """A little house standing on y, w wide."""
    h = w * .62
    d.rectangle((x, y - h, x + w, y), fill=wall)
    d.polygon([(x - w * .1, y - h), (x + w / 2, y - h - w * .5), (x + w * 1.1, y - h)], fill=roof)
    for k in (.16, .6):
        d.rectangle((x + w * k, y - h * .72, x + w * (k + .24), y - h * .32), fill=(255, 214, 110) if lit else (44, 74, 67))


def turbine(d, x, y, tall, angle, colour=PALE):
    """A wind turbine standing on y, its blades turned by angle (radians)."""
    import math
    top, r = y - tall, tall * .62
    d.polygon([(x - tall * .035, y), (x + tall * .035, y), (x + tall * .016, top), (x - tall * .016, top)], fill=colour)
    for k in range(3):
        a = angle + k * 2 * math.pi / 3
        tip, side = (x + r * math.sin(a), top - r * math.cos(a)), tall * .04
        mid = (x + r * .25 * math.sin(a) + side * math.cos(a), top - r * .25 * math.cos(a) + side * math.sin(a))
        d.polygon([(x, top), mid, tip], fill=colour)
    d.ellipse((x - tall * .05, top - tall * .05, x + tall * .05, top + tall * .05), fill=colour)


def road_frames(spec, secs, into, first, accent):
    """Cars leaving one place for another by a road that can fill up: a picture of power and the cables that carry it.
    spec = {'from': 'homes' or 'wind', 'busy': (at the start, at the end), 0 quiet to 1 full, 'lanes': (at the start, at the
    end), 'names': (left, right)}. When the road is full the cars crawl, and a wind farm's turbines stop one by one."""
    (b0, b1), (l0, l1) = spec['busy'], spec.get('lanes', (1, 1))
    name = cover.font(46, 800)
    n, run, spin = round(secs * FPS), 0, [0, .7, 1.5]
    left, right, mid, lane = 300, 800, 1010, 78
    for i in range(n):
        p = ease((i / max(1, n) - .25) / .35)  # the change comes early, so it's there as the voice says it
        busy, lanes = b0 + (b1 - b0) * p, l0 + (l1 - l0) * p
        img, d = street(900)
        half = lane * lanes / 2
        d.rectangle((left - 60, mid - half - 8, right + 80, mid + half + 8), fill=PALE)
        d.rectangle((left - 60, mid - half, right + 80, mid + half), fill=(44, 54, 58))
        for k in range(1, round(lanes)):
            for x in range(left - 50, right + 70, 60):
                y = mid - half + k * 2 * half / round(lanes)
                d.line((x, y, x + 30, y), fill=PALE, width=4)
        full = max(0, busy - .6) / .4
        gap = 250 - 150 * busy  # nose to tail when it's busy
        run += (9 - 7.6 * full) * 30 / FPS
        rows = max(1, round(lanes))
        for row in range(rows):
            y = mid - half + (row + .5) * 2 * half / rows
            x = left - 60 + (run + row * 70) % gap
            while x < right + 10:
                d.rounded_rectangle((x, y - 20, x + 76, y + 20), 12, fill=accent)
                d.rounded_rectangle((x + 16, y - 14, x + 54, y + 14), 6, fill=(210, 232, 236))
                if full > .5:
                    d.rectangle((x, y - 16, x + 7, y + 16), fill=(255, 84, 70))  # brake lights
                x += gap
        d.rectangle((0, 820, left - 50, 1225), fill=GROUND)
        d.rectangle((right + 70, 820, W, 1225), fill=GROUND)
        d.rectangle((0, 820, left - 50, 899), fill=STREET)
        d.rectangle((right + 70, 820, W, 899), fill=STREET)
        if spec['from'] == 'wind':
            for k, (x, y, tall) in enumerate(((70, 1080, 330), (160, 950, 260), (215, 1130, 300))):
                stopped = full > .5 and k == 1
                spin[k] += 0 if stopped else .11 * 30 / FPS
                turbine(d, x, y, tall, spin[k], (150, 172, 166) if stopped else PALE)
        else:
            for x, y, w in ((30, 930, 100), (150, 950, 90), (20, 1080, 110), (150, 1120, 100)):
                house(d, x, y, w)
        for x, y, w in ((900, 930, 110), (985, 1080, 100), (880, 1120, 110)):
            house(d, x, y, w, roof=(91, 168, 222))
        for text, x in zip(spec['names'], (140, 940)):
            d.text((x, 1170), text, font=name, fill=PALE, anchor='mm')
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


def turbines_frames(spec, secs, into, first, accent):
    """A share shown as turbines: spec = {'of': 8, 'stop': 1}. All of them turn, then the last few slow down and stop."""
    of, stop = spec['of'], spec['stop']
    n, cols = round(secs * FPS), (of + 1) // 2
    spin = [k * 1.3 for k in range(of)]
    for i in range(n):
        slow = ease((i / max(1, n) - .3) / .3)
        img, d = street(1120)
        for k in range(of):
            row, col = divmod(k, cols)
            x, y = W * (col + .5) / cols, 870 + row * 300
            off = k >= of - stop
            spin[k] += .12 * 30 / FPS * (1 - slow if off else 1)
            shade = tuple(round(a + (b - a) * slow) for a, b in zip(PALE, (224, 115, 92))) if off else PALE
            turbine(d, x, y, 190, spin[k], shade)
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


def loaf(d, x, y, w=74):
    """A loaf of bread, centred on x, standing on y."""
    d.rounded_rectangle((x - w / 2, y - w * .58, x + w / 2, y), w * .22, fill=(214, 150, 78))
    for k in (-.22, 0, .22):
        d.line((x + w * k - 5, y - w * .44, x + w * k + 5, y - w * .2), fill=(250, 220, 160), width=5)


def swap_frames(spec, secs, into, first, accent):
    """Two neighbours with bread, some of it crossing between them: a picture of power traded through the undersea links.
    spec = {'names': (left, right), 'have': (loaves, loaves) at the start, 'come': how many cross to the left, 'go': how many
    then cross to the right, 'sea': water between them, not a fence, 'wind': a turbine by the left house, 'bake': loaves each
    bakes while we watch, (left, right)}."""
    import math
    come, go, bake = spec.get('come', 0), spec.get('go', 0), spec.get('bake', (0, 0))
    (have_l, have_r), moves = spec['have'], come + go
    name, n = cover.font(50, 800), round(secs * FPS)

    def spot(side, k):  # the piles sit in front of each house, five to a row
        return (70 if side == 0 else 690) + 42 + k % 4 * 82, 1150 - k // 4 * 50

    for i in range(n):
        t = i / max(1, n)
        img, d = street(960)
        if spec.get('sea'):
            d.polygon([(455, 960), (625, 960), (655, 1225), (425, 1225)], fill=(70, 150, 205))
            for k in range(4):
                x = 470 + (k * 53 + i * 1.5) % 130
                d.arc((x, 990 + k * 55, x + 44, 1012 + k * 55), 200, 340, fill=PALE, width=4)
        else:
            for x in range(478, 600, 32):
                d.polygon([(x, 1100), (x, 900), (x + 11, 882), (x + 22, 900), (x + 22, 1100)], fill=(232, 238, 232))
            d.rectangle((468, 940, 612, 954), fill=(232, 238, 232))
        house(d, 120, 960, 230, roof=(91, 168, 222))
        house(d, 730, 960, 230, roof=(156, 124, 214))
        if spec.get('wind'):
            turbine(d, 410, 960, 290, i * .12 * 30 / FPS)
        done = [min(1, max(0, (t - .22 - .5 * k / max(1, moves)) / .1)) for k in range(moves)]  # one after another, all across by 0.8
        gone = [sum(q > 0 for q in done[come:]), sum(q > 0 for q in done[:come])]
        landed = [sum(q >= 1 for q in done[:come]), sum(q >= 1 for q in done[come:])]
        baked = [sum(t > .15 + .5 * k / b for k in range(b)) for b in bake]
        for side, count in ((0, have_l - gone[0] + landed[0] + baked[0]), (1, have_r - gone[1] + landed[1] + baked[1])):
            for k in range(count):
                loaf(d, *spot(side, k))
        for k, q in enumerate(done):
            if 0 < q < 1:
                a, b = (spot(1, 2), spot(0, 1)) if k < come else (spot(0, 1), spot(1, 2))
                loaf(d, a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q - 330 * math.sin(math.pi * q))
        for text, x in zip(spec['names'], (235, 845)):
            d.text((x, 1192), text, font=name, fill=PALE, anchor='mm')
        if moves:  # a running count, so the sum is on screen as the voice gives it
            for count, x in ((landed[0], 235), (landed[1], 845)):
                d.rounded_rectangle((x - 62, 592, x + 62, 690), 24, fill=PALE)
                d.text((x, 641), str(count), font=cover.font(66, 800), fill=INK, anchor='mm')
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


DRAWN = {'windows': windows_frames, 'shops': shops_frames, 'road': road_frames, 'turbines': turbines_frames, 'swap': swap_frames}  # the explainers' moving pictures, by scene key


def label_box(side, x, y, tw):
    """The box of a pin's name: above or below the pin (kept on screen), or to its left or right."""
    if side in ('above', 'below'):
        lx = min(max(40, x - tw / 2), W - 40 - tw)
        ly = y - 124 if side == 'above' else y + 44
        return (lx - 24, ly, lx + tw + 24, ly + 80)
    if side == 'left':
        return (x - 44 - tw - 48, y - 40, x - 44, y + 40)
    return (x + 44, y - 40, x + 44 + tw + 48, y + 40)


def label_sides(pins, xy, view, font, routes=()):
    """For each pin, where its name goes: 'above', 'below', 'left' or 'right'. Decided once, where the pins end up after
    the zoom. The higher of two pins takes its name above, the other below; a name moves to another side if it would sit on
    another name, the title, the caption, a route drawn on the map or off the screen (Max, 22 Dec render: Moray East and
    West's names collided, and England's hid under the caption; 23 Dec: a name covered the cable it named the end of)."""
    import math
    k = min(W / (view[2] - view[0]), H * .62 / (view[3] - view[1]))
    cx, cy = (view[0] + view[2]) / 2, (view[1] + view[3]) / 2
    S = lambda x, y: (W / 2 + (x - cx) * k, H * .52 + (y - cy) * k)
    at = [S(x, y) for x, y in xy]
    on_route = []  # a point every 10 pixels along each route
    for line in routes:
        pts = [S(x, y) for x, y in line]
        for a, b in zip(pts, pts[1:]):
            steps = max(1, int(math.dist(a, b) / 10))
            on_route += [(a[0] + (b[0] - a[0]) * j / steps, a[1] + (b[1] - a[1]) * j / steps) for j in range(steps)]
    d = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    placed, sides = [], []
    for (x, y), pin in zip(at, pins):
        tw = d.textlength(pin['name'], font=font)
        first = 'above' if len(at) > 1 and y < max(yy for _, yy in at) else 'below'
        order = [first, 'below' if first == 'above' else 'above', 'left', 'right']

        def hit(b):
            covered = sum(max(0, min(b[2], o[2]) - max(b[0], o[0])) * max(0, min(b[3], o[3]) - max(b[1], o[1])) for o in placed + list(KEEP_CLEAR))
            crossed = sum(b[0] <= px <= b[2] and b[1] <= py <= b[3] for px, py in on_route) * 800
            off = 10 ** 7 if b[0] < 12 or b[2] > W - 12 else 0  # names above and below are kept 16 pixels in from the edge
            return covered + crossed + off
        side = min(order, key=lambda s: (hit(label_box(s, x, y, tw)), order.index(s)))
        placed.append(label_box(side, x, y, tw))
        sides.append(side)
    return sides


def nearest(pts, to):
    """The point on the line through pts closest to `to`."""
    best, bd = pts[0], float('inf')
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        f = max(0, min(1, ((to[0] - a[0]) * dx + (to[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
        q = (a[0] + dx * f, a[1] + dy * f)
        dd = (q[0] - to[0]) ** 2 + (q[1] - to[1]) ** 2
        if dd < bd:
            best, bd = q, dd
    return best


def scene_tone(s, accent):
    """The colour of a scene's big title and lit words: its subject's fuel, given as 'tone' or shared by all its pins
    (Max, 23 Dec: gas plants in gas's colour, so "Gas turned up" isn't written in wind's blue), else the Reel's colour."""
    if s.get('tone') in cover.FUEL:
        return cover.FUEL[s['tone']]
    cols = {colour_of(p, None) for p in (s.get('map') or {}).get('pins', ())}
    return cols.pop() if len(cols) == 1 and None not in cols and NEUTRAL not in cols else accent


def chunks(words, most=3):
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= most or w[2].endswith((',', '.', '?', '!', ':')):
            out.append(cur)
            cur = []
    return out + ([cur] if cur else [])


def title_lines(d, big, k=1.0):
    """The scene's title in two lines at up to 150 px, else three at up to 100 px. Titles are full sentences (Max's
    readability rule, 27 Dec 2026), so none may lose its last words, and three smaller lines stand no taller than two
    big ones, clear of the map below."""
    for most, top, least in ((2, 150, 96), (3, 100, 60)):
        f, lines = cover.fit(d, big, W - 160, most=most, big=int(top * (.85 + .15 * k)), small=least)
        if lines == cover.wrap(d, big, f, W - 160):
            break
    return f, lines


def overlay(path, big, accent, caption, lit, t, kicker='', label=''):
    """Draw the scene's big number (pops in over the first few frames) and the spoken words onto one frame."""
    img = Image.open(path).convert('RGB')
    shade = Image.new('L', (1, H))
    for y in range(H):
        shade.putpixel((0, y), int(170 * max(0, 1 - y / (H * .42)) + 150 * max(0, (y - H * .55) / (H * .45))))
    img = Image.composite(Image.new('RGB', (W, H), (0, 0, 0)), img, shade.resize((W, H)))
    d = ImageDraw.Draw(img)
    if big:
        k = min(1, t / .25)
        f, lines = title_lines(d, big, k)
        y = 300
        for line in lines:
            d.text((80, y), line, font=f, fill=accent if k >= 1 else tuple(int(c * k + 255 * (1 - k)) for c in accent),
                   stroke_width=5, stroke_fill=(6, 20, 17))  # a bright sky washed the title out (22 Dec render)
            y += int(f.size * 1.05)
    if kicker:
        d.text((80, 230), kicker.upper(), font=cover.font(40, 700, 'Figtree.ttf'), fill=(255, 255, 255))
    if caption:
        size = 74
        f = cover.font(size, 800)
        text = ' '.join(w for _, _, w in caption)
        width = d.textlength(text, font=f)
        while width > W - 100 and size > 44:  # long names ("Ratcliffe-on-Soar in Nottinghamshire") ran off both edges (22 Dec render)
            size -= 4
            f = cover.font(size, 800)
            width = d.textlength(text, font=f)
        x, y = (W - width) / 2, 1280 + (74 - size) // 2
        for n, (_, _, w) in enumerate(caption):
            d.text((x, y), w, font=f, fill=accent if n == lit else (255, 255, 255), stroke_width=6, stroke_fill=(0, 0, 0))
            x += d.textlength(w + ' ', font=f)
    if label:  # credits and the "stock"/"typical" tag sit small in the far corner (Max, 13 Dec)
        f = cover.font(22, 600, 'Figtree.ttf')
        d.text((W - 24 - d.textlength(label, font=f), H - 46), label, font=f, fill=(235, 242, 239), stroke_width=2, stroke_fill=(0, 0, 0))
    img.save(path, quality=88)


def end_card(into, first, ask, accent, seconds):
    n = round(seconds * FPS)
    img = Image.new('RGB', (W, H), (15, 33, 29))
    d = ImageDraw.Draw(img)
    f, lines = cover.fit(d, ask, W - 200, most=3, big=96, small=64)
    y = 420
    for line in lines:
        d.text((100, y), line, font=f, fill=(230, 242, 238))
        y += int(f.size * 1.08)
    d.text((100, y + 40), 'Tell me in the comments', font=cover.font(46, 700, 'Figtree.ttf'), fill=(157, 184, 176))
    # the site is the goal (Max, 13 Dec): the biggest thing on the end card is where to go next
    d.text((100, 1240), "What's powering", font=cover.font(84, 800), fill=(230, 242, 238))
    d.text((100, 1335), 'your area right now?', font=cover.font(84, 800), fill=(230, 242, 238))
    d.rounded_rectangle((80, 1460, 1000, 1580), 24, fill=accent)
    d.text((110, 1482), 'Search your area: link in bio', font=cover.font(62, 800), fill=(15, 33, 29))
    d.text((100, 1630), 'wheresmyenergyfrom.co.uk', font=cover.font(46, 700, 'Figtree.ttf'), fill=(230, 242, 238))
    for i in range(n):
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


def make(work, ff, history=(), say=None, topic=None, insert=None, insert_after=None):
    """Draw the footage Reel into work/f0000.jpg ... Returns info shaped like the page Reels' (format, frames, seconds, thumb,
    caption, ask, voices, cover image) or None. `say(text, path)` voices a line and returns its seconds (None: no voice)."""
    t = pick(history, topic)
    number = 1 + sum(1 for r in history if str(r.get('type', '')).startswith('reel|footage'))  # a numbered series gives people a reason to follow
    kicker = t.get('kicker_full') or f"Energy fact #{number}" + (f" · {t['kicker']}" if t.get('kicker') else '')
    accent = cover.FUEL.get(t.get('colour'), cover.FUEL['green'])
    import voice
    voices, frame, plan = [], 0, []
    for n, s in enumerate(t['scenes']):
        path = work / f'voice{n}.wav'
        secs = say(s['line'], path) if say else None
        words = voice.words(s['line'], path, secs) if secs else voice.guess_words(s['line'], 3.2)
        length = max(2.4, (secs or 3.2) + .35)
        plan.append((s, length, words, secs))
    seed = sum(map(ord, t['id']))
    first_frame = None
    avoid, shown = clips_used(history), []  # no clip twice in one Reel, nor one a recent Reel showed
    for n, (s, length, words, secs) in enumerate(plan):
        if insert and n == insert_after:  # the site's own map, cut in between the footage
            for i in range(insert['frames']):
                (insert['dir'] / f'f{i:04d}.jpg').replace(work / f'f{frame + i:04d}.jpg')
            voices += [(frame / FPS + at, path) for at, path in insert['voices']]
            frame += insert['frames']
        start = frame
        real, label = scene_photo(s)
        clip, cid = None, None
        if not (real or s.get('map') or s.get('chart')):  # Max, 20 Dec: only clips that were looked at and approved (the scene's "clips", from
            for c in s.get('clips', []):  # tools/clip_audit.py), never one a recent Reel showed; none left: a typical photo
                if str(c) not in avoid:
                    clip, cid = pixabay_id(c, length, work, n)
                    if clip:
                        avoid.add(cid)
                        shown.append(cid)
                        break
        tone = scene_tone(s, accent)
        if s.get('map'):  # where it is: our own map (only the pylon lines need a credit)
            frame += locator_frames(s['map'], length, work, frame, tone)
            src, label = 'map', map_credit(s['map'])
        elif s.get('chart'):  # our own figures, drawn while the voice explains them
            frame += chart_frames(s['chart'], length, work, frame, tone)
            src, label = 'chart', ''
        elif s.get('bars'):  # amounts side by side, our own figures too
            frame += bars_frames(s['bars'], length, work, frame, tone)
            src, label = 'chart', ''
        elif any(s.get(k) for k in DRAWN):  # an everyday picture that moves, such as five shops or a busy road
            kind = next(k for k in DRAWN if s.get(k))
            frame += DRAWN[kind](s[kind], length, work, frame, tone)
            src, label = 'chart', ''
        elif real:
            frame += photo_frames(real, length, work, frame, seed + n)
            src = 'place'
        elif clip:
            frame += clip_frames(ff, clip, length, work, frame)
            src, label = 'video', 'Stock footage'  # never passes for the real place (same rule as "typical" photos)
        else:
            photo, label = photo_for(s.get('photo', 'offshore'), seed + n, s.get('near', ''))
            if not photo:
                return None
            frame += photo_frames(photo, length, work, frame, seed + n)
            src = 'photo'
        print('footage scene', n, src, f'{length:.1f}s', s['q'], f'clip {cid}' if src == 'video' and cid else '')
        if first_frame is None:
            first_frame = Image.open(work / f'f{start + 8:04d}.jpg').copy()
        if secs:
            voices.append((start / FPS, work / f'voice{n}.wav'))
        groups = chunks(words)
        for i in range(start, frame):
            at = (i - start) / FPS
            cap = next((g for g in reversed(groups) if g[0][0] <= at), groups[0] if groups else [])
            lit = max((k for k, w in enumerate(cap) if w[0] <= at), default=-1)
            overlay(work / f'f{i:04d}.jpg', s.get('big'), tone, cap, lit, at, kicker if n == 0 else '', label)
    if insert and insert_after is None:  # by default the map comes after the story, as "and where you live today", not a tangent mid-story (Max, 16 Dec)
        for i in range(insert['frames']):
            (insert['dir'] / f'f{i:04d}.jpg').replace(work / f'f{frame + i:04d}.jpg')
        voices += [(frame / FPS + at, path) for at, path in insert['voices']]
        frame += insert['frames']
    if t.get('cover_photo'):  # an opening of drawings or words would show through the cover's headline, so it names a plain photo
        photo, _ = photo_for(t['cover_photo'][0], seed, t['cover_photo'][1])
        if photo:
            first_frame = cover.fill(Image.open(photo).convert('RGB'), focus_x(photo)).resize((W, H), Image.LANCZOS)
    end_secs = END_SECONDS
    if say:
        cta = work / 'voice_cta.wav'
        got = say(CTA_LINE, cta)
        if got:
            voices.append((frame / FPS + .3, cta))
            end_secs = max(END_SECONDS, got + .9)
    frame += end_card(work, frame, t['ask'], accent, end_secs)
    return {'format': t.get('format', 'footage'), 'story': t.get('story'), 'topic': t['id'], 'frames': frame, 'seconds': frame / FPS, 'thumb': 300, 'caption': t['caption'], 'ask': t['ask'],
            'voices': voices, 'headline': t['cover'], 'kicker': kicker, 'number': number, 'colour': t.get('colour', 'green'), 'cover_frame': first_frame,
            'hook': t['id'], 'hookStyle': 'footage', 'focus': t.get('colour'), 'clips': shown, 'trial': t.get('trial', True), 'signoff': '\n\nSee where your power comes from: wheresmyenergyfrom.co.uk (link in bio)\n\n#energy #renewables #uk #electricity'}
