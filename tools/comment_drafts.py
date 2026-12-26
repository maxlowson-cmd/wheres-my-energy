"""Carries comment replies between the relay and the scheduled Claude task that writes them on the owner's subscription.
Run by the private data repo's comment_drafts.yml, so the queue and the owner's notes stay in its private log. The task has no
keys of its own: it starts that workflow and reads its log.

Usage: python comment_drafts.py export            prints RULES and one ITEM line per waiting comment
       python comment_drafts.py import            reads the drafts from the DRAFTS environment variable:
                                                  [{"id": "...", "reply": "...", "skip": false}, ...]"""
import json, os, pathlib, sys, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT.parent / 'social')]
import comments, dash_ping, keys


def relay(op, **body):
    req = urllib.request.Request(dash_ping.RELAY, data=json.dumps({'op': op, **body}).encode(), method='POST',
                                 headers={'X-Key': keys.get('SOCIAL_KEY'), 'Content-Type': 'text/plain', 'User-Agent': 'wme-dashboard/1.0'})
    return json.loads(urllib.request.urlopen(req, timeout=30).read() or b'{}')


def brief(m):
    """One comment in the words VOICE uses."""
    out = {'id': m['id'], 'comment_by': m['user'], 'comment': m['comment'], 'post_caption': m.get('caption', ''), 'post_date': m.get('posted', '')}
    if m.get('thread'):
        out['earlier_in_thread'] = m['thread']
    if m.get('note'):
        out['owner_note'] = m['note']
    if m.get('reply'):
        out['your_last_draft'] = m['reply']
    return out


def export():
    items = relay('comment_queue', rules=comments.RULES)['items']
    print('COUNT', len(items))
    if items:
        print('RULES', json.dumps(comments.VOICE, ensure_ascii=False))
    for m in items:
        print('ITEM', json.dumps(brief(m), ensure_ascii=False))


def take(drafts):
    fresh = 0
    for d in drafts:
        cid, reply, skip = str(d['id']), str(d.get('reply') or '').strip(), d.get('skip') is True
        problems = [] if skip else comments.check_reply(reply) if reply else ['empty']
        if problems:
            print('PROBLEM', cid, '; '.join(problems))
            continue
        pri = d.get('priority') if d.get('priority') in (1, 2, 3) else None  # 1 reply first, 2 worth a reply, 3 low
        got = relay('comment_draft', id=cid, reply='' if skip else reply, skip=skip, priority=pri, rules=comments.RULES)
        print('SAVED' if got.get('saved') else 'DROPPED', cid)  # dropped: the owner has dealt with it, or it isn't in the queue
        fresh += bool(got.get('fresh'))
    if fresh:  # one Telegram for the batch, with the Review button; redone drafts need none
        relay('comment_digest')
    print('DONE', fresh, 'new')


def history():
    """Every post's comments and our replies, one POST line each, for a read-through (Max, 26 Dec 2026)."""
    got = relay('comment_history')
    if got.get('error'):
        print('ERROR', got['error'])
    for p in got.get('posts', []):
        print('POST', json.dumps(p, ensure_ascii=False))


if __name__ == '__main__':
    mode = sys.argv[1]
    export() if mode == 'export' else history() if mode == 'history' else take(json.loads(os.environ['DRAFTS']))
