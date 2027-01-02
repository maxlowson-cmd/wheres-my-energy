"""Daily Instagram agent: gather post ideas from the live site, pick one, publish it, and learn from how past posts did.

Every number comes from the site's own data feeds; nothing here writes figures. Run by .github/workflows/social.yml.
DRY_RUN=1 renders every idea into out/ and publishes nothing.
"""
from zoneinfo import ZoneInfo
import base64, datetime as dt, json, math, os, pathlib, random, re, time, urllib.error, urllib.parse, urllib.request
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import extras
from playwright.sync_api import sync_playwright

SITE = 'https://www.wheresmyenergyfrom.co.uk/'
RELAY = 'https://wheres-my-energy-relay.wheresmyenergy.workers.dev'
GRAPH = 'https://graph.facebook.com/v25.0'
IG = '17841480414221894'
UA = 'wheres-my-energy-agent/1.0'
TOKEN, KEY = os.environ.get('INSTAGRAM_TOKEN', ''), os.environ['SOCIAL_KEY']
DRY = os.environ.get('DRY_RUN') == '1'
OUT = pathlib.Path('out')
ANTHROPIC_KEY = os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('ANTHROPIC_IDENTITY_TOKEN_FILE', '')  # a stored key, or GitHub's identity swapped for a Claude token
_claude = None


def claude():
    """One Claude client for the whole run. Each new client swaps the run's GitHub identity for a Claude sign-in again,
    and Claude refuses a second swap of the same identity (HTTP 401): on 23 Dec that failed 5 of 6 comment drafts."""
    global _claude
    if _claude is None:
        import anthropic
        _claude = anthropic.Anthropic()
    return _claude


# Max's own Claude plan instead of the pay-as-you-go API (Max, 27 Dec 2026: "Can you not push them through GitHub so it comes from
# my prepaid for credits?"). Claude Code signs in with CLAUDE_CODE_OAUTH_TOKEN, a one-year token Max made with `claude setup-token`
# and saved as a GitHub secret himself. Without it, everything still goes to the API as before.
SUBSCRIPTION = bool(os.environ.get('CLAUDE_CODE_OAUTH_TOKEN'))


class Said:
    """Enough of an API answer for the code that reads one: a stop reason and one text block."""
    def __init__(self, text, stop_reason='end_turn'):
        self.stop_reason, self.usage, self.model = stop_reason, None, 'claude-code'
        self.content = [Block(text)]


class Block:
    type = 'text'

    def __init__(self, text):
        self.text = text


def ask_claude(kind, system, messages, schema, effort, max_tokens):
    """One answer from Claude as JSON text that fits schema, in an object read like an API answer. On Max's plan when the
    token is there, else the API (counted in the daily spend)."""
    if SUBSCRIPTION:
        return claude_code(system, messages, schema, effort)
    return spent(kind, claude().beta.messages.create(model='claude-opus-5-5', max_tokens=max_tokens, system=[{'type': 'text', 'text': system}], messages=messages,
                                                     betas=['server-side-fallback-2026-07-01'], fallbacks='default', output_config={'effort': effort, 'format': {'type': 'json_schema', 'schema': schema}}))


def claude_code(system, messages, schema, effort):
    """Claude Code in print mode on Max's plan: no tools, no saved session, run from an empty folder so no CLAUDE.md is read.
    Never --bare, which ignores the plan's token. A rewrite request goes in as one prompt with the earlier answer marked."""
    import subprocess, tempfile
    prompt = messages[0]['content'] if len(messages) == 1 else '\n\n'.join(f"[{'Your earlier answer' if m['role'] == 'assistant' else 'Request'}]\n{m['content']}" for m in messages)
    cmd = ['claude', '-p', '--output-format', 'json', '--json-schema', json.dumps(schema), '--system-prompt', system, '--model', 'opus', '--effort', effort,
           '--tools', '', '--no-session-persistence']
    with tempfile.TemporaryDirectory() as here:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900, cwd=here, env={**os.environ, 'DISABLE_AUTOUPDATER': '1'})
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f'Claude Code gave no answer (exit {r.returncode}): {r.stderr.strip()[-160:]}') from None
    if out.get('is_error'):
        raise RuntimeError(f"Claude Code: {str(out.get('result'))[:160]}")
    if 'structured_output' not in out:  # it declined, or never fitted the schema
        return Said('', 'refusal')
    return Said(json.dumps(out['structured_output'], ensure_ascii=False))


# Dollars per million tokens: input, output, cache write, cache read (Anthropic's price list, Dec 2026). A web search is 1 cent.
CLAUDE_PRICES = {'claude-opus-5': (5, 25, 6.25, 0.5), 'claude-opus-5-5': (4, 20, 5, 0.2), 'claude-opus-5-6': (4, 20, 5, 0.2)}
WEB_SEARCH = 0.01


def claude_cost(response):
    """What one Claude answer cost in dollars, from the token counts that come back with it. None if it carries no counts."""
    u = getattr(response, 'usage', None)
    count = lambda o, name: v if isinstance(v := getattr(o, name, 0), int) else 0
    if not count(u, 'input_tokens') and not count(u, 'output_tokens'):
        return None
    price = CLAUDE_PRICES.get(str(getattr(response, 'model', '')), CLAUDE_PRICES['claude-opus-5-5'])
    tokens = [count(u, n) for n in ('input_tokens', 'output_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')]
    return sum(n * p for n, p in zip(tokens, price)) / 1e6 + count(getattr(u, 'server_tool_use', None), 'web_search_requests') * WEB_SEARCH


def spent(kind, response):
    """Add an answer's cost to today's Claude spend, for the morning numbers. Never stops the job it is counting."""
    try:
        cost = claude_cost(response)
        if cost:
            relay('spend', kind=kind, micros=round(cost * 1e6))  # millionths of a dollar, so the relay adds whole numbers
    except Exception as e:
        print('spend not saved:', str(e)[:120])
    return response


ANGLES = ('guess', 'everyday', 'rivalry', 'surprise', 'question')


def http(url, method='GET', data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers={'User-Agent': UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {'raw': raw[:200].decode(errors='replace')}


def relay(op, **body):
    s, d = http(f'{RELAY}/social', 'POST', json.dumps({'op': op, **body}).encode(), {'X-Key': KEY, 'Content-Type': 'text/plain'})
    if s >= 300:
        raise RuntimeError(f'relay {op}: {s} {d}')
    return d


def relay_soft(op, **body):
    """For steps after the post is live: try three times, never fail the run, so a re-run can't post twice."""
    for wait in (0, 10, 30):
        time.sleep(wait)
        try:
            return relay(op, **body)
        except Exception as e:
            err = e
    print(f'relay {op} not saved:', str(err)[:120])


def graph(path, method='GET', **params):
    params['access_token'] = TOKEN
    q = urllib.parse.urlencode(params)
    return http(f'{GRAPH}{path}?{q}', method) if method == 'GET' else http(f'{GRAPH}{path}', method, q.encode(), {'Content-Type': 'application/x-www-form-urlencoded'})


def short(text, n):
    """Telegram messages are read as a phone notification, so each is one short line."""
    text = ' '.join(str(text).split())
    return text if len(text) <= n else text[:n - 1].rsplit(' ', 1)[0] + '…'


def token_ok():
    """Check the Instagram token before each run, so a dead token is a clear message, not a confusing failure.
    To fix one: developers.facebook.com > Wheres My Energy Posts > Use cases > Instagram API > API setup with Unified login >
    Generate token, save it to Claude/Meta-Token.txt, then run update_ig_token.py --store."""
    s, d = graph(f'/{IG}', fields='username')
    if s >= 300 or (d or {}).get('username') != 'wheresmyenergyfrom':
        relay('telegram', text="Instagram stopped: Meta token rejected. Ask Claude.")
        return False
    s, d = graph(f'/{IG}/insights', metric='reach', period='day')
    if s >= 300:
        relay('telegram', text="Instagram can't read reach. Still posting. Ask Claude.")
    return True


def upload(name, data_url):
    raw = base64.b64decode(data_url.split(',', 1)[1])
    s, d = http(f'{RELAY}/social/image?id={name}', 'POST', raw, {'X-Key': KEY, 'Content-Type': 'image/jpeg'})
    if s >= 300:
        raise RuntimeError(f'image upload: {s} {d}')
    return f'{RELAY}/social/img/{name}.jpg', len(raw)


def score_posts(history):
    """Turn each measured post into 0..1 by rank, so one lucky post cannot dominate."""
    measured = []
    for row in history:
        st = row.get('stats') or {}
        if not st:
            continue
        value = st.get('likes', 0) + 2 * st.get('comments', 0) + 3 * st.get('saved', 0) + 3 * st.get('shares', 0)
        for part in row['type'].split('|'):
            measured.append((-1 if st.get('archived') else value / st['reach'] if st.get('reach') else value, part))  # the owner archiving a post is the clearest verdict there is
    measured.sort(key=lambda x: x[0])
    by_type = {}
    for i, (_, kind) in enumerate(measured):
        by_type.setdefault(kind, []).append((i + .5) / len(measured))
    return by_type


def category_of(kind):
    lead = kind.split('|')[0]
    return 'explain' if lead == 'explainer' else 'new' if lead == 'new-site' else 'history' if lead in ('year-trend', 'growth', 'mix-years', 'demand-years', 'bills-years') or lead.startswith(('milestone-', 'savings-')) else 'fact' if lead == 'fact' else 'now'


HERE = pathlib.Path(__file__).resolve().parent
EXPLAINERS = json.loads((HERE / 'explainers.json').read_text(encoding='utf8'))
LESSONS = json.loads((HERE / 'lessons.json').read_text(encoding='utf8'))  # what we've learned so far, added to at each review
REPEAT_DAYS = 30  # a pre-written post or fact can come back, but not within this many days


def repeat_cutoff():
    return (time.time() - REPEAT_DAYS * 86400) * 1000


def explainer_state(history):
    """How many explainers have gone out, how many posts ago the last one was, and how many posts there are."""
    ordered = sorted(history, key=lambda r: r['posted'], reverse=True)
    since = next((i for i, r in enumerate(ordered) if r['type'].startswith('explainer')), len(ordered))
    return sum(1 for r in ordered if r['type'].startswith('explainer')), since, len(ordered)


def explainers_free(history):
    """Explainers not used lately, the never-used ones first and then the longest ago."""
    last = {}
    for row in sorted(history, key=lambda r: r['posted']):
        found = re.search(r'\|explain(\d+)', row['type'])
        if found:
            last[int(found[1])] = row['posted']
    binned = [r.get('caption') or '' for r in history if (r.get('stats') or {}).get('archived')]  # the exact wording archived: a reworded explainer can come back
    return sorted((n for n in range(len(EXPLAINERS)) if last.get(n, 0) < repeat_cutoff() and not any(x.startswith(EXPLAINERS[n]['caption']) for x in binned)), key=lambda n: (last.get(n, 0), n))


def explainer_due(history):
    """Every fourth post explains how the site works, so people understand and trust it, if one hasn't been used lately."""
    _, since, total = explainer_state(history)
    return total >= 3 and since >= 3 and bool(explainers_free(history))


def review_due(history):
    """True once only: at the point the next explainer would have been due and the first set has run out."""
    done, since, _ = explainer_state(history)
    return done >= len(EXPLAINERS) and since == 3


SUBJECT_DAYS = 7  # the same subject (a site, a fuel, the regions, the day ahead) can't come back within this many days, whatever the post type
SAME = {'divide': 'regions', 'league': 'regions'}


def subjects(idea):
    """What a post is about, so the feed doesn't keep coming back to the same thing in a different wrapper."""
    return idea.get('subjects') or [SAME.get(idea['type'], idea['type'])]


def stock_opener(text):
    """Formula openings the feed has worn out."""
    t = text.strip().lower()
    return bool(re.match(r"(here'?s (a|something|your)|a quick (guess|one)|quick guess|guess what|did you know|ever wondered)", t)) or bool(re.search(r'\bfor your (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b', t))


def fact_tag(idea):
    """A short label recording which did-you-know fact a post used."""
    return 'fact:' + re.sub(r'\W+', '-', idea['shows'][:30]).strip('-').lower()


def next_explainer(history):
    number = (explainers_free(history) or [0])[0]
    return EXPLAINERS[number], number


def choose(ideas, history, today):
    """Half how unusual today is, half what has worked, with enough randomness to keep trying everything."""
    rng = random.Random(today)
    perf = score_posts(history)
    ordered = sorted(history, key=lambda r: r['posted'], reverse=True)
    recent = [r['type'].split('|')[0] for r in ordered[:2]]
    last_cat = category_of(ordered[0]['type']) if ordered else None
    table = []
    for idea in ideas:
        got = perf.get(idea['type'], [])
        mean = sum(got) / len(got) if got else .5
        sampled = min(1, max(0, rng.gauss(mean, .35 / math.sqrt(len(got) + 1))))
        total = .5 * idea['novelty'] + .5 * sampled - (.5 if idea['type'] in recent else 0) - (.3 if idea['cat'] == last_cat else 0)
        table.append((round(total, 3), idea['id'], round(idea['novelty'], 2), round(mean, 2), len(got)))
    table.sort(reverse=True)
    for row in table:
        print(' ', row)
    return next(i for i in ideas if i['id'] == table[0][1])


ASKING = ('guess', 'question')  # the angles that open with a question


def pick_angle(history, today):
    rng = random.Random(today + 'angle')
    perf = score_posts(history)
    def draw(name):
        got = perf.get(name, [])
        return rng.gauss(sum(got) / len(got) if got else .5, .35 / math.sqrt(len(got) + 1))
    # a bold statement is the normal opener; a question at most one post in three, so the feed isn't question after question
    asked = any(part in ASKING for r in sorted(history, key=lambda r: r['posted'], reverse=True)[:4] for part in r['type'].split('|'))  # at most about one post in five
    return max((a for a in ANGLES if not (asked and a in ASKING)), key=draw)


def moment_today(d):
    """Dates the wording may refer to. Anything not listed here is off limits, so it cannot invent an occasion."""
    last_sunday = lambda month: max(dt.date(d.year, month, day) for day in range(25, 32) if dt.date(d.year, month, day).weekday() == 6)
    fixed = {(1, 1): "New Year's Day", (1, 25): 'Burns Night', (2, 14): "Valentine's Day", (4, 23): "St George's Day", (6, 21): 'the longest day of the year', (10, 31): 'Halloween', (11, 5): 'Bonfire Night', (12, 21): 'the shortest day of the year', (12, 24): 'Christmas Eve', (12, 25): 'Christmas Day', (12, 26): 'Boxing Day', (12, 31): "New Year's Eve", (3, 1): "St David's Day", (3, 17): "St Patrick's Day", (11, 30): "St Andrew's Day"}
    if d == last_sunday(3):
        return 'the day the clocks go forward'
    if d == last_sunday(10):
        return 'the day the clocks go back'
    return fixed.get((d.month, d.day))


VOICE = """You write daily Instagram posts for Where's My Energy From?, a free British site that shows people where their electricity and gas come from.

Your job is to make someone stop scrolling and think "huh, that's interesting, I want to know more". Stats alone are boring. Find the human angle in today's figures: what it means for their washing, their car, their heating, their part of the country, or their day. Don't mention kettles or tea: they've been used too often (Max, 13 Dec). If the post has no natural link to home life, don't force one: the interesting fact is enough.

Voice: warm, curious, a bit playful, plain British English. Talk to "you". Short sentences. No jargon, no hype, no exclamation-mark enthusiasm, at most one emoji in the caption and none on the slides. Never preachy: nobody gets told off for using electricity. No politics, no blaming companies or governments, and no knocking the people of any region. Never bring up privacy, personal data, tracking, cookies or safety: nobody is asking, and raising it only makes people wonder. Never say where our figures come from, and never call them free, public, published or open data: how we work it out stays behind the scenes, which keeps the account worth following. The people who follow us want to see the energy transition happening, so frame things by what is being built and what it can do, not by its limits: a site "can make up to 70 MW", never "70 MW is the most it can make". Stay honest, but look on the bright side.

Truth rules, which matter more than being catchy:
- Use only numbers that appear in the data you are given, exactly as given. Don't calculate new figures or round them differently. Loose words like "about a third" or "nearly three times" are fine where the data clearly supports them.
- The data shows what is happening, not why. Don't claim a cause for today's figures unless the data shows it: no storms, weather events, records, outages, news or price changes for customers. Give two of today's figures as two plain facts ("Wind is only around 5% this evening. Gas is making around 66%.") and don't link them with "so" or "because".
- "how_things_connect" lists how the grid generally works, checked against published sources. Use these to join one part of a story to the next. Say what usually happens, never that it happened today: "Batteries can charge when power is cheap and sell it back when it's dear" is fine, "Batteries charged at 04:30" is not. Don't add any other explanation of your own.
- "lessons_so_far" lists what we have learned from earlier posts. Apply every one of them, but they never override the truth rules.
- "Renewable" only means wind, solar, hydro and biomass. A low renewable share doesn't mean a place is dirty or doing badly: it may be running on nuclear or imports. Never quote a region's low renewable share on its own. Say what it is mainly running on, using "mainly_running_on" in the data, and compare places only in a way that is fair to both.
- Mention an occasion only if the data names one under "occasion_today".
- The demand-years and bills-years slides show whole-year figures. Say so, explain changes only with the reasons in their "shows" text, and say bills are not adjusted for inflation.
- The year-trend slide shows yearly averages. Always say they are yearly averages, never mix them with a "right now" figure for the same fuel, and explain the change only with the reason given in its "shows" text (it comes from published sources). Never compare a single day with another single day.
- The figures are forecasts and estimates, so say "right now" or "around" rather than sounding exact to the kilowatt.

Clarity, which matters as much as the truth rules: every sentence has to make sense the first time it is read, by someone who knows nothing about the energy grid. One idea per sentence. Say the plain thing rather than a figure of speech ("doing more of the work", "the timing is yours to play with"). A figure in MW or GW on its own leaves people asking "in how long?" (Max, on "Up to 443 MW of power"). Keep the MW, because people know farms by it, and when the data gives them, say what the site can make over a year, then what that is equivalent to, in one sentence: "Whitelee in Strathclyde, a 539 MW wind farm, can make about 1,100 GWh of electricity a year, as much as 455,000 homes use." MW is how fast power is made, like mph, so never write MW "a year": a total over a year is in GWh. Never call GWh "units". The caption has to stand on its own, because many people read it without swiping, so don't answer a question it hasn't asked yet. If a guess is used, ask it in the caption first. Read each sentence back and rewrite any that needs reading twice.

Shape, which matters as much as clarity: every post is one of two shapes, and never half of each. Choose one and put it in "shape".
- "story": one thread from start to finish, and the reader should never feel the subject change. Write the thread in "story" as one sentence. Each slide answers the question the one before it raised, and says how it connects: if the post moves from how many batteries Britain has to the price of power, a line must say that batteries can charge when power is cheap and sell it back when it's dear. Leave out any slide or fact that doesn't serve the thread, however interesting it is. Two slides that connect beat five that don't. A household tip, such as when to run the washing, only belongs if the thread leads to it.
- "bulletin": a plain run-through of today's facts, like a news round-up. Say so from the first line, such as "Today on the grid: three things worth knowing", and in "story" write what the round-up covers. Each slide is its own fact and needs no link to the next, so don't invent links or build up to anything. Don't open like a story and then turn into a list.
Pick "story" when the facts really connect, and "bulletin" when they don't.

Slides: one thought per slide. In a story, the opening slide is a hook that makes people want to swipe without giving the whole story away, and each slide makes you want the next. Open with a bold, clear statement, such as \"Gas is making over half of Britain's power tonight.\", not a question: a plain striking fact pulls people in better than a rhetorical question. Only the guess and question angles open with a question. In a bulletin, the opening slide says what the round-up is. The closing slide always ends by inviting the reader to look up their own area on the site, using the words "search your area" (never ask for their postcode: it reads like we want to know where they live). Only promise what the site shows: what's powering their area right now, where their gas started out and the cleanest time to run the washing. If there's room, wrap up the post's subject first in one short line. Keep to the character limit given for each slide. A slide's text sits beside the chart or map it describes, so it must match that slide's figures.
Every post must feel new: don't reuse the opening words, structure or subject of any of the recent captions you are given, and never open with a stock line such as \"Here's a guess for your Monday morning\", \"Here's something you might not expect\" or a mention of the day of the week.
Some slides show a big figure in large type with your words straight underneath it ("big_figure_above_your_words"). People read the two together, so carry on from the figure and never repeat it. Under "57%", for example: "of Britain's power is coming from gas right now. Over the last year it averaged 25%." Some slides also have a small header label at the top ("header_label"), such as "2019 TO 2025, YEAR BY YEAR". It is only a label: your words must make complete sense without it, so never start or finish a sentence from it, and say any year, place or time your sentence needs. Write every slide in plain sentences, never as notes or labels such as "All of Britain: gas around 57% now."

Angles:
- guess: ask the reader to guess something, with the answer on the next swipe or later in the caption.
- everyday: translate it into a real household moment.
- rivalry: friendly comparison between places, like for like, saying what each one is running on.
- surprise: lead with the most counter-intuitive thing in the data.
- question: ask something the reader has never thought to ask.

Write the caption in the same shape as the slides, in two or three short paragraphs: for a story, each paragraph picks up where the last one stopped; for a bulletin, it reads as a clear run-through from the first line. End with a question people would want to answer. Don't include links or hashtags, as those are added afterwards."""

PLAN_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['shape', 'story', 'hook_kicker', 'hook', 'slides', 'closing', 'caption', 'alt'], 'properties': {
    'shape': {'type': 'string', 'enum': ['story', 'bulletin']}, 'story': {'type': 'string'}, 'hook_kicker': {'type': 'string'}, 'hook': {'type': 'string'},
    'slides': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['id', 'text'], 'properties': {'id': {'type': 'string'}, 'text': {'type': 'string'}}}},
    'closing': {'type': 'string'}, 'caption': {'type': 'string'}, 'alt': {'type': 'string'}}}
NUMBER = re.compile(r'\d+(?:[.:,]\d+)*')
BANNED = re.compile(r'\b(storms?|record|records|record-breaking|ever|blackouts?|outages?|heatwave|government|ministers?|bills? (?:will|are going)|public(?:ly)? (?:data|available|information)|free data|open data|published data|NESO|Elexon)\b', re.I)
SOURCE_LINE = re.compile(r'\n\n(?:Figures: |Estimates from the NESO|Yearly averages from the NESO)[^\n]*')


def no_sources(caption):
    """Posts don't say where the figures come from (the site's method page does): a bit of mystery makes the account feel worth following."""
    return SOURCE_LINE.sub('', caption)


def allowed_numbers(sheet, ideas):
    text = json.dumps(sheet) + ' '.join(i['shows'] for i in ideas)
    return {n.strip('.,:').replace(',', '') for n in NUMBER.findall(text)} | {'24', '12'}


def check_plan(plan, ideas, sheet, album, angle=''):
    """Returns the problems found. The model's wording only goes out if this comes back empty."""
    problems = []
    opener = plan['hook'] if album else (plan['slides'][0]['text'] if plan['slides'] else '')
    if stock_opener(opener) or stock_opener(plan['caption']):
        problems.append('the post opens with a worn-out formula such as "Here\'s a guess for your Monday morning"; open with the most striking fact itself')
    if angle and angle not in ASKING and '?' in opener:
        problems.append('the opening is a question; open with a bold, clear statement instead')
    by_id = {i['id']: i for i in ideas}
    allowed = allowed_numbers(sheet, ideas)
    fields = [plan['caption'], plan['alt']]
    for s in plan['slides']:
        if s['id'] not in by_id:
            problems.append(f"unknown slide id {s['id']}")
        elif by_id[s['id']]['art'] != 'fact' and len(s['text']) > by_id[s['id']]['limit']:
            problems.append(f"slide {s['id']} is over {by_id[s['id']]['limit']} characters")
        elif by_id[s['id']].get('big') and by_id[s['id']]['big'] in s['text']:
            problems.append(f"slide {s['id']} repeats {by_id[s['id']]['big']}, which is already shown in large type above it; carry on from it instead")
        fields.append(s['text'])
    if album:
        fields += [plan['hook'], plan['hook_kicker'], plan['closing']]
        if not 2 <= len(plan['slides']) <= 5:
            problems.append('an album needs 2 to 5 chart slides')
        if len(plan['hook']) > 90 or len(plan['closing']) > 140 or len(plan['hook_kicker']) > 28:
            problems.append('hook, kicker or closing is too long')
        if not re.search(r'your (area|postcode|region)', plan['closing'], re.I):
            problems.append('the closing slide must invite the reader to look up your area')
        if len({s['id'] for s in plan['slides']}) != len(plan['slides']):
            problems.append('a slide is used twice')
        ids = {s['id'] for s in plan['slides']}
        if 'year-trend' in ids and any(x.startswith('fuel-') for x in ids):
            problems.append('year-trend shows yearly averages, so it cannot share an album with a right-now fuel-mix slide')
        if any(x in ('demand-years', 'bills-years') for x in ids) and any(category_of(x) == 'now' for x in ids):
            problems.append('demand-years and bills-years are whole-year figures, so they cannot share an album with right-now slides; tell that story on its own')
    elif len(plan['slides']) != 1:
        problems.append('a single post needs exactly one slide')
    if len(plan['caption']) > 1800:
        problems.append('caption too long')
    for text in fields:
        for n in NUMBER.findall(text):
            if n.strip('.,:').replace(',', '') not in allowed:
                problems.append(f'number not in the data: {n}')
        hit = BANNED.search(text)
        if hit:
            problems.append(f'banned claim word: {hit.group(0)}')
        for r in sheet.get('regions_renewable_now_percent', []):
            fuels = [f['fuel'] for f in r.get('mainly_running_on', [])]
            if r['percent'] < 30 and r['region'] in text and f"{r['percent']}%" in text and not any(f in text.lower() for f in fuels):
                problems.append(f"{r['region']} is given as {r['percent']}% renewable without saying it is mainly running on {' and '.join(fuels)}")
    return problems


EDITOR = """You are the last check on an Instagram post from a free British site about where electricity comes from. Picture someone with no knowledge of the energy grid, reading quickly on their phone.

List every sentence or slide line they would have to read twice, or could not act on or picture. Flag lines that are vague or sound nice but say nothing ("the timing is yours to play with"), figures of speech standing in for a plain statement ("gas is doing more of the work"), two facts joined as if one caused the other without saying how, and anything that answers a question not yet asked or relies on something the reader hasn't seen. Read in order, the caption and the slides must each make sense.

You are told the post's shape. If it is a "story", also flag any jump: a place in the caption, or between one slide and the next, where the subject changes and no words say how the two connect, so it feels like a new post has started. Quote the words on either side of it. The closing slide always invites the reader to look up their own area, and that invitation is never a jump. If it is a "bulletin", separate facts are correct and are not jumps, but flag it if the opening doesn't make clear this is a round-up, or if it starts like a story and turns into a list. A post that is half story and half list is always worth flagging.

You only see the words. Each slide sits beside a chart or map that carries the rest of its figures, so don't flag a slide for leaving out part of a breakdown. If "already_raised" is given, this is a rewrite: check only whether those points are now fixed, and raise something new only if a line makes no sense at all.

Some slides start with a big figure shown in large type, written in square brackets; the words underneath are read straight after it. Some slides have a small header label, shown in round brackets; it is only a label. Flag a slide whose words only make sense if read on from that header (for example a header "THIS DAY IN 2018" then "36% of our grid power came from gas", which leaves the year to the header). Flag a slide that repeats the big figure or that reads as notes or labels rather than sentences, such as "All of Britain: gas around 57% now. 12-month average: 25%."

Quote the exact words and say in a few words what is unclear. Don't flag tone, style, length or the figures themselves. Units such as MW or grams of CO2 are fine when the same slide or sentence gives a sense of scale or comparison. The first slide is also shown on its own, as the cover and the day's Story, so flag a figure there that only makes sense with the caption, such as "Up to 443 MW" with nothing to say what that amounts to. Also flag MW or GW used as an amount over time, such as "539 MW a year": a total over time is in GWh. Flag only what would really trip someone up, and list at most the two worst. A post doesn't have to explain every term: never ask for more explanation of a single fact, such as why a time is cleaner or what CO2 is. Different figures can come from different sources, so don't flag those. If everything is clear first time, return an empty list."""
EDITOR_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['unclear'], 'properties': {'unclear': {'type': 'array', 'items': {'type': 'string'}}}}


def unclear_lines(plan, album, raised):
    """A fresh read of the finished wording. Returns the lines that need rewriting."""
    post = {'shape': plan['shape'], 'caption': plan['caption'], 'slides': ([plan['hook']] if album else []) + [s['text'] for s in plan['slides']] + ([plan['closing']] if album else []), **({'already_raised': raised} if raised else {})}
    response = ask_claude('posts', EDITOR, [{'role': 'user', 'content': json.dumps(post, ensure_ascii=False)}], EDITOR_SCHEMA, 'medium', 4000)
    if response.stop_reason in ('refusal', 'max_tokens'):
        return ['the editor could not read this post']
    return [f'unclear: {x}' for x in json.loads(next(b.text for b in response.content if b.type == 'text'))['unclear']]


# General background the writer may use to join facts together. Sources: Modo Energy (battery income), First Hydro (pumped storage), Carbon Brief and Institute for Government (gas and price), UKERC and Modo Energy (Scottish constraints), NESO (carbon intensity).
HOW_THINGS_CONNECT = [
    "Grid batteries earn much of their money by charging when electricity is cheap and selling it back when it is dear. They are also paid to help keep the grid steady.",
    "Pumped hydro works like a giant battery: water is pumped uphill when power is plentiful and let back down through turbines when it's needed.",
    "Wholesale prices are often set by gas plants, because the last power station needed sets the price for everyone in that period, and that is often a gas plant.",
    "The cables from Scotland to England have a limit. When they are full, some Scottish wind farms are asked to turn down and power stations further south, often gas, are asked to run instead.",
    "A time of day counts as cleaner when each unit of electricity comes with less CO2, which happens when less of the power is being made by burning gas.",
]


def write_plan(lead, ideas, sheet, angle, album, recent, today):
    if not ANTHROPIC_KEY and not SUBSCRIPTION:
        return None
    brief = {'data': {**sheet, 'occasion_today': moment_today(today)}, 'how_things_connect': HOW_THINGS_CONNECT, 'lessons_so_far': [x['lesson'] for x in LESSONS if x['area'] == 'writing'], 'format': 'album' if album else 'single image', 'angle_to_use': angle, 'lead_slide_id': lead['id'],
             'available_slides': [{'id': i['id'], 'shows': i['shows'], 'character_limit': i['limit'], 'interest_score': round(i['novelty'], 2), **({'big_figure_above_your_words': i['big']} if i.get('big') else {}), **({'header_label': i['eyebrow']} if i.get('eyebrow') else {})} for i in ideas],
             'instructions': ('Choose the shape first, story or bulletin. Then write 2 to 5 chart slides in order, plus the hook and closing. The post is about the lead slide, so it must be included, usually first. In a story, use only the slides that belong to its thread. Hook at most 90 characters, kicker at most 28, closing at most 140. The fact slide cannot be reworded.' if album else 'Write exactly one slide: the lead slide. Leave hook, hook_kicker and closing as empty strings.'),
             'recent_captions_to_avoid_repeating': recent}
    messages = [{'role': 'user', 'content': json.dumps(brief, ensure_ascii=False)}]
    raised = []
    for attempt in range(4):
        response = ask_claude('posts', VOICE, messages, PLAN_SCHEMA, 'medium', 16000)
        if response.stop_reason in ('refusal', 'max_tokens'):
            print('no usable wording:', response.stop_reason)
            return None
        text = next(b.text for b in response.content if b.type == 'text')
        plan = json.loads(text)
        problems = check_plan(plan, ideas, sheet, album, angle) + ([] if any(s['id'] == lead['id'] for s in plan['slides']) else [f"the post must include the lead slide {lead['id']}"])
        if not problems:
            big, head = {i['id']: i.get('big') for i in ideas}, {i['id']: i.get('eyebrow') for i in ideas}
            shown = {**plan, 'slides': [{**s, 'text': (f"(header label: {head[s['id']]}) " if head.get(s['id']) else '') + (f"[{big[s['id']]} in large type] {s['text']}" if big.get(s['id']) else s['text'])} for s in plan['slides']]}
            problems = unclear_lines(shown, album, raised)
            raised += problems
        print('wording check', attempt, problems or 'passed')
        if not problems:
            return plan
        messages += [{'role': 'assistant', 'content': text}, {'role': 'user', 'content': 'Please fix these and return the whole post again. Fix an unclear line by cutting it or saying the plain thing. Fix a jump by adding a short line that connects the two parts, using how_things_connect, or by removing the part that does not belong. If the facts do not really connect, make it a bulletin instead. Otherwise shorter is better: ' + '; '.join(problems)}]
    return None


PHOTOS = json.loads((pathlib.Path(__file__).resolve().parent / 'photos.json').read_text(encoding='utf8'))
PHOTO_GAP, SCENE_GAP = 20, 12  # posts before the same photo or the same illustration can come back
POSTER_ALL = ['sun', 'mint', 'blue', 'paper', 'coral', 'lilac']
SPARE_SCENES = {'wind': ['sea', 'hills'], 'solar': ['sunrise', 'roof'], 'wash': ['kettle', 'car'], 'pylons': ['night', 'hills'], 'hob': ['kettle', 'night'], 'gas': ['night'], 'nuclear': ['night'], 'hydro': ['hills'], '': ['night', 'sunrise']}  # other drawings on the same theme, for when the usual one was used lately
POSTER_COLOURS = {'now': ['sun', 'mint', 'blue'], 'history': ['sun', 'paper', 'mint'], 'new': ['blue', 'mint'], 'explain': ['lilac'], 'fact': ['coral', 'paper']}
LOOK_WEIGHT = {'photo': -1,  # real photos have had more views than graphics so far, so they win unless two of the last three covers were photos
                'flag': .1, 'price': .1, 'battery': .1, 'scene': .2, 'poster': .6}
SUBJECTS = {'fuel-wind': ('wind', ['offshore', 'onshore']), 'fuel-solar': ('solar', ['solar']), 'fuel-gas': ('gas', ['gas']), 'fuel-nuclear': ('nuclear', ['nuclear']), 'fuel-imports': ('pylons', ['pylons']), 'gas-origin': ('hob', ['gas_import']), 'day': ('wash', ['home']), 'prices': ('pylons', ['home', 'pylons']), 'league': ('wind', ['onshore', 'hydro', 'pylons']), 'divide': ('pylons', ['pylons', 'onshore', 'hydro']), 'year-trend': ('pylons', ['pylons', 'onshore', 'solar', 'offshore']), 'growth-battery': (None, ['battery']), 'growth-solar-photovoltaics': ('solar', ['solar']), 'growth-wind-offshore': ('wind', ['offshore']), 'growth-wind-onshore': ('wind', ['onshore'])}
FACT_SUBJECTS = [(r'hydro|\bdam\b|reservoir|Cruachan|Dinorwig|pumped', ('hydro', ['hydro'])), (r'nuclear|Sizewell|Calder Hall|Torness', ('nuclear', ['nuclear'])), (r'offshore|off the \w+ coast|\bkm off\b|Hornsea|Dogger Bank', ('wind', ['offshore'])), (r'wind|turbine', ('wind', ['offshore', 'onshore'])), (r'solar', ('solar', ['solar'])), (r'\bgas\b|North Sea|LNG', ('hob', ['gas_import'])), (r'biomass|Drax|wood pellet', (None, ['biomass'])), (r'battery|batteries', (None, ['battery'])), (r'home|house|kettle|heat pump', ('wash', ['home']))]


def cover_subject(pick, spec):
    """Which illustrated scene and which photos suit this post. Returns (scene or None, photo tags)."""
    if pick['id'] == 'fact':
        return next((v for pattern, v in FACT_SUBJECTS if re.search(pattern, spec.get('text', ''), re.I)), (None, []))
    if pick['id'] in ('new-site', 'biggest', 'county'):
        fuel = str(spec.get('spotFuel') or spec.get('fuelGlow') or '')
        if spec.get('photoTags'):  # the site's own kind: an onshore wind farm never gets a photo of one at sea
            return ('wind' if fuel == 'wind' else 'solar' if fuel == 'solar' else None), list(spec['photoTags'])
        return ('wind', ['offshore', 'onshore']) if fuel == 'wind' else ('solar', ['solar']) if fuel == 'solar' else (None, ['battery'])
    return SUBJECTS.get(pick['id'], ('pylons', ['pylons']))


def named_site(pick, spec):
    """The one site a post is about (Britain's biggest, a new site), or ''."""
    return str(spec.get('spotLabel') or '') if pick.get('id') in ('biggest', 'new-site') else ''


def of_site(photo, site):
    """True if the photo shows that very site. Max, 13 Dec: real place photos first, and a stand-in is labelled, so it never
    passes for the real site (28 Dec: a Story about Viking in Shetland showed Crook Hill in the Pennines)."""
    core = ' '.join(re.sub(r'\b(energy|storage|battery|bess|park|farm|offshore)\b', ' ', extras.farm_key(site)).split())
    return bool(core) and bool(re.search(rf'\b{re.escape(core)}\b', f"{photo.get('place', '')} {photo.get('title', '')}".lower()))


PLACE_WORDS = re.compile(r"\b(?:wind|farm|offshore|onshore|power|stations?|solar|panels?|park|hydro|electric|lng|terminal|jetty|gas|turbines?|installation|terraced|houses?|homes?|street|heat|pumps?|air|source|scheme|penstocks|head|north|south|east|west|the|and|in|on|at|of)\b")


def names_photo(photo, text):
    """True if a fact names the very place the photo shows: a Dinorwig fact and the photo of Dinorwig, not of Cruachan."""
    core = [w for w in PLACE_WORDS.sub(' ', photo.get('place', '').split(',')[0].lower()).split() if len(w) >= 5]
    return any(re.search(rf'\b{re.escape(w)}\b', text.lower()) for w in core)


def photo_credit(photo, site='', fact=''):
    """The photo's credit, labelled 'Typical scene.' when it stands in for the site or the place a fact is about."""
    typical = (site and not of_site(photo, site)) or (fact and not names_photo(photo, fact))
    return ('Typical scene. ' if typical else '') + f"Photo: {photo['place']}. {photo['artist']}, {photo['license']}"


def data_cover(pick, spec, sheet):
    """A cover drawn entirely from the post's own figures, for posts that aren't opening with a hook."""
    if pick['id'].startswith('fuel-'):
        mix = sorted(((k, v) for k, v in sheet['britain_now_percent'].items() if v >= 3), key=lambda x: -x[1])
        return {'look': 'flag', 'text': "What's powering Britain right now", 'mix': [list(x) for x in mix]}
    if pick['id'] == 'prices':
        found = [re.search(r'(\d\d:\d\d) \((£[\d,]+)\)', str(r[2])) for r in spec.get('rows', [])]
        if len(found) == 2 and all(found):
            return {'look': 'price', 'low': [found[0][2], found[0][1]], 'high': [found[1][2], found[1][1]]}
    if pick['id'] == 'growth-battery':
        (d0, v0), (d1, v1) = spec['rows']
        number = lambda v: int(v.replace(' MW', '').replace(',', ''))
        return {'look': 'battery', 'then': [number(v0), v0, d0], 'now': [number(v1), v1, d1]}
    return None


def cache_art(page, part_id):
    """The art a page slide is drawn with ('fact', 'map', 'bars' ...), or None."""
    try:
        return (page.evaluate('id => WMESocial.spec(id)', part_id) or {}).get('art')
    except Exception:
        return None


def choose_cover(pick, spec, sheet, history, is_hook, explainer, seed, explain_tags=()):
    """Picks the look least used lately, so neighbouring squares on the grid differ. Returns (cover, label, caption credit)."""
    rng = random.Random(seed)
    past = [part.split(':', 1)[1] for row in sorted(history, key=lambda r: r['posted'], reverse=True) for part in row['type'].split('|') if part.startswith('cover:')]
    recent = [p.split(':')[0] for p in past[:3]]
    scene, tags = (('explain', list(explain_tags)) if explainer else cover_subject(pick, spec))
    cat = 'explain' if explainer else pick.get('cat', 'now')
    colours = POSTER_COLOURS[cat]
    fresh = [c for c in colours if f'poster:{c}' not in past[:6]] or [c for c in POSTER_ALL if f'poster:{c}' not in past[:6]] or colours
    options = {'poster': {'look': 'poster', 'colour': rng.choice(fresh)}}
    scene = scene if scene and f'scene:{scene}' not in past[:SCENE_GAP] else next((s for s in SPARE_SCENES.get(scene or '', []) if f'scene:{s}' not in past[:SCENE_GAP]), None)
    if scene and (scene != 'wash' or not is_hook):
        options['scene'] = {'look': 'scene', 'scene': scene}
    photos = [p for p in PHOTOS if p['tag'] in tags]
    fresher = [p for p in photos if f"photo:{p['file']}" not in past[:PHOTO_GAP]] or photos
    if explainer:  # how-it-works posts aren't about one fuel, so any photo not used lately will do
        fresher = [p for p in fresher if f"photo:{p['file']}" not in past[:PHOTO_GAP]] or [p for p in PHOTOS if f"photo:{p['file']}" not in past[:PHOTO_GAP]]
    site = named_site(pick, spec)
    if fresher:
        named = [p for p in PHOTOS if of_site(p, site)] if site else [p for p in fresher if p['place'].split(',')[0] in str(spec.get('text', ''))]
        options['photo'] = {'look': 'photo', 'chosen': rng.choice(named or fresher)}
    extra = None if is_hook or explainer else data_cover(pick, spec, sheet)
    if extra:
        options[extra['look']] = extra
    name = min(options, key=lambda k: recent.count(k) + LOOK_WEIGHT[k] + rng.random() * .3)
    cover = dict(options[name])
    credit, label = '', name
    if name == 'photo':
        p = cover.pop('chosen')
        raw = (pathlib.Path(__file__).resolve().parent / 'photos' / p['file']).read_bytes()
        cover['photo'] = 'data:image/jpeg;base64,' + base64.b64encode(raw).decode()
        cover['credit'] = photo_credit(p, site)
        if p.get('fx') is not None:  # a tall Story cut from it keeps the subject in frame
            cover['fx'] = p['fx']
        credit = f"{cover['credit']}, cropped. All photo credits: wheresmyenergyfrom.co.uk/credits"
        label = f"photo:{p['file']}"
    elif name == 'poster':
        label = f"poster:{cover['colour']}"
    elif name == 'scene':
        label = f"scene:{cover['scene']}"
    return cover, label, credit


# picture posts take turns between these looks, one look for every slide of a post (Max, 25 Dec 2026: "Do you think the feed looks
# quite dark?"). Posts drawn on a ready-made cover (poster, photo, scene) keep its own colours.
FEED_LOOKS = ['sunrise', 'light', 'dark']


def feed_look(history):
    """The look for the next picture post: the one after the last post's, counting picture posts only (Reels have their own covers).
    A test can ask for one with REEL_STYLE, to draft a post in each look."""
    if DRY and os.environ.get('REEL_STYLE') in FEED_LOOKS:
        return os.environ['REEL_STYLE']
    return FEED_LOOKS[sum(1 for r in history if not str(r.get('type', '')).startswith('reel')) % len(FEED_LOOKS)]


STORY_LOOKS = ['chart:light', 'chart:sunrise', 'chart:paper', 'scene', 'poster']  # between the photos; never dark (Max, 14 Dec 2026: stories were all the same dark map)
STORY_GAP = 4  # stories before the same in-between look can come back, so the two photo-free slots in a row differ
STORY_DARK_SCENES = ('explain', 'night', 'car', 'cables', 'storm', 'sea', 'nuclear', 'globe', 'pylons')  # night-time drawings: a story should be bright


def choose_story(pick, spec, cover, cover_label, lead_part, words, eyebrow, history, cat, seed):
    """The day's Instagram story. Max, 14 Dec 2026: 'a mix of everything, just more photos', so every other story is a real photo and
    the ones between take turns: the post's map or chart in a bright colour, a drawing or a poster. Each ends on the panel that sends people to the site.
    Returns (part id, overrides for image(), label for the log)."""
    rng = random.Random(seed)
    newest = sorted(history, key=lambda r: r['posted'], reverse=True)
    past = [part.split(':', 1)[1] for row in newest for part in row['type'].split('|') if part.startswith('story:')]
    between = [p if p.startswith('chart') else p.split(':')[0] for p in past if not p.startswith('photo')]
    chartable = not (lead_part[1] or {}).get('cover')  # a ready-made page has no chart behind it, only its own picture
    looks = [x for x in STORY_LOOKS if chartable or not x.startswith('chart')]
    if (past and not past[0].startswith('photo')) or named_site(pick, spec):  # a post about one site shows it, never our map (Max, 29 Dec: "I prefer the image to the map")
        look = 'photo'
    else:
        look = rng.choice([x for x in looks if x not in between[:STORY_GAP]] or looks)
    big = spec.get('big') if spec.get('big') and str(words)[:1].islower() else None  # 'of Britain's power...' needs its figure in front
    text = {'text': words, 'eyebrow': eyebrow, 'big': big}
    if look.startswith('chart'):
        return lead_part[0], {**(lead_part[1] or {}), 'style': look.split(':')[1], 'cta': True}, look
    if cover.get('look') == look and not (look == 'scene' and cover.get('scene') in STORY_DARK_SCENES):  # the feed's own picture, so the story looks like the post it leads to
        return 'cover', {'cover': {**cover, **text, 'swipe': False}, 'full': True}, cover_label
    shown = [part.split(':', 1)[1] for row in newest for part in row['type'].split('|') if part.startswith(('cover:', 'story:'))]
    scene, tags = cover_subject(pick, spec)
    if look == 'photo':
        site, fact = named_site(pick, spec), (spec.get('text', '') if pick['id'] == 'fact' else '')
        tagged = [p for p in PHOTOS if p['tag'] in tags]
        own = [p for p in PHOTOS if of_site(p, site)] if site else [p for p in tagged if names_photo(p, fact)] if fact else []
        pool = own or [p for p in tagged if f"photo:{p['file']}" not in shown[:PHOTO_GAP]] or tagged
        if pool:  # Max, 2 Jan 2027, on a coal fact's Story that showed a solar park: "What's happened here with the photo?". No photo of the subject, no photo
            p = rng.choice(pool)
            raw = (pathlib.Path(__file__).resolve().parent / 'photos' / p['file']).read_bytes()
            art = {'look': 'photo', 'photo': 'data:image/jpeg;base64,' + base64.b64encode(raw).decode(), 'credit': photo_credit(p, site, fact), **({'fx': p['fx']} if p.get('fx') is not None else {})}
            return 'cover', {'cover': {**art, **text}, 'full': True}, f"photo:{p['file']}"
        look = 'scene' if scene else 'poster'
    if look == 'scene':
        spare = ['hills', 'roof', 'kettle']  # drawings that don't name a fuel, for posts whose own drawing is a night one
        options = [s for s in [scene] + SPARE_SCENES.get(scene or '', []) + spare if s and s not in STORY_DARK_SCENES and f'scene:{s}' not in shown[:SCENE_GAP]]
        name = options[0] if options else rng.choice(spare)
        return 'cover', {'cover': {'look': 'scene', 'scene': name, **text}, 'full': True}, f'scene:{name}'
    colour = rng.choice([c for c in POSTER_COLOURS.get(cat, POSTER_ALL) if f'poster:{c}' not in shown[:2]] or [c for c in POSTER_ALL if f'poster:{c}' not in shown[:2]])
    return 'cover', {'cover': {'look': 'poster', 'colour': colour, **text}, 'full': True}, f'poster:{colour}'


def photo_pages(pages, history, seed):
    """Pages that name a photo subject get a real photo of it, each one different and not used lately. Returns the pages, the caption credits and the first photo's label."""
    rng = random.Random(seed)
    past = [part.split(':', 1)[1] for row in sorted(history, key=lambda r: r['posted'], reverse=True) for part in row['type'].split('|') if part.startswith('cover:photo:')]
    taken, credits, out, label = set(), [], [], ''
    unnamed = {'cables': 'scene:cables', 'neighbours': 'scene:cables'}  # list posts before 18 Nov 2026 logged a bare 'scene'; these two both used the undersea cables drawing
    shown = [unnamed.get(row['type'].split('|')[0], 'scene') if part == 'cover:scene' else part.split(':', 1)[1]
             for row in sorted(history, key=lambda r: r['posted'], reverse=True) for part in row['type'].split('|') if part.startswith('cover:')]
    for pg in pages:
        options = pg.pop('lead_options', None)
        if options:  # a list post's opening picture: a drawing not shown in the last SCENE_GAP posts, or a photo, never the same drawing twice running
            fresh = [o for o in options if o[0] == 'photo' or f'scene:{o[1]}' not in shown[:SCENE_GAP]] or [o for o in options if o[0] == 'photo'] or options
            kind, name = rng.choice(fresh)
            pg = {k: v for k, v in pg.items() if k not in ('look', 'scene', 'photo_tag')}
            pg.update({'look': 'scene', 'scene': name} if kind == 'scene' else {'photo_tag': name})
            if kind == 'scene':
                label = label or f'scene:{name}'
        tag = pg.get('photo_tag')
        if not tag:
            out.append(pg)
            continue
        pool = [x for x in PHOTOS if x['tag'] == tag and x['file'] not in taken]
        pool = [x for x in pool if f"photo:{x['file']}" not in past[:PHOTO_GAP]] or pool
        if not pool:  # Max, 2 Jan 2027: "What's happened here with the photo?" No photo of the subject left means a poster, never any photo at all
            out.append({**{k: v for k, v in pg.items() if k != 'photo_tag'}, 'look': 'poster', 'colour': rng.choice(POSTER_ALL)})
            continue
        x = rng.choice(pool)
        taken.add(x['file'])
        raw = (pathlib.Path(__file__).resolve().parent / 'photos' / x['file']).read_bytes()
        credit = f"Photo: {x['place']}. {x['artist']}, {x['license']}"
        out.append({**{k: v for k, v in pg.items() if k != 'photo_tag'}, 'look': 'photo', 'photo': 'data:image/jpeg;base64,' + base64.b64encode(raw).decode(), 'credit': credit})
        credits.append(f"{x['place']} ({x['artist']}, {x['license']})")
        label = label or f"photo:{x['file']}"
    return out, credits, label


def with_credit(caption, credit):
    """Puts the photo credit above the hashtags."""
    if not credit:
        return caption
    head, sep, tags = caption.rpartition('\n\n#')
    return f'{head}\n\n{credit}{sep}{tags}' if sep else f'{caption}\n\n{credit}'


def publish_album(urls, caption):
    kids = []
    for url in urls:
        s, d = graph(f'/{IG}/media', 'POST', image_url=url, is_carousel_item='true')
        if s >= 300:
            raise RuntimeError(f'album item: {s} {d}')
        wait_ready(d['id'])
        kids.append(d['id'])
    s, d = graph(f'/{IG}/media', 'POST', media_type='CAROUSEL', children=','.join(kids), caption=caption)
    if s >= 300:
        raise RuntimeError(f'album: {s} {d}')
    wait_ready(d['id'])
    s, d = graph(f'/{IG}/media_publish', 'POST', creation_id=d['id'])
    if s >= 300:
        raise RuntimeError(f'album publish: {s} {d}')
    return d['id']


def wait_ready(box, tries=18):
    for _ in range(tries):
        s, st = graph(f'/{box}', fields='status_code')
        if st.get('status_code') == 'FINISHED':
            return
        if st.get('status_code') in ('ERROR', 'EXPIRED'):
            raise RuntimeError(f'container status: {st}')
        time.sleep(10)
    raise RuntimeError('container never became ready')


def publish(image_url, caption=None, story=False, alt=None):
    params = {'image_url': image_url}
    if story:
        params['media_type'] = 'STORIES'
    else:
        params.update(caption=caption, alt_text=alt or '')
    s, d = graph(f'/{IG}/media', 'POST', **params)
    if s >= 300:
        raise RuntimeError(f'container: {s} {d}')
    box = d['id']
    wait_ready(box)
    s, d = graph(f'/{IG}/media_publish', 'POST', creation_id=box)
    if s >= 300:
        raise RuntimeError(f'publish: {s} {d}')
    return d['id']


REEL_DAYS = (1, 4)  # Tuesday and Friday: the evening post is a Reel
REEL_APPROVAL = False  # Max (6 Dec 2026): post Reels straight away; True brings back the Telegram Post it step
REEL_DAILY_UNTIL = dt.date(2027, 1, 17)  # Max's test: every evening is a Reel; from 9 Dec (his call, 8 Dec) a midday Reel too, so 2 Reels + 1 picture post a day. Max (20 Dec): keep it up about 4 more weeks, so every Reel format gets its fair go (FAIR_GO)
REEL_NOON_FROM = dt.date(2026, 12, 9)


def reel_evening(day):
    return day.weekday() in REEL_DAYS or day <= REEL_DAILY_UNTIL


def reel_noon(day):
    return REEL_NOON_FROM <= day <= REEL_DAILY_UNTIL


# at midday the day is half forecast, so the midday Reel leads with formats that don't lean on today's whole day
NOON_FORMATS = ('news', 'clock', 'then', 'world', 'months', 'trend', 'journey')
REEL_FORMATS = ('news', 'area', 'homes', 'journey', 'price', 'guess', 'race', 'fight', 'then', 'day', 'two', 'world', 'clock', 'months', 'trend')  # map and no-map formats alternate, so the feed doesn't look the same twice. Max, 20 Dec: a format retires on its numbers once it has had a fair go (weak_formats), not after one Reel
REEL_STYLES = ('dark', 'light', 'sunrise', 'midnight', 'paper')  # the share pictures' three looks plus two Reel-only ones (neon navy, newspaper); they take turns too
MUSIC = pathlib.Path(__file__).resolve().parent / 'music'  # royalty-free tracks the owner chose (Pixabay licence: social use, no credit needed)


def beat_of(track, ff):
    """The track's beat length and where its beats fall, so the Reel's cuts land on them. A simple onset-strength tempo
    estimate in the 95-150 bpm range; good enough for the electronic tracks used here. Returns (beat seconds, first beat seconds)."""
    import subprocess, numpy as np
    raw = subprocess.run([ff, '-v', 'error', '-i', str(track), '-t', '60', '-ac', '1', '-ar', '11025', '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    hop = 256
    frames = len(x) // hop
    energy = np.sqrt(np.add.reduceat(x[:frames * hop] ** 2, np.arange(0, frames * hop, hop)) / hop)
    onset = np.maximum(0, np.diff(energy, prepend=energy[0]))
    onset = onset - onset.mean()
    rate = 11025 / hop
    lags = np.arange(int(rate * 60 / 150), int(rate * 60 / 95) + 1)
    ac = np.array([np.dot(onset[:-l], onset[l:]) for l in lags])
    k = int(np.argmax(ac))
    lag = int(lags[k])
    exact = float(lag)
    if 0 < k < len(ac) - 1:  # the true beat falls between analysis frames: fit a parabola through the peak, or the cuts drift ~3% off the music
        a, b, c = ac[k - 1], ac[k], ac[k + 1]
        if a - 2 * b + c < 0:
            exact += 0.5 * (a - c) / (a - 2 * b + c)
    phases = [onset[ph::lag].sum() for ph in range(lag)]
    return exact / rate, int(np.argmax(phases)) / rate


def pick_track(history):
    tracks = sorted(MUSIC.glob('*.mp3'))
    if not tracks:
        return None
    used = sum(1 for r in history if str(r.get('type', '')).startswith('reel'))
    return tracks[used % len(tracks)]  # take turns, so the same track never plays twice in a row


BANNED_FORMATS = ('cuppa', 'mystery')  # Max's rules, not the numbers. A test run can still draw them.
# cuppa: no kettles (13 Dec). mystery, 28 Dec, on its first ever run: "I could tell from the off what it was going to be, a fossil
# fuel, then all the time in between it was just pointless facts. It's a bad premise of a reel badly educated." Max kept race,
# homes, months and day (29 Dec): they still get their fair go below.
FAIR_GO = 3  # Max, 20 Dec: retire weak Reels, but a barely tested one gets a few goes first. A format is judged after this many
SETTLED_DAYS = 3  # Trial Reels are tried on non-followers and pushed further (or not) within about 72 hours: judge views after that
RECENT_REELS = 6  # a format posted in the last 6 Reels never goes first, so a format still on trial doesn't run twice in a row


def reel_kind(row):
    parts = str(row.get('type', '')).split('|')
    return parts[1] if parts[0] == 'reel' and len(parts) > 1 else None


def reel_scores(history):
    """How each Reel format has done: {format: [views of each Reel old enough to judge]}, and the bar a Reel must beat to
    count as a hit, twice the typical (median) Reel. Every Reel is a Trial Reel, shown to about 100 non-followers first;
    one with twice the typical views was pushed past them. No bar until 6 Reels can be judged."""
    now, scores = time.time() * 1000, {}
    for r in history:
        kind, views = reel_kind(r), (r.get('stats') or {}).get('views')
        try:
            settled = now - float(r.get('posted')) >= SETTLED_DAYS * 86400 * 1000
        except (TypeError, ValueError):
            settled = False
        if kind and isinstance(views, (int, float)) and settled:
            scores.setdefault(kind, []).append(views)
    pool = sorted(v for vs in scores.values() for v in vs)
    bar = 2 * pool[len(pool) // 2] if len(pool) >= 6 else None
    return scores, bar


def weak_formats(history):
    """Formats that have had a fair go (FAIR_GO judged Reels) and never once beat the bar: retired until their Reels drop out of
    the history the relay keeps (the last 200 posts, about two months), when they get a fresh go."""
    scores, bar = reel_scores(history)
    return {f for f, views in scores.items() if bar and len(views) >= FAIR_GO and max(views) < bar}


def told_lately(history, f, days=None):
    """Whether format f went out within the evergreen wait (rows carry 'day' YYYY-MM-DD, or 'posted' in epoch ms)."""
    today = dt.datetime.now(ZoneInfo('Europe/London')).date()
    for r in history:
        if reel_kind(r) == f:
            try:
                when = dt.date.fromisoformat(str(r['day'])[:10]) if r.get('day') else dt.datetime.fromtimestamp(r['posted'] / 1000, ZoneInfo('Europe/London')).date()
                if (today - when).days < (days or EVERGREEN_DAYS):
                    return True
            except (ValueError, TypeError, KeyError):
                pass
    return False


def testing(history):
    """Page formats still on trial that could go out now (an evergreen told in the last six weeks has to wait): while there
    are any, evenings test them and lunchtime keeps the proven Reels (record news, else footage or the data series)."""
    return {f for f in on_trial(history) & set(REEL_FORMATS) - {'news'} if not (f in EVERGREEN and told_lately(history, f))}


def on_trial(history):
    """Formats posted fewer than FAIR_GO times: they go first, so each gets its few goes quickly (Max, 20 Dec)."""
    goes = {}
    for r in history:
        kind = reel_kind(r)
        if kind:
            goes[kind] = goes.get(kind, 0) + 1
    return {f for f in REEL_FORMATS + ('footage', 'coming') if goes.get(f, 0) < FAIR_GO}
EVERGREEN = ('then', 'trend', 'months')  # the same story every time (history, yearly and monthly figures barely move): once in 6 weeks, else they're reruns
EVERGREEN_DAYS = 42
WIND_FORMATS = ('price', 'race', 'months')  # formats that are always about wind


def recent_fuels(history, n=2):
    """The fuels the last n Reels were about, from their fuel: tags (older rows: price/race are wind, footage its topic's colour)."""
    out = []
    try:
        import footage
        colour = {t['id']: t.get('colour') for t in footage.TOPICS}
    except Exception:
        colour = {}
    for row in sorted(history, key=lambda r: str(r.get('posted', '')), reverse=True):
        parts = str(row.get('type', '')).split('|')
        if parts[0] != 'reel':
            continue
        tag = next((p[5:] for p in parts if p.startswith('fuel:')), None)
        if tag is None and len(parts) > 1:
            tag = 'wind' if parts[1] in WIND_FORMATS else colour.get(next((p[6:] for p in parts if p.startswith('topic:')), ''))
        out.append(tag)
        if len(out) >= n:
            break
    return {f for f in out if f}


def reel_plan(history, slot=None):
    """Which formats to try, in order, and which look. Formats take turns; looks take turns out of step with them, so over
    formats x looks Reels every format appears in every look. REEL_FORMAT and REEL_STYLE (tests) pick one."""
    used = sum(1 for r in history if str(r.get('type', '')).startswith('reel'))
    k = len(REEL_FORMATS)
    # the format used longest ago goes first (never used first of all), read from what was really posted: a turn counter
    # repeats a format when the list changes (adding the news Reel on 9 Dec showed the same Reel two nights running)
    last = {}
    for n, row in enumerate(sorted(history, key=lambda r: str(r.get('posted', '')), reverse=True)):
        parts = str(row.get('type', '')).split('|')
        if parts[0] == 'reel' and len(parts) > 1 and parts[1] in REEL_FORMATS:
            last.setdefault(parts[1], n)
    if last:
        order = sorted(REEL_FORMATS, key=lambda f: (-last.get(f, 10 ** 6), REEL_FORMATS.index(f)))
    else:
        order = list(REEL_FORMATS[used % k:] + REEL_FORMATS[:used % k])
    recent = {reel_kind(r) for r in [r for r in sorted(history, key=lambda r: str(r.get('posted', '')), reverse=True) if reel_kind(r)][:RECENT_REELS]}
    fresh = lambda f: f not in recent  # not one of the last few Reels
    trial = on_trial(history)
    order = [f for f in order if f in trial and fresh(f)] + [f for f in order if not (f in trial and fresh(f))]  # still on trial: goes first
    stale = [f for f in order if f in EVERGREEN and told_lately(history, f)]
    order = [f for f in order if f not in stale] + stale  # a rerun only if nothing else has a story
    if 'wind' in recent_fuels(history):  # Max, 14 Dec: nearly every Reel was about wind; wind-only formats wait their turn
        order = [f for f in order if f not in WIND_FORMATS] + [f for f in order if f in WIND_FORMATS]
    if slot == 'noon':
        order = [f for f in order if f in NOON_FORMATS] + [f for f in order if f not in NOON_FORMATS]
        order = ['news'] + [f for f in order if f != 'news']  # the lunchtime Reel is yesterday's news, whenever there's a story
    elif slot == 'pm':
        order = [f for f in order if f != 'news'] + ['news']  # the evening leaves the news to lunchtime, so it isn't told twice
    weak = weak_formats(history)
    order = [f for f in order if f not in weak] + [f for f in order if f in weak]  # retired: only if nothing else has a story
    if os.environ.get('REEL_FORMAT') in REEL_FORMATS + BANNED_FORMATS:  # a test run can still draw a banned format
        order = [os.environ['REEL_FORMAT']]
    style = os.environ.get('REEL_STYLE') if os.environ.get('REEL_STYLE') in REEL_STYLES else REEL_STYLES[(used if math.gcd(k, len(REEL_STYLES)) == 1 else used // k + used) % len(REEL_STYLES)]
    return order, style


FONTS = pathlib.Path(__file__).resolve().parent.parent / 'fonts'
_FONT_DATA = {}


def use_local_fonts(page):
    """Load the house fonts from fonts/ into the page, so a slow or blocked Google Fonts can't silently swap them for a
    fallback (document.fonts.status says "loaded" either way). The local files are variable fonts, so weight 800 is real too."""
    if not _FONT_DATA:
        for fam, f in (('Bricolage Grotesque', 'Bricolage.ttf'), ('Figtree', 'Figtree.ttf')):
            _FONT_DATA[fam] = base64.b64encode((FONTS / f).read_bytes()).decode()
    return page.evaluate("""async (fonts) => {
        for (const [fam, data] of Object.entries(fonts)) {
            const face = new FontFace(fam, `url(data:font/ttf;base64,${data})`, { weight: '200 900' });
            await face.load(); document.fonts.add(face);
        }
        await document.fonts.ready;
        return document.fonts.check('800 80px "Bricolage Grotesque"') && document.fonts.check('600 30px Figtree');
    }""", _FONT_DATA)


def open_site(p, url=None):
    """The site page, ready for WMESocial: loaded (one retry, since a single slow load shouldn't cost a post) and with the house fonts."""
    browser = p.chromium.launch(executable_path=os.environ.get('WME_CHROMIUM') or None)
    page = browser.new_page(viewport={'width': 1080, 'height': 1400})
    if os.environ.get('WME_CLOCK'):  # tests pin the page clock to the fixture day, so they pass whatever hour they run
        page.clock.set_fixed_time(os.environ['WME_CLOCK'])
    target = url or os.environ.get('REEL_SITE') or f'{SITE}?agent={int(time.time())}'  # REEL_SITE: a page built from a branch, to test changes before they're live
    for attempt in (1, 2):
        try:
            page.goto(target, wait_until='load', timeout=120000)
            page.wait_for_function('window.WMESocial && document.fonts.status === "loaded"', timeout=60000)
            break
        except Exception as e:
            if attempt == 2:
                browser.close()
                raise
            print('site slow to load, trying again:', str(e)[:120])
    try:
        if not use_local_fonts(page):
            print('house fonts not confirmed; using what loaded')
    except Exception as e:
        print('house fonts not loaded:', str(e)[:120])
    return browser, page


REEL_VOICE_ON = os.environ.get('REEL_VOICE', '1') == '1'  # the teaching Reels get a voiceover (social/voice.py)
VOICE_MAX_SECONDS = 45
MADE_SECONDS = VOICE_MAX_SECONDS + 5  # the made-up music's length: story Reels and deep dives that run longer get it remade to fit


MONTHS = 'January|February|March|April|May|June|July|August|September|October|November|December'


def spoken(text):
    """Dates as people say them: "17 October", "17th October" and "October 17" all become "the 17th of October" (Max, 31 Dec)."""
    import re
    nth = lambda d: d + ('th' if 10 < int(d) % 100 < 14 else {'1': 'st', '2': 'nd', '3': 'rd'}.get(d[-1], 'th'))

    def say(m, day, month):
        opens = m[0][0] == 'T' or re.search(r'(^|[.!?]\s+)$', text[:m.start()])  # a date that starts its sentence
        return f"{'The' if opens else 'the'} {nth(day)} of {month}"
    text = re.sub(rf'\b(?:[Tt]he )?(\d{{1,2}})(?:st|nd|rd|th)? (?:of )?({MONTHS})\b', lambda m: say(m, m[1], m[2]), text)
    return re.sub(rf'\b({MONTHS}) (\d{{1,2}})\b(?!,? ?\d)', lambda m: say(m, m[2], m[1]), text)


def plan_voice(info, beat, work):
    """Voice each of the Reel's lines and plan the Reel's clock around them. Only a scene whose line is longer than the scene
    plays on longer (in half beats, so the cuts stay on the music); the rest keep their pace, so nothing drags.
    Returns (knots, clips): knots are [video seconds, story seconds] pairs and clips are (video seconds, wav). No voice: (None, [])."""
    lines = info.get('voice') or []
    if not REEL_VOICE_ON or not lines:
        return None, [], []
    import voice
    cues, said = [a for a, _ in lines] + [info['voiceEnd']], []
    for n, (at, text) in enumerate(lines):
        text = spoken(text)
        path = work / f'voice{n}.wav'
        secs = voice.say(text, path)
        if secs is None:
            return None, [], []
        said.append((path, secs, text))
    knots, out, clips, half = [[0.0, 0.0]], 0.0, [], beat / 2
    caps = []
    for n, (path, secs, text) in enumerate(said):
        start, story = cues[n] * beat, (cues[n + 1] - cues[n]) * beat
        if start > knots[-1][1]:  # any silent opening keeps its pace
            out += start - knots[-1][1]
            knots.append([out, start])
        clips.append((out, path))
        caps += [[out + a, out + b, words, [[out + x, out + y, w] for x, y, w in ws]] for a, b, words, ws in caption_chunks(voice.words(text, path, secs))]
        need = math.ceil((secs + .35) / half - 1e-9) * half
        if need > story + 1e-6:  # play the scene's opening at full speed so it lands crisply, then ease through the rest while the line finishes
            quick = story * .6
            knots.append([out + quick, start + quick])
            out += need
        else:
            out += story
        knots.append([out, start + story])
    total = info['beats'] * beat
    out += total - knots[-1][1]  # the end card at its own pace
    knots.append([out, total])
    if out > VOICE_MAX_SECONDS:  # squeeze evenly rather than cut
        k = VOICE_MAX_SECONDS / out
        knots = [[x * k, y] for x, y in knots]
        clips = [(x * k, p) for x, p in clips]
        caps = [[a * k, b * k, w, [[x * k, y * k, v] for x, y, v in ws]] for a, b, w, ws in caps]
    return knots, clips, caps


def caption_chunks(words, most=3, chars=16):
    """Group spoken words into short on-screen captions: up to three words, breaking after punctuation, each held until the
    next starts (or a moment after its last word). Returns [[start, end, text, words], ...] in seconds from the line's start,
    with each word's own [start, end, word] so the one being spoken can light up."""
    out, cur = [], []
    for w in words:
        cur.append(w)
        text = ' '.join(x[2] for x in cur)
        if len(cur) >= most or len(text) >= chars or w[2][-1:] in '.,?!:;':
            out.append([cur[0][0], cur[-1][1], text, [list(x) for x in cur]])
            cur = []
    if cur:
        out.append([cur[0][0], cur[-1][1], ' '.join(x[2] for x in cur), [list(x) for x in cur]])
    for a, b in zip(out, out[1:]):
        a[1] = b[0]
    if out:
        out[-1][1] += .3
    return out


ASSETS = 'https://reel-assets.invalid'
PHOTO_DIR = pathlib.Path(__file__).resolve().parent / 'photos'
TILES = pathlib.Path(os.environ.get('RUNNER_TEMP') or '/tmp') / 'wme-tiles'
TILE_URL = 'https://tile.openstreetmap.org/{}/{}/{}.png'


REEL_KINDS = {'pylons': ('pylons', lambda p: 'substation' not in p['place'].lower()), 'substation': ('pylons', lambda p: 'substation' in p['place'].lower()),
              'gas-station': ('gas', None), 'tanker': ('gas_import', lambda p: 'jetty' in p['place'].lower()), 'term:Milford Haven': ('gas_import', lambda p: 'south hook' in p['place'].lower()),
              'wind-offshore': ('offshore', None), 'wind-onshore': ('onshore', None)}


def reel_photos(day=None):
    """Photos for the journey Reel: key -> file (under social/photos), credit. Kinds (pylons, substation, gas-station ...)
    come from the picture posts' library, taking turns by day; st:<station> and term:<terminal> from social/photos/reel
    (fetched by photos.yml). Every one is free to use with its photographer credited."""
    day = int(time.time() // 86400) if day is None else day
    out = {}
    for p in PHOTOS:  # a station the picture library has a photo of
        if p['tag'] == 'gas':
            out.setdefault(f"st:{p['place'].split(',')[0]}", p)
    for key, (tag, want) in REEL_KINDS.items():
        pool = [p for p in PHOTOS if p['tag'] == tag and (want is None or want(p))]
        if pool:
            out[key] = pool[day % len(pool)]
    out = {k: {'file': p['file'], 'credit': f"Photo: {p['artist'][:40]}, {p['license']}"} for k, p in out.items()}
    try:
        lib = json.loads((PHOTO_DIR / 'reel' / 'reel.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        lib = {}
    out.update({k: {'file': f"reel/{v['file']}", 'credit': v.get('credit', '')} for k, v in lib.items() if k.startswith(('st:', 'term:')) or k not in out})
    return {k: v for k, v in out.items() if (PHOTO_DIR / v['file']).exists()}


def reel_asset(route):
    """Answer the page's picture requests: map tiles (fetched once, then kept on the runner) and library photos."""
    path, body, kind = urllib.parse.urlparse(route.request.url).path, b'', 'image/png'
    try:
        if path.startswith('/photo/'):
            f = (PHOTO_DIR / urllib.parse.unquote(path[7:])).resolve()
            if PHOTO_DIR.resolve() not in f.parents:
                raise ValueError('outside the photo folder')
            body, kind = f.read_bytes(), 'image/jpeg'
        elif path.startswith('/tile/'):
            z, x, y = (int(n) for n in path[6:].removesuffix('.png').split('/'))
            f = TILES / f'{z}-{x}-{y}.png'
            if not f.exists():
                TILES.mkdir(parents=True, exist_ok=True)
                req = urllib.request.Request(TILE_URL.format(z, x, y), headers={'User-Agent': 'wheresmyenergy-reels/1.0 (+https://www.wheresmyenergyfrom.co.uk)'})
                with urllib.request.urlopen(req, timeout=20) as r:
                    f.write_bytes(r.read())
            body = f.read_bytes()
    except Exception as e:  # a missing tile leaves a dark square; the Reel still draws
        print('reel asset', path, str(e)[:80])
    route.fulfill(status=200 if body else 404, body=body, headers={'Access-Control-Allow-Origin': '*', 'Content-Type': kind})


def render_reel(page, order, beat, style, work, history=()):
    """Draw the first format with a story today into work/f0000.jpg ... Returns its info (with the caption's sign-off) or None.
    A voiced format gets longer scenes where its lines need them; info['voices'] holds (start seconds, wav) for each line."""
    info = None
    page.route(f'{ASSETS}/**', reel_asset)  # real map tiles and photos for the Reel, served from here so the canvas can be saved
    page.evaluate('p => { window.REEL_PHOTOS = p; }', reel_photos())
    if 'news' in order[:3]:  # yesterday's story needs a year of history, fetched now (about half a minute)
        import news
        story = news.today(avoid=recent_fuels(history))
        if story and story.get('kind') != 'swing':  # records only (Max, 13 Dec): a plain swing Reel got ~200 views, a record 1,000+
            page.evaluate('n => { window.REEL_NEWS = n; }', story)
    for fmt in order:
        tried = sum(1 for r in history if str(r.get('type', '')).startswith(f'reel|{fmt}|'))  # each format's hooks take turns
        reels = sum(1 for r in history if str(r.get('type', '')).startswith('reel'))  # and hook styles take turns across all Reels
        info = page.evaluate('([f, b, s, h, k]) => WMESocial.reel(f, b, s, h, k)', [fmt, beat, style, tried, reels])
        if info:
            break
    if not info:
        return None
    knots, clips, caps = plan_voice(info, beat, work)
    info['voices'], info['beat'] = clips, beat
    info['voice_at'] = [round(at, 2) for at, _ in clips]
    if clips:
        import soundtrack
        starts = [at for at, _ in clips]
        ask = knots[-2][0] if knots and len(knots) > 2 else None  # the end question comes up as the last scene ends
        info['fx'] = soundtrack.effects(work / 'fx.wav', info['seconds'] if not knots else knots[-1][0], starts[1:-1], starts[-1] if len(starts) > 1 else None,
                                        seed=reels, hook=0.0, ask=ask, voices=clips)  # a different mix of real sounds each Reel
    if knots:
        info['frames'] = page.evaluate('k => WMESocial.reelWarp(k)', knots)
        page.evaluate('([c, k]) => WMESocial.reelCaptions(c, k)', [caps, [at for at, _ in clips]])  # most people watch with the sound off: the voice as words on screen
        info['seconds'] = info['frames'] / 30
        story = info['thumb'] / 1000  # the cover moment, moved to where it falls in the longer video
        info['thumb'] = round(1000 * next((a[0] + (b[0] - a[0]) * (story - a[1]) / ((b[1] - a[1]) or 1) for a, b in zip(knots, knots[1:]) if a[1] <= story <= b[1]), story))
    for i in range(info['frames']):
        (work / f'f{i:04d}.jpg').write_bytes(base64.b64decode(page.evaluate('i => WMESocial.reelFrame(i)', i).split(',', 1)[1]))
    info['signoff'] = page.evaluate('WMESocial.signoff')
    return info


REEL_MAX_BYTES = 9_000_000  # Telegram shows a video inline up to 20 MB and the relay keeps it in 1.8 MB pieces; keep well under
REEL_LONG_SECS, REEL_LONG_BYTES = 60, 18_000_000  # a Reel over a minute may take twice the room, still under Telegram's 20 MB: the 106-second South West deep dive came out 17.4 MB at 2000k and was refused (27 Dec 2026)


def video_facts(ff, path):
    """(seconds, has sound) from ffmpeg's own reading of the file."""
    import subprocess
    err = subprocess.run([ff, '-hide_banner', '-i', str(path)], capture_output=True, text=True).stderr
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', err)
    secs = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    return secs, 'Audio:' in err


def sound_secs(ff, path):
    """How long the video's sound really lasts. The container gives the longest stream, so a sound track that stops
    early passes as full length: every Reel over 50 seconds went silent at 50 s that way (22 and 23 Dec 2026)."""
    import subprocess
    err = subprocess.run([ff, '-hide_banner', '-i', str(path), '-map', '0:a', '-f', 'null', '-'], capture_output=True, text=True).stderr
    t = re.findall(r'time=(\d+):(\d+):([\d.]+)', err)
    return int(t[-1][0]) * 3600 + int(t[-1][1]) * 60 + float(t[-1][2]) if t else 0.0


def encode_reel(work, secs, ff, track=None, first=0.0, voices=(), fx=None):
    """Join work/f%04d.jpg (30 fps) into an Instagram-ready MP4 with the track (or silence), and any voice clips laid over it
    at their start times with the music turned down underneath. Lowers the bitrate if the file comes out too big, and checks
    the length and sound before handing it on. Returns the video bytes."""
    import subprocess
    video = work / 'reel.mp4'
    if track:
        audio = ['-stream_loop', '-1', '-ss', f'{first:.3f}', '-i', str(track)]  # the Reel's first cut lands on one of the track's beats; a track shorter than the Reel starts again rather than leaving it silent
        fade = ['-af', f'afade=t=in:st=0:d=0.08,afade=t=out:st={max(0, secs - 1.4):.2f}:d=1.4']
    else:
        audio, fade = ['-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=stereo'], []
    if voices:
        for _, path in voices:
            audio += ['-i', str(path)]
        if fx:
            audio += ['-i', str(fx)]
        music = f"[1:a]volume={.28 if track else 1},afade=t=in:st=0:d=0.08,afade=t=out:st={max(0, secs - 1.4):.2f}:d=1.4[m]"
        lays = ''.join(f"[{n + 2}:a]aresample=44100,pan=stereo|c0=c0|c1=c0,volume=1.6,adelay={int(at * 1000)}|{int(at * 1000)},apad[v{n}];" for n, (at, _) in enumerate(voices))
        if fx:  # whooshes on the cuts, a riser and hit on the payoff: under the voice, over the music
            lays += f"[{len(voices) + 2}:a]aresample=44100,pan=stereo|c0=c0|c1=c0,volume=.9,apad[fx];"
        ins = len(voices) + 1 + (1 if fx else 0)
        fade = ['-filter_complex', f"{music};{lays}[m]{''.join(f'[v{n}]' for n in range(len(voices)))}{'[fx]' if fx else ''}amix=inputs={ins}:duration=first,volume={ins}[a]", '-map', '0:v', '-map', '[a]']
    most = REEL_LONG_BYTES if secs > REEL_LONG_SECS else REEL_MAX_BYTES
    fit = min(5000, int(8 * most * .9 / max(secs, 1) / 1000) - 170)  # kbit/s of video that fits the size limit at this length (long, voiced Reels need it)
    for rate in sorted({5000, 3000, 2000, fit, int(fit * .8)}, reverse=True):
        if rate < 600:
            continue
        subprocess.run([ff, '-y', '-loglevel', 'error', '-framerate', '30', '-i', str(work / 'f%04d.jpg'), *audio, '-t', f'{secs:.3f}', *fade,
                        '-c:v', 'libx264', '-preset', 'medium', '-crf', '23', '-maxrate', f'{rate}k', '-bufsize', f'{rate * 2}k', '-pix_fmt', 'yuv420p', '-profile:v', 'high', '-r', '30',
                        '-c:a', 'aac', '-b:a', '160k', '-ar', '44100', '-movflags', '+faststart', str(video)], check=True)
        if video.stat().st_size <= most:
            break
        print('reel', video.stat().st_size, 'bytes at', f'{rate}k', '- making it smaller')
    else:
        raise RuntimeError(f'reel too big: {video.stat().st_size} bytes')
    got, sound = video_facts(ff, video)
    if got < 3 or abs(got - secs) > 0.5 or not sound:  # Instagram refuses Reels under 3 seconds; a missing sound track fails its checks
        raise RuntimeError(f'reel came out wrong: {got:.2f}s of {secs:.2f}s, sound {sound}')
    heard = sound_secs(ff, video)
    if heard < got - .5:  # the sound must last as long as the picture, or the last lines and the call to action play silent
        raise RuntimeError(f'reel came out wrong: the sound stops at {heard:.1f}s of {got:.1f}s')
    return video.read_bytes()


# sends (shares by message) are what carries a Reel to people who don't follow us, so every caption asks for one
SEND = {
    'two': 'Send this to a mate in the other half of the country.',
    'guess': 'Send this to someone and see who guessed closer.',
    'day': 'Send this to someone who thinks the grid never changes.',
    'homes': 'Send this to whoever pays the energy bill in your house.',
    'race': 'Send this to someone and make them pick a winner first.',
    'clock': 'Send this to whoever runs the washing machine in your house.',
    'journey': 'Send this to someone who thinks power just comes out of the wall.',
    'price': 'Send this to someone who says wind makes bills dearer.',
    'then': 'Send this to someone who remembers coal fires.',
    'world': 'Send this to a friend who lives abroad.',
    'cuppa': 'Send this to the tea maker in your life.',
    'fight': 'Send this to someone from the losing side.',
    'area': 'Send this to someone who lives there.',
    'coming': 'Send this to someone who lives near one of these.',
    'months': "Send this to someone who thinks solar doesn't work in Britain.",
    'trend': 'Send this to someone who thinks nothing ever changes.',
    'mystery': 'Send this to the detective in your life.',
    'news': 'Send this to someone who still thinks Britain runs on coal.',
}


def voice_turn(history):
    """Which voice reads the next Reel: one never used first, else the one used longest ago (Max, 22 Dec: try different voices)."""
    import voice
    last = {}
    for row in history:
        for part in str(row.get('type', '')).split('|'):
            if part.startswith('voice:'):
                last[part[6:]] = max(last.get(part[6:], 0), float(row.get('posted') or 0))
    names = list(voice.VOICES)
    return min(names, key=lambda n: (n in last, last.get(n, 0), names.index(n)))


def make_reel(history=(), url=None, slot=None):
    """Draw the Reel in the site page frame by frame and join the frames into an MP4 with the chosen music, cut to its beat
    (a silent track when there's no music). Returns (video bytes, caption, info) or None when there isn't a story today."""
    import tempfile, imageio_ffmpeg, voice
    voice.use(voice_turn(history))
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    work = pathlib.Path(tempfile.mkdtemp())
    track = pick_track(history)
    beat, first, pick = .5, 0.0, None
    if track:
        try:
            beat, first = beat_of(track, ff)
        except Exception as e:
            print('beat not measured:', str(e)[:120])
    else:  # no chosen tracks yet: a made-up one rather than silence, at a tempo we know exactly
        import soundtrack
        pick = int(time.time() // 60)  # a different style, key, tempo and tune for (almost) every Reel
        track = work / f'made-{soundtrack.STYLES[pick % len(soundtrack.STYLES)]}-{pick % 997}.wav'
        beat = 60 / soundtrack.write(track, pick, seconds=MADE_SECONDS)  # long enough for a voiced Reel; a longer story gets it remade below
    order, style = reel_plan(history, slot)
    info = story_reel(work, ff, history) if story_turn(slot) else None
    use_footage = None if info else footage_turn(history, slot)
    if use_footage == 'after_news':  # lunchtime: yesterday's news when there's a real record, else a footage explainer
        order = ['news']
    elif use_footage:
        info = footage_reel(work, ff, history, url)
    if not info and use_footage is not True:
        with sync_playwright() as p:
            browser, page = open_site(p, url)
            try:
                info = render_reel(page, order, beat, style, work, history)
            finally:
                browser.close()
    if not info and use_footage == 'after_news':
        info = footage_reel(work, ff, history, url)
    if not info and use_footage is True:  # footage failed: the usual rotation rather than no Reel
        order = [f for f in order if f != 'news'] or order
        with sync_playwright() as p:
            browser, page = open_site(p, url)
            try:
                info = render_reel(page, order, beat, style, work, history)
            finally:
                browser.close()
    if not info and use_footage is False:  # every data format refused (old site data in a feed outage): footage needs no live figures
        print('no data Reel today: trying footage')
        info = footage_reel(work, ff, history, url)
    if not info:
        return None
    if pick is not None and info['seconds'] + 1 > MADE_SECONDS:  # a story Reel or deep dive longer than the music: the same tune and tempo, made long enough
        soundtrack.write(track, pick, seconds=info['seconds'] + 3)
    video = encode_reel(work, info['seconds'], ff, track, first, info.pop('voices', ()), info.pop('fx', None))
    info['track'] = track.name
    info['voice_name'] = voice.spoken_by()
    info['style'] = style
    info['bpm'] = round(60 / beat)
    send = SEND.get(info['format'])
    ask = info.get('ask')  # the same question as the end card: comments tell Instagram people care
    info['cover'] = reel_cover(info, history, work)
    signoff = info.pop('signoff').replace('\n\nSee where your power comes from: wheresmyenergyfrom.co.uk (link in bio)', '')  # the call to action below says it, higher up
    return video, no_sources(info['caption'] + f'\n\n{SITE_CTA}' + (f'\n\n{ask} Tell me in the comments.' if ask else '') + (f'\n\n{send}' if send else '') + signoff), info


# Max, 13 Dec: the goal is people using the site, not an energy page to follow. Every Reel points to it, straight after the story.
SITE_CTA = "👉 What's powering your area right now? Search your area now at wheresmyenergyfrom.co.uk (link in bio)."  # Max, 13 Dec: "search your area", never "put your postcode in" (it reads like we want to know where you live)


def footage_turn(history, slot):
    """True: make a footage explainer. 'after_news': try the news first, footage if there's no record. False: the usual rotation.
    Max chose (13 Dec): lunchtime is the news when there's a real record, else footage; evenings alternate footage and the rest."""
    want = os.environ.get('REEL_FORMAT')
    if want:
        return want in ('footage', 'coming')
    if slot == 'noon':
        return True if 'news' in weak_formats(history) else 'after_news'
    if slot == 'pm':
        if testing(history):  # Max, 20 Dec: untried formats get their few goes; evenings are theirs until each has had them
            return False
        evenings = [r for r in sorted(history, key=lambda r: r.get('posted', 0), reverse=True)
                    if str(r.get('type', '')).startswith('reel') and posted_slot(r) == 'pm']
        return not evenings or not str(evenings[0].get('type', '')).startswith(('reel|footage', 'reel|coming'))
    return False


MAP_FUEL = {'wind': 'wind', 'gas': 'gas', 'nuclear': 'nuclear', 'imports': 'imports', 'solar': 'solar'}  # a topic's colour -> the fuel its map shows; anything else maps all renewables


def fuel_map(topic, url=None):
    """The data middle of a footage Reel (Max, 13 Dec: footage cut with our own maps): the day's share of the topic's fuel,
    region by region, drawn by the site page with its own voice and captions. {'dir', 'frames', 'voices'} or None."""
    import tempfile
    work = pathlib.Path(tempfile.mkdtemp())
    fuel = topic.get('mapfuel') or MAP_FUEL.get(topic.get('colour'), 'renewables')
    with sync_playwright() as p:
        browser, page = open_site(p, url)
        try:
            page.evaluate('f => { window.REEL_MAPFUEL = f; }', fuel)
            info = page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s, 0, 0)', ['fuelmap', .5, 'dark'])
            if not info:
                return None
            knots, clips, caps = plan_voice(info, .5, work)
            frames = info['frames']
            if knots:
                frames = page.evaluate('k => WMESocial.reelWarp(k)', knots)
                page.evaluate('([c, k]) => WMESocial.reelCaptions(c, k)', [caps, [at for at, _ in clips]])
            for i in range(frames):
                (work / f'f{i:04d}.jpg').write_bytes(base64.b64decode(page.evaluate('i => WMESocial.reelFrame(i)', i).split(',', 1)[1]))
        finally:
            browser.close()
    print('fuel map', fuel, frames, 'frames')
    return {'dir': work, 'frames': frames, 'voices': clips}


def data_turn(history):
    """The footage slot alternates footage explainers with the data series (coming to your area, just switched on, the battery
    boom, built vs blocked; Max asked for all four, 17 Dec): whichever of the two went out longer ago goes next."""
    want = os.environ.get('REEL_FORMAT')
    if want in ('footage', 'coming'):
        return want == 'coming'
    weak = weak_formats(history) & {'footage', 'coming'}
    if len(weak) == 1:  # one side has had its fair go and never got past the trial audience: the other takes its turns
        return 'footage' in weak
    for r in sorted(history, key=lambda r: r.get('posted', 0), reverse=True):
        t = str(r.get('type', ''))
        if t.startswith('reel|coming'):
            return False
        if t.startswith('reel|footage'):
            return True
    return True


STORY_SLOTS = ('pm',)  # Max, 22 Dec: Reels were shallow. Evenings tell yesterday's real grid story when there is one (social/story.py)


def story_turn(slot):
    want = os.environ.get('REEL_FORMAT')
    return want == 'story' or (not want and slot in STORY_SLOTS)


def story_reel(work, ff, history):
    """Yesterday's grid story (where, why, what it means), or None when there isn't one worth telling."""
    try:
        import story, footage, voice
        t = story.pick(history)
        if not t:
            print('no story today')
            return None
        say = (lambda text, path: voice.say(spoken(text), path)) if REEL_VOICE_ON else None
        return footage.make(work, ff, history, say, t)
    except Exception as e:  # the slot still gets its usual Reel
        print('story reel not made:', str(e)[:200])
        for old in work.glob('f*.jpg'):
            old.unlink()
        return None


def footage_reel(work, ff, history, url=None):
    try:
        import footage, voice
        say = (lambda text, path: voice.say(spoken(text), path)) if REEL_VOICE_ON else None
        if data_turn(history):
            try:
                import coming
                want = os.environ.get('REEL_TOPIC') or None
                got = coming.make(work, ff, history, say, *((want, None) if want in coming.SERIES else (None, want)))
                if got:
                    return got
            except Exception as e:  # the slot still gets a footage Reel
                print('data reel not made:', str(e)[:200])
            for old in work.glob('f*.jpg'):
                old.unlink()
        topic = footage.pick(history, avoid=recent_fuels(history))
        try:  # a topic with no fuel story (a blackout, a TV pickup) sets "mapfuel": "none", since a regional fuel map there is a non sequitur (Max, 16 Dec)
            insert = None if topic.get('mapfuel') == 'none' else fuel_map(topic, url)
        except Exception as e:  # the footage Reel still goes out without its map
            print('fuel map not made:', str(e)[:200])
            insert = None
        return footage.make(work, ff, history, say, topic['id'], insert)
    except Exception as e:
        print('footage reel not made:', str(e)[:200])
        return None


# Cover photos and colours follow what the Reel is about. Max, 28 Dec 2026: "seems to be using very similar cover photos": every
# Reel from the page was read as being about 'green' (its 'top' is a region, not a fuel), so covers took turns between the same
# mint card and the same pylon photos.
COVER_FUELS = {'gas': ['gas', 'gas_import'], 'wind': ['offshore', 'onshore'], 'solar': ['solar'], 'nuclear': ['nuclear'], 'hydro': ['hydro'],
               'biomass': ['biomass'], 'imports': ['interconnector', 'pylons'], 'battery': ['battery'], 'other': ['battery']}
COVER_TURNS = ['offshore', 'solar', 'hydro', 'onshore', 'battery', 'pylons']  # photos a cover takes in turn when its Reel is about no one fuel
CARD_TURNS = ['green', 'wind', 'solar', 'hydro', 'nuclear', 'imports']  # and card colours, likewise (never coal's near-black)
FUEL_WORD = re.compile(r'\b(wind|solar|nuclear|hydro|gas|batter(?:y|ies)|imports?|biomass)\b', re.I)
HEADLINE = """Write the cover headline for an Instagram Reel from a British account about where electricity comes from. It shows on the profile grid, so it must make a stranger tap. 3 to 6 words, at most 34 characters. Plain British English, no hashtags, no emoji, no full stop, no quotation marks. Use only facts and numbers that appear in the Reel's lines; never invent one. Don't start with a date or a day. Make it about what's surprising, not a label (good: "Wind just beat gas by miles"; bad: "Wind share on Saturday")."""


LEANS_BACK = {"that's", 'that', 'it', "it's", 'this', 'they', 'and', 'but', 'so', 'meanwhile', 'normally', 'here', "here's"}  # a sentence starting so needs the one before it


def stand_in_headline(info):
    """Cover words without Claude: the page's own title for its format, else the first spoken sentence short enough to show whole.
    Never a line cut off mid-phrase: from 25 to 27 Dec, with Claude's credit gone, covers read "Guess how much of Britain's power
    came" (Max: "A lot of the titles you're posting just don't read well"). Titles need not be sentences, but must make sense."""
    if str(info.get('title') or '').strip():
        return str(info['title']).strip()
    for line in [t for _, t in (info.get('voice') or [])] + [info.get('caption') or '']:
        first = re.split(r'(?<=[.?!])\s+', line.strip())[0].strip().rstrip('.!')
        if 2 <= len(first.split()) <= 7 and len(first) <= 40 and first.split()[0].lower().strip(',') not in LEANS_BACK:
            return first
    return "Where Britain's power came from"


def reel_headline(info):
    """A few words for the cover. Claude writes it from the Reel's own lines; stand_in_headline when Claude can't."""
    if info.get('headline'):
        return info['headline']
    lines = [t for _, t in (info.get('voice') or [])]
    try:
        schema = {'type': 'object', 'additionalProperties': False, 'required': ['headline'], 'properties': {'headline': {'type': 'string'}}}
        r = ask_claude('reels', HEADLINE, [{'role': 'user', 'content': json.dumps({'lines': lines, 'caption': info['caption']}, ensure_ascii=False)}], schema, 'low', 2000)
        got = json.loads(next(b.text for b in r.content if b.type == 'text'))['headline'].strip().strip('"').rstrip('.')
        nums = set(re.findall(r'\d[\d,.]*', got))
        said = ' '.join(lines) + ' ' + info['caption']
        if 2 <= len(got.split()) <= 7 and len(got) <= 40 and all(n.rstrip('.,') in said for n in nums):
            return got
        print('headline refused:', got)
    except Exception as e:
        print('headline not written:', str(e)[:120])
    return stand_in_headline(info)


def cover_fuel(info, headline):
    """The fuel a Reel is about, for its cover: its own colour when that's a fuel, else the first fuel its headline names, else
    the page's focus. None for a Reel about Britain's power as a whole."""
    own = str(info.get('colour') or '').lower()
    if own and own != 'green':
        return own
    word = FUEL_WORD.search(headline or '')
    if word:
        w = word.group(1).lower()
        return 'battery' if w.startswith('batter') else 'imports' if w.startswith('import') else w
    return info.get('focus') or None


def last_cover(history, kind):
    """What the latest Reel cover of that kind ('card' or 'photo') used: its colour or photo tag, from the log; '' if none says."""
    for r in history:  # newest first
        m = re.search(r'\|cover:(card|photo)-([a-z_]+)', str(r.get('type', '')))
        if m and m.group(1) == kind:
            return m.group(2)
    return ''


def cover_look(info, headline, n, history=()):
    """(photo tags, card colour) for the n-th Reel's cover. Photos and cards take turns (even n a photo). Both follow the fuel the
    Reel is about; otherwise each turns through its own list. Either way a cover never repeats the colour or the photo subject of
    the last cover of its kind, so the grid never shows two blue cards or two wind farms one after the other."""
    fuel, turn = cover_fuel(info, headline), n // 2
    tags = list(COVER_FUELS.get(fuel) or [COVER_TURNS[turn % len(COVER_TURNS)]])
    last = last_cover(history, 'photo')
    if last in tags:
        tags = [t for t in tags if t != last] or [COVER_TURNS[(COVER_TURNS.index(last) + 1) % len(COVER_TURNS)] if last in COVER_TURNS else COVER_TURNS[0]]
    colour = fuel if fuel in ('wind', 'solar', 'nuclear', 'hydro', 'gas', 'imports', 'biomass') else CARD_TURNS[turn % len(CARD_TURNS)]
    if colour == last_cover(history, 'card'):  # a Reel about a fuel keeps its meaning: our green, not another fuel's colour
        colour = 'green' if fuel and colour == fuel else CARD_TURNS[(CARD_TURNS.index(colour) + 1) % len(CARD_TURNS)] if colour in CARD_TURNS else 'green'
    return tags, colour


def reel_cover(info, history, work):
    """JPEG bytes for the Reel's cover: a headline over a video frame or photo, or on a bold colour card, taking turns so the
    grid never shows the same cover twice in a row. None if it can't be drawn (Instagram then uses a frame of the video)."""
    try:
        import cover
        n = sum(1 for r in history if str(r.get('type', '')).startswith('reel'))
        headline = reel_headline(info)
        tags, colour = cover_look(info, headline, n, history)
        bg, photo = info.pop('cover_frame', None), None
        if bg is None and n % 2 == 0:
            pool = [p for p in PHOTOS if p['tag'] in tags]
            if pool:
                photo = pool[(n // 2) % len(pool)]
                f = pathlib.Path(__file__).resolve().parent / 'photos' / photo['file']
                bg = f if f.exists() else None
        told = {}
        data = cover.make(headline, bg, colour, info.get('kicker', ''), seed=n, told=told)
        info['cover_look'] = f'card-{colour}' if told.get('card') else f"photo-{photo['tag']}" if photo and bg else 'frame'  # logged, so the next cover differs
        (work / 'cover.jpg').write_bytes(data)
        info['headline'] = headline
        return data
    except Exception as e:
        print('cover not made:', str(e)[:200])
        return None


def upload_video(name, data):
    """The relay keeps the video in pieces of under 1.8 MB and serves them back as one file."""
    for n, at in enumerate(range(0, len(data), 1_800_000)):
        s, d = http(f'{RELAY}/social/image?id={name}-v{n:02d}', 'POST', data[at:at + 1_800_000], {'X-Key': KEY, 'Content-Type': 'application/octet-stream'})
        if s >= 300:
            raise RuntimeError(f'video upload: {s} {d}')
    return f'{RELAY}/social/vid/{name}.mp4'


# Trial Reels go to people who don't follow us first; Instagram shares them with followers too if they do well (Max chose
# this 8 Dec 2026: organic follows are the goal, so strangers are the audience that matters). False posts normally.
REEL_TRIAL = True


def publish_reel(video_url, caption, thumb, cover_url=None, trial=True):
    """trial=False posts to followers too from the start: a follow-up is for the people who saw the first Reel (Max chose this, 23 Dec).
    Returns the media id and whether it really went out as a trial: the log marks the rest |trial:0, so the trial view check
    (comments.trial_check) never asks Max to share a Reel that everyone can already see."""
    trial = REEL_TRIAL and trial
    base = dict(media_type='REELS', video_url=video_url, caption=caption, share_to_feed='true', **({'cover_url': cover_url} if cover_url else {'thumb_offset': str(thumb)}))
    s, d = graph(f'/{IG}/media', 'POST', **base, **({'trial_params': json.dumps({'graduation_strategy': 'SS_PERFORMANCE'})} if trial else {}))
    if s >= 300 and trial:  # an account Instagram won't run trials for still gets its Reel, posted normally
        print('trial reel refused, posting normally:', str(d)[:200])
        trial = False
        s, d = graph(f'/{IG}/media', 'POST', **base)
    if s >= 300:
        raise RuntimeError(f'reel container: {s} {d}')
    wait_ready(d['id'], tries=40)  # video takes Instagram longer than a picture
    s, d = graph(f'/{IG}/media_publish', 'POST', creation_id=d['id'])
    if s >= 300:
        raise RuntimeError(f'reel publish: {s} {d}')
    return d['id'], trial


def reel_post(today, slot, history=()):
    """Make and post the Reel. True when it went out (or, in a test, was made); False means post a normal post instead."""
    try:
        made = make_reel(history, slot=slot)
    except Exception as e:
        print('reel not made:', str(e)[:200])
        made = None
    if not made:
        return False
    video, caption, info = made
    print('reel made', info['format'], info['style'], 'hook', info.get('hook'), len(video), 'bytes,', info['seconds'], 's, track', info['track'], info['bpm'], 'bpm')
    if DRY:
        OUT.mkdir(exist_ok=True)
        (OUT / 'reel.mp4').write_bytes(video)
        (OUT / 'reel.txt').write_text(caption, encoding='utf8')
        if info.get('cover'):
            (OUT / 'reel_cover.jpg').write_bytes(info['cover'])
        if os.environ.get('REEL_SEND') not in ('1', 'upload'):  # a test can still send it to Telegram, to watch it on the phone (Post it then really posts it)
            return True
    name = f"{today}-{slot}-reel-{time.strftime('%H%M%S', time.gmtime())}"  # a fresh name each attempt: a retry's pieces can't mix with an earlier, longer video's
    try:
        upload_video(name, video)
    except Exception as e:
        print('reel not uploaded:', str(e)[:200])
        relay_soft('telegram', text='Reel failed, posting a normal post.')
        return False
    cover_url = None
    if info.get('cover'):  # kept beside the video, so a Reel posted later by hand (Post it, publish_reel) has its cover too (23 Dec)
        try:
            cover_url = upload(f'{name}-cover', 'data:image/jpeg;base64,' + base64.b64encode(info['cover']).decode())[0]
        except Exception as e:
            print('cover not uploaded, using a video frame:', str(e)[:120])
    if DRY and os.environ.get('REEL_SEND') == 'upload':  # a test to watch from the relay link, with no live Post it button
        print('reel uploaded for review:', f'{RELAY}/social/vid/{name}.mp4', 'cover:', cover_url or 'none')
        return True
    if REEL_APPROVAL or DRY:  # a test sent to the phone always waits for Post it
        try:
            relay('reel_ready', name=name, caption=caption, thumb=info['thumb'], format=info['format'])  # the owner watches it on Telegram and taps Post it
        except Exception as e:
            print('reel not sent for approval:', str(e)[:200])
            relay_soft('telegram', text='Reel failed, posting a normal post.')
            return False
        print('reel sent for approval', name)
        return True
    try:  # straight to Instagram: the checks in encode_reel stand in for the owner's look
        media, trial = publish_reel(f'{RELAY}/social/vid/{name}.mp4', caption, info['thumb'], cover_url, trial=info.get('trial', True))
    except Exception as e:
        print('reel not posted:', str(e)[:300])
        relay_soft('telegram', text='Reel turned down by Instagram, posting a normal post.')
        return False
    relay_soft('log', media_id=media, day=today, type=f"reel|{info['format']}|subj:regions|slot:{slot}" + (f"|hook:{info['format']}-{info['hook']}|hookstyle:{info.get('hookStyle')}" if info.get('hook') else '') + (f"|topic:{info['topic']}" if info.get('topic') else '') + (f"|story:{info['story']}" if info.get('story') else '') + ('' if trial else '|trial:0') + (f"|series:{info['series']}" if info.get('series') else '') + (f"|region:{info['region']}" if info.get('region') else '') + (f"|fuel:{info['focus']}" if info.get('focus') else '') + (f"|clips:{','.join(info['clips'])}" if info.get('clips') else '') + (f"|voice:{info['voice_name']}" if info.get('voice_name') else '') + (f"|cover:{info.get('cover_look') or 'headline'}" if cover_url else ''), caption=caption, novelty=0.5)
    relay_soft('telegram', text=f"Reel posted ({info['format']}): {short(caption.split(chr(10))[0], 60)}")
    print('posted reel', media)
    return True


def stored_cover(name):
    """The link to the cover kept beside a stored Reel, or None (Instagram then shows a frame of the video)."""
    url = f'{RELAY}/social/img/{name}-cover.jpg'
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=30) as r:
            return url if r.status == 200 and r.read()[:3] == b'\xff\xd8\xff' else None
    except Exception:
        return None


def post_approved_reel(name):
    """The owner tapped Post it: publish exactly the video, caption and cover they saw. If Instagram turns it down, say so in one
    line and free the Post it button so a second tap tries again (the run itself succeeds, so nothing re-runs it and posts twice)."""
    try:
        meta = relay('reel_get', name=name)
        media, trial = publish_reel(f'{RELAY}/social/vid/{name}.mp4', meta['caption'], meta.get('thumb', 0), stored_cover(name))
    except Exception as e:
        print('reel not posted:', str(e)[:300])
        relay_soft('reel_retry', name=name)
        relay_soft('telegram', text="Reel didn't post: Instagram turned it down. Tap Post it again to retry.")
        return False
    relay_soft('log', media_id=media, day=name[:10], type=f"reel|{meta.get('format', 'two')}|subj:regions" + ('' if trial else '|trial:0'), caption=meta['caption'], novelty=0.5)
    relay_soft('telegram', text=f"Reel posted: {short(meta['caption'].split(chr(10))[0], 70)}")
    print('posted reel', media)
    return True


def refresh_stats(history):
    """Read how recent posts did. Likes and comments always work; reach, saves and shares need the insights permission."""
    now = time.time()
    for row in history:
        age = now - row['posted'] / 1000
        if age < 86400 or age > 30 * 86400:
            continue
        s, d = graph(f"/{row['media_id']}", fields='like_count,comments_count')
        if s >= 300:
            continue
        stats = {**{k: v for k, v in (row.get('stats') or {}).items() if k in ARCHIVE_KEYS}, 'likes': d.get('like_count', 0), 'comments': d.get('comments_count', 0)}
        for metrics in ('reach,saved,shares,views,ig_reels_avg_watch_time', 'reach,saved,shares,views', 'reach,saved,shares', 'reach'):  # watch time only exists for Reels  # one measure Meta won't give for a post type fails the whole ask, so fall back
            s, ins = graph(f"/{row['media_id']}/insights", metric=metrics)
            if s < 300:
                stats.update({m['name']: m['values'][0]['value'] for m in ins.get('data', [])})
                break
        try:
            relay('stats', media_id=row['media_id'], stats=stats)
        except Exception as e:  # a slow relay here once stopped the post going out (23 Nov 2026): skip the bookkeeping, still post
            print('stats not saved, relay slow:', str(e)[:120])
            return
        row['stats'] = stats


ARCHIVE_KEYS = ('archived', 'why', 'lesson', 'area', 'avoid', 'noticed')
ARCHIVE_DAYS = 45  # look this far back for posts that have gone from the profile
AVOID_DAYS = 90  # a subject the owner archived stays away this long
ARCHIVIST = """The owner of the Instagram account for Where's My Energy From? (a British site showing where your electricity and gas come from) has archived one of our posts. Nobody archives a post without a reason. Work out the most likely reason, and turn it into one lesson the writer must follow from now on.

You get the archived post, the posts the owner kept from around the same days, other posts they archived with what we concluded, and the lessons already learned. Compare the archived post with the kept ones and look for what only the archived one does. Typical reasons: the same subject, site, photo or opening too soon after another post; a figure or claim that looks wrong, odd or doubtful; something the owner doesn't want said (such as where the data comes from, or anything about privacy); wording that is unclear or clumsy; a tired formula such as a stock opener; a subject that is dull or off-brand for an optimistic account about the energy transition. A post's "type" lists its tags: the kind of post, single or album, the angle, the cover used (cover:...) and its subjects (subj:...).

Give the single most likely reason in "why", in one or two sentences, quoting the words or naming the tag that gives it away. If an existing lesson already covers it, say so and restate that lesson more firmly rather than writing a near-copy. The lesson is one or two plain sentences of instruction for the writer, general enough to guide future posts, not only this one. In "avoid_subjects", copy the subject tags (the parts after "subj:", such as "site:gonerby moor") that should stay away for a long time, but only if repetition or the subject itself was the problem; otherwise leave it empty. Say how sure you are. Plain British English."""
ARCHIVE_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['why', 'lesson', 'area', 'avoid_subjects', 'confidence'], 'properties': {
    'why': {'type': 'string'}, 'lesson': {'type': 'string'}, 'area': {'type': 'string', 'enum': ['writing', 'planning', 'visuals']},
    'avoid_subjects': {'type': 'array', 'items': {'type': 'string'}}, 'confidence': {'type': 'string', 'enum': ['high', 'medium', 'low']}}}


def on_profile():
    """Every post still showing on the profile, or None if Instagram can't be read (so nothing is mistaken for archived)."""
    live, (s, d) = set(), graph(f'/{IG}/media', fields='id', limit=100)
    for _ in range(20):
        if s >= 300:
            return None
        live |= {m['id'] for m in d.get('data', [])}
        nxt = d.get('paging', {}).get('next')
        if not nxt:
            return live
        s, d = http(nxt)
    return live


def work_out_why(row, history):
    near = lambda r: abs(r['posted'] - row['posted']) < 4 * 86400 * 1000 and r is not row
    brief = {'archived_post': {'posted': dt.datetime.fromtimestamp(row['posted'] / 1000, dt.timezone.utc).strftime('%a %d %b %H:%M UTC'), 'type': row['type'], 'caption': row.get('caption', '')},
             'kept_posts_nearby': [{'posted': dt.datetime.fromtimestamp(r['posted'] / 1000, dt.timezone.utc).strftime('%a %d %b %H:%M'), 'type': r['type'], 'caption': (r.get('caption') or '')[:900]} for r in sorted(history, key=lambda r: r['posted']) if near(r) and not (r.get('stats') or {}).get('archived')],
             'other_archived_posts': [{'type': r['type'], 'opening': (r.get('caption') or '')[:300], 'we_concluded': r['stats'].get('why', '')} for r in history if r is not row and (r.get('stats') or {}).get('archived')],
             'lessons_already_learned': [x['lesson'] for x in LESSONS]}
    response = ask_claude('archive', ARCHIVIST, [{'role': 'user', 'content': json.dumps(brief, ensure_ascii=False)}], ARCHIVE_SCHEMA, 'high', 8000)
    if response.stop_reason in ('refusal', 'max_tokens'):
        return None
    return json.loads(next(b.text for b in response.content if b.type == 'text'))


def check_archived(history, save=True):
    """Posts that vanish from the profile were archived by the owner, for a reason: work out the reason and keep the lesson."""
    live = on_profile()
    now = time.time() * 1000
    recent = [r for r in history if 3 * 3600e3 < now - r['posted'] < ARCHIVE_DAYS * 86400e3 and r.get('media_id')]
    if not live or not recent:
        return
    gone = [r for r in recent if r['media_id'] not in live]
    if len(gone) > max(5, len(recent) // 2):  # most of the feed missing means Instagram is misreporting, not a clear-out
        print('archived check skipped: too many posts missing', len(gone))
        return
    for row in sorted(gone, key=lambda r: r['posted']):
        st = row.get('stats') or {}
        if st.get('lesson') or not ANTHROPIC_KEY:
            continue
        found = work_out_why(row, history)
        if not found:
            continue
        st = {**st, 'archived': True, 'why': found['why'], 'lesson': found['lesson'], 'area': found['area'], 'avoid': [s.lower() for s in found['avoid_subjects']], 'noticed': dt.date.today().isoformat()}
        row['stats'] = st
        when = dt.datetime.fromtimestamp(row['posted'] / 1000, ZoneInfo('Europe/London')).strftime('%a %d %b %H:%M')
        print('archived', when, row['type'].split('|')[0], found['confidence'], '|', found['why'], '|', found['lesson'], '|', st['avoid'])
        if save:
            relay('stats', media_id=row['media_id'], stats=st)
            relay('telegram', text=f"Archive noted ({when}): {short(found['why'], 90)}")


def archive_lessons(history):
    """What archived posts taught us, newest first, for the writer."""
    rows = sorted((r for r in history if (r.get('stats') or {}).get('lesson')), key=lambda r: r['posted'], reverse=True)[:15]
    return [{'area': 'writing', 'source': 'archived post', 'lesson': x} for x in dict.fromkeys(r['stats']['lesson'] for r in rows)]


def avoided(history):
    cut = (time.time() - AVOID_DAYS * 86400) * 1000
    return {s for r in history if (r.get('stats') or {}).get('archived') and r['posted'] >= cut for s in r['stats'].get('avoid', [])}


def weekly(history):
    week = [r for r in history if time.time() - r['posted'] / 1000 < 7 * 86400 and r.get('stats')]
    if not week:
        return
    best = max(week, key=lambda r: r['stats'].get('likes', 0) + 2 * r['stats'].get('comments', 0))
    relay('telegram', text=f"Instagram week: {len(week)} posts, {sum(r['stats'].get('reach', 0) for r in week):,} reach, {sum(r['stats'].get('likes', 0) for r in week)} likes.")


def slot_name(moment):
    """Which of the day's posting times this falls in, by the UK clock."""
    hour = moment.astimezone(ZoneInfo('Europe/London')).hour
    return 'am' if hour < 11 else 'noon' if hour < 17 else 'pm'


def posted_slot(row):
    """The slot a post was made for: its slot: tag (a catch-up post can go out later than its slot), else its time."""
    tag = next((p[5:] for p in str(row.get('type', '')).split('|') if p.startswith('slot:')), None)
    return tag or slot_name(dt.datetime.fromtimestamp(row['posted'] / 1000, dt.timezone.utc))


def ready_post(page, ideas, today, slot, history=()):
    """A post asked for by name (POST_IDEA, from 24 Dec 2026): its slides and caption are fixed in extras.py, so the draft the
    owner checked is exactly what goes out. A test (DRY_RUN=1) uploads the slides and prints their links, posting nothing."""
    want = os.environ['POST_IDEA']
    idea = next((x for x in ideas if x['id'] == want and x.get('ready')), None)
    if not idea:
        print('no ready post called', want)
        return False
    ids = [f"{idea['id']}-{n}" for n in range(len(idea['slides']))]
    page.evaluate('(x) => WMESocial.addExtras(x)', [{'id': i, 'cat': idea.get('cat', 'new'), 'spec': s} for i, s in zip(ids, idea['slides'])])
    name = f"{today}-{slot}-post-{time.strftime('%H%M%S', time.gmtime())}"
    look = feed_look(history)
    urls = [upload(f'{name}-{n + 1}', page.evaluate('([a, b, c]) => WMESocial.image(a, b, c)', [i, 'single', {'style': look}]))[0] for n, i in enumerate(ids)]
    if DRY:
        print('post uploaded for review:', ' '.join(urls))
        return True
    album = len(urls) > 1
    media = publish_album(urls, idea['caption']) if album else publish(urls[0], idea['caption'], alt=idea['alt'])
    relay_soft('log', media_id=media, day=today, type=f"{idea['type']}|{'album' if album else 'single'}|ready|look:{look}|subj:{','.join(idea.get('subjects', []))}|slot:{slot}",
               caption=idea['caption'], novelty=idea.get('novelty', .5))
    relay_soft('telegram', text=f"Posted: {short(idea['caption'].split(chr(10))[0], 70)}")
    print('posted', media)
    return True


def main():
    if os.environ.get('PUBLISH_REEL'):
        return post_approved_reel(os.environ['PUBLISH_REEL'])
    today = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
    history = relay('history').get('posts', [])
    now_utc = dt.datetime.now(dt.timezone.utc)
    slot = f'x{now_utc:%H%M}' if os.environ.get('EXTRA_POST') == '1' else slot_name(now_utc)  # a post asked for by hand gets its own slot
    if os.environ.get('SLOT') in ('am', 'noon', 'pm'):  # a catch-up after a fix (catchup.py): the slot that failed, not the one the clock says
        slot = os.environ['SLOT']
    same_slot = lambda r: r['day'] == today and posted_slot(r) == slot
    if not DRY and any(same_slot(r) for r in history):
        print('already posted in this slot')
        return
    if DRY and os.environ.get('MOCK_ALBUM') == 'archive':  # a test of the archive check: works out the reasons, saves and sends nothing
        check_archived(history, save=False)
        return
    if not DRY and not token_ok():
        return
    if not DRY:
        try:
            refresh_stats(history)
        except Exception as e:  # reading old posts' numbers must never stop today's post
            print('stats skipped:', str(e)[:120])
        try:
            check_archived(history)
        except Exception as e:
            print('archived check failed', e)
        if review_due(history):
            relay('telegram', text="All explainer posts used. Time to plan new ones.")
    LESSONS.extend(archive_lessons(history))  # what archived posts taught us
    uk_now = dt.datetime.now(ZoneInfo('Europe/London'))
    if not DRY and slot == 'am' and uk_now.date() == REEL_DAILY_UNTIL + dt.timedelta(days=1):
        relay_soft('telegram', text='Daily Reel test done. Compare Reel follows with picture posts, then ask Claude.')
    reel_slot = (slot == 'pm' and reel_evening(uk_now.date())) or (slot == 'noon' and reel_noon(uk_now.date()))
    if os.environ.get('REEL') == '1' or (reel_slot and os.environ.get('MOCK_ALBUM', '0') == '0' and not os.environ.get('POST_IDEA')):
        if reel_post(today, slot, history):
            return
    with sync_playwright() as p:
        browser, page = open_site(p)
        page.add_script_tag(path=str(pathlib.Path(__file__).resolve().parent / 'covers.js'))
        ideas = page.evaluate('WMESocial.candidates()')  # live-figure posts: none while the site's data is old (a feed outage)
        # ready-made posts don't use live figures, so they still go out during an outage
        signoff = page.evaluate('WMESocial.signoff')
        uk = dt.datetime.now(ZoneInfo('Europe/London'))
        cap_until = page.evaluate('typeof CAP_UNTIL === "number" ? CAP_UNTIL : null')
        if cap_until and time.time() * 1000 >= cap_until and uk.hour < 11 and not DRY:
            relay('telegram', text="Price cap figure expired. Ask Claude to update.")
        more = extras.build(uk, [r.get('caption', '') for r in history])
        if os.environ.get('POST_IDEA'):  # a post asked for by name: exactly the draft the owner checked, or nothing
            ready_post(page, more, today, slot, history)
            return
        page.evaluate('(x) => WMESocial.addExtras(x)', more)
        for x in more:
            x['caption'] += signoff.replace('Estimates from the NESO Carbon Intensity forecast.', f"Figures: {x['source']}.") if x.get('source') else signoff
            x.pop('spec')
        ideas += more
        used = {part for r in history if r['posted'] >= repeat_cutoff() for part in r['type'].split('|')}
        ideas = [i for i in ideas if i['id'] != 'fact' or fact_tag(i) not in used]
        lately = {s for r in history if r['posted'] >= (time.time() - SUBJECT_DAYS * 86400) * 1000 for part in r['type'].split('|') if part.startswith('subj:') for s in part[5:].split(',')}
        ideas = [i for i in ideas if not set(subjects(i)) & lately] or ideas  # nothing about the same subject within SUBJECT_DAYS days, unless that would leave nothing
        binned = avoided(history)
        ideas = [i for i in ideas if not set(subjects(i)) & binned] or ideas  # a subject the owner archived stays away for AVOID_DAYS
        ideas = [i for i in ideas if not (i.get('pages') or i['id'] in ('demand-years', 'bills-years')) or i['type'] not in used]  # ready-made posts and yearly figures don't change, so each waits REPEAT_DAYS days
        print('ideas', [(i['id'], round(i['novelty'], 2)) for i in ideas])
        if not ideas:
            if not DRY:
                relay('telegram', text='Instagram skipped: site data too old.')
            return
        pick = next((i for i in ideas if i.get('must')), None) or choose(ideas, history, f'{today}{slot}')  # an anniversary goes out on its day
        test_pick = os.environ.get('MOCK_ALBUM', '').partition(':')[2] if DRY else ''  # a no-post test can name the story to try
        if test_pick:
            pick = next(i for i in ideas if i['id'] == test_pick)
        print('pick', pick['id'])
        sheet = page.evaluate('WMESocial.facts()')
        signoff = page.evaluate('WMESocial.signoff')
        day = dt.date.fromisoformat(today)
        last = history[0]['type'] if history else ''
        album = '|single|' in last or not history or os.environ.get('MOCK_ALBUM', '').startswith('album')  # take turns, so the feed mixes single images with posts of a few pages
        if DRY and os.environ.get('MOCK_ALBUM', '').startswith('single'):
            album = False
        angle = pick_angle(history, f'{today}{slot}')
        print('format', 'album' if album else 'single', 'angle', angle)
        for idea, (big, eyebrow) in zip(ideas, page.evaluate('ids => ids.map((id) => [String((WMESocial.spec(id) || {}).big || ""), String((WMESocial.spec(id) || {}).eyebrow || "")])', [i['id'] for i in ideas])):
            idea['big'], idea['eyebrow'] = big, eyebrow
        explain_now = explainer_due(history) and not pick.get('must') and not test_pick  # an anniversary, or a story named for a test, comes first
        plan = None if explain_now or os.environ.get('MOCK_ALBUM') == 'explain' else None if pick.get('pages') else write_plan(pick, [i for i in ideas if not i.get('pages')], sheet, angle, album, [r.get('caption', '')[:200] for r in history[:14]], day)
        if plan is None and DRY and os.environ.get('MOCK_ALBUM') == '1':
            lead = [pick['id']] + [i['id'] for i in ideas if i['id'] != pick['id'] and i['type'] != 'fact'][:3]
            plan = {'hook_kicker': 'TEST KICKER', 'hook': 'Test hook: this slide opens the story without giving it away.', 'slides': [{'id': x, 'text': 'Test wording for this slide.'} for x in lead], 'closing': 'Test closing that brings the story back to the reader.', 'caption': 'Test caption.', 'alt': 'Test.'}
            album = True
            print('mock check', check_plan(plan, ideas, sheet, True))
        feed_style = feed_look(history)
        def image(a, fmt, over=None):
            if over and over.get('cover'):
                return page.evaluate('([s, f]) => WMECovers[f](s)', [over['cover'], 'storyFull' if over.get('full') else fmt])
            if fmt == 'feed':
                over = {**(over or {}), 'style': feed_style}
            return page.evaluate('([a, b, c]) => WMESocial.image(a, b, c)', [a, fmt, over])
        no_text = lambda s: None if next(i for i in ideas if i['id'] == s['id'])['art'] == 'fact' else {'text': s['text']}
        cat = pick.get('cat', 'now')
        force = os.environ.get('MOCK_ALBUM') == 'explain'
        if explain_now or force:
            item, number = next_explainer(history)
            album, cat = True, 'explain'
            caption, alt = item['caption'] + (signoff.replace('Estimates from the NESO Carbon Intensity forecast.', f"Figures: {item['source']}.") if item.get('source') else signoff.replace('Estimates from the NESO Carbon Intensity forecast.\n\n', '')), item['hook']
            parts = [('explain', {'text': item['hook'], 'eyebrow': item['kicker'], 'swipe': True})] + [('explain', {'text': s, 'eyebrow': item['kicker']}) for s in item['slides']] + ([('key', {'eyebrow': item['kicker']})] if item.get('colour_key') else []) + [('closing', {'text': item['closing'], 'eyebrow': item['kicker'], 'cat': 'explain'})]
            kind = f'explainer|album|explain{number}'
            explain_tags = item.get('photo_tags', [])
            plan = {'explainer': number}
        elif pick.get('pages'):  # a ready-made post of several pages, such as each year's mix, one page per year
            album = True
            caption, alt = pick['caption'], pick['alt']
            pages, page_credits, page_label = photo_pages(pick['pages'], history, f'{today}{slot}pages')
            parts = [('cover', {'cover': {**pg, 'swipe': i == 0}}) for i, pg in enumerate(pages)] + [('closing', {'text': "What's powering your area right now? Look it up in seconds.", 'label': 'NOW FOR YOUR AREA'})]
            kind = f"{pick['type']}|album|pages"
        elif plan is None:
            album = False
            caption, alt = pick['caption'], pick['alt']
            parts = [(pick['id'], None)]
            kind = f"{pick['type']}|single|template"
            if ANTHROPIC_KEY and not DRY:
                relay('telegram', text='Instagram used backup wording today.')
        else:
            sources = [i['source'] for i in ideas if i.get('source') and i['id'] in {s['id'] for s in plan['slides']}]
            caption, alt = plan['caption'].strip() + (signoff.replace('Estimates from the NESO Carbon Intensity forecast.', 'Figures: ' + '; '.join(sources) + '.') if sources else signoff), plan['alt']
            parts = [(s['id'], no_text(s)) for s in plan['slides']]
            if album:
                parts = [('hook', {'text': plan['hook'], 'eyebrow': plan['hook_kicker'].upper(), 'cat': cat})] + [(a, {**(o or {}), 'cat': cat}) for a, o in parts] + [('closing', {'text': plan['closing'], 'cat': cat})]
            kind = f"{pick['type']}|{'album' if album else 'single'}|{angle}"
        spec = page.evaluate('id => WMESocial.spec(id)', pick['id']) or {}
        explainer = kind.startswith('explainer')
        lead_part = next((p for p in parts if p[0] not in ('cover', 'hook', 'closing')), parts[0])
        story_over = {k: v for k, v in (lead_part[1] or {}).items() if k not in ('cover', 'swipe')} or None
        if kind.endswith('|pages'):
            lead_part, story_over = parts[-2], parts[-2][1]  # the story shows the latest year's page
        cover, label, credit = choose_cover(pick, spec, sheet, history, album, explainer, f'{today}{slot}cover', explain_tags if explainer else ())
        if pick.get('pages') and kind.endswith('|pages'):
            label, credit = (page_label, '') if page_label.startswith('scene:') and not page_credits else (page_label, ('Photos: ' if len(page_credits) > 1 else 'Photo: ') + '; '.join(page_credits) + ', cropped. All photo credits: wheresmyenergyfrom.co.uk/credits') if page_credits else (('flag-years' if pick['pages'][0].get('look', 'flag') == 'flag' else pick['pages'][0]['look']), '')
        elif album and page.evaluate('t => WMESocial.namesPlace(t)', parts[0][1].get('text', '')) and (parts[0][1].get('art') or (cache_art(page, parts[0][0]))) == 'fact':
            parts[0] = (parts[0][0], {**parts[0][1], 'swipe': True})  # a slide that names a place opens on our map with the place pinned (Max, 16 Dec)
            label, credit = 'map', ''
        elif album:
            first = parts[0][1]
            parts[0] = (parts[0][0], {**first, 'cover': {**cover, 'text': first['text'], 'eyebrow': first['eyebrow'], 'swipe': True}})
        else:
            words = (parts[0][1] or {}).get('text') or spec.get('headline') or spec.get('sub') or re.split(r'(?<=[.!?])\s', spec.get('text', ''))[0]
            if spec.get('big') and cover.get('look') not in ('scene', 'photo', 'poster', 'battery') and words[:1].islower():
                words = f"{spec['big']} {words}"  # this cover style doesn't show the big figure, so the words must carry it
            if spec.get('art') in ('bars', 'day', 'clock', 'league'):  # the chart is the point (a trend, a day's curve), so it is the main image, not a photo
                parts, label, credit = [lead_part], 'chart', ''
            elif spec.get('art') == 'fact' and page.evaluate('t => WMESocial.namesPlace(t)', words):  # a place: our map with it pinned, not a drawing (Max, 16 Dec)
                parts, label, credit = [(lead_part[0], {**(lead_part[1] or {}), 'text': words, 'swipe': True})], 'map', ''
            else:
                parts = [('cover', {'cover': {**cover, 'big': spec.get('big'), 'text': words, 'eyebrow': spec.get('eyebrow', ''), 'swipe': True}})]
            parts += [('closing', {'text': "What's powering your area right now? Look it up in seconds.", 'label': 'NOW FOR YOUR AREA'})]
            album = True  # a single post is one main image plus the page inviting people to look up their area
        if parts[-1][0] == 'closing':
            shade = random.Random(f'{today}{slot}end').choice(POSTER_COLOURS[pick.get('cat', 'now')])
            parts[-1] = ('closing', {**parts[-1][1], 'cover': {'look': 'poster', 'colour': shade, 'text': parts[-1][1]['text'], 'eyebrow': parts[-1][1].get('label', 'WHAT IT MEANS FOR YOU'), 'note': 'Search your area now at the link in our bio.'}})
        caption = no_sources(with_credit(caption, credit))  # the photo credit stays: the licence asks for it
        head = (parts[0][1] or {}).get('cover') or {}
        story_words = head.get('text') or (lead_part[1] or {}).get('text') or spec.get('headline') or spec.get('sub') or re.split(r'(?<=[.!?])\s', spec.get('text', ''))[0]
        story_spec = {**spec, 'big': (head if head.get('text') else {}).get('big') or spec.get('big')}  # a ready-made page keeps its figure on the page, not the spec (27 Dec: a Story began 'of gas imports' with no £5.9bn)
        story_part, story_over, story_label = choose_story(pick, story_spec, cover, label, (lead_part[0], story_over), story_words, head.get('eyebrow') or spec.get('eyebrow', ''), history, cat, f'{today}{slot}story')
        print('story', story_label)
        kind += f'|cover:{label}|story:{story_label}|look:{feed_style}|subj:' + ','.join(subjects(pick))
        if plan and plan.get('shape'):
            kind += f"|shape:{plan['shape']}"  # so a review can compare stories with bulletins
        fact = next((i for i in ideas if i['id'] == 'fact'), None)
        if fact and any(a == 'fact' for a, _ in parts):
            kind += f'|{fact_tag(fact)}'
        print('cover', label)
        if DRY:
            OUT.mkdir(exist_ok=True)
            shots = [image(a, 'feed', over) for a, over in parts]
            for n, ((a, _), data) in enumerate(zip(parts, shots)):
                (OUT / f'post_{n:02d}_{a}.jpg').write_bytes(base64.b64decode(data.split(',', 1)[1]))
            for idea in (i for i in ideas if not i.get('pages')):  # a ready-made post of pages has no single chart to draw
                (OUT / f"{idea['id']}_feed.jpg").write_bytes(base64.b64decode(image(idea['id'], 'feed').split(',', 1)[1]))
            story_shot = image(story_part, 'story', story_over)
            (OUT / 'story.jpg').write_bytes(base64.b64decode(story_shot.split(',', 1)[1]))
            if os.environ.get('REEL_SEND') == 'upload':  # a test to check from relay links, as the owner sees it: the slides, then the story
                name = f"{today}-{slot}-draft-{time.strftime('%H%M%S', time.gmtime())}"
                links = [upload(f'{name}-{n + 1}', data)[0] for n, data in enumerate(shots)] + [upload(f'{name}-story', story_shot)[0]]
                print('post uploaded for review:', ' '.join(links))
            (OUT / 'ideas.json').write_text(json.dumps({'pick': pick['id'], 'kind': kind, 'album': album, 'plan': plan, 'facts': sheet, 'caption': caption}, indent=1, ensure_ascii=False), encoding='utf8')
            return
        feeds = [image(a, 'feed', over) for a, over in parts]
        story = image(story_part, 'story', story_over)
        browser.close()
    urls = []
    for n, data in enumerate(feeds):
        url, size = upload(f'{today}-{slot}-{n}', data)
        urls.append(url)
        print('image bytes', size)
    media = publish_album(urls, caption) if album else publish(urls[0], caption=caption, alt=alt)
    relay_soft('log', media_id=media, day=today, type=f'{kind}|slot:{slot}', caption=caption, novelty=pick['novelty'])
    relay_soft('telegram', text=f"Posted: {short(caption.split(chr(10))[0], 80)}")
    try:
        story_url, _ = upload(f'{today}-{slot}-story', story)
        publish(story_url, story=True)
    except Exception as e:
        relay_soft('telegram', text='Story failed. The post went out.')
    if now_utc.weekday() == 6 and not any(r['day'] == today for r in history):
        try:
            weekly(history)
        except Exception as e:
            print('weekly summary skipped:', str(e)[:120])
    print('posted', media)


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        try:
            relay('telegram', text=f'Instagram post failed: {short(str(e), 70)} Ask Claude.')
        finally:
            raise
