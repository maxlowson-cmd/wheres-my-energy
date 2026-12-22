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
    for k, v in lib.items():
        if want in k.lower() and (HERE / 'photos' / 'reel' / v['file']).exists():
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


def photo_frames(photo, secs, into, first, seed):
    """A still photo with a slow push-in and drift, so it still moves."""
    n = round(secs * FPS)
    img = cover.fill(Image.open(photo)).resize((int(W * 1.18), int(H * 1.18)), Image.LANCZOS)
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


def locator_frames(spot, secs, into, first, accent):
    """Where it is, on our own map: Britain, then a slow zoom in to a glowing pin with the place's name (Max, 13 Dec:
    "if you're explaining where a wind farm is, show it on a map"). spot = {'lat', 'lon', 'name'}."""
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
    if spot.get('link'):  # the far end abroad (Denmark, Norway) needs their coast too, from the picture posts' Europe outlines
        rings = rings + europe_rings(kx)
    pins = spot.get('pins') or ([spot] if 'lat' in spot else [])  # several places at once, e.g. the two plants that tripped in 2019 (Max, 16 Dec)
    xy = [(q['lon'] * kx, -q['lat']) for q in pins]
    wide = (-8.6 * kx, -61.2, 2.6 * kx, -49.6)  # all of Britain
    near = wide  # dots alone (every planned data centre) keep the whole of Britain in shot
    if xy:
        px, py = sum(x for x, _ in xy) / len(xy), sum(y for _, y in xy) / len(xy)
        span = max(6.5 * kx, (max(x for x, _ in xy) - min(x for x, _ in xy)) * 1.6, (max(y for _, y in xy) - min(y for _, y in xy)) * 1.6 * W / H / .62)  # the close view: wide enough for every pin, and the coast stays in shot
        near = (px - span / 2, py - span * H / W / 2, px + span / 2, py + span * H / W / 2)
    dots = [(q['lon'] * kx, -q['lat']) for q in spot.get('dots', ())]  # many places, unnamed: they light up one by one
    n = round(secs * FPS)
    font = cover.font(54, 800)
    above = label_sides(pins, xy, near, font)
    for i in range(n):
        t = min(1, max(0, i - FPS * .5) / max(1, n * .7 - FPS * .5))  # half a second of all Britain first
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
        x, y = P(*xy[0]) if xy else (0, 0)
        if spot.get('link') and len(xy) > 1:  # a cable between its two ends (Viking Link, North Sea Link): dashed, as on the picture posts
            (ax, ay), (bx, by) = P(*xy[0]), P(*xy[1])
            steps = max(1, int(math.hypot(bx - ax, by - ay) / 22))
            for q in range(0, steps, 2):
                a0, a1 = q / steps, min(1, (q + 1) / steps)
                d.line((ax + (bx - ax) * a0, ay + (by - ay) * a0, ax + (bx - ax) * a1, ay + (by - ay) * a1), fill=(240, 248, 245), width=5)
        if spot.get('from'):  # a dashed line from the shore, for "89 km out"
            fx, fy = P(spot['from']['lon'] * kx, -spot['from']['lat'])
            steps = max(1, int(math.hypot(x - fx, y - fy) / 22))
            for q in range(0, steps, 2):
                a0, a1 = q / steps, min(1, (q + 1) / steps)
                d.line((fx + (x - fx) * a0, fy + (y - fy) * a0, fx + (x - fx) * a1, fy + (y - fy) * a1), fill=(240, 248, 245), width=5)
        pulse = .5 + .5 * math.sin(i / FPS * 6)
        lit = int(len(dots) * min(1, i / max(1, n * .6)))
        for q in dots[:lit]:
            x, y = P(*q)
            d.ellipse((x - 11, y - 11, x + 11, y + 11), fill=accent, outline=(240, 248, 245), width=2)
        spots = [(P(*q), pin['name']) for q, pin in zip(xy, pins)]
        for (x, y), _ in spots:
            for r, a in ((46 + 14 * pulse, 60), (30, 120)):
                glow = Image.new('L', (W, H), 0)
                ImageDraw.Draw(glow).ellipse((x - r, y - r, x + r, y + r), fill=a)
                img = Image.composite(Image.new('RGB', (W, H), accent), img, glow)
        d = ImageDraw.Draw(img)
        for ((x, y), name), up in zip(spots, above):
            d.ellipse((x - 16, y - 16, x + 16, y + 16), fill=accent, outline=(255, 255, 255), width=4)
            if t > .45:
                tw = d.textlength(name, font=font)
                lx = min(max(40, x - tw / 2), W - 40 - tw)
                ly = y - 124 if up else y + 44
                d.rounded_rectangle((lx - 24, ly, lx + tw + 24, ly + 80), 40, fill=(9, 26, 23), outline=accent, width=3)
                d.text((lx, ly + 8), name, font=font, fill=(240, 248, 245))
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


KEEP_CLEAR = ((0, 280, W, 470), (0, 1236, W, 1372))  # the big title and the spoken caption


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
    for i, w in enumerate(weeks):
        if (i == 0 or weeks[i - 1].month != w.month) and w.month % 3 == 1 and 0 < i < len(weeks) - 2:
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
            d.text((R, ya - 14), f"Average {fmt.format(avg)}", font=small, fill=(240, 248, 245), anchor='rb')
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


def label_sides(pins, xy, view, font):
    """For each pin, whether its name goes above it (True) or below. Decided once, where the pins end up after the zoom.
    The higher of two pins takes its name above; a name moves to the other side if it would sit on another name or on the
    title or caption (Max, 22 Dec render: Moray East and West's names collided, and England's hid under the caption)."""
    k = min(W / (view[2] - view[0]), H * .62 / (view[3] - view[1]))
    cx, cy = (view[0] + view[2]) / 2, (view[1] + view[3]) / 2
    at = [(W / 2 + (x - cx) * k, H * .52 + (y - cy) * k) for x, y in xy]
    d = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    placed, sides = [], []
    for (x, y), pin in zip(at, pins):
        tw = d.textlength(pin['name'], font=font)
        lx = min(max(40, x - tw / 2), W - 40 - tw)
        box = lambda ly: (lx - 24, ly, lx + tw + 24, ly + 80)
        hit = lambda b: sum(max(0, min(b[2], o[2]) - max(b[0], o[0])) * max(0, min(b[3], o[3]) - max(b[1], o[1])) for o in placed + list(KEEP_CLEAR))
        first = len(at) > 1 and y < max(yy for _, yy in at)
        up = min((first, not first), key=lambda u: (hit(box(y - 124 if u else y + 44)), u != first))
        placed.append(box(y - 124 if up else y + 44))
        sides.append(up)
    return sides


def chunks(words, most=3):
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= most or w[2].endswith((',', '.', '?', '!', ':')):
            out.append(cur)
            cur = []
    return out + ([cur] if cur else [])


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
        f, lines = cover.fit(d, big, W - 160, most=2, big=int(150 * (.85 + .15 * k)), small=70)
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
        real, label = place_photo(s.get('place'))
        clip, cid = None, None
        if not (real or s.get('map') or s.get('chart')):  # Max, 20 Dec: only clips that were looked at and approved (the scene's "clips", from
            for c in s.get('clips', []):  # tools/clip_audit.py), never one a recent Reel showed; none left: a typical photo
                if str(c) not in avoid:
                    clip, cid = pixabay_id(c, length, work, n)
                    if clip:
                        avoid.add(cid)
                        shown.append(cid)
                        break
        if s.get('map'):  # where it is: our own map, no credit needed
            frame += locator_frames(s['map'], length, work, frame, accent)
            src, label = 'map', ''
        elif s.get('chart'):  # our own figures, drawn while the voice explains them
            frame += chart_frames(s['chart'], length, work, frame, accent)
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
            overlay(work / f'f{i:04d}.jpg', s.get('big'), accent, cap, lit, at, kicker if n == 0 else '', label)
    if insert and insert_after is None:  # by default the map comes after the story, as "and where you live today", not a tangent mid-story (Max, 16 Dec)
        for i in range(insert['frames']):
            (insert['dir'] / f'f{i:04d}.jpg').replace(work / f'f{frame + i:04d}.jpg')
        voices += [(frame / FPS + at, path) for at, path in insert['voices']]
        frame += insert['frames']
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
            'hook': t['id'], 'hookStyle': 'footage', 'focus': t.get('colour'), 'clips': shown, 'signoff': '\n\nSee where your power comes from: wheresmyenergyfrom.co.uk (link in bio)\n\n#energy #renewables #uk #electricity'}
