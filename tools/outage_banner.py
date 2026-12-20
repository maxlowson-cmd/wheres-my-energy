"""When a site build fails, the workflow republishes the last good build with a warning banner on every page:
when the figures were last updated, and why the new ones didn't come through. Reads site/ (restored from the cache)
and build.log (the failed build's output). The banner goes away by itself on the next build that works."""
import datetime as dt, json, pathlib, re, sys, zoneinfo

LONDON = zoneinfo.ZoneInfo('Europe/London')
SITE = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'site')
LOG = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else 'build.log')
MARK = '<!--OUTAGE-->'


def when(t):
    """'6:07pm on Saturday 19 December' in UK time."""
    t = t.astimezone(LONDON)
    return f"{t.hour % 12 or 12}:{t:%M}{'am' if t.hour < 12 else 'pm'} on {t:%A} {t.day} {t:%B}"


def reason(log):
    """The failed build's error, in plain English. Never names the data source."""
    tail = log[-4000:]
    feed = 'live power station feed' if 'refresh.py' in tail else 'grid data feed'
    if re.search(r'KeyError|JSONDecodeError|empty|IndexError', tail):
        return f'the national {feed} is sending back empty data'
    m = re.search(r'HTTP Error (\d{3})', tail)
    if m and m.group(1).startswith('5'):
        return f'the national {feed} is down (server error {m.group(1)})'
    if m:
        return f'the national {feed} refused our request (error {m.group(1)})'
    if re.search(r'timed out|TimeoutError|URLError|Connection', tail):
        return f'the national {feed} isn\'t responding'
    return 'a problem building the latest figures'


def banner(since, why, tried):
    return (f'{MARK}<div role="status" style="position:relative;z-index:2000;background:#b3261e;color:#fff;padding:10px 16px;'
            'font:600 15px/1.4 system-ui,-apple-system,sans-serif;text-align:center">'
            f'&#9888; Live figures paused since {since}: {why}. '
            f'<span style="font-weight:400">Last tried {tried}. The site updates by itself once it\'s back.</span></div>')


def main():
    info = json.loads((SITE / 'build-info.json').read_text(encoding='utf8'))
    since = when(dt.datetime.fromisoformat(info['taken'].replace('Z', '+00:00')))
    log = LOG.read_text(encoding='utf8', errors='replace') if LOG.exists() else ''
    html = banner(since, reason(log), when(dt.datetime.now(dt.timezone.utc)))
    n = 0
    for f in SITE.rglob('*.html'):
        t = f.read_text(encoding='utf8')
        t = re.sub(re.escape(MARK) + r'<div role="status".*?</div>', '', t, count=1, flags=re.S)  # never stack two banners
        new, k = re.subn(r'(<body[^>]*>)', lambda m: m.group(1) + html, t, count=1)
        if k:
            f.write_text(new, encoding='utf8'); n += 1
    print('banner on', n, 'pages:', re.sub('<[^>]+>', '', html))


if __name__ == '__main__':
    main()
