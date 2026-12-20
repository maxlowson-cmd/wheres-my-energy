"""Backup for the regional forecast feed. When it goes down, carry on from the last good forecast we published, so the site
and the postcode search keep working. Each time of day takes its value from the most recent stored day, and the page labels
the figures an estimate with the time of our last real update."""
import datetime as dt, json, os, re, urllib.request

SITES = ['https://www.wheresmyenergyfrom.co.uk', 'https://wheresmyenergyfrom.co.uk']
SLOT = dt.timedelta(minutes=30)
MAX_AGE = dt.timedelta(days=7)  # older than this, a repeated day would mislead, so the build fails and the outage banner shows


def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'wme-build-backup/1.0', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode('utf8')


def from_page(html):
    """The forecast inside a published home page (const SNAPSHOT = {...};)."""
    m = re.search(r'const SNAPSHOT = ', html)
    if not m:
        raise ValueError('no SNAPSHOT in page')
    snap, _ = json.JSONDecoder().raw_decode(html, m.end())
    return {k: snap[k] for k in ('taken', 'start', 'regions', 'mix')}


def last_good():
    """The last good forecast: a local file if FORECAST_BACKUP_FILE is set (tests), else forecast.json, else the home page."""
    if os.environ.get('FORECAST_BACKUP_FILE'):
        text = open(os.environ['FORECAST_BACKUP_FILE'], encoding='utf8').read()
        return (from_page(text) if 'const SNAPSHOT' in text else json.loads(text)), 'file'
    errors = []
    for site in SITES:
        for path, parse in (('/forecast.json', json.loads), ('/', from_page)):
            try:
                return parse(_get(site + path)), site + path
            except Exception as e:  # noqa: BLE001
                errors.append(f'{site}{path}: {e!r}'[:200])
    raise RuntimeError('no backup forecast: ' + '; '.join(errors))


def parse_t(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00'))


def extend(src, start, end):
    """Stored per-slot lists, laid out from start to end; each slot repeats the latest stored day for that time of day
    (a time of day not stored at all holds the latest stored value)."""
    s0 = parse_t(src['start'])
    n = min(len(v) for v in src['regions'].values())
    if n < 24:  # under half a day is too little to estimate from
        raise ValueError(f'backup forecast too short ({n} slots)')
    count = -(-(end - start) // SLOT)
    idx = []
    for k in range(count):
        j = (start + k * SLOT - s0) // SLOT
        if j >= n:
            j -= -(-(j - n + 1) // 48) * 48  # step back whole days until inside the stored range
        if j < 0:
            j = n - 1  # a time of day the stored part-day doesn't reach: hold its latest value
        idx.append(j)
    regions = {int(i): [v[j] for j in idx] for i, v in src['regions'].items()}
    mix = {int(i): [v[j] for j in idx] for i, v in src['mix'].items()}
    return regions, mix


def estimate(midnight, now):
    src, via = last_good()
    if now - parse_t(src['taken']) > MAX_AGE:
        raise RuntimeError(f"backup forecast too old ({src['taken']})")
    regions, mix = extend(src, midnight, now + dt.timedelta(hours=48))
    return {'taken': src['taken'], 'start': midnight.strftime('%Y-%m-%dT%H:%MZ'), 'regions': regions, 'mix': mix, 'via': via,
            'source': src}
