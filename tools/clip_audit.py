"""Which stock clips the footage Reels have used, and how many fresh ones each scene can still get (Max, 20 Dec: "I think
I'm seeing repeats, we need more content"). Runs in Actions, since the cloud sandbox can't reach Pixabay (clips.yml).

Until 20 Dec the Reels took the most popular match for each search every time, so the same search, or two searches whose
best match is the same clip, showed the same clip again. That rule was deterministic, so searching again now finds the
clips the posted Reels used (barring a change in Pixabay's likes). Prints:
  - the clip each posted scene used (by the old rule), and every clip that more than one scene used
  - the clip the next Reel of each topic will use, by today's rule (every `must` group matched, nothing grim or abroad,
    no clip a Reel has shown), and how many fresh clips each scene has left
  - contact sheets of both, as base64 JPEG lines between CONTACT SHEET markers, to look at them
Since 20 Dec the Reels only use clips someone has looked at: each scene's "clips" in footage.json. So the NEXT part lists,
for every scene with fewer than 3 approved clips left, its top fresh candidates by the rule (not used, approved or turned
down in social/clips_blocked.json), with a contact sheet labelled topic/scene/id: look, then add the good ids to the
scene's "clips" and the bad ones to clips_blocked.json, and run it again.
"""
import base64, io, json, os, pathlib, sys, time, urllib.parse, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'social'))
import footage
from PIL import Image, ImageDraw

# The footage Reels posted to 19 Dec and their stock scenes (query, seconds), from the social.yml run logs. Scenes drawn
# from our own maps or place photos are left out: they use no stock.
POSTED = [
    ('13 Dec test', 'blackout2019', [('lightning storm', 4.8), ('power station', 4.5), ('city lights night', 5.5), ('train station crowd', 4.7)]),
    ('15 Dec', 'wash30', [('washing machine', 2.8), ('laundry clothes', 4.8), ('water heating', 4.5), ('clean clothes folded', 3.3)]),
    ('15 Dec', 'kettles', [('football fans watching tv', 3.3), ('kettle boiling', 3.8), ('power station night', 3.9), ('football penalty', 4.9)]),
    ('16 Dec', 'blackout2019', [('lightning strike', 4.9), ('power station', 4.4), ('lightning power line', 5.6), ('train station crowd', 4.9)]),
    ('17 Dec', 'hornsea', [('wind turbine blade close', 4.2), ('offshore wind farm', 4.1)]),
    ('18 Dec', 'lng', [('lng tanker ship', 3.6), ('cargo ship ocean aerial', 3.7), ('tanker ship port', 5.7)]),
    ('19 Dec', 'calderhall', [('old black white film', 4.3), ('cooling towers', 3.5), ('city lights night aerial', 4.0)]),
    ('19 Dec', 'cutout', [('storm sea waves', 2.4), ('wind turbine storm', 4.8), ('wind turbine blades turning', 4.0), ('offshore wind farm', 3.3)]),
]
_cache = {}


def search(q):
    """Pixabay's first 80 hits for q, most popular first (its default order, so the first 20 are what the Reels saw)."""
    if q not in _cache:
        url = 'https://pixabay.com/api/videos/?' + urllib.parse.urlencode({'key': os.environ['PIXABAY_API_KEY'], 'q': q, 'per_page': 80, 'safesearch': 'true'})
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': footage.UA}), timeout=30) as r:
            _cache[q] = json.loads(r.read()).get('hits', [])
        time.sleep(.8)  # Pixabay allows 100 searches a minute
    return _cache[q]


def old_on_topic(tags, q):
    """The rule before 20 Dec: one shared subject word was enough."""
    words = {footage.stem(w) for x in str(tags).split(',') for w in x.split()}
    return bool(words & {footage.stem(w) for w in q.split() if w.lower() not in footage.GENERIC})


def usable(hits, q, secs, need=None, must=None, abroad=(), old=False):
    """The Reel's own checks, in its own order (footage.pixabay; old=True: as it was before 20 Dec)."""
    match = (lambda tags: old_on_topic(tags, q)) if old else (lambda tags: footage.on_topic(tags, q, need, must, abroad))
    ok = [h for h in hits if h.get('duration', 0) >= secs + .5 and not footage.people(h.get('tags', '')) and match(h.get('tags', ''))]
    ok.sort(key=lambda h: -(h.get('likes', 0) + h.get('downloads', 0) / 50))
    return [h for h in ok if any((h.get('videos', {}).get(k, {}).get('height') or 0) >= 720 for k in ('large', 'medium', 'small'))]


def thumb(h):
    v = h.get('videos', {})
    url = next((v[k].get('thumbnail') for k in ('medium', 'small', 'large', 'tiny') if v.get(k, {}).get('thumbnail')), None)
    if not url:
        return None
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': footage.UA}), timeout=30) as r:
        return Image.open(io.BytesIO(r.read())).convert('RGB')


def main():
    used = {}  # clip id -> [(when, topic, query)]
    hits_by_id = {}
    print('POSTED SCENES (when, topic, search -> clip id, tags)')
    for when, topic, scenes in POSTED:
        for q, secs in scenes:
            pool = usable(search(q)[:20], q, secs, old=True)
            if not pool:
                print(f'  {when:12} {topic:13} {q!r:32} -> none (a stand-in photo)')
                continue
            h = pool[0]
            hits_by_id[h['id']] = h
            used.setdefault(h['id'], []).append((when, topic, q))
            print(f"  {when:12} {topic:13} {q!r:32} -> {h['id']}  {h.get('tags', '')[:60]}")
    print('\nREPEATS (one clip in more than one scene)')
    for cid, where in used.items():
        if len(where) > 1:
            print(f'  {cid}: ' + '; '.join(f'{w} {t} {q!r}' for w, t, q in where))
    print(f"CLIP IDS USED: {json.dumps(sorted(used))}")
    if os.environ.get('POSTED_SHEET'):  # looked at on 20 Dec; set it to see the posted clips again
        sheet('POSTED', used, hits_by_id)
    blocked = {str(c) for c in json.loads((footage.HERE / 'clips_blocked.json').read_text())} if (footage.HERE / 'clips_blocked.json').exists() else set()
    approved = {str(c) for t in footage.TOPICS for s in t['scenes'] for c in s.get('clips', [])}
    avoid = footage.clips_used([]) | {str(c) for c in used} | blocked | approved
    print(f'\nNEXT (candidates for scenes with under 3 approved clips left; {len(approved)} approved, {len(blocked)} turned down)')
    nxt, empty = {}, []
    for t in footage.TOPICS:
        for n, s in enumerate(t['scenes']):
            if s.get('map') or footage.place_photo(s.get('place'))[0]:
                continue
            left = [c for c in s.get('clips', []) if str(c) not in {str(k) for k in used}]
            if len(left) >= 3:
                continue
            pool = [h for h in usable(search(s['q']), s['q'], 4.5, s.get('need'), s.get('must'), t.get('abroad', ())) if str(h['id']) not in avoid][:3]
            print(f"  {t['id']:13} {n} {s['q']!r:30} approved {len(left)}  candidates " + (', '.join(str(h['id']) for h in pool) or 'none'))
            if not left and not pool:
                empty.append((t['id'], n, s['q']))
            for h in pool:
                avoid.add(str(h['id']))
                hits_by_id[h['id']] = h
                nxt[h['id']] = [(f"{t['id']} {n}", t['id'], s['q'])]
    print('\nNO CLIP AT ALL (a typical photo until one is approved):', empty or 'none')
    sheet('NEXT', nxt, hits_by_id)


def sheet(name, used, hits_by_id):
    cells = []
    for cid, where in used.items():
        try:
            img = thumb(hits_by_id[cid])
        except Exception as e:
            print('no thumbnail', cid, str(e)[:80])
            img = None
        cells.append((cid, where, img))
    w, h, cols = 288, 162, 4  # small enough that the whole sheet survives the job log
    sheet = Image.new('RGB', (cols * w, ((len(cells) + cols - 1) // cols) * (h + 46)), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    for i, (cid, where, img) in enumerate(cells):
        x, y = (i % cols) * w, (i // cols) * (h + 46)
        if img:
            img.thumbnail((w, h))
            sheet.paste(img, (x, y))
        d.text((x + 4, y + h + 2), f"{cid}{'  x' + str(len(where)) if len(where) > 1 else ''}", fill=(255, 220, 90) if len(where) > 1 else (230, 230, 230))
        d.text((x + 4, y + h + 16), (where[0][0] if name == 'NEXT' else ', '.join(sorted({t for _, t, _ in where})))[:48], fill=(180, 180, 180))
        d.text((x + 4, y + h + 30), where[0][2][:48], fill=(140, 140, 140))
    buf = io.BytesIO()
    sheet.save(buf, 'JPEG', quality=64)
    data = base64.b64encode(buf.getvalue()).decode()
    print(f'CONTACT SHEET {name} START')
    for i in range(0, len(data), 8000):
        print(data[i:i + 8000])
    print(f'CONTACT SHEET {name} END')


if __name__ == '__main__':
    main()
