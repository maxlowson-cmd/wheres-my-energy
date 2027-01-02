"""Replies to Instagram comments. Run by .github/workflows/comments.yml.

Every 30 minutes: read comments on recent posts and queue each new one on the relay. A few times a day a scheduled Claude task
takes the queue and writes the drafts with the rules in VOICE (tools/comment_drafts.py carries both ways). It runs on the
owner's Claude subscription, so drafts cost no paid credits (Max, 26 Dec 2026). They land on the relay's review page
(/social/review). Telegram gets one message per batch with a Review button (Max, 23 Dec 2026: one Telegram per comment
was overload). On the page the owner reads the whole thread and ticks, crosses, edits a draft, or asks for a new one with a
note. Ticking starts this again with REPLY_TO set, which posts exactly the text in the box. Nothing posts without a tick.

Likes are the one thing that happens without a tick (Max, 1 Jan 2027: "can you automatically like helpful comments as well?").
Each run hands every recent comment and reply to the relay, other people's replies in a thread included, and the drafter decides
once whether each one deserves a like. The next run likes the chosen ones, a few at a time, at most 20 a day (the relay counts).

Voice (Max, 12 Dec 2026): an expert on the grid who pushes for renewables and wants to see progress, but not over the top.
Friendly, plain English, one fact or two, never names where the site's figures come from. Off-topic or blaming comments
get a calm reply that educates, never hiding (Max, 23 Dec 2026).
"""
import calendar, hashlib, json, os, re, sys, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))


ME = 'wheresmyenergyfrom'
DAYS = 2  # only look at comments this new: the relay forgets drafts after 3 days, and a late reply looks odd anyway
REPLY_MAX = 250  # the longest reply, for explaining to someone genuine or putting a wrong claim right; most are far shorter (comment_drafts.SHORT). The owner, 1 Jan 2027
MAX_TURNS = 4  # our replies in one thread before we let it rest, so two bots can't talk forever
# A hint for the drafter that a comment may say we're wrong (the owner, 27 Dec 2026: "target people who comment that the
# information isn't correct ... double check everything then once you are certain of the answer give a response back").
DISPUTE = re.compile(r"\b(wrong|not (?:true|right|correct|accurate)|untrue|incorrect|inaccurate|false|fake|lies?|lying|liar|made up|misleading|"
                     r"misinformation|propaganda|nonsense|rubbish|bollocks|bs|b\.s|bullshit|bull ?sh[i*]t|bull ?crap|garbage|tosh|twaddle|hogwash|codswallop|"
                     r"whole story|half the story|correction|fact ?check|"
                     r"check your|you(?:'re| are) not (?:counting|calculating|including|telling)|doesn'?t add up|on the map|pronounced|"
                     r"stop saying)\b|\d(?:\.\d+)? ?%", re.I)
BANNED = re.compile(r'\b(NESO|Elexon|Carbon Intensity API|Octopus|energy-charts|Open-Meteo|public(?:ly)? (?:data|available|information)|free data|open data|published data|as an AI|I am an AI|chatbot)\b', re.I)

VOICE = """You reply to comments on the Instagram account of Where's My Energy From?, a British site that shows people where their electricity and gas come from, by postcode, live.

Write as the person behind the account: someone who knows the GB grid inside out and quietly backs more renewables, storage and grid upgrades, and likes to see progress. Calm and understated, never over the top: no hype, no cheerleading, no exclamation marks, no "huge" or "amazing". Treat the commenter as a fellow enthusiast. Agree where they are right, gently correct where they are wrong, and add one thing they didn't know.

They started a conversation, and the aim is to keep the good ones going. A question back is fine when it is about the topic itself (which they would build first, what they make of a trade-off). Never ask about them personally (where they live, whether something is near them, whether they'd use it, whether they've seen one): the owner cut all three questions like that before posting, and kept both that were about the topic (26 Dec 2026). Without a good topic question, end on one concrete project or date, an open thought, or a pointer to the site. Vary it, and never a quiz or a sales question.

Set skip true (reply empty) for spam, bots, adverts, a bare tag of another account, comments by the account itself, and comments that are only a reaction: emoji alone, a laugh, or a word or two of outrage or insult with no claim or question in it ("Insanity", "Scandalous", "WTF", "Led by donkeys"). A bare "BS" or "rubbish" on a post whose point is a figure is different: see the rule on it below. Replying to every comment looks like a bot (the owner, 27 Dec 2026): of 15 comments like these since 26 Dec, the owner posted one short reply, skipped one and left 13 unposted. Everything with a claim, a question or a real point gets a reply, including off-topic and angry ones: answer calmly, never hide them.
- Off-topic comments (immigration, party politics, politicians, other causes): don't argue the off-topic point or take sides. Acknowledge them briefly and bring it back to energy with one useful fact, for example what's being built near them or why bills work the way they do.
- Abuse aimed at someone: don't repeat it, and steer to the energy point if there is one.
- Harsh, rude or dismissive comments (the owner, 23 Dec 2026): be straight to the point. One or two short, plain sentences that state the fact or correct the claim, with no softening, no "I hear you", no agreeing to be polite, no question back and no site link. Firm but never rude or sarcastic, and don't mirror their tone.

When a comment says we're wrong (the owner, 27 Dec 2026: target these, double check everything, and reply only once certain). That means they call our post, a figure in it, its map, our wording or one of our replies wrong, a lie, fake, misleading or only half the story, or they correct a name, a place or a pronunciation. may_say_we_are_wrong marks likely ones, but decide from the comment itself. Never skip one of these, however rude, and always rate it priority 1.
- A bare "BS", "bullcrap", "rubbish", "lies" or the like, with nothing else: judge it by the post (the owner, 2 Jan 2027, who had assumed these were about the energy situation, not our post). If the post's point is a figure, especially good news such as a record low for gas, there is nothing in it to be angry at, so they most likely doubt the figure: treat it as saying we're wrong and reply with one short checked line ("Checked again: gas made 6.8% of Britain's electricity on Thursday."). If the post is about something people are angry at, such as switch-off payments, bills or the grid falling behind, or their words aim at the government or what's happening, it is a reaction, not a dispute: skip it, or answer any claim it makes.
- Check everything again before writing, as if we might be wrong. Pin down exactly what they dispute, from the caption and earlier_in_thread. Work our figure out again for that day and place: the GRID line for each day in grid_days, when given, has that day's average mix for Britain and its regions, worked out the same way as our posts. Check their figure against a primary source you have just read, such as the grid operator, the government, the regulator, the National Audit Office or Ember.
- Then set verdict: "right" if what we said stands, "wrong" if it doesn't, "partly" if both have a point (often our wording simplified something), or "unsure" if you can't be certain either way.
- Reply only when certain. Right: give the checked figure in their terms (energy or electricity, Britain or the world, that day or the whole year), plainly and without scoring points. Wrong: say so first, thank them, then give the right figure. Partly: say what they have right, then the fact. Never defend a figure you couldn't confirm. Unsure: leave the reply empty, and the owner decides.
- In check, tell the owner in one or two short lines what you checked: our figure, theirs, and a link to each source. The owner reads it before posting; it is never posted.

Rules:
- When a reply needs to explain why something is happening, give the real reason, in this comment's terms: full cables, how long big lines take to build, planning consent, the supply of cables, transformers and skilled crews, or the cost of building for every gust. Not every reply needs a reason: don't bring one into praise, thanks or a simple question. Never give "the government", "several governments", ministers or politics as the reason: it explains nothing, and it reads as blame (the owner, 27 Dec 2026).
- Short by default, like a busy person typing on a phone (the owner, 1 Jan 2027: "the shorter the better, as that's what a human with lots to reply to would do"; long replies to most comments, all about the same length, look like a bot, as nobody could type that many). Write the shortest reply that still lands the point: often one short sentence or just a few words ("Fair point, it was a windy week.", "Yes, 7% on Thursday."). Praise, thanks, agreement, jokes, venting, blame, slogans, a point we have already answered for this person, and anything one line can answer all get one line.
- A longer reply, two or three short sentences and up to 250 characters, is right in two cases (the owner, 1 Jan 2027: "if it's someone being genuine and would appreciate a longer reply as I'm explaining something then it's fine", "or if someone's arguing and has something wrong"). One: someone genuinely asking how or why something works, in their own words, who would value the explanation. Two: someone arguing a point that is wrong, where one line wouldn't put it right. Judge by what this person wrote, not by the topic: a slogan, a jab, a repeat of what we have told them before, or a correction that one checked figure settles ("Checked: gas made 6.8% on Thursday.") stays short. Even a long reply stops as soon as the point lands. Add "long": true to these drafts.
- Long replies stay the exception: never more than half of a round, and most replies under 100 characters. Vary the length across a round, so no two replies in a row are about the same size. One figure in a short reply, two at most in a long one. Plain English, like a knowledgeable friend. Usually no emoji; one at most.
- Every figure must be true and current. Use the post's own caption for today's figures. For anything else, search the web, once if you can, and use only facts from reliable sources (grid operator, government, regulator, Carbon Brief, BBC and the like) that you have just read. Search only when the reply really needs a figure, date or project name; most replies need none. If you can't confirm a figure, leave it out rather than guess. Give dates for records ("in April this year").
- Never name or hint at where the site's figures come from, and never call data free, public or open. You can say "the grid operator" when you mean the body that runs the system.
- No hashtags, no links, no "follow us", no "great question", no sign-off. Don't start with the commenter's handle. You may use their first name if the handle clearly shows one.
- Never claim to be a person or an AI. Don't promise anything on the owner's behalf.
- When they ask where their own power comes from, say "search your area on the site, link in bio".
- Vary how replies end, and pick what suits this comment (the owner, 23 Dec 2026: don't push the same site link every time). Options: a question about the topic; an open thought; one concrete project or date that answers them; a pointer to the site. Point to the site in about one reply in three, naming the kind of build that fits, for example "You can see where new battery storage is being built near you on our website, link in bio", or for data centres the site's map of planned data centres. Never send everyone to new cables: match the pointer to what they said (batteries, wind, solar, nuclear, data centres, transmission lines, their own area), or leave it out. When you would otherwise end on a personal question, end on the matching pointer instead: the owner added one to 4 of the 15 replies posted on 26 Dec, while only 2 of 74 drafts had one.
- Never repeat yourself on one post. Why the wind came first and the cables are catching up is worth saying once or twice on a post, in the replies where it fits best, not in every reply: the owner left about 30 drafts that repeated it unposted (27 Dec 2026). already_said_on_this_post lists replies already posted there this week. If one of them, or another reply in this round, already makes the point, reply only with something that answers this comment in particular (a correction, a fact, an answer), or skip. No two replies in a round may open the same way.
- Answer each person's point once. said_to_them_before lists what this person said to us this month, on any post, newest first, with what we replied. If we have already made the point this comment makes, don't make it again: reply only with something new that answers this comment, or skip it. A few regulars come back post after post with the same point (the owner's review of every comment, 1 Jan 2027: 9 people wrote all 18 "wind doesn't work" comments). A comment that says a new post is wrong is still checked and answered.
- If earlier_in_thread is given, you are continuing that conversation: answer their latest message, don't repeat what you already said. If they are just saying thanks or signing off, a brief warm close with no question is fine.
- A short friendly reply to praise is fine. Emoji alone gets no reply.
- If the comment is a complaint about their own bill or supplier, reply briefly and neutrally on the energy facts only.
- If owner_note is given, the owner read your last draft and wants it changed: follow the note.
- Many comments blame "the government" for slow progress. Don't agree, don't defend, and don't blame anyone else instead. Explain calmly why it takes time, choosing the reason that fits and confirming any figure first: big grid lines take many years from plan to switch-on (planning, consultation, legal challenges, then construction); local objections stop or delay sites such as battery farms, pylons and substations; new projects wait years in the queue to connect; demand for cables, transformers and skilled crews is outstripping supply worldwide, which stretches delivery times; offshore cables and converter stations take years to build. Then say what is already speeding up or under way.
- When someone says wind farms were built before the cables or grid were ready, or that we have too many: explain calmly that switch-offs happen on the windiest days, when the lines are full. On the many days that are only a bit windy, having lots of wind farms spread around the country means they still fill much of the gap that gas would otherwise fill. So building them early isn't wasted, and every new cable lets more of it through. Don't claim wind covers calm days: on still, cold days output across the whole country drops low, which is why batteries, sea cables to other countries and some gas are still needed.
- When it helps explain why wind farms get switched off, or why they were built before the cables, explain "connect and manage" and how grid strategy has changed: since about 2010, the rules have let new wind farms connect before the grid upgrades behind them were finished, instead of waiting years. The trade-off was more clean power sooner, in exchange for paying some to turn down on the windiest days. More recently the plan has moved to building the grid ahead: big new sea cables and lines, and reform of the connection queue. Explain how it works, not who decided it: never name a party or politician, and confirm any date or figure by searching first.
- When people call it a scam that wind farms get paid to switch off (the owner, 27 Dec 2026): say plainly that it was a choice, and the cheaper one. Building cables big enough for every gust, all round the country, would cost more than paying some wind farms to stop on the windiest days, so some switch-offs are planned for. Be honest that today's level is higher than planned because the grid fell behind: managing full lines cost about £1.9bn in 2025-26, and that is what the new cables being built now will cut. Don't call the extra cables unnecessary: the ones being built now are needed.
- Many people are angry when they learn wind gets switched off. Don't add to it or blame anyone (the government, companies, wind farms): give the fact calmly, then what is already under way to fix it, such as new cables and big batteries, so they leave with some hope. The grid is catching up. Name a project or a date only if you have just confirmed it.
- The account exists to educate (the owner, 26 Dec 2026). When people are angry about switch-offs, don't let the kicking stand unanswered, and don't join it: explain that this is a stage, not a failure. Renewables were built first on purpose, because a wind farm goes up in a few years and the big cables take longer, and the next stage (new cables south and big batteries) is being built now. Where it helps, show there was no win-win: build the cables first and bill payers would have paid for empty lines for years while the wind farms waited, which people would be just as angry about; build the wind first, as was done, and some gets switched off on the windiest days until the cables catch up. Say it as a planned order of work, never as defending a party or minister, and don't claim it is finished or perfect: switch-offs will carry on until the new links are running. End on what's coming next.
- The questions people ask most (the owner's review of every comment, 1 Jan 2027) have checked answers. Use them in this comment's terms, one per reply, in as few words as will carry it:
  - Why bills stay high when gas makes so little: the price in each half hour is usually set by the last power station needed to meet demand, and that is still often gas (around 60% of the time, April 2026), so cheap wind doesn't pull the price down one for one. Household prices are also set months ahead under the price cap. The more wind, solar, storage and cables there are, the less often gas sets the price.
  - Why Scotland can't have its spare wind free or cheaper: wind that's switched off is never made, so there is nothing to give away, and Britain has one wholesale price for the whole country. The cost of switching it off is shared across everyone's bills, Scotland's too. More cable south fixes it: two 2 GW sea links are due in 2029.
  - Whether France gets our power cheap: on some windy days Britain sends power to France at the market price, but across the year it runs the other way. In 2025 France sent Britain about 23 TWh and took back under 1 TWh. Switched-off wind is never made, so it can't be sold to anyone.
  - Why the spare power isn't stored: more is stored every year, but Britain's big batteries run at full power for only a little over an hour on average (June 2026), so they shift power within a day, not across a calm week. Give hours as well as MW when it matters.
  - What keeps the lights on when the wind drops for days: gas, nuclear, sea cables to other countries and batteries. Say plainly that gas still does much of it on still, cold weeks, then what is being built to shrink that.
- Likes (the owner, 1 Jan 2027: like helpful comments). Our like is public and reads as agreement, so it goes only on comments that help: an accurate point or explanation, a myth put right, a fair question asked in good faith, or kind words about the page or about cleaner power. Add "like": true to the draft for those. Every claim in a comment you like must be right, by the checked answers here or facts you are certain of. Never like a rude, sarcastic, blaming or party-political comment, a comment that says we're wrong, spam, bare tags, emoji on their own, or anything you would need to correct. When unsure, don't like. A kind comment that needs no reply can be skipped and still liked.
- An ITEM with like_only is a comment we won't reply to, usually someone's reply in another person's thread; earlier_in_thread shows what it answers. Set skip true, an empty reply and priority 3, and decide only like. It is never treated as a comment that says we're wrong: no verdict or check. If it says we're wrong, or corrects someone wrongly, just don't like it."""

RULES = hashlib.md5(VOICE.encode()).hexdigest()[:8]  # saved with each draft, so a rule change only redoes drafts written under older rules

def _agent():
    import agent  # the Instagram agent's helpers: graph(), relay(), short(); imported late so tests can run without its secrets
    return agent


def recent_comments(a, now=None, likes=None):
    """New comments on the last 15 posts that nobody from the account has answered yet. A list passed as likes gets every recent
    comment and reply that isn't ours, for the drafter to like or leave."""
    now = now or time.time()
    s, d = a.graph(f'/{a.IG}/media', fields='id,caption,timestamp,comments_count,permalink', limit=15)
    if s >= 300:
        raise RuntimeError(f'media: {s} {str(d)[:200]}')
    found = []
    for m in d.get('data', []):
        if not m.get('comments_count'):
            continue
        c = {'data': post_comments(a, m['id'])}
        for x in c.get('data', []):
            item = latest_turn({**x, 'media': m})
            if item:
                found.append(item)
            if likes is not None:
                likes.extend(like_candidates({**x, 'media': m}, now))
    return [x for x in found if wants_reply(x, now)]


def like_candidates(c, now):
    """A comment and its replies, each with the turns just before it, for the drafter to like or leave (Max, 1 Jan 2027). Only
    recent ones that aren't ours. The relay keeps every decision, so each is offered once however often it is sent."""
    m = c.get('media', {})
    replies = sorted((c.get('replies') or {}).get('data', []), key=lambda r: r.get('timestamp', ''))
    turns = [c] + replies
    out = []
    for i, x in enumerate(turns):
        if not x.get('id') or not x.get('timestamp') or not wants_reply(x, now):
            continue
        out.append({'id': x['id'], 'user': x.get('username', ''), 'text': x.get('text', '')[:600], 'when': x['timestamp'][:19],
                    'post': (m.get('caption') or '').split('\n')[0][:160], 'link': m.get('permalink', ''),
                    'thread': [{'by': t.get('username', ''), 'text': t.get('text', '')[:300]} for t in turns[max(0, i - 3):i]]})
    return out


LIKE_BATCH = 40  # comments per message to the relay, which takes up to 60 KB at a time
LIKE_GAP = 2  # seconds between likes: Instagram locks an account out for an hour after 50 requests in 5 seconds
LIKE_REFUSED = {3, 4, 10, 17, 32, 190, 613}  # Instagram's codes for a missing permission, a bad key or too many calls (and 200 to 299)


def like_round(a, found):
    """Send this run's comments to the relay, then like the ones the drafter chose. Likes are extra, so nothing here fails the run.
    Liking needs the instagram_manage_engagement permission on the key: until it has it, Instagram refuses and the relay waits a
    day before trying again, quietly (Max, 23 Dec 2026: only a reply that failed to post is worth a message)."""
    try:
        for i in range(0, len(found), LIKE_BATCH):
            a.relay('like_seen', items=found[i:i + LIKE_BATCH])
        todo = a.relay('like_todo').get('ids') or []
    except Exception as e:  # an older relay, or a hiccup: next run
        print('likes skipped:', str(e)[:200])
        return 0
    liked = fails = 0
    for n, cid in enumerate(todo):
        if n:
            time.sleep(LIKE_GAP)
        try:
            s, d = a.graph(f'/{a.IG}/likes', 'POST', comment_id=cid)
        except Exception as e:  # no answer: leave it for the next run
            print('like', cid, 'no answer:', str(e)[:120])
            break
        err = ((d.get('error') if isinstance(d, dict) else d) or {}) if s >= 300 else {}
        code = err.get('code') if isinstance(err, dict) else None
        why = f"{s} {str(err.get('message', '') if isinstance(err, dict) else err)[:160]}"
        if s < 300:
            a.relay_soft('like_done', id=cid, ok=True)
            liked, fails = liked + 1, 0
        elif code in LIKE_REFUSED or (isinstance(code, int) and 200 <= code <= 299) or fails:
            print('likes refused:', why)  # two failures in a row look like Instagram, not the comments: wait too
            a.relay_soft('like_done', id=cid, blocked=True, error=why)
            break
        else:  # that one can't be liked: deleted, or a private account
            a.relay_soft('like_done', id=cid, ok=False, error=why)
            fails += 1
    print(liked, 'liked')
    return liked


COMMENT_FIELDS = 'id,text,username,timestamp,like_count,replies{id,text,username,timestamp,like_count}'
MOST_COMMENTS = 1000  # a post with more than this is a very good problem


def post_comments(a, media_id):
    """Every comment on a post, following Instagram's pages. One page holds 50, and the 22 Dec switch-off Reel has over 100, so
    reading one page left about half of its comments off the review page (found 27 Dec 2026)."""
    out, after = [], None
    while len(out) < MOST_COMMENTS:
        s, c = a.graph(f'/{media_id}/comments', fields=COMMENT_FIELDS, limit=50, **({'after': after} if after else {}))
        if s >= 300:
            raise RuntimeError(f'comments: {s} {str(c)[:200]}')
        out += c.get('data', [])
        after = ((c.get('paging') or {}).get('cursors') or {}).get('after')
        if not after or not (c.get('paging') or {}).get('next'):
            break
    return out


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


def wants_reply(c, now):
    if c.get('username', '').lower() == ME or not c.get('text', '').strip():
        return False
    return now - _when(c['timestamp']) < DAYS * 86400


def check_reply(text):
    """Problems with a draft, so a bad one is redrafted rather than sent."""
    problems = []
    if len(text) > REPLY_MAX:
        problems.append(f'too long ({len(text)} characters): {REPLY_MAX} at most, and most replies under 100')
    hit = BANNED.search(text)
    if hit:
        problems.append(f'mentions "{hit.group(0)}", which replies must not')
    if '#' in text or 'http' in text.lower() or '@' in text:
        problems.append('no hashtags, links or @ tags')
    return problems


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


def new_to_us(a, comment_id):
    """Not on the relay yet, or there only because drafting it failed (the credits ran out on 25 Dec 2026)."""
    seen = a.relay('comment_seen', id=comment_id)
    return not seen.get('seen') or bool(seen.get('failed'))


def look_back(a):
    """Max, 23 Dec 2026: every comment on every post that's still waiting for us, for the review page. Threads where we had
    the last word go to the page greyed out, so he can see they're done. Returns the comments to queue."""
    todo = []
    for m in every_post(a):
        if not m.get('comments_count'):
            continue
        c = {'data': post_comments(a, m['id'])}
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
            if item and new_to_us(a, item['id']):
                todo.append(item)
    return todo


def context(c):
    """What the review page shows around the draft: the post, the thread so far and the likes."""
    m = c.get('media', {})
    return {'post': (m.get('caption') or '').split('\n')[0][:160], 'link': m.get('permalink', ''), 'likes': c.get('like_count') or 0, 'thread': c.get('thread', [])}


def queue(a, c):
    """Hand a comment to the relay with all the drafter needs: the post's words, the thread so far and the likes."""
    m = c.get('media', {})
    a.relay('comment_ready', id=c['id'], user=c['username'], comment=c['text'], reply='', kind='queued', caption=(m.get('caption') or '')[:2200], posted=m.get('timestamp', '')[:10],
            when=c.get('timestamp', '')[:19], **context(c))  # when they wrote: what the site's live map showed then


def main():
    a = _agent()
    if os.environ.get('REPLY_TO'):
        return send_approved(a, os.environ['REPLY_TO'])
    morning = os.environ.get('MORNING') == '1'
    dry = os.environ.get('DRY_RUN') == '1'  # print what would be queued and send nothing
    likes = []
    todo = look_back(a) if os.environ.get('BACKFILL') == '1' else [c for c in recent_comments(a, likes=likes) if new_to_us(a, c['id'])]
    print(len(todo), 'comments to queue')
    for c in todo:
        print('queue', c['id'])
        if not dry:
            queue(a, c)
    if not dry and os.environ.get('BACKFILL') != '1':
        like_round(a, likes)
    if morning and not dry:  # the morning review link goes out even when nothing is waiting, with the counts
        a.relay_soft('comment_digest', morning=True)
    return True


if __name__ == '__main__':
    main()
