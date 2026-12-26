"""One Telegram line with the headline numbers and a Numbers button to the private dashboard (Max, 23 Dec 2026), like
the comments update. Run by the private data repo's ping.yml, which the Claude task that refreshes the dashboard starts
once the dashboard holds the new numbers. DASH_URL is set only there, so the link isn't in this public repo.
Usage: python numbers_ping.py numbers.json"""
import json, os, pathlib, sys, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import dash_ping
import keys


SPEND_NAMES = {'replies': 'comment replies', 'posts': 'posts', 'reels': 'Reel covers', 'archive': 'archive checks'}


def spend_line(rows):
    """Yesterday's Claude spend and what it went on, dearest first (Max, 26 Dec 2026). Empty until the first cost is recorded."""
    spend, days = [r for r in rows if r['table'] == 'spend'], [r['day'] for r in rows if r['table'] == 'daily']
    if not spend or len(days) < 2:
        return ''
    kinds = sorted((r for r in spend if r['day'] == days[-2]), key=lambda r: -r['usd'])
    split = ', '.join(f"{SPEND_NAMES.get(r['kind'], r['kind'])} ${r['usd']:.2f}" for r in kinds)
    return f" · Claude ${sum(r['usd'] for r in kinds):.2f} yesterday" + (f' ({split})' if split else '')


def numbers_line(rows):
    """The last 7 full days, so today's near-empty count at 07:30 isn't one of them."""
    summary = next(r for r in rows if r['table'] == 'summary')
    daily = [r for r in rows if r['table'] == 'daily'][-8:-1]
    week = lambda f: sum(r.get(f) or 0 for r in daily)
    then = daily[0].get('followers') if daily else None
    now = summary.get('followers')
    change = f" ({'+' if now - then >= 0 else ''}{now - then})" if now is not None and then is not None else ''
    return f"📊 {now if now is not None else '?'} followers{change} · {week('visits')} visits · {week('searches')} searches · last 7 days" + spend_line(rows)


if __name__ == '__main__':
    rows = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf8'))
    body = json.dumps({'op': 'numbers', 'text': numbers_line(rows), 'url': os.environ['DASH_URL']}).encode()
    req = urllib.request.Request(dash_ping.RELAY, data=body, method='POST',
                                 headers={'X-Key': keys.get('SOCIAL_KEY'), 'Content-Type': 'text/plain', 'User-Agent': 'wme-dashboard/1.0'})
    print('sent', urllib.request.urlopen(req, timeout=30).status)
