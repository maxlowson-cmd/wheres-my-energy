"""Build the site page from fixed, made-up data, offline, so Reels can be drawn and checked without the live site.

build_page(folder, tweak=None) runs the real map and region scripts (on the repo's data/, with no live stations) and fills
template.html through assemble.page, exactly as build.py does, but with the snapshot below in place of the live feeds.
tweak(snapshot) can change the snapshot first, to set up a particular day.
"""
import datetime as dt, json, math, os, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FUELS = ['gas', 'wind', 'nuclear', 'imports', 'biomass', 'solar', 'hydro', 'coal', 'other']
SLOT = dt.timedelta(minutes=30)
# each region's mix at midnight, roughly as a windy winter day looks: Scotland mostly wind, South Wales mostly gas
BASE = {1: (2, 88, 0, 0, 2, 0, 8, 0, 0), 2: (3, 62, 30, 1, 1, 0, 3, 0, 0), 3: (12, 40, 30, 8, 6, 0, 2, 0, 2), 4: (10, 38, 24, 20, 6, 0, 1, 0, 1),
        5: (22, 30, 6, 6, 34, 0, 0, 0, 2), 6: (28, 34, 12, 10, 12, 0, 2, 0, 2), 7: (64, 12, 2, 10, 6, 0, 4, 0, 2), 8: (40, 26, 10, 12, 10, 0, 0, 0, 2),
        9: (36, 30, 12, 8, 12, 0, 0, 0, 2), 10: (30, 36, 10, 14, 8, 0, 0, 0, 2), 11: (38, 26, 18, 10, 6, 0, 0, 0, 2), 12: (34, 28, 20, 12, 4, 0, 0, 0, 2),
        13: (42, 22, 8, 20, 6, 0, 0, 0, 2), 14: (32, 28, 10, 24, 4, 0, 0, 0, 2), 18: (24, 42, 13, 10, 8, 0, 2, 0, 1)}


def uk_midnight(now):
    import zoneinfo
    uk = now.astimezone(zoneinfo.ZoneInfo('Europe/London'))
    return uk.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc)


def row_at(base, slot):
    """Wind eases through the day while solar has a small midday hump and gas fills the gap; rows add up to 100."""
    hour = slot / 2 % 24
    sun = max(0.0, math.sin((hour - 8) / 8 * math.pi)) * 10
    calm = 0.75 + 0.25 * math.cos(slot / 96 * 2 * math.pi)
    r = list(base)
    wind = r[1] * calm
    r[0] += r[1] - wind - sun * .6
    r[1], r[5] = wind, r[5] + sun
    r[0] = max(r[0], 0)
    total = sum(r)
    out = [round(v * 100 / total) for v in r]
    out[0] += 100 - sum(out)
    return out


def snapshot(now=None, slots=96):
    now = (now or dt.datetime.now(dt.timezone.utc)).replace(second=0, microsecond=0)
    start = uk_midnight(now)
    mix = {i: [row_at(BASE[i], k) for k in range(slots)] for i in BASE}
    regions = {i: [max(10, round(sum(r[f] * w for f, w in ((0, 3.9), (3, 2), (4, .9), (8, 3)))) ) for r in mix[i]] for i in range(1, 15)}
    # dearer when the wind is low, as on a real day (gas fills the gap); yesterday's half is a plain wave
    prices = [{'t': (start - dt.timedelta(days=1) + k * SLOT).strftime('%Y-%m-%dT%H:%M:00Z'), 'p': round((70 + 30 * math.sin(k / 8)) if k < 48 else 150 - 1.6 * mix[18][k - 48][1], 2)} for k in range(96)]
    return {'taken': now.strftime('%Y-%m-%dT%H:%M:00Z'), 'start': start.strftime('%Y-%m-%dT%H:%MZ'), 'regions': regions, 'mix': mix, 'fuels': FUELS,
            'topImport': 'France', 'prices': prices, 'year': json.loads((ROOT / 'year.json').read_text(encoding='utf8')),
            'annual': {y: v['mix'] for y, v in json.loads((ROOT / 'social' / 'annual_mix.json').read_text(encoding='utf8'))['years'].items()},
            'world': json.loads((ROOT / 'social' / 'world.json').read_text(encoding='utf8'))}


def map_data(folder):
    """map.json and regions.svg from the real scripts, run in a scratch copy so nothing in the repo is overwritten."""
    folder = pathlib.Path(folder)
    work = folder / 'model'
    if (work / 'map.json').exists() and (work / 'regions.svg').exists():
        return json.loads((work / 'map.json').read_text(encoding='utf8')), (work / 'regions.svg').read_text(encoding='utf8')
    work.mkdir(parents=True, exist_ok=True)
    for f in ('model.py', 'regions.py'):
        shutil.copy(ROOT / f, work / f)
    if not (work / 'data').exists():
        os.symlink(ROOT / 'data', work / 'data')
    (work / 'units_all.json').write_text(json.dumps(UNITS))
    (work / 'grid_snapshot.json').write_text('{"mix_now": []}')
    for f in ('model.py', 'regions.py'):
        subprocess.run([sys.executable, '-I', str(work / f)], check=True, stdout=subprocess.DEVNULL, cwd=work)
    return json.loads((work / 'map.json').read_text(encoding='utf8')), (work / 'regions.svg').read_text(encoding='utf8')


UNITS = [{'unit': u, 'mw': mw, 'fuel': f} for u, mw, f in (('T_PEMB-11', 1800, 'Gas'), ('T_GRAI-6', 1100, 'Gas'), ('T_STAY-1', 1500, 'Gas'), ('T_KEAD-1', 700, 'Gas'), ('T_SCCL-1', 900, 'Gas'),
                                                          ('T_HOWAO-1', 1100, 'Wind'), ('T_WLNYW-1', 600, 'Wind'), ('T_SIZB-1', 1150, 'Nuclear'), ('T_DRAXX-1', 1600, 'Biomass'))]
MEMBER = json.dumps({'agile': {}, 'go': {}, 'regions': {str(i): [] for i in range(1, 15)}, 'days': []})
def gas_now():
    """Gas landing at three terminals, with where it came from, as gas_data.py writes it."""
    T = lambda name, xy, flow, mix, frm: {'name': name, 'xy': xy, 'flow': flow, 'mix': mix, 'from': frm}
    return json.dumps({'taken': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:00Z'), 'lngTop': ['US', 70], 'terminals': [
        T('Easington', [138.2, -39.4], 60.0, {'norway': 50.0, 'uk': 10.0}, {'norway': {'xy': [254.4, 486.5], 'label': 'Norway'}, 'uk': {'xy': [235.6, -11.1], 'label': 'North Sea'}}),
        T('St Fergus', [11.0, 395.6], 40.0, {'norway': 30.0, 'uk': 10.0}, {'norway': {'xy': [276.0, 619.1], 'label': 'Norway'}, 'uk': {'xy': [143.6, 464.4], 'label': 'North Sea'}}),
        T('Milford Haven', [-201.2, -253.4], 20.0, {'lng': 20.0}, {'lng': {'xy': [-381.3, -420.3], 'label': 'Tanker'}})]})


def news_slots(now=None, days=200):
    """A made-up year of half hours: wind rises and falls over weeks, and yesterday is the windiest in two months."""
    sys.path.insert(0, str(ROOT / "social"))
    import news
    now = now or dt.datetime.now(dt.timezone.utc)
    end = now.astimezone(news.LONDON).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc)
    out = []
    for k in range(days * 48):
        t = end - dt.timedelta(minutes=30 * (days * 48 - k))
        d = k // 48
        wind = 30 + 18 * math.sin(d / 9) + 10 * math.sin(k / 15) + (35 if d == days - 1 else 0)
        wind = max(2, min(80, wind))
        gas = max(3, 60 - wind)
        row = [gas, wind, 15, 8, 5, max(0, 6 * math.sin((k % 48 - 12) / 24 * math.pi)), 1, 0, 0]
        regs = {i: [v * (0.6 + i / 20) if f == 1 else v for f, v in enumerate(row)] for i in range(1, 15)}
        regs[18] = row
        out.append((t.strftime('%Y-%m-%dT%H:%MZ'), regs))
    return out


def news_story(now=None):
    sys.path.insert(0, str(ROOT / "social"))
    import news
    return news.story(news_slots(now))


def test_now():
    """Mid-afternoon UK time today: the price Reel needs 8 hours of today and a real wind swing, so tests run at a fixed
    hour (the page clock is pinned to it too) and pass whatever time CI runs."""
    import zoneinfo
    uk = dt.datetime.now(zoneinfo.ZoneInfo('Europe/London')).replace(hour=15, minute=0, second=0, microsecond=0)
    return uk.astimezone(dt.timezone.utc)


def build_page(folder, tweak=None, now=None):
    """Write folder/index.html and return its file:// URL."""
    import assemble
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    m, svg = map_data(folder)
    snap = snapshot(now)
    if tweak:
        tweak(snap)
    lookup = json.loads((ROOT / 'lookup.json').read_text(encoding='utf8'))
    html = assemble.page(snap, m, lookup, MEMBER, gas_now(), regions_svg=svg)
    # yesterday's news, from a made-up year: the Reel agent fetches the real one and sets window.REEL_NEWS the same way
    html = html.replace('<script', f'<script>window.REEL_NEWS = {json.dumps(news_story(now))};</script><script', 1)
    (folder / 'index.html').write_text(html, encoding='utf8')
    return (folder / 'index.html').as_uri()
