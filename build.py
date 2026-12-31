"""Fetch the 48-hour regional carbon forecast plus GB grid data, and write index.html from template.html + lookup.json."""
from html import escape as esc_html
import json, pathlib, shutil, subprocess, sys, time, urllib.error, urllib.request, datetime as dt, collections

HERE = pathlib.Path(__file__).resolve().parent
FUELS = ['gas', 'wind', 'nuclear', 'imports', 'biomass', 'solar', 'hydro', 'coal', 'other']

# 1. regional forecast and fuel mix, per half hour
now = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0)


def last_sunday(year, month):
    d = dt.date(year, month + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def uk_offset(t):
    start = dt.datetime.combine(last_sunday(t.year, 3), dt.time(1), dt.timezone.utc)
    end = dt.datetime.combine(last_sunday(t.year, 10), dt.time(1), dt.timezone.utc)
    return dt.timedelta(hours=1) if start <= t < end else dt.timedelta(0)


today_uk = (now + uk_offset(now)).date()
def uk_midnight(day):
    guess = dt.datetime.combine(day, dt.time(0), dt.timezone.utc)
    return guess - uk_offset(guess - dt.timedelta(hours=2))


midnight = uk_midnight(today_uk)
yesterday = uk_midnight(today_uk - dt.timedelta(days=1))
def fetch(req):
    """Open a URL, retrying one-off server errors and timeouts rather than failing the whole build."""
    for attempt in range(4):
        try:
            return urllib.request.urlopen(req, timeout=60)
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 3 or (isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429):
                raise
            time.sleep(5 * (attempt + 1))


url = f'https://api.carbonintensity.org.uk/regional/intensity/{midnight:%Y-%m-%dT%H:%MZ}/fw48h'
req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'when-to-run/1.0'})
try:
    with fetch(req) as r:
        rows = [x for x in json.load(r)['data'] if x['from'] >= midnight.strftime('%Y-%m-%dT%H:%MZ')]
    if rows and len(rows) < 96:  # the feed cuts a window short at the new year (31 Dec 2026), so ask again from just past where it stopped (asking from its last slot returns nothing new)
        with fetch(urllib.request.Request(f"https://api.carbonintensity.org.uk/regional/intensity/{dt.datetime.fromisoformat(rows[-1]['to'].replace('Z', '+00:00')) + dt.timedelta(minutes=30):%Y-%m-%dT%H:%MZ}/fw24h", headers=req.headers)) as r:
            rows += [x for x in json.load(r)['data'] if x['from'] > rows[-1]['from']]
except Exception as e:  # noqa: BLE001  the feed has gone down or sent back nothing ({} or an empty list)
    print('regional forecast unavailable:', repr(e)[:200])
    rows = []
regions = {i: [] for i in range(1, 15)}
mix = {i: [] for i in [*range(1, 15), 18]}  # 18 is the whole of Great Britain
for row in rows:
    for reg in row['regions']:
        i = reg['regionid']
        if i in regions:
            regions[i].append(reg['intensity']['forecast'])
        if i in mix:
            perc = {m['fuel']: m['perc'] for m in reg['generationmix']}
            mix[i].append([round(perc.get(f, 0)) for f in FUELS])
backup = None
if not rows or len(rows) < 48 or not all(regions.values()):
    # Backup: the feed is down, so carry on from the last good forecast we published (forecast.json, else the page itself),
    # repeating its most recent day for each time of day. The page keeps the old 'taken' and labels the figures an estimate.
    import forecast_backup
    backup = forecast_backup.estimate(midnight, now)
    regions, mix = backup['regions'], backup['mix']
    print('BACKUP: regional forecast estimated from our last good update', backup['taken'], 'via', backup['via'])

# 2. GB-wide stations, imports and prices, from refresh.py
subprocess.run([sys.executable, str(HERE / 'refresh.py')], check=True, stdout=subprocess.DEVNULL)
grid = json.loads((HERE / 'grid_snapshot.json').read_text(encoding='utf8'))
imports = collections.Counter()
for m in grid['mix_now']:
    if m['group'] == 'Imports' and m['mw'] > 0:
        imports[m['fuel'].split(' (')[0]] += m['mw']
top_import = imports.most_common(1)[0][0] if imports else None
B = 'https://data.elexon.co.uk/bmrs/api/v1'
def get(u):
    with fetch(urllib.request.Request(u, headers={'Accept': 'application/json', 'User-Agent': 'where-my-energy/1.0'})) as r:
        return json.load(r)['data']
system = {x['startTime']: float(x['systemSellPrice']) for day in (today_uk - dt.timedelta(days=1), today_uk) for x in get(f'{B}/balancing/settlement/system-prices/{day}?format=json')}
market = {x['startTime']: x['price'] for x in get(f"{B}/datasets/MID?from={yesterday:%Y-%m-%dT%H:%MZ}&to={now:%Y-%m-%dT%H:%MZ}&format=json") if x['dataProvider'] == 'APXMIDP' and x['price']}
first = yesterday.strftime('%Y-%m-%dT%H:%M:00Z')
prices = [{'t': t, 'p': round(market.get(t, system[t]), 2)} for t in sorted(system) if t >= first]

snapshot = {'taken': backup['taken'] if backup else now.strftime('%Y-%m-%dT%H:%M:00Z'), 'start': backup['start'] if backup else rows[0]['from'], 'regions': regions, 'mix': mix, 'fuels': FUELS,
            'topImport': top_import, 'prices': prices, 'year': json.loads((HERE / 'year.json').read_text(encoding='utf8')),
            'annual': {y: v['mix'] for y, v in json.loads((HERE / 'social' / 'annual_mix.json').read_text(encoding='utf8'))['years'].items()},  # Britain year by year, for the seven-years Reel
            'world': json.loads((HERE / 'social' / 'world.json').read_text(encoding='utf8'))}  # Britain and the world, refreshed by tools/fetch_world.py

lookup = json.loads((HERE / 'lookup.json').read_text())
lookup['areas'].update({'EC': 13, 'WC': 13})  # central London; the API only accepts these with a letter suffix (EC1A)

if backup:
    snapshot['backup'] = True  # the page says these are estimates, never current figures
subprocess.run([sys.executable, '-I', str(HERE / 'model.py')], check=True, stdout=subprocess.DEVNULL)
subprocess.run([sys.executable, '-I', str(HERE / 'regions.py')], check=True, stdout=subprocess.DEVNULL)
m = json.loads((HERE / 'map.json').read_text(encoding='utf8'))
subprocess.run([sys.executable, '-I', str(HERE / 'member_data.py')], check=True, stdout=subprocess.DEVNULL)
subprocess.run([sys.executable, '-I', str(HERE / 'gas_data.py')], check=True, stdout=subprocess.DEVNULL)

import assemble
page = assemble.page(snapshot, m, lookup, (HERE / 'member.json').read_text(encoding='utf8'), (HERE / 'gas.json').read_text(encoding='utf8'))
(HERE / 'index.html').write_text(page, encoding='utf8')

# the public website: a complete document (index.html above is the same page without its <head>)
TITLE = "Where's My Energy From?"
DESCRIPTION = "Type your postcode to see what's powering your area right now, where your gas came from and the cleanest time to run the washing. Free across Britain."  # under 155 characters so it isn't cut off
SEARCH_TITLE = "Where's My Energy From? What powers your postcode"  # the line a search result shows, kept under 60 characters so Google doesn't cut it off; shares keep the plain name
SITE = 'https://www.wheresmyenergyfrom.co.uk/'
# the icon as real files, linked from every page: search engines only show an icon they can download
ICONS = '<link rel="manifest" href="/manifest.webmanifest">\n<meta name="theme-color" content="#0a1b17">\n<link rel="icon" href="/favicon.ico" sizes="48x48">\n<link rel="icon" href="/favicon.svg" type="image/svg+xml">\n<link rel="icon" href="/icon-192.png" type="image/png" sizes="192x192">\n<link rel="apple-touch-icon" href="/apple-touch-icon.png">'
# tells search engines the site's name (shown above the result instead of the bare address), its logo and its Instagram
SCHEMA = json.dumps({'@context': 'https://schema.org', '@graph': [
    {'@type': 'WebSite', '@id': SITE + '#website', 'name': TITLE, 'alternateName': ['Wheres My Energy From', 'wheresmyenergyfrom.co.uk'], 'url': SITE},
    {'@type': 'Organization', '@id': SITE + '#org', 'name': TITLE, 'url': SITE, 'logo': SITE + 'icon-512.png', 'sameAs': ['https://www.instagram.com/wheresmyenergyfrom/']},
    {'@type': 'WebApplication', 'name': TITLE, 'url': SITE, 'applicationCategory': 'UtilitiesApplication', 'operatingSystem': 'Any', 'areaServed': 'GB', 'isAccessibleForFree': True,
     'offers': {'@type': 'Offer', 'price': '0', 'priceCurrency': 'GBP'}, 'publisher': {'@id': SITE + '#org'}}]}, ensure_ascii=False).replace('</', '<\\/')
ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Ccircle cx='16' cy='16' r='16' fill='%2306704b'/%3E%3Cpath d='M18 5 9 18h6l-1 9 9-13h-6z' fill='%23f2fbf7'/%3E%3C/svg%3E"
split = page.index('</style>') + len('</style>')
head, body = page[:split], page[split:]
head = head.replace('<meta name="claude:viewport-fit-sides" content="cover">\n', '').replace('<meta charset="utf-8">\n', '')
head = head.replace(f'<title>{TITLE}</title>\n', '')
beacon = '<script defer src="hit.js" data-page="home"></script>'
document = f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{SEARCH_TITLE}</title>
<meta name="description" content="{DESCRIPTION}">
<meta property="og:title" content="{TITLE}">
<meta property="og:description" content="{DESCRIPTION}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{TITLE}">
<meta property="og:locale" content="en_GB">
<meta property="og:url" content="https://www.wheresmyenergyfrom.co.uk/">
<link rel="canonical" href="https://www.wheresmyenergyfrom.co.uk/">
<meta name="theme-color" content="#06704b">
<meta property="og:image" content="https://www.wheresmyenergyfrom.co.uk/share.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
{ICONS}
<script type="application/ld+json">{SCHEMA}</script>
<style>:root{{color-scheme:light;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}}body{{margin:0}}img{{max-width:100%}}</style>
{head}
</head>
<body>
{body}
{beacon}
</body>
</html>
"""
(HERE / 'site').mkdir(exist_ok=True)
(HERE / 'site' / 'index.html').write_text(document, encoding='utf8')
BRANDBAR = ('<a href="/" style="display:flex;width:max-content;align-items:center;gap:.5rem;text-decoration:none;font-weight:800;margin-bottom:1rem;color:inherit">'
            '<svg width="34" height="34" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="16" fill="#06704b"/><path d="M18 5 9 18h6l-1 9 9-13h-6z" fill="#f2fbf7"/></svg><span>Where\'s My Energy From?</span></a>')  # the logo at the top of every extra page
import places  # for the floating search button
for extra in (HERE / 'pages').glob('*.html'):
    (HERE / 'site' / extra.name).write_text(extra.read_text(encoding='utf8').replace('</title>\n', '</title>\n' + ICONS + '\n', 1).replace('<main>', '<main>\n' + BRANDBAR, 1).replace('</body>', places.FLOAT_SEARCH + '</body>', 1), encoding='utf8')
for icon in ('favicon.ico', 'favicon.svg', 'icon-192.png', 'icon-512.png'):
    shutil.copy(HERE / 'brand' / icon, HERE / 'site' / icon)
shutil.copy(HERE / 'brand' / 'share_preview.png', HERE / 'site' / 'share.png')
shutil.copy(HERE / 'gas_net.json', HERE / 'site' / 'gas_net.json')
shutil.copy(HERE / 'data' / 'world_map.json', HERE / 'site' / 'world_map.json')  # outlines for the 'UK and the world' map, made by tools/make_world_map.py
shutil.copy(HERE / 'member.json', HERE / 'site' / 'member.json')
# lets phones add the site to the home screen like an app
(HERE / 'site' / 'manifest.webmanifest').write_text(json.dumps({'name': "Where's My Energy From?", 'short_name': 'My Energy', 'start_url': '/?from=home', 'display': 'standalone',
    'background_color': '#0a1b17', 'theme_color': '#0a1b17', 'icons': [{'src': '/icon-192.png', 'sizes': '192x192', 'type': 'image/png'}, {'src': '/icon-512.png', 'sizes': '512x512', 'type': 'image/png'}]}), encoding='utf8')  # the next build falls back to this if a price source fails
shutil.copy(HERE / 'pages' / 'hit.js', HERE / 'site' / 'hit.js')
shutil.copy(HERE / 'pages' / 'suggest.js', HERE / 'site' / 'suggest.js')  # place suggestions as you type a town
shutil.copy(HERE / 'brand' / 'apple_touch_icon.png', HERE / 'site' / 'apple-touch-icon.png')  # the icon a phone shows when the site is added to the home screen
# a page for every postcode area, written as plain text so search engines can read each area's answer
import places, stations
FACTS = json.loads((HERE / 'social' / 'facts.json').read_text(encoding='utf8'))
try:  # the station pages are extra: if they break, the rest of the site still publishes
    CATALOGUE = stations.catalogue(FACTS)  # every power station and new project, so the area pages can link to their pages
except Exception as e:
    print('station pages skipped:', repr(e)); CATALOGUE = None
AREA_PAGES, AREAS, SUPPLY = places.build(snapshot, m['geo'], lookup, HERE / 'site', ICONS, FACTS, stations.links(CATALOGUE) if CATALOGUE else {})
# a page for every power station (live output) and every big new project, plus the future energy page
STATION_PAGES = []
if CATALOGUE:
    try:
        STATION_PAGES = stations.build(CATALOGUE, AREAS, SUPPLY, snapshot, HERE / 'site', ICONS, FACTS, sum(x['mw'] for x in grid['mix_now'] if x['mw'] > 0))
    except Exception as e:
        print('station pages skipped:', repr(e))
import datacentres
try:  # planned data centres on a map, from data/data_centres.json
    STATION_PAGES += datacentres.build(HERE / 'site', ICONS, FACTS, sum(x['mw'] for x in grid['mix_now'] if x['mw'] > 0), snapshot['taken'], CATALOGUE)
except Exception as e:
    print('data centre page skipped:', repr(e))
import water
try:  # where your tap water comes from, from data/water.json
    STATION_PAGES += water.build(HERE / 'site', ICONS, snapshot['taken'])
except Exception as e:
    print('water page skipped:', repr(e))
# let search engines find every page
if stations.SHOWCASE and datacentres.CARD:  # data centres get the third card
    stations.SHOWCASE = stations.SHOWCASE.replace('</section>', datacentres.CARD + '\n</section>', 1)
if stations.SHOWCASE:  # the home page shows off the station and future pages, under the search
    home = HERE / 'site' / 'index.html'
    home.write_text(home.read_text(encoding='utf8').replace('<!--SHOWCASE-->', stations.SHOWCASE, 1), encoding='utf8')
PAGES = ['', 'method.html', 'privacy.html', 'credits.html'] + AREA_PAGES + STATION_PAGES
(HERE / 'site' / 'robots.txt').write_text('User-agent: *\nAllow: /\n\nSitemap: https://www.wheresmyenergyfrom.co.uk/sitemap.xml\n', encoding='utf8')
(HERE / 'site' / 'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + ''.join(f'  <url><loc>https://www.wheresmyenergyfrom.co.uk/{p}</loc><lastmod>{snapshot["taken"][:10]}</lastmod></url>\n' for p in PAGES) + '</urlset>\n', encoding='utf8')
credit_rows = '\n'.join(f'''  <li><strong>{esc_html(p['place'])}</strong>: <a href="{esc_html(p['source'])}">{esc_html(p['title'])}</a> by {esc_html(p['artist'])}, <a href="{esc_html(p['license_url'] or p['source'])}">{esc_html(p['license'])}</a></li>''' for p in sorted(json.loads((HERE / 'social' / 'photos.json').read_text(encoding='utf8')), key=lambda p: p['place']))
credits_page = (HERE / 'pages' / 'method.html').read_text(encoding='utf8')
credits_page = credits_page[:credits_page.index('<main>')] + f'''<main>
  {BRANDBAR}
  <a href="./">&#8592; Back to the site</a>
  <h1>Photo credits</h1>
  <p>The photos on our Instagram posts come from Wikimedia Commons, and we're grateful to the photographers who share them. We crop each one and add words on top. Our edited versions of the CC BY-SA photos are shared under the same licence as the original. The photos show real sites, but they don't mean your power came from that place.</p>
  <ul>
{credit_rows}
  </ul>
</main>
</body>
</html>
'''
(HERE / 'site' / 'credits.html').write_text(credits_page.replace("How it works | Where's My Energy From?", "Photo credits | Where's My Energy From?").replace('</title>', '</title>\n' + ICONS, 1), encoding='utf8')
# the last good regional forecast, so a later build can carry on if the feed goes down (a backup build passes the original on)
(HERE / 'site' / 'forecast.json').write_text(json.dumps(backup['source'] if backup else {'taken': snapshot['taken'], 'start': snapshot['start'], 'regions': regions, 'mix': mix},
                                                        separators=(',', ':')), encoding='utf8')
(HERE / 'site' / 'build-info.json').write_text(json.dumps({'taken': snapshot['taken'], 'built': now.isoformat()}), encoding='utf8')  # an outage banner says how old the figures are
print('OK' + (' (BACKUP estimate)' if backup else ''), snapshot['taken'], 'slots', len(rows) or len(regions[1]), 'bytes', len(page.encode('utf8')), 'top import', top_import)
