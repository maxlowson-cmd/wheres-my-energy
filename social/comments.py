"""Replies to Instagram comments. Run by .github/workflows/comments.yml.

Every 15 minutes: read comments on recent posts, draft a reply to each new one, and send the draft to Telegram with a
Reply button. Tapping Reply (a page on the relay, then a second tap) starts this again with REPLY_TO set, which posts
exactly the draft the owner saw. COMMENT_APPROVAL = False would post replies straight away instead.

Voice (Max, 12 Dec 2026): an expert on the grid who pushes for renewables and wants to see progress, but not over the top.
Friendly, plain English, one fact or two, never names where the site's figures come from.
"""
import calendar, json, os, re, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

COMMENT_APPROVAL = True  # Max (12 Dec 2026): drafts wait for a tap on Telegram; False posts them straight away
ME = 'wheresmyenergyfrom'
DAYS = 2  # only look at comments this new: the relay forgets drafts after 3 days, and a late reply looks odd anyway
MAX_PER_RUN = 6  # a spam wave can't run up the Claude bill
REPLY_MAX = 320
MAX_TURNS = 4  # our replies in one thread before we let it rest, so two bots can't talk forever
BANNED = re.compile(r'\b(NESO|Elexon|Carbon Intensity API|Octopus|energy-charts|Open-Meteo|public(?:ly)? (?:data|available|information)|free data|open data|published data|as an AI|I am an AI|chatbot)\b', re.I)

VOICE = """You reply to comments on the Instagram account of Where's My Energy From?, a British site that shows people where their electricity and gas come from, by postcode, live.

Write as the person behind the account: someone who knows the GB grid inside out and quietly backs more renewables, storage and grid upgrades, and likes to see progress. Calm and understated, never over the top: no hype, no cheerleading, no exclamation marks, no "huge" or "amazing". Treat the commenter as a fellow enthusiast. Agree where they are right, gently correct where they are wrong, and add one thing they didn't know.

They started a conversation, and the aim is to keep it going: more back-and-forth is better. So leave the door open. Usually end with a short, genuine question back to them (what they think, what they've seen, where they are), and sometimes instead end on an open-ended thought they'll want to answer. Vary it; don't use the same question shape every time. Never a quiz or a sales question.

Rules:
- Plain English, like a knowledgeable friend. Match the comment: a real question gets a proper answer in 1 or 2 short sentences (under 250 characters, at most one figure); a throwaway comment or emoji gets a light reply of about the same size. Usually no emoji; one at most.
- Every figure must be true and current. Use the post's own caption for today's figures. For anything else, search the web and use only facts from reliable sources (grid operator, government, regulator, Carbon Brief, BBC and the like) that you have just read. If you can't confirm a figure, leave it out rather than guess. Give dates for records ("in April this year").
- Never name or hint at where the site's figures come from, and never call data free, public or open. You can say "the grid operator" when you mean the body that runs the system.
- No hashtags, no links, no "follow us", no "great question", no sign-off. Don't start with the commenter's handle. You may use their first name if the handle clearly shows one.
- Never claim to be a person or an AI. Don't promise anything on the owner's behalf.
- Mention the site only if it really answers what they asked (for example where their own power comes from): say "search your area on the site, link in bio".
- A good way to keep the conversation going, when the comment is about new wind, solar, batteries, nuclear, cables or the grid catching up: invite them to look up what's being built near them on the site (link in bio), and ask what they find. If the comment is about data centres, invite them to check the site's map of planned data centres near them (link in bio) instead. Do this in some replies, not every one, and never as a sales line.
- If earlier_in_thread is given, you are continuing that conversation: answer their latest message, don't repeat what you already said. If they are just saying thanks or signing off, a brief warm close with no question is fine.
- Skip (set skip true, reply empty) spam, bots, adverts, abuse, a bare tag of another account, and comments by the account itself. A short friendly reply to emoji or praise is fine.
- If the comment is about something you shouldn't weigh in on (politics of a named party, a person, a complaint about a bill or a supplier), reply briefly and neutrally on the energy facts only, or skip.
- Many people are angry when they learn wind gets switched off. Don't add to it or blame anyone (the government, companies, wind farms): give the fact calmly, then what is already under way to fix it, such as new cables and big batteries, so they leave with some hope. The grid is catching up. Name a project or a date only if you have just confirmed it."""

SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['skip', 'reply', 'sources'],
          'properties': {'skip': {'type': 'boolean'}, 'reply': {'type': 'string'}, 'sources': {'type': 'array', 'items': {'type': 'string'}}}}


def _agent():
    import agent  # the Instagram agent's helpers: graph(), relay(), short(); imported late so tests can run without its secrets
    return agent


def recent_comments(a, now=None, redo=()):
    """New comments on the last 15 posts that nobody from the account has answered yet."""
    now = now or time.time()
    s, d = a.graph(f'/{a.IG}/media', fields='id,caption,timestamp,comments_count,permalink', limit=15)
    if s >= 300:
        raise RuntimeError(f'media: {s} {str(d)[:200]}')
    found = []
    for m in d.get('data', []):
        if not m.get('comments_count'):
            continue
        s, c = a.graph(f"/{m['id']}/comments", fields='id,text,username,timestamp,like_count,replies{id,text,username,timestamp,like_count}', limit=50)
        if s >= 300:
            raise RuntimeError(f'comments: {s} {str(c)[:200]}')
        for x in c.get('data', []):
            item = latest_turn({**x, 'media': m})
            if item:
                found.append(item)
    return [x for x in found if wants_reply(x, now, redo)]


def latest_turn(c):
    """The message in a thread that is waiting for us: the comment itself, or their newest reply after ours.
    Instagram threads are one level deep, so a follow-up is answered on the top comment (parent)."""
    replies = sorted((c.get('replies') or {}).get('data', []), key=lambda r: r.get('timestamp', ''))
    ours = [r for r in replies if r.get('username', '').lower() == ME]
    if not ours:
        return c
    if len(ours) >= MAX_TURNS or replies[-1].get('username', '').lower() == ME:
        return None
    if replies[-1].get('username', '').lower() != c.get('username', '').lower():
        return None  # someone else joined in: leave it to the owner
    turns = [{'by': c['username'], 'text': c.get('text', '')}] + [{'by': r.get('username', ''), 'text': r.get('text', '')} for r in replies[:-1]]
    return {**replies[-1], 'media': c['media'], 'parent': c['id'], 'thread': turns}


def _when(stamp):
    return calendar.timegm(time.strptime(stamp[:19], '%Y-%m-%dT%H:%M:%S'))  # Instagram gives UTC (+0000)


def wants_reply(c, now, redo=()):
    if c.get('username', '').lower() == ME or not c.get('text', '').strip():
        return False
    return c['id'] in redo or now - _when(c['timestamp']) < DAYS * 86400  # an asked-for redraft may be older


def check_reply(text):
    """Problems with a draft, so a bad one is redrafted rather than sent."""
    problems = []
    if len(text) > REPLY_MAX:
        problems.append(f'too long ({len(text)} characters, keep under 250)')
    hit = BANNED.search(text)
    if hit:
        problems.append(f'mentions "{hit.group(0)}", which replies must not')
    if '#' in text or 'http' in text.lower() or '@' in text:
        problems.append('no hashtags, links or @ tags')
    return problems


def draft(c, client=None):
    """Return (reply, sources), or None to skip the comment."""
    client = client or _agent().claude()  # one client per run: a new one per draft was refused sign-in (HTTP 401)
    m = c['media']
    brief = {'post_caption': m.get('caption', ''), 'post_date': m.get('timestamp', '')[:10], 'comment_by': c['username'], 'comment': c['text'], 'today': time.strftime('%Y-%m-%d')}
    if c.get('thread'):
        brief['earlier_in_thread'] = c['thread']
    messages = [{'role': 'user', 'content': json.dumps(brief, ensure_ascii=False)}]
    for attempt in range(3):
        response = client.beta.messages.create(
            model='claude-opus-5-5', max_tokens=16000, system=[{'type': 'text', 'text': VOICE}], messages=messages,
            tools=[{'type': 'web_search_20260318', 'name': 'web_search', 'max_uses': 4, 'user_location': {'type': 'approximate', 'country': 'GB'}}],
            betas=['server-side-fallback-2026-07-01'], fallbacks='default',
            output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': SCHEMA}})
        if response.stop_reason == 'pause_turn':  # the search ran long: let it carry on
            messages = messages[:1] + [{'role': 'assistant', 'content': response.content}]
            continue
        if response.stop_reason in ('refusal', 'max_tokens'):
            print('no draft:', response.stop_reason)
            return None
        text = [b.text for b in response.content if b.type == 'text'][-1]
        out = json.loads(text)
        if out['skip']:
            return None
        problems = check_reply(out['reply'])
        if not problems:
            return out['reply'].strip(), out['sources'][:3]
        print('redraft:', problems)
        messages = messages[:1] + [{'role': 'assistant', 'content': response.content}, {'role': 'user', 'content': 'Please fix and return the whole reply again: ' + '; '.join(problems)}]
    return None


def post_reply(a, comment_id, text):
    s, d = a.graph(f'/{comment_id}/replies', 'POST', message=text)
    if s >= 300:
        raise RuntimeError(f'reply: {s} {str(d)[:200]}')
    return d['id']


def send_approved(a, comment_id):
    """The owner tapped Reply: post exactly the draft they saw."""
    meta = a.relay('comment_get', id=comment_id)
    s, d = a.graph(f'/{comment_id}', fields='parent_id')  # a follow-up is answered on the top comment
    target = (d or {}).get('parent_id') if s < 300 else None
    try:
        post_reply(a, target or comment_id, meta['reply'])
    except Exception as e:
        print('reply not posted:', str(e)[:300])
        a.relay_soft('comment_retry', id=comment_id)
        a.relay_soft('telegram', text="Reply didn't post: Instagram turned it down. Tap Reply again to retry.")
        return False
    done = a.relay_soft('comment_done', id=comment_id) or {}  # the draft leaves Telegram, so only undone ones are left there
    if not done.get('hidden'):  # an old draft with no message to take away: say it went, as before
        a.relay_soft('telegram', text=f"Replied to {meta['user']}.")
    return True


def main():
    a = _agent()
    if os.environ.get('REPLY_TO'):
        return send_approved(a, os.environ['REPLY_TO'])
    todo = []
    redo = set(filter(None, os.environ.get('REDRAFT', '').replace(',', ' ').split()))  # draft these again, e.g. after a voice change
    for c in recent_comments(a, redo=redo):
        seen = a.relay('comment_seen', id=c['id'])
        if c['id'] in redo or not seen.get('seen') or (seen.get('failed') and time.time() - seen.get('made', 0) / 1000 > 3600):  # a failed draft is retried hourly
            todo.append((c, seen.get('failed')))
    todo.sort(key=lambda t: -(t[0].get('like_count') or 0))  # the most-liked first: they sit at the top, where most people read
    print(len(todo), 'comments to draft')
    dry = os.environ.get('DRY_RUN') == '1'  # print the drafts and send nothing: no Telegram, nothing marked as seen or failed
    for c, failed_before in todo[:MAX_PER_RUN]:
        try:
            made = draft(c)
        except Exception as e:
            print('draft failed:', str(e)[:300])
            if dry:
                continue
            if not failed_before:  # one Telegram per comment, not one every 15 minutes
                a.relay_soft('telegram', text=f"Couldn't draft a reply to {c['username']}. Ask Claude.")
            a.relay_soft('comment_ready', id=c['id'], user=c['username'], comment=c['text'][:500], reply='', skip=True, failed=True)
            continue
        if not made:
            print('skipped', c['id'])
            if not dry:
                a.relay('comment_ready', id=c['id'], user=c['username'], comment=c['text'][:500], reply='', skip=True)
            continue
        reply, sources = made
        print('draft', c['id'], reply, sources)
        if dry:
            continue
        if COMMENT_APPROVAL:
            a.relay('comment_ready', id=c['id'], user=c['username'], comment=c['text'][:500], reply=reply)
        else:
            a.relay('comment_ready', id=c['id'], user=c['username'], comment=c['text'][:500], reply=reply, skip=True)
            post_reply(a, c['id'], reply)
            a.relay_soft('telegram', text=f"Replied to {c['username']}: {a.short(reply, 70)}")
    return True


if __name__ == '__main__':
    main()
