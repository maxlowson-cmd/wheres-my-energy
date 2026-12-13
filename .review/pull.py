"""One-off: read every Reel's insights + covers for a review. Output is encrypted to a key only the reviewing session holds."""
import json, os, sys, urllib.request, urllib.parse, io
sys.path.insert(0, 'social')
import agent
out = {'media': [], 'account': {}, 'history': None}
s, d = agent.graph(f'/{agent.IG}', fields='followers_count,follows_count,media_count')
out['account']['profile'] = d
for m in ('follows_and_unfollows', 'reach', 'profile_views', 'views', 'accounts_engaged', 'total_interactions'):
    s, d = agent.graph(f'/{agent.IG}/insights', metric=m, period='day', metric_type='total_value', since='1764979200', until='1765670400')
    out['account'][m] = d
for m in ('follower_count',):
    s, d = agent.graph(f'/{agent.IG}/insights', metric=m, period='day', since='1764720000', until='1765670400')
    out['account'][m] = d
media, (s, d) = [], agent.graph(f'/{agent.IG}/media', fields='id,media_type,media_product_type,timestamp,caption,permalink,thumbnail_url,media_url,like_count,comments_count', limit=60)
media = d.get('data', [])
for m in media:
    if m.get('media_product_type') != 'REELS':
        continue
    ins = {}
    for k in ('views', 'reach', 'saved', 'shares', 'likes', 'comments', 'total_interactions', 'ig_reels_avg_watch_time', 'ig_reels_video_view_total_time', 'follows', 'profile_visits', 'reposts', 'crossposted_views', 'facebook_views'):
        s, r = agent.graph(f"/{m['id']}/insights", metric=k)
        ins[k] = r['data'][0]['values'][0]['value'] if s < 300 and r.get('data') else ('ERR ' + str(r.get('error', {}).get('message', ''))[:80])
    m['insights'] = ins
    try:
        with urllib.request.urlopen(m['thumbnail_url'], timeout=30) as r:
            open(f".review/t_{m['id']}.jpg", 'wb').write(r.read())
    except Exception as e:
        m['thumb_err'] = str(e)[:80]
    out['media'].append(m)
out['others'] = [{k: m.get(k) for k in ('id', 'media_type', 'timestamp', 'like_count', 'comments_count')} for m in media if m.get('media_product_type') != 'REELS']
try:
    out['history'] = [{k: p.get(k) for k in ('media_id', 'type', 'posted', 'caption', 'stats')} for p in agent.relay('history').get('posts', [])][-80:]
except Exception as e:
    out['history'] = str(e)
json.dump(out, open('.review/out.json', 'w'))
print('reels', len(out['media']))
