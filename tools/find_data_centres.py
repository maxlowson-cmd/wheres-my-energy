"""Find data centre projects in Great Britain that data/data_centres.json doesn't list yet.

No single list of them exists: Ofgem counts 373 data centre projects in the grid queue (Dec 2026) but keeps the names
confidential. So this reads the public records that name them, from the places a data centre has to go through:
- planning applications from every council (PlanIt, which copies about 424 councils' registers, Scotland and Wales included),
  including screening and scoping requests, which often show up a year or more before the news;
- national planning: section 35 directions that send a data centre to the nationally significant regime (GOV.UK);
- Environment Agency permits for the backup generators (GOV.UK), which carry the site postcode.
It groups the applications into sites, marks the sites the page already has (known_as), and writes them all to
data/data_centre_candidates.json. A person or Claude checks each candidate before it goes on the page.
Each run also lists under "new" the applications that weren't there the run before, next to sites the page already has
too: data centres cluster (Park Royal, Slough, Iver), so a second scheme beside a known one would otherwise be missed.

Runs monthly in GitHub Actions (.github/workflows/data_centres.yml); a cloud session needs www.planit.org.uk allowed in its network settings.
--dump also prints every matching application, one JSON line each, so they can be read from the job log.
"""
import collections, datetime as dt, json, math, pathlib, re, sys, time, urllib.parse, urllib.request

HERE = pathlib.Path(__file__).resolve().parent.parent
UA = {'User-Agent': 'wheres-my-energy/1.0 (+https://www.wheresmyenergyfrom.co.uk/data-centres/)'}
PLANIT = 'https://www.planit.org.uk/api/applics/json'
SEARCH = '"data centre" or "data center" or "data centres" or datacentre or "data hall" or hyperscale'
# applications that mention a data centre but don't propose one
NOISE = re.compile(r'discharge|non[- ]material|minor[- ]material|variation of condition|details pursuant|approval of details|'
                   r'advertisement|signage|\bsign\b|tree|telecom|mast|antenna|cctv|fence|gates?\b|lawful development|certificate of lawful|'
                   r'prior approval|listed building|solar panels? on|roof[- ]?mounted|server room|comms room|change of use of (?:a|the) (?:shop|unit)', re.I)
FIELDS = 'uid,name,area_name,start_date,decided_date,app_state,app_type,app_size,address,postcode,description,location_x,location_y,link,url'
PAGE = 600  # PlanIt allows up to 5000 records or 1000 kB a request; these fields come to about 1.2 kB a record
DC = re.compile(r'data ?cent(?:re|er)s?|datacent|hyperscale|data hall|\bAI (?:campus|factory|data)', re.I)
EARLY = re.compile(r'screening|scoping|pre-?app', re.I)
MAIN = re.compile(r'full|outline|hybrid|reserved', re.I)  # the application itself, not a condition or a neighbour's consultation
# words too common in addresses to show two records are the same site
COMMON = set('land site former road lane street avenue close drive way park farm estate industrial business data centre centres campus '
             'london north south east west adjacent adjoining near between both sides unit units plot phase new hall house limited'.split())
MW = re.compile(r'(\d{1,4}(?:[.,]\d+)?)\s?(MW|megawatts?|GW|gigawatts?)\b', re.I)
OPERATORS = ('data centre', 'data center', 'datacentre', 'amazon data services', 'equinix', 'virtus', 'cyrusone', 'vantage', 'kao data',
             'global switch', 'telehouse', 'ntt global', 'ark data', 'pure data', 'colt data', 'yondr', 'iron mountain', 'digital realty',
             'microsoft', 'google', 'qts', 'nscale', 'latos', 'apatura', 'cloudhq', 'ada infrastructure', 'green mountain', 'edgeconnex',
             'global technical realty', 'era4', 'deep green')


def get(url, tries=4):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get('Retry-After') or 65)
                print(f'  {e.code}, waiting {wait}s'); time.sleep(min(wait, 300)); continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            print('  retry after', e); time.sleep(30)
    raise RuntimeError('gave up on ' + url)


def km(a, b):
    dlat, dlon = math.radians(b[0] - a[0]), math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a[0])) * math.cos(math.radians(b[0])) * math.sin(dlon / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def planit(since):
    """Every planning application since `since` whose description mentions a data centre. PlanIt asks for about one request a minute."""
    out, page = [], 1
    while True:
        q = {'search': SEARCH, 'start_date': since, 'pg_sz': PAGE, 'page': page, 'compress': 1, 'sort': '-start_date', 'select': FIELDS}
        d = get(PLANIT + '?' + urllib.parse.urlencode(q))
        recs = d.get('records', [])
        out += recs
        print(f'planit page {page}: {len(recs)} of {d.get("total")}')
        if len(recs) < PAGE or len(out) >= (d.get('total') or 0):
            return out
        page += 1
        time.sleep(62)


def point(r):
    lat, lng = r.get('location_y') or r.get('lat'), r.get('location_x') or r.get('lng')
    if lat is None and isinstance(r.get('location'), dict):
        lng, lat = (r['location'].get('coordinates') or [None, None])[:2]
    return (float(lat), float(lng)) if lat and lng else None


def proposals(recs):
    """Keep applications that propose a data centre, not ones that only mention one."""
    keep = []
    for r in recs:
        text = f"{r.get('description') or ''}"
        if not DC.search(text) or NOISE.search(text[:200]) or not point(r):
            continue
        keep.append(r)
    return keep


def sites(recs, seen=frozenset()):
    """Group applications within 1 km of each other in the same council into one site. With `seen` (PlanIt names from
    the last run), each site lists the applications that are new since then."""
    groups = []
    for r in sorted(recs, key=lambda r: r.get('start_date') or ''):
        p = point(r)
        g = next((g for g in groups if g['area'] == r.get('area_name') and km(g['point'], p) < 1), None)
        if not g:
            g = {'area': r.get('area_name'), 'point': p, 'apps': []}
            groups.append(g)
        g['apps'].append(r)
    for g in groups:
        apps = g['apps']
        # The latest full or outline application says where the site is and how far it has got. A later condition or
        # amendment can read "permitted" while the application itself is still undecided.
        main = next((a for a in reversed(apps) if MAIN.search(a.get('app_type') or '')), apps[-1])
        mws = [float(m.group(1).replace(',', '')) * (1000 if m.group(2).upper().startswith('G') else 1) for a in apps for m in MW.finditer(a.get('description') or '')]
        g.update(first=apps[0].get('start_date'), latest=apps[-1].get('start_date'), state=main.get('app_state'), address=main.get('address'),
                 postcode=main.get('postcode') or next((a.get('postcode') for a in reversed(apps) if a.get('postcode')), None), mw=max(mws) if mws else None,
                 early=all(EARLY.search(a.get('description') or '') for a in apps), description=(main.get('description') or '')[:300],
                 main=main.get('uid'), council=main.get('url') or main.get('link'),
                 links=[a.get('link') or a.get('url') for a in apps][-5:], refs=[a.get('uid') or a.get('name') for a in apps][-5:],
                 new=[{'ref': a.get('uid'), 'date': a.get('start_date'), 'type': a.get('app_type'), 'state': a.get('app_state'),
                       'address': a.get('address'), 'description': (a.get('description') or '')[:300], 'link': a.get('url') or a.get('link')}
                      for a in apps if seen and a.get('name') not in seen])
        g['lat'], g['lon'] = (round(x, 5) for x in point(main))
        del g['apps'], g['point']
    return groups


def words(text):
    return set(re.findall(r'[a-z]{4,}', (text or '').lower())) - COMMON


def matcher(known):
    """find(lat, lon, address) gives the page's entry for a site: one within 400 m, or one within 2 km that shares a
    place word with the address. Data centres cluster (Park Royal, Iver, Slough), so distance alone would hide a new
    scheme next to a known one. Only words that one entry alone uses count, so "Iver" or "Acton" don't."""
    df = collections.Counter(w for k in known for w in words(k['name'] + ' ' + k['address']))
    def find(lat, lon, text='', within=2.0):
        mine = {w for w in words(text) if df[w] < 2}
        for k in sorted(known, key=lambda k: km((k['lat'], k['lon']), (lat, lon))):
            d = km((k['lat'], k['lon']), (lat, lon))
            if d > within:
                return None
            if d <= 0.4 or mine & words(k['name'] + ' ' + k['address']):
                return k['name']
        return None
    return find


def govuk(q, extra=''):
    url = f'https://www.gov.uk/api/search.json?q={urllib.parse.quote(q)}&count=1000&fields=title,link,public_timestamp{extra}'
    return get(url)['results']


def permits():
    """Environment Agency permits for data centre backup generators. The postcode is the start of the title."""
    out = []
    for r in govuk('data centre', '&filter_organisations=environment-agency'):
        t = r['title']
        if 'permit' not in t.lower() or not any(o in t.lower() for o in OPERATORS):
            continue
        pcs = re.findall(r'\b([A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2})\b', t.split(':')[0])
        out.append({'title': t, 'postcode': pcs[0] if pcs else None, 'date': r.get('public_timestamp', '')[:10], 'link': 'https://www.gov.uk' + r['link']})
    pcs = [p['postcode'] for p in out if p['postcode']]
    found = {}
    for i in range(0, len(pcs), 100):
        req = urllib.request.Request('https://api.postcodes.io/postcodes', data=json.dumps({'postcodes': pcs[i:i + 100]}).encode(),
                                     headers={'Content-Type': 'application/json', **UA})
        for x in json.load(urllib.request.urlopen(req, timeout=60))['result']:
            if x['result']:
                found[x['query']] = (x['result']['latitude'], x['result']['longitude'])
    for pc in set(pcs) - set(found):  # older permits can carry a postcode that has since been retired
        try:
            x = get('https://api.postcodes.io/terminated_postcodes/' + urllib.parse.quote(pc), tries=1)['result']
            found[pc] = (x['latitude'], x['longitude'])
        except Exception:
            pass
    for p in out:
        if p['postcode'] in found:
            p['lat'], p['lon'] = found[p['postcode']]
    return out


def nationals():
    """Data centres sent to the nationally significant regime (section 35 directions): the biggest ones, often years before building."""
    return [{'title': r['title'], 'date': r.get('public_timestamp', '')[:10], 'link': 'https://www.gov.uk' + r['link']}
            for r in govuk('section 35 direction data centre') if re.search('data cent', r['title'], re.I) and 'Section 35' in r['title']]


def main():
    dump = '--dump' in sys.argv
    since = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--since=')), (dt.date.today() - dt.timedelta(days=3 * 365)).isoformat())
    near_known = matcher(json.loads((HERE / 'data' / 'data_centres.json').read_text(encoding='utf8'))['projects'])
    cand = HERE / 'data' / 'data_centre_candidates.json'
    seen = set(json.loads(cand.read_text(encoding='utf8')).get('seen', [])) if cand.exists() else set()

    out = {'checked': dt.date.today().isoformat(), 'since': since, 'note': __doc__.split('\n\n')[0], 'planning': [], 'permits': [], 'national': [],
           'seen': sorted(seen)}
    try:
        recs = planit(since)
        props = proposals(recs)
        if dump:
            for r in props:
                print('REC ' + json.dumps({k: r.get(k) for k in ('uid', 'name', 'area_name', 'start_date', 'app_state', 'app_type', 'app_size', 'address',
                                                                   'postcode', 'description', 'link', 'url')} | {'pt': point(r)}, ensure_ascii=False))
        for s in sites(props, seen):
            s['known_as'] = near_known(s['lat'], s['lon'], s['address'])
            out['planning'].append(s)
        out['seen'] = sorted(seen | {r['name'] for r in props if r.get('name')})
        print(f'planning: {len(recs)} applications mention a data centre, {len(props)} propose one, {len(out["planning"])} sites, '
              f'{sum(1 for s in out["planning"] if not s["known_as"])} not on the page, '
              f'{sum(len(s["new"]) for s in out["planning"])} applications new since the last run')
    except Exception as e:  # one source down shouldn't lose the others
        print('planning search failed:', repr(e)); out['planning_error'] = repr(e)
    for name, fn in (('permits', permits), ('national', nationals)):
        try:
            out[name] = fn()
            for p in out[name]:
                if p.get('lat'):
                    p['known_as'] = near_known(p['lat'], p['lon'], p['title'].split(':')[0], 1.0)
            print(f'{name}: {len(out[name])}')
        except Exception as e:
            print(f'{name} failed:', repr(e)); out[name + '_error'] = repr(e)
    if dump:
        print('OUT ' + json.dumps(out, ensure_ascii=False))
    (HERE / 'data' / 'data_centre_candidates.json').write_text(json.dumps(out, indent=1, ensure_ascii=False) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
