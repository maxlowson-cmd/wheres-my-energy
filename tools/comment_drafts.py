"""Carries comment replies between the relay and the scheduled Claude task that writes them on the owner's subscription.
Run by the private data repo's comment_drafts.yml, so the queue and the owner's notes stay in its private log. The task has no
keys of its own: it starts that workflow and reads its log.

Usage: python comment_drafts.py export            prints RULES, a GRID line per day that a comment may dispute (that day's mix,
                                                  worked out as the posts do) and one ITEM line per waiting comment
       python comment_drafts.py import            reads the drafts from the DRAFTS environment variable:
                                                  [{"id": "...", "reply": "...", "skip": false}, ...]
                                                  and, for a comment that says we're wrong, "verdict" and "check".
                                                  "like": true marks a comment to like. An ITEM with like_only (its id
                                                  starts "like:") is a comment we won't reply to: only its like counts.
"""
import datetime as dt, functools, json, os, pathlib, sys, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT.parent / 'social')]
import comments, dash_ping, keys, news

VERDICTS = ('right', 'wrong', 'partly', 'unsure')  # what a fresh check of a comment that says we're wrong found
SHORT = 100  # characters. Most replies in a round must be this short or shorter (Max, 1 Jan 2027: "the shorter the better")
RENEWABLE = ('wind', 'solar', 'hydro', 'biomass')  # as the posts count it


def relay(op, **body):
    req = urllib.request.Request(dash_ping.RELAY, data=json.dumps({'op': op, **body}).encode(), method='POST',
                                 headers={'X-Key': keys.get('SOCIAL_KEY'), 'Content-Type': 'text/plain', 'User-Agent': 'wme-dashboard/1.0'})
    return json.loads(urllib.request.urlopen(req, timeout=30).read() or b'{}')


def brief(m):
    """One comment in the words VOICE uses."""
    out = {'id': m['id'], 'comment_by': m['user'], 'comment': m['comment'], 'post_caption': m.get('caption', ''), 'post_date': m.get('posted', '')}
    if m.get('when'):
        out['commented_at'] = m['when'] + 'Z'
    if comments.DISPUTE.search(m.get('comment') or ''):
        out['may_say_we_are_wrong'] = True
        try:  # a post often covers the day before it went out, so both days' figures go with it
            d = dt.date.fromisoformat(out['post_date'])
            out['grid_days'] = [(d - dt.timedelta(days=1)).isoformat(), d.isoformat()]
        except ValueError:
            pass
    if m.get('thread'):
        out['earlier_in_thread'] = m['thread']
    if m.get('note'):
        out['owner_note'] = m['note']
    if m.get('reply'):
        out['your_last_draft'] = m['reply']
    if m.get('said'):
        out['already_said_on_this_post'] = m['said']
    if m.get('told'):  # what this person said to us this month, on any post, and what we replied (Max, 1 Jan 2027)
        out['said_to_them_before'] = m['told']
    return out


@functools.lru_cache(maxsize=None)
def day_mix(day):
    """Britain's and each region's average mix on one UK day, worked out the way the posts are (social/news.py: the mean of the
    day's half-hourly shares), so the drafter can check a figure a commenter says is wrong. None if the grid data won't come."""
    try:
        d = dt.date.fromisoformat(day)
        start, end = (dt.datetime.combine(x, dt.time(), tzinfo=news.LONDON).astimezone(dt.timezone.utc) for x in (d, d + dt.timedelta(days=1)))
        rows = [r for r in news._pull((start, end)) if news._day(r['from']) == d]
    except Exception as e:
        print('NOTE no grid figures for', day, type(e).__name__)
        return None
    sums, counts, names = {}, {}, {}
    for row in rows:
        for reg in row.get('regions', []):
            rid = reg['regionid']
            names[rid] = 'Britain' if rid == 18 else reg.get('shortname') or str(rid)
            counts[rid] = counts.get(rid, 0) + 1
            for m in reg.get('generationmix', []):
                sums.setdefault(rid, {})[m['fuel']] = sums.get(rid, {}).get(m['fuel'], 0) + m['perc']
    out = {}
    for rid in sorted(sums, key=lambda r: (r != 18, r)):  # Britain first, then the regions in the usual order
        mix = {f: v / counts[rid] for f, v in sums[rid].items()}
        out[names[rid]] = {'renewable': round(sum(mix.get(f, 0) for f in RENEWABLE), 1),
                           **{f: round(v, 1) for f, v in sorted(mix.items(), key=lambda x: -x[1]) if v >= .5}}
    return out or None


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
            'before writing anything. Copy the style of what was posted untouched (its tone and facts, not its length: keep to the '
            'length rules above), make the owner\'s usual edits yourself, and avoid '
            'what was skipped or left.\n\n' + '\n\n'.join(parts))


def like_brief(x):
    """A comment we won't reply to, often someone's reply in another person's thread, for the drafter to like or leave (Max,
    1 Jan 2027: "can you automatically like helpful comments as well?"). The id says so, so its answer goes to the likes."""
    out = {'id': 'like:' + str(x['id']), 'like_only': True, 'comment_by': x.get('user', ''), 'comment': x.get('text', ''), 'post_caption': x.get('post', '')}
    if x.get('thread'):
        out['earlier_in_thread'] = x['thread']
    return out


def export():
    items = relay('comment_queue', rules=comments.RULES)['items']
    try:
        likes = relay('like_queue').get('likes') or []
    except Exception as e:  # an older relay: replies only
        print('NOTE no likes:', e)
        likes = []
    print('COUNT', len(items) + len(likes))
    if items or likes:
        try:  # the examples go with the rules but outside their hash, so a new choice by the owner doesn't redo every draft
            extra = lessons_text(relay('comment_lessons'))
        except Exception as e:  # an older relay, or a hiccup: draft with the rules alone
            print('NOTE no lessons:', e)
            extra = ''
        print('RULES', json.dumps(comments.VOICE + extra, ensure_ascii=False))
    briefs = [brief(m) for m in items]
    for day in sorted({d for b in briefs for d in b.get('grid_days', [])}):
        if day_mix(day):
            print('GRID', json.dumps({'day': day, 'mix': day_mix(day)}, ensure_ascii=False))
    for b in briefs:
        if 'grid_days' in b:
            b['grid_days'] = [d for d in b['grid_days'] if day_mix(d)]
            if not b['grid_days']:
                del b['grid_days']
        print('ITEM', json.dumps(b, ensure_ascii=False))
    for x in likes:
        print('ITEM', json.dumps(like_brief(x), ensure_ascii=False))


def problems_with(d):
    """What stops a draft being saved, so it stays queued and the drafter fixes it."""
    reply, skip, verdict = str(d.get('reply') or '').strip(), d.get('skip') is True, d.get('verdict')
    if verdict is not None and verdict not in VERDICTS:
        return ['verdict must be right, wrong, partly or unsure']
    if verdict:  # the owner, 27 Dec 2026: double check everything, then reply once certain
        if skip:
            return ['a comment that says we are wrong is never skipped: check it, then reply, or set verdict unsure']
        if not str(d.get('check') or '').strip():
            return ['say in check what you checked, with a link to each source']
        if verdict == 'unsure':
            return ['unsure means no reply yet: leave reply empty'] if reply else []
    if skip:
        return []
    return comments.check_reply(reply) if reply else ['empty']


def save_like(cid, yes):
    """Saves the drafter's choice to like a comment or not. Never stops the import: an older relay just doesn't take it."""
    try:
        got = relay('like_decide', id=cid, like=yes)
    except Exception as e:
        print('NOTE like not saved', cid, str(e)[:120])
        return
    if got.get('saved'):
        print('LIKE' if got.get('state') == 'like' else 'NO LIKE', cid)


def too_long_for_the_round(drafts):
    """Ids to send back to be cut down when more than half of a round's replies run past SHORT (Max, 1 Jan 2027: long replies
    to most comments look like a bot, as nobody could type that many). Long replies not marked "long" go back first, as only an
    explanation for someone genuine or a wrong claim put right earns the length; then the longest. Rounds of 4 or more only,
    so a single fix sent back on its own always gets through."""
    replies = [d for d in drafts if not str(d.get('id', '')).startswith('like:') and d.get('skip') is not True and str(d.get('reply') or '').strip()]
    if len(replies) < 4:
        return set()
    long = sorted((d for d in replies if len(str(d['reply']).strip()) > SHORT),
                  key=lambda d: (d.get('long') is True, -len(str(d['reply']).strip())))
    return {str(d['id']) for d in long[:max(0, len(long) - len(replies) // 2)]}


def take(drafts):
    fresh = 0
    cut = too_long_for_the_round(drafts)
    for d in drafts:
        cid, reply, skip, verdict = str(d['id']), str(d.get('reply') or '').strip(), d.get('skip') is True, d.get('verdict')
        if cid.startswith('like:'):  # a comment we won't reply to: only the like counts
            save_like(cid[5:], d.get('like') is True)
            continue
        problems = problems_with(d) or ([f'most replies in a round must be under {SHORT} characters, like a person typing on a phone, '
                                          'and a longer reply is only for a genuine question or a wrong claim that needs explaining: '
                                          'cut this one down'] if cid in cut else [])
        if problems:
            print('PROBLEM', cid, '; '.join(problems))
            continue
        pri = 1 if verdict else d.get('priority') if d.get('priority') in (1, 2, 3) else None  # 1 reply first, 2 worth a reply, 3 low
        checked = {'verdict': verdict, 'check': ' '.join(str(d['check']).split())[:900]} if verdict else {}
        got = relay('comment_draft', id=cid, reply='' if skip else reply, skip=skip, priority=pri, rules=comments.RULES, **checked)
        print('SAVED' if got.get('saved') else 'DROPPED', cid)  # dropped: the owner has dealt with it, or it isn't in the queue
        fresh += bool(got.get('fresh'))
        if d.get('like') is True and not verdict:  # never a like on a comment that says we're wrong
            save_like(cid, True)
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
