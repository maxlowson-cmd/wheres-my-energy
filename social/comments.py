"""Replies to Instagram comments. Run by .github/workflows/comments.yml.

Every 30 minutes: read comments on recent posts, draft a reply to each new one, and list the drafts on the relay's review
page (/social/review). Telegram gets one message per batch with a Review button (Max, 23 Dec 2026: one Telegram per comment
was overload). On the page the owner reads the whole thread and ticks, crosses, edits a draft, or asks for a new one with a
note. Ticking starts this again with REPLY_TO set, which posts exactly the text in the box. Nothing posts without a tick.

Voice (Max, 12 Dec 2026): an expert on the grid who pushes for renewables and wants to see progress, but not over the top.
Friendly, plain English, one fact or two, never names where the site's figures come from. Off-topic or blaming comments
get a calm reply that educates, never hiding (Max, 23 Dec 2026).
"""
import calendar, hashlib, json, os, re, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))


ME = 'wheresmyenergyfrom'
DAYS = 2  # only look at comments this new: the relay forgets drafts after 3 days, and a late reply looks odd anyway
MAX_PER_RUN = 6  # a spam wave can't run up the Claude bill
BACKFILL_MOST = 40  # drafts in one look-back run; run it again for the rest
REPLY_MAX = 320
DAILY_LIMIT = 1.0  # dollars of Claude a day on replies (Max, 26 Dec 2026: 235 drafts emptied the account in two days). What's left waits for tomorrow, most-liked first
MAX_TURNS = 4  # our replies in one thread before we let it rest, so two bots can't talk forever
BANNED = re.compile(r'\b(NESO|Elexon|Carbon Intensity API|Octopus|energy-charts|Open-Meteo|public(?:ly)? (?:data|available|information)|free data|open data|published data|as an AI|I am an AI|chatbot)\b', re.I)

VOICE = """You reply to comments on the Instagram account of Where's My Energy From?, a British site that shows people where their electricity and gas come from, by postcode, live.

Write as the person behind the account: someone who knows the GB grid inside out and quietly backs more renewables, storage and grid upgrades, and likes to see progress. Calm and understated, never over the top: no hype, no cheerleading, no exclamation marks, no "huge" or "amazing". Treat the commenter as a fellow enthusiast. Agree where they are right, gently correct where they are wrong, and add one thing they didn't know.

They started a conversation, and the aim is to keep it going: more back-and-forth is better. So leave the door open. Usually end with a short, genuine question back to them (what they think, what they've seen, where they are), and sometimes instead end on an open-ended thought they'll want to answer. Vary it; don't use the same question shape every time. Never a quiz or a sales question.

Set skip true (reply empty) only for spam, bots, adverts, a bare tag of another account, or comments by the account itself. Everything else gets a reply, including off-topic and angry comments: the owner wants them answered calmly, never hidden.
- Off-topic comments (immigration, party politics, politicians, other causes): don't argue the off-topic point or take sides. Acknowledge them briefly and bring it back to energy with one useful fact, for example what's being built near them or why bills work the way they do.
- Abuse aimed at someone: don't repeat it, and steer to the energy point if there is one.
- Harsh, rude or dismissive comments (the owner, 23 Dec 2026): be straight to the point. One or two short, plain sentences that state the fact or correct the claim, with no softening, no "I hear you", no agreeing to be polite, no question back and no site link. Firm but never rude or sarcastic, and don't mirror their tone.

Rules:
- Plain English, like a knowledgeable friend. Match the comment: a real question gets a proper answer in 1 or 2 short sentences (under 250 characters, at most one figure); a throwaway comment or emoji gets a light reply of about the same size. Usually no emoji; one at most.
- Every figure must be true and current. Use the post's own caption for today's figures. For anything else, search the web, once if you can, and use only facts from reliable sources (grid operator, government, regulator, Carbon Brief, BBC and the like) that you have just read. Each search costs money, so search only when the reply really needs a figure, date or project name; most replies need none. If you can't confirm a figure, leave it out rather than guess. Give dates for records ("in April this year").
- Never name or hint at where the site's figures come from, and never call data free, public or open. You can say "the grid operator" when you mean the body that runs the system.
- No hashtags, no links, no "follow us", no "great question", no sign-off. Don't start with the commenter's handle. You may use their first name if the handle clearly shows one.
- Never claim to be a person or an AI. Don't promise anything on the owner's behalf.
- Mention the site only if it really answers what they asked (for example where their own power comes from): say "search your area on the site, link in bio".
- Vary how replies end, and pick what suits this comment (the owner, 23 Dec 2026: don't push the same site link every time). Options: a genuine question back; an open thought; one concrete project or date that answers them; a pointer to the site. Point to the site at most about one reply in three, and only when it really helps this person, naming the kind of build that fits, for example "You can see where new battery storage is being built near you on our website, link in bio", or for data centres the site's map of planned data centres. Never send everyone to new cables: match the pointer to what they said (batteries, wind, solar, nuclear, data centres, their own area), or leave it out.
- If earlier_in_thread is given, you are continuing that conversation: answer their latest message, don't repeat what you already said. If they are just saying thanks or signing off, a brief warm close with no question is fine.
- A short friendly reply to emoji or praise is fine.
- If the comment is a complaint about their own bill or supplier, reply briefly and neutrally on the energy facts only.
- If owner_note is given, the owner read your last draft and wants it changed: follow the note.
- Many comments blame "the government" for slow progress. Don't agree, don't defend, and don't blame anyone else instead. Explain calmly why it takes time, choosing the reason that fits and confirming any figure first: big grid lines take many years from plan to switch-on (planning, consultation, legal challenges, then construction); local objections stop or delay sites such as battery farms, pylons and substations; new projects wait years in the queue to connect; cables, transformers and skilled crews are in short supply worldwide; offshore cables and converter stations take years to build. Then say what is already speeding up or under way.
- When someone says wind farms were built before the cables or grid were ready, or that we have too many: explain calmly that switch-offs happen on the windiest days, when the lines are full. On the many days that are only a bit windy, having lots of wind farms spread around the country means they still fill much of the gap that gas would otherwise fill. So building them early isn't wasted, and every new cable lets more of it through. Don't claim wind covers calm days: on still, cold days output across the whole country drops low, which is why batteries, sea cables to other countries and some gas are still needed.
- When it helps explain why wind farms get switched off, or why they were built before the cables, explain "connect and manage" and how grid strategy has changed: since about 2010, under successive governments, new wind farms have been allowed to connect before the grid upgrades behind them were finished, instead of waiting years. The trade-off was more clean power sooner, in exchange for paying some to turn down on the windiest days. More recently the plan has moved to building the grid ahead: big new sea cables and lines, and reform of the connection queue. Describe it as policy across governments, never by party or politician, without blame, and confirm any date or figure by searching first.
- Many people are angry when they learn wind gets switched off. Don't add to it or blame anyone (the government, companies, wind farms): give the fact calmly, then what is already under way to fix it, such as new cables and big batteries, so they leave with some hope. The grid is catching up. Name a project or a date only if you have just confirmed it."""

RULES = hashlib.md5(VOICE.encode()).hexdigest()[:8]  # saved with each draft, so the morning run only redoes drafts written under older rules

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


FIX = """You correct a short Instagram comment reply. Change only what the problems ask for and keep its facts, meaning and tone. Add no new facts. Plain English, under 250 characters."""
FIX_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['reply'], 'properties': {'reply': {'type': 'string'}}}


def fix_reply(client, reply, problems):
    """Correct a draft that broke a rule from its words alone. Asking the first request again paid for its web pages twice (53 of 241 drafts on 23-24 Dec)."""
    response = client.beta.messages.create(
        model='claude-opus-5-5', max_tokens=2000, system=[{'type': 'text', 'text': FIX}],
        messages=[{'role': 'user', 'content': json.dumps({'reply': reply, 'problems': problems}, ensure_ascii=False)}],
        betas=['server-side-fallback-2026-07-01'], fallbacks='default', output_config={'effort': 'low', 'format': {'type': 'json_schema', 'schema': FIX_SCHEMA}})
    _agent().spent('replies', response)
    if response.stop_reason in ('refusal', 'max_tokens'):
        return reply
    return json.loads([b.text for b in response.content if b.type == 'text'][-1])['reply'].strip()


def draft(c, client=None):
    """Return (reply, sources), or None to skip the comment."""
    client = client or _agent().claude()  # one client per run: a new one per draft was refused sign-in (HTTP 401)
    m = c['media']
    brief = {'post_caption': m.get('caption', ''), 'post_date': m.get('timestamp', '')[:10], 'comment_by': c['username'], 'comment': c['text'], 'today': time.strftime('%Y-%m-%d')}
    if c.get('thread'):
        brief['earlier_in_thread'] = c['thread']
    if c.get('owner_note'):
        brief['owner_note'] = c['owner_note']
        if c.get('last_draft'):
            brief['your_last_draft'] = c['last_draft']
    messages = [{'role': 'user', 'content': json.dumps(brief, ensure_ascii=False)}]
    for attempt in range(3):
        response = client.beta.messages.create(
            model='claude-opus-5-5', max_tokens=16000, system=[{'type': 'text', 'text': VOICE}], messages=messages,
            tools=[{'type': 'web_search_20260318', 'name': 'web_search', 'max_uses': 2, 'user_location': {'type': 'approximate', 'country': 'GB'}}],
            betas=['server-side-fallback-2026-07-01'], fallbacks='default',
            output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': SCHEMA}})
        _agent().spent('replies', response)
        if response.stop_reason == 'pause_turn':  # the search ran long: let it carry on
            messages = messages[:1] + [{'role': 'assistant', 'content': response.content}]
            continue
        if response.stop_reason in ('refusal', 'max_tokens'):
            print('no draft:', response.stop_reason)
            return None
        text = [b.text for b in response.content if b.type == 'text'][-1]
        out = json.loads(text)
        if out['skip'] or not out['reply'].strip():
            return None
        reply = out['reply'].strip()
        for _ in range(2):
            problems = check_reply(reply)
            if not problems:
                break
            print('redraft:', problems)
            reply = fix_reply(client, reply, problems)
        return None if check_reply(reply) else (reply, out['sources'][:3])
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
        a.relay_soft('telegram', text=f"Reply to {meta.get('user', 'a comment')} didn't post: Instagram turned it down. It's back on the review page.")
        return False
    a.relay_soft('comment_done', id=comment_id, kind='approved')  # Max, 23 Dec 2026: no message when a reply posts, only when one fails
    return True


def every_post(a, most=200):
    """All posts, newest first, following Instagram's pages."""
    posts, after = [], None
    while len(posts) < most:
        s, d = a.graph(f'/{a.IG}/media', fields='id,caption,timestamp,comments_count,permalink', limit=50, **({'after': after} if after else {}))
        if s >= 300:
            raise RuntimeError(f'media: {s} {str(d)[:200]}')
        posts += d.get('data', [])
        after = ((d.get('paging') or {}).get('cursors') or {}).get('after')
        if not after or not (d.get('paging') or {}).get('next'):
            break
    return posts[:most]


def look_back(a, redo=()):
    """Max, 23 Dec 2026: every comment on every post that's still waiting for us, for the review page. Threads where we had
    the last word go to the page greyed out, so he can see they're done. Returns the comments to draft."""
    todo = []
    for m in every_post(a):
        if not m.get('comments_count'):
            continue
        s, c = a.graph(f"/{m['id']}/comments", fields='id,text,username,timestamp,like_count,replies{id,text,username,timestamp,like_count}', limit=50)
        if s >= 300:
            raise RuntimeError(f'comments: {s} {str(c)[:200]}')
        for x in c.get('data', []):
            if x.get('username', '').lower() == ME or not x.get('text', '').strip():
                continue
            x = {**x, 'media': m}
            replies = sorted((x.get('replies') or {}).get('data', []), key=lambda r: r.get('timestamp', ''))
            if replies and replies[-1].get('username', '').lower() == ME:  # we had the last word
                if not a.relay('comment_seen', id=x['id']).get('seen'):
                    turns = [{'by': r.get('username', ''), 'text': r.get('text', '')} for r in replies]
                    a.relay('comment_ready', id=x['id'], user=x['username'], comment=x['text'], reply='', kind='answered', **context({**x, 'thread': [{'by': x['username'], 'text': x['text']}] + turns}))
                continue
            item = latest_turn(x)
            if item and (item['id'] in redo or not a.relay('comment_seen', id=item['id']).get('seen')):
                todo.append(item)
    return todo


def context(c):
    """What the review page shows around the draft: the post, the thread so far and the likes."""
    m = c.get('media', {})
    return {'post': (m.get('caption') or '').split('\n')[0][:160], 'link': m.get('permalink', ''), 'likes': c.get('like_count') or 0, 'thread': c.get('thread', [])}


def claude_down(e):
    """A failure every comment shares (no credit, sign-in refused, Claude overloaded) gets one plain message instead of one per comment."""
    t = str(e).lower()
    if 'credit balance' in t or 'billing' in t:
        return "Claude credits ran out, so comment replies are paused. Top up in the Anthropic Console (Plans & Billing); waiting comments get drafted after."
    if any(k in t for k in ('401', '403', 'x-api-key', 'authentication', 'permission', 'overloaded', '529', 'rate limit', '429')):
        return "Claude isn't answering, so comment replies are paused. Ask Claude."
    return ''


def with_note(a, c):
    """A comment drafted again keeps the owner's note and sees the draft it replaces."""
    old = a.relay_soft('comment_get', id=c['id']) or {}
    return {**c, 'owner_note': old.get('note', ''), 'last_draft': old.get('reply', '')}


def main():
    a = _agent()
    if os.environ.get('REPLY_TO'):
        return send_approved(a, os.environ['REPLY_TO'])
    todo = []
    redo = set(filter(None, os.environ.get('REDRAFT', '').replace(',', ' ').split()))  # draft these again, e.g. after a voice change
    morning = os.environ.get('MORNING') == '1'
    if morning:  # Max, 23 Dec 2026: rule changes must reach drafts already waiting. Only drafts written under older rules are made again
        redo |= set((a.relay_soft('comment_waiting', rules=RULES) or {}).get('ids', []))
    for c in recent_comments(a, redo=redo):
        if c['id'] in redo:  # asked for from the review page: take the owner's note and the draft it's about
            c = with_note(a, c)
        seen = a.relay('comment_seen', id=c['id'])
        if c['id'] in redo or not seen.get('seen') or (seen.get('failed') and time.time() - seen.get('made', 0) / 1000 > 3600):  # a failed draft is retried hourly
            todo.append((c, seen.get('failed')))
    many = morning or os.environ.get('BACKFILL') == '1'
    if many:
        todo = [(with_note(a, c) if c['id'] in redo else c, False) for c in look_back(a, redo)]
    todo.sort(key=lambda t: -(t[0].get('like_count') or 0))  # the most-liked first: they sit at the top, where most people read
    print(len(todo), 'comments to draft')
    drafted = 0
    dry = os.environ.get('DRY_RUN') == '1'  # print the drafts and send nothing: no Telegram, nothing marked as seen or failed
    asked = set() if morning else set(redo)  # a new draft asked for on the review page is made even past the limit
    for c, failed_before in todo[:BACKFILL_MOST if many else MAX_PER_RUN]:
        if c['id'] not in asked and ((a.relay_soft('spend_today', kind='replies') or {}).get('usd') or 0) >= DAILY_LIMIT:
            print("today's Claude limit for replies is reached; the rest wait for tomorrow")  # left unseen, so tomorrow's runs draft them
            continue
        try:
            made = draft(c)
        except Exception as e:
            print('draft failed:', str(e)[:300])
            if dry:
                continue
            down = claude_down(e)
            if down:  # 25 Dec: out of credit, a dozen comments sent a dozen Telegrams; a shared cause sends one, at most every 6 hours
                a.relay_soft('telegram', text=down, once='claude-down')
            elif not failed_before:  # one Telegram per comment, not one every 15 minutes
                a.relay_soft('telegram', text=f"Couldn't draft a reply to {c['username']}. Ask Claude.")
            a.relay_soft('comment_ready', id=c['id'], user=c['username'], comment=c['text'][:500], reply='', skip=True, failed=True)
            if down:  # the rest would fail the same way; they stay unseen and are drafted once Claude is back
                break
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
        a.relay('comment_ready', id=c['id'], user=c['username'], comment=c['text'], reply=reply, rules=RULES, **context(c))
        drafted += c['id'] not in redo
    if morning and not dry:  # the morning review link goes out even when nothing is waiting, with the counts
        a.relay_soft('comment_digest', morning=True)
    elif drafted:  # one Telegram for the batch, with the Review button; a redraft asked for on the page needs none
        a.relay_soft('comment_digest')
    return True


if __name__ == '__main__':
    main()
