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
    if m.get('said'):
        out['already_said_on_this_post'] = m['said']
    return out


def _cut(text, n=300):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= n else text[:n - 1] + '…'


def lessons_text(got):
    """The owner's latest choices on the review page, as examples the drafter learns from (Max, 27 Dec 2026: "we learn as we
    progress"). Posting means the reply passed the owner's sense check; a skip or a draft left on the page means it didn't."""
    def said(r):
        return f'{r.get("user") or "someone"} said: "{_cut(r.get("comment"), 220)}"'
    parts = []
    if got.get('untouched'):
        parts.append('Posted exactly as you drafted them. Keep doing this:\n' + '\n'.join(
            f'- {said(r)} You: "{_cut(r.get("drafted"))}"' for r in got['untouched']))
    if got.get('edited'):
        parts.append('Edited by the owner before posting. Make the same kind of change yourself next time:\n' + '\n'.join(
            f'- {said(r)} Your draft: "{_cut(r.get("drafted"))}" What the owner posted: "{_cut(r.get("posted"))}"' for r in got['edited']))
    if got.get('notes'):
        parts.append('Notes the owner wrote about a draft:\n' + '\n'.join(
            f'- {said(r)} Your draft: "{_cut(r.get("drafted"))}" Note: "{_cut(r.get("note"), 200)}"' for r in got['notes']))
    if got.get('wrong'):
        parts.append('Skipped by the owner as not right. Don\'t write replies like these:\n' + '\n'.join(
            f'- {said(r)} Your draft: "{_cut(r.get("drafted"))}"' for r in got['wrong']))
    if got.get('noreply'):
        parts.append('The owner chose no reply at all. For comments like these, set skip true:\n' + '\n'.join(
            f'- {said(r)}' for r in got['noreply']))
    if got.get('left'):
        parts.append('Left on the review page for over a day without posting, so most likely not right. Try a clearly different reply, '
                     'or skip if the comment doesn\'t need one:\n' + '\n'.join(
            f'- {said(r)} Your draft: "{_cut(r.get("drafted"))}"' for r in got['left']))
    if not parts:
        return ''
    return ('\n\nWHAT THE OWNER DID WITH YOUR RECENT DRAFTS. These are the best guide to what the owner wants, so learn from them '
            'before writing anything. Copy the style of what was posted untouched, make the owner\'s usual edits yourself, and avoid '
            'what was skipped or left.\n\n' + '\n\n'.join(parts))


def export():
    items = relay('comment_queue', rules=comments.RULES)['items']
    print('COUNT', len(items))
    if items:
        try:  # the examples go with the rules but outside their hash, so a new choice by the owner doesn't redo every draft
            extra = lessons_text(relay('comment_lessons'))
        except Exception as e:  # an older relay, or a hiccup: draft with the rules alone
            print('NOTE no lessons:', e)
            extra = ''
        print('RULES', json.dumps(comments.VOICE + extra, ensure_ascii=False))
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
