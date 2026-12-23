"""Save the private dashboard's numbers to a file. Keys come from tools/keys.py (STATS_URL, GOOGLE_SERVICE_ACCOUNT,
SOCIAL_KEY) and are never printed. Runs each morning on GitHub Actions in the private data repo (see OPERATIONS.md), or by hand.

Usage: python dashboard_feed.py <output.json>
"""
import os, json, pathlib, re, sys, urllib.parse, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import keys

link = keys.get('STATS_URL')
key = re.search(r'[?&]key=([^&\s]+)', link).group(1)
base = link.split('/stats')[0]
# the owner's own test postcodes, one per line, kept in the private data repo so they never appear in this public code
tests = pathlib.Path('test_postcodes.txt')
skip = ','.join(x.strip() for x in tests.read_text().splitlines() if x.strip() and not x.startswith('#')) if tests.exists() else ''
request = urllib.request.Request(f'{base}/dashboard?key={key}' + (f'&skip={urllib.parse.quote(skip)}' if skip else ''), headers={'User-Agent': 'wme-dashboard/1.0'})
import dash_ping
try:
    rows = json.load(urllib.request.urlopen(request, timeout=60))
except Exception as e:
    dash_ping.telegram("Numbers dashboard: site counter didn't answer. Ask Claude.")
    raise
try:  # Google's figures are a bonus: if they fail, the rest still updates, and Telegram says Google wasn't read
    import google_feed
    rows += google_feed.rows()
    google = 'google ok'
except Exception as e:
    google = f'google FAILED ({type(e).__name__})'
    dash_ping.telegram("Numbers dashboard updated, but Google figures failed.")


def without_bots(rows):
    """A bot that works through postcodes in order (30 Nov and 6 Dec 2026: 443 and 177 'searches' on days with almost no
    visits) isn't people. Drop those days' search counts, and areas swept in a run (LL70, LL72... all with the same count).
    Every searched district comes through now (for the map), so a run means 4+ districts in one area with the same count
    and numbers no more than 2 apart, not just 4 with the same count: four people in B1, B14, B30 and B90 are real."""
    for r in rows:
        if r['table'] == 'daily' and (r['searches'] or 0) > 30 + 5 * max(r['views'] or 0, r['visits'] or 0):
            r['searches'] = None
    sweep = {}
    for r in rows:
        m = r['table'] == 'area' and re.match(r'([A-Z]+)(\d+)', r['district'])
        if m:
            sweep.setdefault((m[1], r['searches']), []).append((int(m[2]), r))
    bots = set()
    for group in sweep.values():
        group.sort(key=lambda x: x[0])
        run = group[:1]
        for prev, cur in zip(group, group[1:]):
            if cur[0] - prev[0] > 2:
                bots |= {id(r) for _, r in run} if len(run) >= 4 else set()
                run = []
            run.append(cur)
        bots |= {id(r) for _, r in run} if len(run) >= 4 else set()
    return [r for r in rows if id(r) not in bots]


rows = without_bots(rows)


def follow_rows(path=pathlib.Path('follows.json')):
    """The private data repo's follows.json: the day following stopped (with the follower count then) and any exact
    counts from Instagram data downloads (tools/follow_check.py). The dashboard works out organic followers from these."""
    if not path.exists():
        return []
    saved = json.loads(path.read_text(encoding='utf8'))
    base = saved.get('baseline') or {}
    out = [{'table': 'follow_baseline', **{k: base.get(k) for k in ('day', 'followers', 'following')}}] if base.get('day') else []
    keep = ('day', 'followers', 'following', 'mutual', 'not_followed_back', 'not_followed_back_since')
    return out + [{'table': 'follow_check', **{k: c.get(k) for k in keep}} for c in saved.get('checks', [])]


try:
    rows += follow_rows()
except Exception as e:  # a broken follows.json mustn't stop the rest of the numbers
    print('follows.json not read:', type(e).__name__)
pathlib.Path(sys.argv[1]).write_text(json.dumps(rows, separators=(',', ':')), encoding='utf8')
summary = next(r for r in rows if r['table'] == 'summary')
print('saved', len(rows), 'rows; followers', summary['followers'], '; counting since', summary['counting_since'], ';', google)

def numbers_line(rows, summary, url):
    """One Telegram line each morning: the headline numbers and the private dashboard's link (Max, 23 Dec 2026).
    The last 7 full days, so today's near-empty count at 07:30 isn't one of them."""
    daily = [r for r in rows if r['table'] == 'daily'][-8:-1]
    week = lambda f: sum(r.get(f) or 0 for r in daily)
    then = daily[0].get('followers') if daily else None
    now = summary.get('followers')
    change = f" ({'+' if now - then >= 0 else ''}{now - then} this week)" if now is not None and then is not None else ''
    return f"Numbers: {now if now is not None else '?'} followers{change}, {week('visits')} visits and {week('searches')} searches in the last 7 days. {url}"


if os.environ.get('DASH_URL'):  # set only in the private data repo's workflow, so the link isn't in this public repo
    dash_ping.telegram(numbers_line(rows, summary, os.environ['DASH_URL']))
