"""Tells Max when a trial Reel is doing well, so he can share it to everyone.

Trial Reels go to non-followers first. Instagram shares one with followers by itself only if it judges it did well in the
first 72 hours, and doesn't say where the bar is. Its API can't share a trial Reel later either: only the "Share to everyone"
button in the app can (checked 27 Dec 2026). So Max asked (27 Dec 2026, card) for a Telegram when a trial Reel passes 500
views, with a link to it, so he can tap that button himself.

Run by .github/workflows/comments.yml every 30 minutes. The relay sends each Reel once, and puts all the new ones in one
message. The log shows no view counts: it is public.
"""
import calendar, os, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

VIEWS = 500  # Max chose 500 over 1,000 (27 Dec 2026)
DAYS = 7  # Reels this new are checked: views come in the first few days, and an old Reel is stale to share
SINCE = calendar.timegm((2026, 12, 23, 12, 0, 0))  # Instagram refused every trial until 23 Dec 2026 (12:12 UK): earlier Reels went to everyone


def _agent():
    import agent  # graph(), relay() and short(); imported late so tests can run without its secrets
    return agent


def trial_reels(history, now):
    """Our Reels from the last week that went out as trials (a follow-up, or a trial Instagram refused, is logged |trial:0)."""
    since = max(SINCE, now - DAYS * 86400)
    return [r for r in history if str(r.get('type', '')).startswith('reel') and '|trial:0' not in r['type'] and (r.get('posted') or 0) / 1000 >= since]


def views(a, media_id):
    """A Reel's views so far, or None if Instagram won't say."""
    s, d = a.graph(f'/{media_id}/insights', metric='views')
    got = [m for m in (d or {}).get('data', []) if m.get('name') == 'views'] if s < 300 else []
    return got[0]['values'][0].get('value') if got and got[0].get('values') else None


def share_signs(a, reels):
    """What Instagram's API shows about each trial Reel that might change when Max taps Share to everyone. Max, 29 Dec 2026:
    sharing one to everyone posts no Story, and he chose (card) a Story that goes out by itself when he does. The API has no
    trial status, so first find what changes: whether the profile's media list has the Reel, and its is_shared_to_feed."""
    listed = a.on_profile() if hasattr(a, 'on_profile') else None
    out = []
    for r in reels:
        s, d = a.graph(f"/{r['media_id']}", fields='is_shared_to_feed,media_product_type')
        d = d if s < 300 else {}
        out.append({'id': r['media_id'], 'listed': None if listed is None else r['media_id'] in listed, 'feed': d.get('is_shared_to_feed'), 'kind': d.get('media_product_type')})
    return out


def check(a, history, now=None, dry=False):
    """Hand the relay every trial Reel past VIEWS; it Telegrams the ones it hasn't told Max about yet."""
    reels, over = trial_reels(history, now or time.time()), []
    for r in reels:
        seen = views(a, r['media_id'])
        if seen is None or seen < VIEWS:
            continue
        s, d = a.graph(f"/{r['media_id']}", fields='permalink')
        if s < 300 and (d or {}).get('permalink'):
            over.append({'id': r['media_id'], 'link': d['permalink'], 'title': a.short((r.get('caption') or 'Reel').split('\n')[0], 60), 'views': seen})
    print(len(reels), 'trial reels checked')
    if dry:  # the test of what changes on a share: dates, titles and yes/no only, as the log is public
        for r, x in zip(reels, share_signs(a, reels)):
            when = time.strftime('%a %d %b %H:%M', time.gmtime((r.get('posted') or 0) / 1000))
            print('trial', when, '|', a.short((r.get('caption') or 'Reel').split('\n')[0], 45), '| listed', x['listed'], '| feed', x['feed'], x['kind'])
    if over and not dry:
        a.relay('trial_views', reels=over, min=VIEWS)
    return over


def main():
    a = _agent()
    check(a, a.relay('history').get('posts', []), dry=os.environ.get('DRY_RUN') == '1')


if __name__ == '__main__':
    main()
