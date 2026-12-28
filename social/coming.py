"""'Coming to your area' Reels (Max chose the series, 17 Dec 2026): one region per Reel, every energy project that has
permission or is being built there pops onto our own map, the gigawatts add up, the biggest one is named, and the Reel ends
on searching your area. Data: the project database (data/repd.csv), drawn with Pillow like the footage Reels' maps."""
import csv, json, math, pathlib, sys
from PIL import Image, ImageDraw

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import cover, footage  # noqa: E402

W, H, FPS = footage.W, footage.H, footage.FPS
LIVE = ('Under Construction', 'Awaiting Construction')
# the database's region names, as people say them; Offshore and Northern Ireland have no map region of their own here
REGIONS = {'Scotland': 'Scotland', 'Wales': 'Wales', 'North East': 'the North East', 'North West': 'the North West',
           'Yorkshire and Humber': 'Yorkshire and the Humber', 'East Midlands': 'the East Midlands', 'West Midlands': 'the West Midlands',
           'Eastern': 'the East of England', 'South East': 'the South East', 'South West': 'the South West', 'London': 'London'}
KIND = {'battery': ('batteries', 'battery', (79, 214, 162)), 'solar': ('solar farms', 'solar farm', cover.FUEL['solar']),
        'wind': ('wind farms', 'wind farm', cover.FUEL['wind']), 'other': ('other projects', 'energy project', cover.FUEL['other'])}


def kind(tech):
    t = tech.lower()
    return 'battery' if 'battery' in t or 'storage' in t else 'solar' if 'solar' in t else 'wind' if 'wind' in t else 'other'


WHAT = (('hydrogen', 'hydrogen plant'), ('pumped', 'pumped hydro plant'), ('efw', 'waste-to-energy plant'), ('incinerat', 'waste-to-energy plant'),
        ('anaerobic', 'biogas plant'), ('biomass', 'biomass plant'), ('tidal', 'tidal project'), ('wave', 'wave project'), ('hydro', 'hydro plant'),
        ('landfill', 'landfill gas plant'), ('geothermal', 'geothermal plant'))


def what(tech):
    """One project in words: 'battery', 'solar farm', and for the rest what it really is (a 3 GW hydrogen plant is no power plant)."""
    k = kind(tech)
    if k != 'other':
        return KIND[k][1]
    t = tech.lower()
    return next((w for key, w in WHAT if key in t), 'energy project')


def size(mw, short=False, adj=False):
    """'1.2 gigawatts'; adj: 'a 1.2 gigawatt battery'; short: '1.2 GW'."""
    unit = 'gigawatt' if mw >= 1000 else 'megawatt'
    n = f"{mw / 1000:.1f}".replace('.0', '') if mw >= 1000 else f"{mw:.0f}"
    if short:
        return f"{n} {'GW' if mw >= 1000 else 'MW'}"
    return f"{n} {unit}" + ('' if adj or n == '1' else 's')


def clean(name):
    """'West Leake Lane, Ratcliffe - Battery Energy Storage System' -> 'West Leake Lane, Ratcliffe'"""
    n = (name or '').split(' - ')[0].split(' – ')[0].strip().rstrip(',')
    return (n[4:] if n.startswith('The ') else n) or 'an unnamed site'


ROWS = None


def day(s):
    import datetime
    try:
        return datetime.datetime.strptime((s or '').strip(), '%d/%m/%Y').date()
    except ValueError:
        return None


def rows():
    """Every project with a place on the map (1 MW and up), its status and its dates."""
    global ROWS
    if ROWS is None:
        import places
        ROWS = []
        for r in csv.DictReader(open(HERE.parent / 'data' / 'repd.csv', encoding='latin-1')):
            try:
                mw = float(r['Installed Capacity (MWelec)'] or 0)
                lat, lon = places.bng_to_ll(float(r['X-coordinate'].replace(',', '')), float(r['Y-coordinate'].replace(',', '')))
            except (ValueError, KeyError):
                continue
            if mw >= 1 and 49 < lat < 61.5 and -9 < lon < 2.5:
                status = (r.get('Development Status (short)') or '').strip()
                ROWS.append({'name': clean(r['Site Name']), 'county': (r.get('County') or '').strip(), 'region': (r.get('Region') or '').strip(), 'mw': mw,
                             'kind': kind(r['Technology Type']), 'what': what(r['Technology Type']), 'status': status, 'building': status == 'Under Construction', 'lat': lat, 'lon': lon,
                             'on': day(r.get('Operational')), 'granted': day(r.get('Planning Permission  Granted')), 'refused': day(r.get('Planning Permission Refused')),
                             'updated': day(r.get('Record Last Updated (dd/mm/yyyy)'))})
    return ROWS


def projects(region):
    return [p for p in rows() if p['region'] == region and p['status'] in LIVE]


def pick_region(history):
    """The region told longest ago (never told first), so every region comes round."""
    last = {}
    for n, row in enumerate(sorted(history, key=lambda r: str(r.get('posted', '')), reverse=True)):
        for part in str(row.get('type', '')).split('|'):
            if part.startswith('region:'):
                last.setdefault(part[7:], n)
    return sorted(REGIONS, key=lambda k: (-last.get(k, 10 ** 6), list(REGIONS).index(k)))[0]


def facts(region):
    ps = projects(region)
    if len(ps) < 5:
        return None
    by = {}
    for p in ps:
        by[p['kind']] = by.get(p['kind'], 0) + p['mw']
    kinds = sorted(by.items(), key=lambda kv: -kv[1])
    return {'region': region, 'say': REGIONS[region], 'projects': ps, 'total': sum(p['mw'] for p in ps), 'kinds': kinds,
            'legend': [(f"{KIND[k][0].capitalize()} {size(m, True)}", KIND[k][2]) for k, m in kinds[:4]],
            'biggest': max(ps, key=lambda p: p['mw']), 'building': sum(1 for p in ps if p['building'])}


def rings(kx):
    if footage.LAND is None:
        footage.LAND = json.loads((HERE.parent / 'data' / 'land.json').read_text(encoding='utf8'))['features']
    out = []
    for f in footage.LAND:
        polys = f['geometry']['coordinates'] if f['geometry']['type'] == 'MultiPolygon' else [f['geometry']['coordinates']]
        for poly in polys:
            if any(-12 < lo < 10 and 48 < la < 62 for lo, la in poly[0]):
                out.append([(lo * kx, -la) for lo, la in poly[0]])
    return out


def scatter(ps):
    return sorted(ps, key=lambda p: (p['lat'] * 7.3 + p['lon'] * 3.1) % 1)


def map_frames(f, secs, into, first, view0, view1, shown=(1, 1), pin=None, pulse_building=False):
    """The region's map: the view eases from view0 to view1 (lon/lat boxes), dots appear up to shown[1] of the projects
    (from shown[0]), coloured by kind, sized by megawatts; pin = a project to name."""
    kx = math.cos(math.radians(54.5))
    land = rings(kx)
    n = round(secs * FPS)
    ps = scatter(f['projects']) if f.get('scatter', True) else f['projects']  # a scattered order, so they pop up all over (or the story's own order)
    font = cover.font(50, 800)
    box = lambda v: (v[0] * kx, -v[3], v[2] * kx, -v[1])
    a0, a1 = box(view0), box(view1)
    g = box(GB); kgb = min(W / (g[2] - g[0]), H * .6 / (g[3] - g[1]))
    for i in range(n):
        t = min(1, i / max(1, n * .7))
        e = 1 - (1 - t) ** 3
        lw = [a + (b - a) * e for a, b in zip(a0, a1)]
        cx, cy = (lw[0] + lw[2]) / 2, (lw[1] + lw[3]) / 2
        k = min(W / (lw[2] - lw[0]), H * .6 / (lw[3] - lw[1]))
        P = lambda x, y: (W / 2 + (x - cx) * k, H * .55 + (y - cy) * k)
        img = Image.new('RGB', (W, H), (9, 26, 23))
        d = ImageDraw.Draw(img, 'RGBA')
        for ring in land:
            pts = [P(x, y) for x, y in ring]
            if len(pts) > 2:
                d.polygon(pts, fill=(34, 68, 59), outline=(74, 118, 104))
        upto = len(ps) * (shown[0] + (shown[1] - shown[0]) * min(1, i / max(1, n * .8)))
        for m, p in enumerate(ps):
            if m >= upto:
                break
            x, y = P(p['lon'] * kx, -p['lat'])
            grow = min(1, (upto - m) / 6)  # each dot pops in over a few frames
            r = (3 + .85 * math.sqrt(p['mw'])) * min(1.6, max(.8, (k / kgb) ** .5)) * grow  # bigger when zoomed in
            col = p.get('col') or KIND[p['kind']][2]
            glow = 1 if not pulse_building or p['building'] else .25
            d.ellipse((x - r, y - r, x + r, y + r), fill=col + (int(200 * glow),), outline=(9, 26, 23, int(255 * glow)), width=2)
        if pin:
            x, y = P(pin['lon'] * kx, -pin['lat'])
            ring_r = 30 + 10 * math.sin(i / FPS * 6)
            d.ellipse((x - ring_r, y - ring_r, x + ring_r, y + ring_r), outline=(255, 255, 255), width=5)
            if t > .4:
                tw = d.textlength(pin['name'], font=font)
                lx = min(max(40, x - tw / 2), W - 40 - tw)
                d.rounded_rectangle((lx - 24, y + 50, lx + tw + 24, y + 128), 39, fill=(9, 26, 23), outline=(255, 255, 255), width=3)
                d.text((lx, y + 57), pin['name'], font=font, fill=(240, 248, 245))
        legend(d, f, i / FPS)
        img.save(into / f'f{first + i:04d}.jpg', quality=88)
    return n


def legend(d, f, at):
    """The kinds, each with its colour, along the foot of the map."""
    small = cover.font(34, 700, 'Figtree.ttf')
    x = 60
    for label, col in f['legend']:
        d.ellipse((x, H * .86 - 14, x + 28, H * .86 + 14), fill=col)
        d.text((x + 40, H * .86 - 22), label, font=small, fill=(230, 242, 238))
        x += 40 + d.textlength(label, font=small) + 40
        if x > W - 200:
            break


def bounds(ps, pad=.25):
    lats, lons = [p['lat'] for p in ps], [p['lon'] for p in ps]
    lo0, lo1, la0, la1 = min(lons), max(lons), min(lats), max(lats)
    w, h = max(lo1 - lo0, 1.2), max(la1 - la0, .8)
    return (lo0 - w * pad, la0 - h * pad, lo1 + w * pad, la1 + h * pad)


GB = (-8.6, 49.8, 2.0, 59.0)


def near(p, w=1.1):
    return (p['lon'] - w, p['lat'] - w * .64, p['lon'] + w, p['lat'] + w * .64)


def place(p):
    return p['name'] + (f", in {p['county']}" if p['county'] and p['county'].lower() not in p['name'].lower() else '')


def story_coming(history, region=None):
    f = facts(region or pick_region(history))
    if not f:
        return None
    reg, big = bounds(f['projects']), f['biggest']
    (k1, m1), rest = f['kinds'][0], f['kinds'][1:]
    second = f" Then {KIND[rest[0][0]][0]}: {size(rest[0][1])}." if rest else ''
    title = f['say'][4:].title() if f['say'].startswith('the ') else f['say']
    return {'series': 'coming', 'topic': f['region'], 'kicker': 'Coming to your area', 'accent': KIND[k1][2], 'f': f, 'ask': 'Did you know this was coming?',
            'headline': f"Coming to {f['say']}", 'scenes': [
                (title, f"If you live in {f['say']}, look at what's about to be built near you.", (GB, reg, (0, 0), None, False)),
                (f"{len(f['projects'])} projects", f"{len(f['projects'])} new energy projects there have permission, or are being built. {size(f['total']).capitalize()} in all.", (reg, reg, (0, 1), None, False)),
                (f"{KIND[k1][0].capitalize()}: {size(m1, True)}", f"Most of it is {KIND[k1][0]}: {size(m1)}.{second}", (reg, reg, (1, 1), None, False)),
                (size(big['mw'], True), f"The biggest is a {size(big['mw'], adj=True)} {big['what']} at {place(big)}.", (reg, near(big), (1, 1), big, False)),
                (f"{f['building']} being built", f"{f['building']} of them are being built right now. The rest are waiting to start.", (near(big), reg, (1, 1), None, True))],
            'caption': (f"Coming to {f['say']}: {len(f['projects'])} energy projects with permission or being built, {size(f['total'], True)} in all. "
                        f"Most of it is {KIND[k1][0]} ({size(m1, True)}). The biggest: a {size(big['mw'], True)} {big['what']} at {place(big)}. "
                        f"{f['building']} are under construction now.")}


def latest():
    return max((p['updated'] for p in rows() if p['updated']), default=None)


def story_switched(history=()):
    """Just switched on: everything 10 MW+ that went live in the 12 months to the database's latest update, newest last."""
    import datetime
    end = latest()
    if not end:
        return None
    ps = sorted([p for p in rows() if p['status'] == 'Operational' and p['on'] and end - datetime.timedelta(days=365) <= p['on'] <= end and p['mw'] >= 10], key=lambda p: p['on'])
    if len(ps) < 5:
        return None
    kinds = {}
    for p in ps:
        kinds[p['kind']] = kinds.get(p['kind'], 0) + p['mw']
    kinds = sorted(kinds.items(), key=lambda kv: -kv[1])
    newest, big = ps[-1], max(ps, key=lambda p: p['mw'])
    total = sum(p['mw'] for p in ps)
    f = {'projects': ps, 'legend': [(f"{KIND[k][0].capitalize()} {size(m, True)}", KIND[k][2]) for k, m in kinds[:4]], 'scatter': False}
    month = lambda p: p['on'].strftime('%B %Y')
    return {'series': 'switched', 'topic': end.isoformat(), 'kicker': 'Just switched on', 'accent': KIND[kinds[0][0]][2], 'f': f, 'ask': 'Has one opened near you?',
            'headline': f"{size(total, True)} of new power in a year", 'scenes': [  # the cover says what, not the label again (Max, 28 Dec)
                ('New this year', f"In the last year, Britain switched on {len(ps)} new solar farms, wind farms and batteries. Watch them appear.", (GB, GB, (0, .15), None, False)),
                (size(total, True), f"{size(total).capitalize()} of new power. Most of it {KIND[kinds[0][0]][0]}: {size(kinds[0][1])}.", (GB, GB, (.15, 1), None, False)),
                (size(big['mw'], True), f"The biggest: a {size(big['mw'], adj=True)} {big['what']} at {place(big)}. It went live in {month(big)}.", (GB, near(big, 1.6), (1, 1), big, False)),
                ('The newest', f"And the newest: a {size(newest['mw'], adj=True)} {newest['what']} at {place(newest)}, in {month(newest)}.", (near(big, 1.6), near(newest, 1.6), (1, 1), newest, False))],
            'caption': (f"Switched on in the last year: {len(ps)} new solar farms, wind farms and batteries (10 MW and up), {size(total, True)} in all. "
                        f"The biggest: a {size(big['mw'], True)} {big['what']} at {place(big)} ({month(big)}). The newest: {newest['name']} ({month(newest)}).")}


def story_batteries(history=()):
    """The battery boom: batteries already running, then the far bigger pipeline popping up all over the map."""
    run = [p for p in rows() if p['kind'] == 'battery' and p['status'] == 'Operational']
    pipe = [p for p in rows() if p['kind'] == 'battery' and p['status'] in LIVE]
    if len(run) < 5 or len(pipe) < 5:
        return None
    mr, mp = sum(p['mw'] for p in run), sum(p['mw'] for p in pipe)
    lit = (79, 214, 162)
    run = scatter([{**p, 'col': lit} for p in run])  # copies: the cached rows keep their own colours
    pipe = scatter([{**p, 'col': (150, 120, 230)} for p in pipe])
    coal = next((p for p in sorted(pipe, key=lambda p: -p['mw']) if 'ratcliffe' in p['name'].lower() and 'nottingham' in p['county'].lower()), None)  # the last coal plant's site
    big = coal or max(pipe, key=lambda p: p['mw'])
    f = {'projects': run + pipe, 'legend': [(f"Running {size(mr, True)}", lit), (f"Coming {size(mp, True)}", (150, 120, 230))], 'scatter': False}
    pin_line = (f"Even where Britain's last coal power station shut, at Ratcliffe, a {size(big['mw'], adj=True)} battery has permission." if coal else
                f"The biggest: a {size(big['mw'], adj=True)} battery at {place(big)}.")
    share = round(len(run) / len(run + pipe), 3)
    return {'series': 'batteries', 'topic': 'batteries', 'kicker': 'The battery boom', 'accent': lit, 'f': f, 'ask': 'Would you have one at home?',
            'headline': f"{size(mp, True)} of batteries on the way", 'scenes': [
                ('The battery boom', "Britain is building batteries faster than anything else. Here's why.", (GB, GB, (0, 0), None, False)),
                (f"{size(mr, True)} running", f"{len(run)} big batteries already run, {size(mr)} of them.", (GB, GB, (0, share), None, False)),
                (f"{size(mp, True)} coming", f"Now look at what has permission, or is being built: {len(pipe)} more. {size(mp).capitalize()}.", (GB, GB, (share, 1), None, False)),
                ('Why?', "They charge when it's windy and sunny, and give it back at teatime, so gas doesn't have to.", (GB, GB, (1, 1), None, False)),
                (size(big['mw'], True), pin_line, (GB, near(big, 1.4), (1, 1), big, False))],
            'caption': (f"The battery boom: {len(run)} big batteries already run in Britain ({size(mr, True)}), and {len(pipe)} more have permission or are being built "
                        f"({size(mp, True)}). They charge when it's windy and sunny and give it back at teatime, so gas doesn't have to. {pin_line}")}


def story_blocked(history=()):
    """Built vs blocked: what got planning permission, and what was refused, over the last 18 months of the database."""
    import datetime
    end = latest()
    if not end:
        return None
    since = end - datetime.timedelta(days=548)
    yes = [p for p in rows() if p['granted'] and since <= p['granted'] <= end]
    no = [p for p in rows() if p['refused'] and since <= p['refused'] <= end]
    if len(yes) < 5 or len(no) < 5:
        return None
    green, red = (79, 214, 162), (224, 115, 92)
    yes = scatter([{**p, 'col': green} for p in yes])
    no = scatter([{**p, 'col': red} for p in no])
    kinds = {}
    for p in no:
        kinds[p['kind']] = kinds.get(p['kind'], 0) + 1
    kinds = sorted(kinds.items(), key=lambda kv: -kv[1])
    regions = {}
    for p in no:
        regions[p['region']] = regions.get(p['region'], 0) + 1
    top = max(regions, key=regions.get)
    top_say = REGIONS.get(top, top)
    f = {'projects': yes + no, 'legend': [(f"Approved {len(yes)}", green), (f"Refused {len(no)}", red)], 'scatter': False}
    m = since.strftime('%B %Y')
    share = round(len(yes) / len(yes + no), 3)
    return {'series': 'blocked', 'topic': end.isoformat(), 'kicker': 'Built vs blocked', 'accent': red, 'f': f, 'ask': 'Should planners say yes more often?',
            'headline': f"{len(yes)} approved, {len(no)} refused", 'scenes': [
                ('Approved or refused?', f"Since {m}, planners across Britain have decided on {len(yes) + len(no)} energy projects. Here's how it went.", (GB, GB, (0, 0), None, False)),
                (f"{len(yes)} approved", f"{len(yes)} got permission. {size(sum(p['mw'] for p in yes)).capitalize()}.", (GB, GB, (0, share), None, False)),
                (f"{len(no)} refused", f"{len(no)} were refused. {size(sum(p['mw'] for p in no)).capitalize()} that won't be built, for now.", (GB, GB, (share, 1), None, False)),
                (f"Most: {KIND[kinds[0][0]][0]}", f"Most of the refusals were {KIND[kinds[0][0]][0]}: {kinds[0][1]} of them." + (f" Then {KIND[kinds[1][0]][0]}: {kinds[1][1]}." if len(kinds) > 1 else ''), (GB, GB, (1, 1), None, False)),
                ('Most refused: ' + (top_say[4:].title() if top_say.startswith('the ') else top_say), f"The most refusals were in {top_say}: {regions[top]}.", (GB, bounds([p for p in no if p['region'] == top]), (1, 1), None, False))],
            'caption': (f"Since {m}, {len(yes)} energy projects got planning permission across Britain ({size(sum(p['mw'] for p in yes), True)}) and {len(no)} were refused "
                        f"({size(sum(p['mw'] for p in no), True)}). Most refusals were {KIND[kinds[0][0]][0]} ({kinds[0][1]}). The most refusals: {top_say} ({regions[top]}).")}


SERIES = {'coming': story_coming, 'switched': story_switched, 'batteries': story_batteries, 'blocked': story_blocked}
SLOW = ('switched', 'batteries', 'blocked')  # national stories that only move when the database does (monthly): once in 6 weeks
SLOW_DAYS = 42


def pick_series(history):
    import datetime
    told, today = {}, datetime.date.today()
    for row in history:
        parts = str(row.get('type', '')).split('|')
        if parts[0] == 'reel' and len(parts) > 2 and parts[1] == 'coming':
            for q in parts:
                if q.startswith('series:'):
                    try:
                        told[q[7:]] = max(told.get(q[7:], datetime.date.min), datetime.date.fromisoformat(str(row.get('day'))[:10]))
                    except ValueError:
                        told.setdefault(q[7:], datetime.date.min)
    due = [k for k in SLOW if k not in told or (today - told[k]).days >= SLOW_DAYS]
    return due[0] if due else 'coming'


def make(work, ff, history=(), say=None, series=None, region=None):
    """Draw one of the four data Reels into work/f0000.jpg ... Returns info shaped like footage.make's, or None."""
    series = series or ('coming' if region else pick_series(history))  # a named region means its own Reel
    st = story_coming(history, region) if series == 'coming' else SERIES[series](history)
    if not st and series != 'coming':
        st = story_coming(history, region)
    if not st:
        return None
    import voice
    f, accent = st['f'], st['accent']
    voices, frame, first_frame = [], 0, None
    for n, (headline, line, (v0, v1, shown, pin, pulse)) in enumerate(st['scenes']):
        path = work / f'voice{n}.wav'
        secs = say(line, path) if say else None
        words = voice.words(line, path, secs) if secs else voice.guess_words(line, 3.2)
        length = max(2.6, (secs or 3.4) + .4)
        start = frame
        frame += map_frames(f, length, work, start, v0, v1, shown, pin, pulse)
        if first_frame is None:
            first_frame = Image.open(work / f'f{start + 8:04d}.jpg').copy()
        if secs:
            voices.append((start / FPS, path))
        groups = footage.chunks(words)
        for i in range(start, frame):
            at = (i - start) / FPS
            cap = next((g for g in reversed(groups) if g[0][0] <= at), groups[0] if groups else [])
            lit = max((q for q, w in enumerate(cap) if w[0] <= at), default=-1)
            footage.overlay(work / f'f{i:04d}.jpg', headline, accent, cap, lit, at, st['kicker'] if n == 0 else '', '')
    end_secs = footage.END_SECONDS
    if say:
        cta = work / 'voice_cta.wav'
        got = say(footage.CTA_LINE, cta)
        if got:
            voices.append((frame / FPS + .3, cta))
            end_secs = max(end_secs, got + .9)
    frame += footage.end_card(work, frame, st['ask'], accent, end_secs)
    return {'format': 'coming', 'series': st['series'], 'topic': st['topic'], 'frames': frame, 'seconds': frame / FPS, 'thumb': 300, 'caption': st['caption'],
            'ask': st['ask'], 'voices': voices, 'headline': st['headline'], 'kicker': st['kicker'], 'number': None, 'colour': 'green',
            'cover_frame': first_frame, 'hook': st['series'], 'hookStyle': 'data', 'focus': None, 'region': st['topic'] if st['series'] == 'coming' else None,
            'signoff': '\n\nSee where your power comes from: wheresmyenergyfrom.co.uk (link in bio)\n\n#energy #renewables #uk #electricity'}
