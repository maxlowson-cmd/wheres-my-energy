"""Exactly who follows the account that it doesn't follow back, from an Instagram data download. The Instagram API only
gives totals (followers_count, follows_count), never the lists, so this is the one exact check. Run it now and then.

Get the download: Instagram > Settings > Accounts Center > Your information and permissions > Download your information >
Download or transfer information > the account > Some of your information > Followers and following > Download to device >
Format JSON (not HTML), date range All time. It arrives as a zip by email/in-app within minutes to hours.

Usage:
    python follow_check.py <download.zip or unzipped folder> [--since 2026-12-06] [--save ../wheres-my-energy-data/follows.json] [--names]

Prints followers, following, mutual, and followers you don't follow back (all, and those who followed on or after --since,
the day follow-for-follow stopped). --save adds the counts (never the usernames) to follows.json in the private data repo,
which the numbers dashboard shows. --names also prints the usernames, on screen only.
"""
import argparse, datetime, json, pathlib, sys, zipfile


def _read(source):
    """{file name: parsed JSON} for the followers and following files, from a zip or a folder."""
    want = lambda name: name.rsplit('/', 1)[-1].startswith(('followers_', 'following')) and name.endswith('.json')
    out = {}
    source = pathlib.Path(source)
    if source.is_dir():
        for p in source.rglob('*.json'):
            if want(p.as_posix()):
                out[p.as_posix()] = json.loads(p.read_text(encoding='utf8'))
    else:
        with zipfile.ZipFile(source) as z:
            for n in z.namelist():
                if want(n):
                    out[n] = json.loads(z.read(n).decode('utf8'))
    return out


def _entries(data):
    """(username, unix time) pairs from either list shape Instagram uses: a bare list, or one under a relationships_ key.
    The name is in string_list_data[].value, or (newer downloads) in the entry's title."""
    if isinstance(data, dict):
        data = next((v for k, v in data.items() if k.startswith('relationships_')), [])
    for item in data:
        info = (item.get('string_list_data') or [{}])[0]
        name = info.get('value') or item.get('title')
        if name:
            yield name.lower(), info.get('timestamp')


def check(source, since=None):
    files = _read(source)
    followers, following = {}, {}
    for name, data in files.items():
        target = followers if name.rsplit('/', 1)[-1].startswith('followers_') else following
        for user, when in _entries(data):
            target[user] = when
    if not followers and not following:
        raise SystemExit('No followers/following JSON found. Ask for the download in JSON format, not HTML.')
    lonely = sorted(set(followers) - set(following))
    start = datetime.datetime.fromisoformat(since).replace(tzinfo=datetime.timezone.utc).timestamp() if since else None
    recent = [u for u in lonely if start and followers[u] and followers[u] >= start]
    newest = max([t for t in list(followers.values()) + list(following.values()) if t] or [0])
    return {
        'day': datetime.datetime.fromtimestamp(newest, datetime.timezone.utc).date().isoformat() if newest else datetime.date.today().isoformat(),
        'followers': len(followers), 'following': len(following), 'mutual': len(set(followers) & set(following)),
        'not_followed_back': len(lonely), 'not_followed_back_since': len(recent) if since else None, 'since': since,
    }, lonely, recent


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('source')
    ap.add_argument('--since', default='2026-12-06', help='day follow-for-follow stopped (default 2026-12-06)')
    ap.add_argument('--save', help='follows.json in the private data repo to add the counts to')
    ap.add_argument('--names', action='store_true', help='also print the usernames (screen only, never saved)')
    a = ap.parse_args(argv)
    counts, lonely, recent = check(a.source, a.since)
    print(f"Followers {counts['followers']}, following {counts['following']}, mutual {counts['mutual']}.")
    print(f"Follow you but you don't follow them: {counts['not_followed_back']} in all, {counts['not_followed_back_since']} of them followed on or after {a.since}.")
    print(f"(Download's newest entry: {counts['day']}.)")
    if a.names:
        print('Not followed back:', ', '.join(lonely) or 'none')
        print(f'Of those, since {a.since}:', ', '.join(recent) or 'none')
    if a.save:
        p = pathlib.Path(a.save)
        saved = json.loads(p.read_text(encoding='utf8')) if p.exists() else {}
        saved['checks'] = [c for c in saved.get('checks', []) if c.get('day') != counts['day']] + [counts]
        p.write_text(json.dumps(saved, indent=2) + '\n', encoding='utf8')
        print('saved to', p)
    return counts


if __name__ == '__main__':
    main(sys.argv[1:])
