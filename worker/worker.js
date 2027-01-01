/* Where's My Energy From? relay: contact form to Telegram, anonymous postcode district counts, morning email alerts, the half-hourly rebuild trigger,
   and email from the site's own address (sent only after Max's OK; replies arrive at /mail/in).
   Secrets, set in Cloudflare and never in this file: TELEGRAM_TOKEN, TELEGRAM_CHAT, STATS_KEY, RESEND_KEY (optional), GITHUB_TOKEN (optional).
   Binding: DB (D1 database, see schema.sql). */

const DISTRICT = /^[A-Z]{1,2}\d[A-Z\d]?$/;
const CONTACT_LIMIT = 5; // messages per person per hour

const allowed = (env) => (env.ALLOWED_ORIGINS || '').split(',').map((s) => s.trim()).filter(Boolean);

function cors(request, env) {
  const origin = request.headers.get('Origin') || '';
  if (!allowed(env).includes(origin)) return null;
  return { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Max-Age': '86400', Vary: 'Origin' };
}

const reply = (status, headers, body) => new Response(body == null ? null : JSON.stringify(body), { status, headers: { ...headers, ...(body == null ? {} : { 'Content-Type': 'application/json' }) } });
const today = () => new Date().toISOString().slice(0, 10);

async function telegram(env, text) {
  const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, text: text.slice(0, 4000), disable_web_page_preview: true }),
  });
  return r.ok;
}

/* a problem alert: Telegram it, and leave Claude a copy so the hourly Claude check can try a fix. The copy is a run of
   alerts.yml in the PRIVATE repo, named after the alert, so the text never shows anywhere public. Contact-form messages and
   the numbers report are not alerts and never go this way. A failed copy changes nothing else. */
const ALERT_REPO = 'maxlowson-cmd/wheres-my-energy-data';
async function alert(env, text) {
  const sent = await telegram(env, text);
  if (env.GITHUB_TOKEN) {
    try {
      await fetch(`https://api.github.com/repos/${env.ALERT_REPO || ALERT_REPO}/actions/workflows/alerts.yml/dispatches`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json', 'User-Agent': 'wheres-my-energy-relay', 'Content-Type': 'application/json' },
        body: JSON.stringify({ ref: 'main', inputs: { text: text.replace(/\s+/g, ' ').slice(0, 300) } }),
      });
    } catch (e) { /* the Telegram already went; Claude's hourly check also reads GitHub's own failures */ }
  }
  return sent;
}

async function sha(text) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 32);
}

/* counts a hit against a named limit and says whether it is still allowed; the salted hash means no IP address is stored */
async function underLimit(env, key, windowMs, max) {
  const slot = Math.floor(Date.now() / windowMs);
  const row = await env.DB.prepare('INSERT INTO limits (key, slot, n) VALUES (?1, ?2, 1) ON CONFLICT (key, slot) DO UPDATE SET n = n + 1 RETURNING n').bind(key, slot).first();
  return row.n <= max;
}

/* Automated visits (Max, 1 Jan 2027: one program opened hundreds of station pages and looked like a record day). Two signs, and neither
   stores anything about a visitor: the visit came from a company that rents out servers, which people don't browse from, or one address
   has started more than DIRECT_MAX visits with no source today. Cloudflare, Akamai's and Fastly's own networks are left out because
   Apple's Private Relay uses them, and so are VPN companies: those are people. */
const SERVERS = [['amazon', /\bamazon\b|\baws\b/i], ['google', /^google(?! fiber)/i], ['microsoft', /^microsoft/i], ['meta', /^facebook|^meta platforms/i],
  ['hosting', /\bovh\b|hetzner|digital ?ocean|linode|akamai connected cloud|vultr|choopa|constant company|contabo|leaseweb|scaleway|alibaba|tencent|huawei cloud|oracle|ionos|hostinger|godaddy|\bhosting\b|\bvps\b|\bcolo(cation|crossing)?\b/i]];
const serverOf = (request) => { const org = String((request.cf && request.cf.asOrganization) || ''); return (SERVERS.find(([, sign]) => sign.test(org)) || [null])[0]; };
const DIRECT_MAX = 8, DAY = 86400000;
const whoIs = (request, env) => sha(`${request.headers.get('CF-Connecting-IP') || ''}|${env.STATS_KEY}`);
const repeats = async (env, who) => { const row = await env.DB.prepare('SELECT n FROM limits WHERE key = ?1 AND slot = ?2').bind(`direct:${who}`, Math.floor(Date.now() / DAY)).first(); return !!row && row.n > DIRECT_MAX; };
/* the scrambled addresses are only needed for the limits above, so they go after two days */
const forgetAddresses = (env) => env.DB.batch([['hit:', 3600000], ['direct:', DAY]].map(([key, size]) => env.DB.prepare('DELETE FROM limits WHERE key LIKE ?1 AND slot < ?2').bind(`${key}%`, Math.floor((Date.now() - 2 * DAY) / size))));

async function readJson(request, most = 6000) {
  const text = await request.text();
  if (text.length > most) return null;
  try { const v = JSON.parse(text); return v && typeof v === 'object' ? v : null; } catch (e) { return null; }
}

/* the owner's own test searches, kept out of every search count. The list lives in the private data repo and arrives with
   each dashboard fetch (?skip=), so no postcode is written in this public code. Only the district ever leaves a visitor's
   device, so a full test postcode can't be told apart from a neighbour's: its district is dropped up to the day the list
   first named it, and after that the owner's own devices stay out with ?notme on the site. A district on its own (LL28
   style) is always dropped. */
const CLEAN = (a, b) => `district NOT IN (SELECT value FROM json_each(?${a})) AND NOT EXISTS (SELECT 1 FROM json_each(?${b}) j WHERE j.key = counts.district AND counts.day <= j.value)`;
async function testList(env, skip) {
  await env.DB.prepare('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)').run();
  const row = await env.DB.prepare("SELECT value FROM settings WHERE key = 'test_postcodes'").first();
  const old = row ? JSON.parse(row.value) : { always: [], past: {} };
  if (skip === null || skip === undefined) return old;
  const list = { always: [], past: {} };
  for (const raw of String(skip).split(/[,;\n]+/)) {
    const pc = raw.toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (DISTRICT.test(pc)) { if (!list.always.includes(pc)) list.always.push(pc); continue; }
    const d = pc.slice(0, -3);
    if (pc.length >= 5 && DISTRICT.test(d) && /^\d[A-Z]{2}$/.test(pc.slice(-3))) list.past[d] = old.past[d] || today();
  }
  if (JSON.stringify(list) !== JSON.stringify(old)) await env.DB.prepare("INSERT OR REPLACE INTO settings (key, value) VALUES ('test_postcodes', ?1)").bind(JSON.stringify(list)).run();
  return list;
}
const testArgs = (t) => [JSON.stringify(t.always), JSON.stringify(t.past)];

async function count(request, env, headers) {
  const body = await readJson(request);
  const d = body && typeof body.d === 'string' ? body.d.toUpperCase() : '';
  if (!DISTRICT.test(d)) return reply(400, headers, { error: 'bad district' });
  if ((await testList(env)).always.includes(d)) return reply(204, headers);
  if (serverOf(request) || await repeats(env, await whoIs(request, env))) return reply(204, headers); // an automated visit, not someone looking up their area
  await env.DB.prepare('INSERT INTO counts (day, district, n) VALUES (?1, ?2, 1) ON CONFLICT (day, district) DO UPDATE SET n = n + 1').bind(today(), d).run();
  return reply(204, headers);
}

async function contact(request, env, headers) {
  const body = await readJson(request);
  if (!body) return reply(400, headers, { error: 'bad request' });
  if (body.website) return reply(204, headers); // the hidden field only a bot fills in: look successful, send nothing
  const message = String(body.message || '').trim();
  const from = String(body.reply || '').trim().slice(0, 200);
  if (message.length < 3 || message.length > 2000) return reply(400, headers, { error: 'length' });
  const who = await sha(`${request.headers.get('CF-Connecting-IP') || ''}|${env.STATS_KEY}`);
  if (!await underLimit(env, `contact:${who}`, 3600000, CONTACT_LIMIT)) return reply(429, headers, { error: 'too many' });
  const ok = await telegram(env, `New message from the site\n\n${message}${from ? `\n\nReply to: ${from}` : ''}`);
  return ok ? reply(204, headers) : reply(502, headers, { error: 'not delivered' });
}

async function stats(url, env) {
  if (!env.STATS_KEY || url.searchParams.get('key') !== env.STATS_KEY) return new Response('Not found', { status: 404 });
  const days = Math.min(365, Math.max(1, Number(url.searchParams.get('days')) || 30));
  const since = new Date(Date.now() - days * 86400000).toISOString().slice(0, 10);
  const { results } = await env.DB.prepare(`SELECT district, SUM(n) AS n FROM counts WHERE day >= ?1 AND ${CLEAN(2, 3)} GROUP BY district ORDER BY n DESC`).bind(since, ...testArgs(await testList(env))).all();
  return new Response(JSON.stringify({ since, total: results.reduce((a, r) => a + r.n, 0), districts: results }), { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
}

/* plain daily totals of page opens, where visits came from, and how far through the slides people get; nothing about any one person is kept */
const HIT_STEPS = new Set(['where-it-s-from', 'britain', 'the-world', 'your-scorecard', 'tap-scorebar', 'your-gas', 'the-whole-country', 'across-britain', 'cost-and-next-24-hours', 'your-area-s-history', 'best-times', 'free-alerts', 'could-you-pay-less', 'where-next', 'tap-next-place', 'tap-share-story', 'tap-welcome-back', 'tap-remind', 'tap-challenge', 'challenge-open', 'tap-moment-share', 'tap-install', 'tap-alerts', 'tap-cleanest-time', 'tap-journey', 'tap-next-stop', 'tap-home-league']);
const HIT_SOURCES = new Set(['direct', 'ai', 'google', 'bing', 'instagram', 'facebook', 'search', 'x', 'whatsapp', 'telegram', 'reddit', 'tiktok', 'linkedin', 'other', 'share', 'email', 'calendar', 'app']); // the last four are our own labelled links (pages/hit.js)
// kinds of page (pageKind in pages/hit.js); '-list' is the page that lists them all
const HIT_KINDS = new Set(['home', 'area', 'area-list', 'station', 'station-list', 'future', 'future-list', 'data-centres', 'data-centres-list', 'water', 'water-list', 'about', 'other']);
const HIT_OUT = new Set(['coffee', 'instagram', 'elsewhere']);
const outOk = (d) => { const [from, to, more] = String(d).split('>'); return more === undefined && HIT_KINDS.has(from) && HIT_OUT.has(to); };
// a single page of ours, such as /station/drax-power-station/, so the numbers can say which ones are opened most
const HIT_PAGE = /^\/(area|station|future|data-centres|water)\/[a-z0-9-]{1,90}\/$/;
// how far down a page: from quarter a (already counted) to quarter b
const depthOk = (b) => HIT_KINDS.has(b.d) && Number.isInteger(b.a) && Number.isInteger(b.b) && b.a >= 0 && b.a < b.b && b.b <= 4;
const HIT_SQL = 'INSERT INTO hits (day, name, detail, n) VALUES (?1, ?2, ?3, 1) ON CONFLICT (day, name, detail) DO UPDATE SET n = n + 1';
async function hit(request, env, headers) {
  if (/bot|crawl|spider|slurp|headless|lighthouse|preview/i.test(request.headers.get('User-Agent') || '')) return reply(204, headers);
  const b = await readJson(request);
  if (!b) return reply(400, headers, { error: 'bad request' });
  const valid = b.e === 'view' ? ['home', 'method', 'privacy', 'area', 'station', 'future', 'water'].includes(b.d) : b.e === 'step' ? HIT_STEPS.has(b.d) : b.e === 'search' ? b.d === 'link' || HIT_KINDS.has(b.d) : b.e === 'out' ? outOk(b.d) : b.e === 'depth' ? depthOk(b) : b.e === 'touch' ? HIT_SOURCES.has(b.d) : b.e === 'share' && b.d === 'open';
  if (!valid) return reply(400, headers, { error: 'bad event' });
  const who = await whoIs(request, env);
  if (!await underLimit(env, `hit:${who}`, 3600000, 200)) return reply(204, headers); // stops one person inflating the numbers
  const day = today(), visit = b.e === 'view' && HIT_SOURCES.has(b.s);
  // automated visits get a total of their own and are left out of everything else
  let auto = serverOf(request);
  if (!auto && visit && b.s === 'direct') auto = await underLimit(env, `direct:${who}`, DAY, DIRECT_MAX) ? null : 'repeat';
  else if (!auto && !visit) auto = await repeats(env, who) ? 'repeat' : null;
  if (auto) {
    if (visit) await env.DB.prepare(HIT_SQL).bind(day, 'auto', auto).run();
    else if (b.e === 'touch') await env.DB.prepare(HIT_SQL).bind(day, 'touch', 'auto').run(); // near none if the two signs are right
    return reply(204, headers);
  }
  if (b.e === 'depth') {
    await env.DB.batch(Array.from({ length: b.b - b.a }, (_, i) => env.DB.prepare(HIT_SQL).bind(day, 'depth', `${b.d}>${(b.a + i + 1) * 25}`)));
    return reply(204, headers);
  }
  const writes = [env.DB.prepare(HIT_SQL).bind(day, b.e, b.d)];
  if (visit) writes.push(env.DB.prepare(HIT_SQL).bind(day, 'visit', b.s), env.DB.prepare(HIT_SQL).bind(day, 'hour', new Date().toISOString().slice(11, 13)));
  if (b.e === 'view' && HIT_KINDS.has(b.at)) {
    if (HIT_SOURCES.has(b.s)) writes.push(env.DB.prepare(HIT_SQL).bind(day, 'land', b.at)); // the page a visit began on
    else if (HIT_KINDS.has(b.p)) writes.push(env.DB.prepare(HIT_SQL).bind(day, 'move', `${b.p}>${b.at}`)); // from one page of ours to the next
    if (b.dp === 1 && b.at !== 'home') writes.push(env.DB.prepare(HIT_SQL).bind(day, 'depth', `${b.at}>0`)); // opened: what the quarters are compared with
    if (HIT_PAGE.test(b.pg)) writes.push(env.DB.prepare(HIT_SQL).bind(day, 'open', b.pg));
  }
  await env.DB.batch(writes);
  return reply(204, headers);
}

const IG_GRAPH = 'https://graph.facebook.com/v25.0', IG_ACCOUNT = '17841480414221894';
async function igNumbers(env) {
  if (!env.INSTAGRAM_TOKEN) return null;
  try {
    const get = async (path, fields) => {
      const r = await fetch(`${IG_GRAPH}/${path}?fields=${fields}&limit=100&access_token=${encodeURIComponent(env.INSTAGRAM_TOKEN)}`);
      return r.ok ? r.json() : null;
    };
    const [account, media] = await Promise.all([get(IG_ACCOUNT, 'followers_count,follows_count,media_count'), get(`${IG_ACCOUNT}/media`, 'id,timestamp,permalink,like_count,comments_count')]);
    return account ? { followers: account.followers_count, following: account.follows_count ?? null, posts: account.media_count, media: media ? media.data : [] } : null;
  } catch { return null; }
}
/* The step between Instagram and the site (Max, 1 Jan 2027): accounts reached, profile views and taps on the link in the bio, for each full
   day. Each is kept once read, so only missing days and the last two (Instagram still adds to those) are asked for again. */
const IG_DAY = { reach: 'ig-reach', profile_views: 'ig-profile', website_clicks: 'ig-link' };
async function igDays(env, had) {
  if (!env.INSTAGRAM_TOKEN) return [];
  const midnight = Math.floor(Date.now() / DAY) * DAY, back = Array.from({ length: 30 }, (_, i) => i + 1);
  const wanted = back.map((n) => [n, new Date(midnight - n * DAY).toISOString().slice(0, 10)]).filter(([n, day]) => n <= 2 || !had.has(day));
  const read = await Promise.all(wanted.map(async ([n, day]) => {
    try {
      const r = await fetch(`${IG_GRAPH}/${IG_ACCOUNT}/insights?metric=${Object.keys(IG_DAY)}&period=day&metric_type=total_value&since=${(midnight - n * DAY) / 1000}&until=${(midnight - (n - 1) * DAY) / 1000}&access_token=${encodeURIComponent(env.INSTAGRAM_TOKEN)}`);
      if (!r.ok) return [];
      return ((await r.json()).data || []).filter((m) => IG_DAY[m.name] && m.total_value && Number.isInteger(m.total_value.value)).map((m) => ({ day, name: IG_DAY[m.name], detail: 'instagram', n: m.total_value.value }));
    } catch { return []; }
  }));
  const rows = read.flat();
  if (rows.length) await env.DB.batch(rows.map((h) => env.DB.prepare('INSERT INTO hits (day, name, detail, n) VALUES (?1, ?2, ?3, ?4) ON CONFLICT (day, name, detail) DO UPDATE SET n = ?4').bind(h.day, h.name, h.detail, h.n)));
  return rows;
}
/* Max, 26 Dec 2026: a deep dive on everything said in the comments. Read only: every post with its comments and their replies,
   one Graph call per page of 25 posts thanks to field expansion. */
async function commentHistory(env) {
  if (!env.INSTAGRAM_TOKEN) return { posts: [] };
  const fields = 'id,caption,timestamp,permalink,like_count,comments_count,comments.limit(100){id,text,username,timestamp,like_count,replies.limit(50){id,text,username,timestamp,like_count}}';
  const posts = [];
  let next = `${IG_GRAPH}/${IG_ACCOUNT}/media?fields=${encodeURIComponent(fields)}&limit=25&access_token=${encodeURIComponent(env.INSTAGRAM_TOKEN)}`;
  for (let page = 0; next && page < 16; page++) {
    const r = await fetch(next);
    if (!r.ok) return { posts, error: `Instagram ${r.status}` };
    const d = await r.json();
    for (const m of d.data || []) {
      if (!m.comments_count) continue;
      const all = [...(m.comments?.data || [])];  // the first 100 come with the post; a busy post has more pages (27 Dec 2026)
      for (let more = m.comments?.paging?.next, n = 0; more && n < 10; n++) {
        const r2 = await fetch(more);
        if (!r2.ok) break;
        const d2 = await r2.json();
        all.push(...(d2.data || []));
        more = d2.paging?.next || null;
      }
      posts.push({ id: m.id, when: m.timestamp, caption: String(m.caption || '').split('\n')[0].slice(0, 160), link: m.permalink, likes: m.like_count, count: m.comments_count, comments: all.map((c) => ({ by: c.username, when: c.timestamp, likes: c.like_count, text: c.text, replies: (c.replies?.data || []).map((x) => ({ by: x.username, when: x.timestamp, likes: x.like_count, text: x.text })) })) });
    }
    next = d.paging?.next || null;
  }
  return { posts };
}
const postGroup = (kind) => { const lead = String(kind).split('|')[0]; return lead === 'explainer' ? 'How it works' : lead === 'new-site' ? 'New' : ['on-this-day', 'growth'].includes(lead) ? 'History' : lead === 'fact' ? 'Did you know?' : 'Right now'; };

/* everything the private dashboard shows, as one list of rows */
async function dashboard(url, env) {
  if (!env.STATS_KEY || url.searchParams.get('key') !== env.STATS_KEY) return new Response('Not found', { status: 404 });
  const iso = (back) => new Date(Date.now() - back * 86400000).toISOString().slice(0, 10);
  const since = iso(59), month = iso(29), ig = await igNumbers(env), tests = testArgs(await testList(env, url.searchParams.get('skip')));
  const keep = (name, n) => env.DB.prepare("INSERT INTO hits (day, name, detail, n) VALUES (?1, ?2, 'instagram', ?3) ON CONFLICT (day, name, detail) DO UPDATE SET n = ?3").bind(today(), name, n).run();
  if (ig) await keep('followers', ig.followers);
  if (ig && ig.following !== null) await keep('following', ig.following); // how many accounts we follow: if it stays flat, new followers are people we don't follow
  const all = (sql, ...args) => env.DB.prepare(sql).bind(...args).all().then((r) => r.results);
  const [hits, searches, areas, alerts, posts, ever] = await Promise.all([
    all('SELECT day, name, detail, n FROM hits WHERE day >= ?1', since),
    all(`SELECT day, SUM(n) AS n FROM counts WHERE day >= ?1 AND ${CLEAN(2, 3)} GROUP BY day`, since, ...tests),
    all(`SELECT district, SUM(n) AS n, COUNT(DISTINCT day) AS days, MAX(n) AS peak FROM counts WHERE day >= ?1 AND ${CLEAN(2, 3)} GROUP BY district ORDER BY n DESC LIMIT 3000`, month, ...tests),
    all('SELECT COUNT(*) AS n FROM subscribers WHERE confirmed = 1'),
    all('SELECT media_id, day, type, caption, posted, stats FROM social_posts ORDER BY posted DESC LIMIT 60'),
    all("SELECT COALESCE(SUM(n), 0) AS n FROM hits WHERE name = 'visit'"),
  ]);
  const fresh = await igDays(env, new Set(hits.filter((h) => h.name === 'ig-profile').map((h) => h.day))).catch(() => []);
  const igHits = [...hits.filter((h) => h.name.startsWith('ig-') && !fresh.some((f) => f.day === h.day && f.name === h.name)), ...fresh];
  const counted = hits.filter((h) => h.name === 'view').map((h) => h.day).sort()[0] || null;
  const total = (rows) => rows.reduce((a, h) => a + h.n, 0);
  const grouped = (name) => [...hits.filter((h) => h.name === name && h.day >= month).reduce((m, h) => m.set(h.detail, (m.get(h.detail) || 0) + h.n), new Map())].sort((a, b) => b[1] - a[1]);
  const rows = [];
  for (let back = 59; back >= 0; back--) {
    const day = iso(back), that = hits.filter((h) => h.day === day), live = counted && day >= counted, follow = that.find((h) => h.name === 'followers'), following = that.find((h) => h.name === 'following');
    const searched = searches.find((s) => s.day === day);
    rows.push({ table: 'daily', day, views: live ? total(that.filter((h) => h.name === 'view')) : null, visits: live ? total(that.filter((h) => h.name === 'visit')) : null, searches: searched ? searched.n : 0, followers: follow ? follow.n : null, following: following ? following.n : null });
  }
  // visits by the hour for the last 8 days (UTC), so a jump can be matched to a Reel; and automated visits, kept out of every other row
  hits.filter((h) => h.name === 'hour' && h.day >= iso(7)).sort((a, b) => (a.day + a.detail < b.day + b.detail ? -1 : 1)).forEach((h) => rows.push({ table: 'hour', at: `${h.day}T${h.detail}:00:00Z`, visits: h.n }));
  hits.filter((h) => h.name === 'auto').sort((a, b) => (a.day < b.day ? -1 : 1)).forEach((h) => rows.push({ table: 'auto', day: h.day, sign: h.detail, visits: h.n }));
  grouped('touch').forEach(([source, n]) => rows.push({ table: 'touch', source, visits: n }));
  const igDay = (day, name) => { const h = igHits.find((x) => x.day === day && x.name === name); return h ? h.n : null; };
  [...new Set(igHits.map((h) => h.day))].sort().forEach((day) => { const site = hits.find((h) => h.day === day && h.name === 'visit' && h.detail === 'instagram'); rows.push({ table: 'instagram', day, reach: igDay(day, 'ig-reach'), profile: igDay(day, 'ig-profile'), link: igDay(day, 'ig-link'), visits: counted && day >= counted ? (site ? site.n : 0) : null }); });
  grouped('visit').forEach(([source, n]) => rows.push({ table: 'source', source, visits: n }));
  grouped('view').forEach(([page, n]) => rows.push({ table: 'page', page, views: n }));
  grouped('step').forEach(([step, n]) => rows.push({ table: 'step', step, people: n }));
  // where people go: the page a visit began on, moves between our pages, links that leave the site, and the page an area search came from
  grouped('land').forEach(([page, n]) => rows.push({ table: 'land', page, visits: n }));
  grouped('move').forEach(([d, n]) => { const [from, to] = d.split('>'); rows.push({ table: 'move', from, to, n }); });
  grouped('out').forEach(([d, n]) => { const [from, to] = d.split('>'); rows.push({ table: 'out', from, to, n }); });
  grouped('depth').forEach(([d, n]) => { const [page, percent] = d.split('>'); rows.push({ table: 'depth', page, percent: Number(percent), n }); });
  grouped('open').slice(0, 30).forEach(([path, n]) => rows.push({ table: 'open', path, n }));
  grouped('search').forEach(([from, n]) => rows.push({ table: 'search_from', from, searches: n }));
  // days: how many different days it was searched on; peak: most searches in one day. Nothing says who searched.
  areas.forEach((a) => rows.push({ table: 'area', district: a.district, searches: a.n, days: a.days, peak: a.peak }));
  hits.filter((h) => h.name === 'spend').sort((a, b) => (a.day < b.day ? -1 : 1)).forEach((h) => rows.push({ table: 'spend', day: h.day, kind: h.detail, usd: h.n / 1e6 }));
  const live = new Map(ig ? ig.media.map((m) => [m.id, m]) : []);
  posts.forEach((p) => {
    const now = live.get(p.media_id), saved = p.stats ? JSON.parse(p.stats) : {};
    rows.push({ table: 'post', post: p.media_id, day: p.day, group: postGroup(p.type), likes: now ? now.like_count ?? 0 : saved.likes ?? null, comments: now ? now.comments_count ?? 0 : saved.comments ?? null, reach: saved.reach ?? null, views: saved.views ?? null, shares: saved.shares ?? null, saves: saved.saved ?? null, watch_s: saved.ig_reels_avg_watch_time != null ? Math.round(saved.ig_reels_avg_watch_time / 100) / 10 : null, kind: String(p.type || '').startsWith('reel') ? String(p.type).split('|')[1] || 'reel' : 'picture', topic: (String(p.type || '').match(/\|(?:topic|hook):([^|]+)/) || [])[1] || null, link: now ? now.permalink : null, caption: String(p.caption || '').split('\n')[0].slice(0, 120) });
  });
  rows.push({ table: 'summary', followers: ig ? ig.followers : null, following: ig ? ig.following : null, instagram_posts: ig ? ig.posts : null, alert_signups: alerts[0].n, share_opens: grouped('share').reduce((a, s) => a + s[1], 0), counting_since: counted, visits_all: ever[0].n, taken: new Date().toISOString() });
  return new Response(JSON.stringify(rows), { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
}

/* a Telegram message at each posting time saying what has changed since the last one, so nobody has to go and look. Silent if nothing changed. */
const SOURCE_NAMES = { ai: 'AI assistants', google: 'Google', bing: 'Bing', instagram: 'Instagram', facebook: 'Facebook', search: 'other search engines', x: 'X', whatsapp: 'WhatsApp', telegram: 'Telegram', reddit: 'Reddit', tiktok: 'TikTok', linkedin: 'LinkedIn', other: 'other sites', share: 'shared links', email: 'alert emails', calendar: 'calendar reminders', app: 'home screen icon', direct: 'direct' };
const signed = (n, word) => `${n > 0 ? '+' : ''}${n} ${word}${Math.abs(n) === 1 ? '' : 's'}`;
const tally = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
async function numbersUpdate(env, preview) {
  await env.DB.prepare('CREATE TABLE IF NOT EXISTS report_state (id INTEGER PRIMARY KEY, data TEXT NOT NULL, taken INTEGER NOT NULL)').run();
  const one = (sql, ...args) => env.DB.prepare(sql).bind(...args).first(), tests = testArgs(await testList(env));
  const [ig, { results: hits }, lookups, signups, saved] = await Promise.all([
    igNumbers(env),
    env.DB.prepare("SELECT name, detail, SUM(n) AS n FROM hits WHERE name IN ('visit', 'share') GROUP BY name, detail").all(),
    one(`SELECT COALESCE(SUM(n), 0) AS n FROM counts WHERE ${CLEAN(1, 2)}`, ...tests),
    one('SELECT COUNT(*) AS n FROM subscribers WHERE confirmed = 1'),
    one('SELECT data, taken FROM report_state WHERE id = 1'),
  ]);
  const before = saved ? JSON.parse(saved.data) : { visits: {}, shares: 0, lookups: 0, signups: 0, followers: 0, posts: {} };
  const now = {
    visits: Object.fromEntries(hits.filter((h) => h.name === 'visit').map((h) => [h.detail, h.n])),
    shares: hits.filter((h) => h.name === 'share').reduce((a, h) => a + h.n, 0),
    lookups: lookups.n,
    signups: signups.n,
    followers: ig ? ig.followers : before.followers, // if Instagram can't be read, keep the last figures so nothing is lost or double counted
    posts: ig && ig.media.length ? Object.fromEntries(ig.media.map((m) => [m.id, [m.like_count || 0, m.comments_count || 0]])) : before.posts,
  };
  let likes = 0, comments = 0, top = null;
  for (const [id, [l, c]] of Object.entries(now.posts)) {
    const [oldL, oldC] = before.posts[id] || [0, 0], score = l - oldL + 2 * (c - oldC);
    likes += l - oldL;
    comments += c - oldC;
    if (score > 0 && (!top || score > top.score)) top = { id, score, likes: l - oldL, comments: c - oldC };
  }
  const followers = now.followers - before.followers, lookupsNew = Math.max(0, now.lookups - before.lookups), signupsNew = now.signups - before.signups, sharesNew = now.shares - before.shares;
  const came = Object.keys(now.visits).map((s) => [s, now.visits[s] - (before.visits[s] || 0)]).filter((x) => x[1] > 0).sort((a, b) => b[1] - a[1]);
  const visits = came.reduce((a, x) => a + x[1], 0);
  if (ig && !followers && !likes && !comments && !visits && !lookupsNew && !signupsNew && !sharesNew) return '';

  // one line for a phone notification: what changed since the last update
  const parts = [
    followers ? `${signed(followers, 'follower')} (${now.followers})` : '',
    likes ? signed(likes, 'like') : '',
    comments ? signed(comments, 'comment') : '',
    visits ? tally(visits, 'visit') : '',
    lookupsNew ? tally(lookupsNew, 'lookup') : '',
    signupsNew ? signed(signupsNew, 'sign-up') : '',
    ig ? '' : 'Instagram not read',
  ].filter(Boolean);
  if (!parts.length) return '';  // only share-menu opens changed: not worth a notification
  const lines = [parts.join(', ') + '.'];
  const text = lines.join('\n').trim();
  if (preview) return text;
  if (await telegram(env, text)) await env.DB.prepare('INSERT OR REPLACE INTO report_state (id, data, taken) VALUES (1, ?1, ?2)').bind(JSON.stringify(now), Date.now()).run();
  return text;
}

/* the Instagram agent's small store: images it hands to Instagram, and how each post did */
const IMAGE_ID = /^[a-z0-9-]{4,40}$/;
async function socialImage(request, url, env) {
  if (request.headers.get('X-Key') !== env.SOCIAL_KEY || !env.SOCIAL_KEY) return new Response('Not found', { status: 404 });
  const id = url.searchParams.get('id') || '';
  if (!IMAGE_ID.test(id)) return new Response('bad id', { status: 400 });
  const data = await request.arrayBuffer();
  if (data.byteLength > 1900000) return new Response('too big', { status: 413 });
  await env.DB.prepare('DELETE FROM social_images WHERE created < ?1').bind(Date.now() - 3 * 86400000).run();
  await env.DB.prepare('INSERT INTO social_images (id, data, created) VALUES (?1, ?2, ?3) ON CONFLICT (id) DO UPDATE SET data = ?2, created = ?3').bind(id, data, Date.now()).run();
  return new Response(JSON.stringify({ ok: true }), { headers: { 'Content-Type': 'application/json' } });
}

async function socialServe(url, env) {
  const id = url.pathname.slice('/social/img/'.length).replace(/\.jpg$/, '');
  if (!IMAGE_ID.test(id)) return new Response('Not found', { status: 404 });
  const row = await env.DB.prepare('SELECT data FROM social_images WHERE id = ?1').bind(id).first();
  if (!row) return new Response('Not found', { status: 404 });
  return new Response(new Uint8Array(row.data), { headers: { 'Content-Type': 'image/jpeg', 'Cache-Control': 'public, max-age=3600' } });
}

/* a Reel's video, stored in pieces (name-v00, name-v01 ...) because one database row holds under 2 MB; Instagram fetches it from here.
   Sent a piece at a time, and only the pieces a range asks for: reading a whole 18 MB deep dive at once ran the relay out of
   memory (27 Dec 2026, error 1101 on most fetches), while a 12 MB one still fitted. */
async function socialVideo(request, url, env, ctx) {
  const id = url.pathname.slice('/social/vid/'.length).replace(/\.mp4$/, '');
  if (!IMAGE_ID.test(id)) return new Response('Not found', { status: 404 });
  const { results } = await env.DB.prepare('SELECT id, length(data) AS n FROM social_images WHERE id >= ?1 AND id < ?2 ORDER BY id').bind(`${id}-v00`, `${id}-v~`).all();
  if (!results.length) return new Response('Not found', { status: 404 });
  const size = results.reduce((a, r) => a + (Number(r.n) || 0), 0);
  const head = { 'Content-Type': 'video/mp4', 'Accept-Ranges': 'bytes', 'Cache-Control': 'public, max-age=3600' };
  let start = 0, end = size - 1, status = 200;
  const range = /bytes=(\d*)-(\d*)/.exec(request.headers.get('Range') || '');
  if (range && (range[1] || range[2])) {
    start = range[1] ? Number(range[1]) : Math.max(0, size - Number(range[2]));
    end = range[1] && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
    if (start >= size || start > end) return new Response(null, { status: 416, headers: { 'Content-Range': `bytes */${size}` } });
    status = 206;
    head['Content-Range'] = `bytes ${start}-${end}/${size}`;
  }
  if (request.method === 'HEAD') return new Response(null, { status, headers: { ...head, 'Content-Length': String(end - start + 1) } });
  const { readable, writable } = new FixedLengthStream(end - start + 1);  // the length goes out up front, as before
  const send = async () => {
    const out = writable.getWriter();
    try {
      let at = 0;
      for (const r of results) {
        const from = at;
        at += Number(r.n) || 0;
        if (at <= start || from > end) continue;
        const row = await env.DB.prepare('SELECT data FROM social_images WHERE id = ?1').bind(r.id).first();
        await out.write(new Uint8Array(row.data).subarray(Math.max(0, start - from), Math.min(at, end + 1) - from));
      }
      await out.close();
    } catch (e) {
      await out.abort(e).catch(() => {});
    }
  };
  if (ctx) ctx.waitUntil(send()); else send();
  return new Response(readable, { status, headers: head });
}

/* Reels wait for the owner: the video goes to Telegram with a Post it button, and only an approval starts the Instagram post */
const REEL_HOURS = 12;  // "right now" figures go stale, so an approval only counts for this long
const reelKey = async (id, env) => (await sha(`reel|${id}|${env.SOCIAL_KEY}`)).slice(0, 24);
async function reelMeta(env, id) {
  const row = await env.DB.prepare('SELECT data FROM social_images WHERE id = ?1').bind(`${id}-meta`).first();
  return row ? JSON.parse(new TextDecoder().decode(new Uint8Array(row.data))) : null;
}
async function reelReady(env, b) {
  const id = String(b.name || '');
  if (!IMAGE_ID.test(id)) return false;
  const meta = { caption: String(b.caption || ''), thumb: Number(b.thumb) || 0, format: String(b.format || 'two').slice(0, 12), made: Date.now() };
  await env.DB.prepare('INSERT INTO social_images (id, data, created) VALUES (?1, ?2, ?3) ON CONFLICT (id) DO UPDATE SET data = ?2, created = ?3')
    .bind(`${id}-meta`, new TextEncoder().encode(JSON.stringify(meta)), Date.now()).run();
  const approve = `${RELAY_URL}/social/approve?id=${id}&k=${await reelKey(id, env)}`, video = `${RELAY_URL}/social/vid/${id}.mp4`;
  const buttons = { inline_keyboard: [[{ text: 'Post it', url: approve }]] };
  const sent = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendVideo`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, video, caption: 'Reel ready. Watch it, then tap Post it.', supports_streaming: true, reply_markup: buttons }),
  });
  if (sent.ok) return true;
  const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, {  // the video didn't go through: send the link instead
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, text: `Reel ready: ${video}`, reply_markup: buttons }),
  });
  return r.ok;
}
/* opening the link only shows a button, so a link checker can't post anything */
async function reelApprove(request, url, env) {
  const id = url.searchParams.get('id') || '', k = url.searchParams.get('k') || '';
  if (!IMAGE_ID.test(id) || k !== await reelKey(id, env)) return alertPage('That link is not right', 'Ask Claude for a new one.');
  const meta = await reelMeta(env, id);
  if (!meta) return alertPage('That Reel has gone', 'Videos are kept for three days.');
  if (Date.now() - meta.made > REEL_HOURS * 3600000) return alertPage('Too late for this one', `Its figures are over ${REEL_HOURS} hours old, so it won't be posted.`);
  const done = await env.DB.prepare('SELECT id FROM social_images WHERE id = ?1').bind(`${id}-done`).first();
  if (done) return alertPage('Already posted', 'This Reel has gone to Instagram.');
  if (request.method === 'GET') return alertPage('Post this Reel to Instagram?', meta.caption.split('\n')[0], 'Yes, post it');
  await env.DB.prepare('INSERT INTO social_images (id, data, created) VALUES (?1, ?2, ?3)').bind(`${id}-done`, new Uint8Array([1]), Date.now()).run();
  if (!await rebuild(env, 'social.yml', { dry_run: '0', publish_reel: id })) {  // GitHub didn't take it: free the button rather than claim it's posting
    await env.DB.prepare('DELETE FROM social_images WHERE id = ?1').bind(`${id}-done`).run();
    return alertPage("Couldn't start the post", 'GitHub did not answer. Tap Post it again in a minute.');
  }
  return alertPage('Posting now', "You'll get a Telegram when it's live on Instagram.");
}

/* Instagram comment replies wait for the owner too: the draft goes to Telegram with a Reply button (social/comments.py) */
const COMMENT_ID = /^[0-9]{6,30}$/;
const commentKey = async (id, env) => (await sha(`comment|${id}|${env.SOCIAL_KEY}`)).slice(0, 24);
async function commentMeta(env, id) {
  const row = await env.DB.prepare('SELECT data FROM social_images WHERE id = ?1').bind(`c${id}-meta`).first();
  return row ? JSON.parse(new TextDecoder().decode(new Uint8Array(row.data))) : null;
}
async function commentReady(env, b) {
  const id = String(b.id || '');
  if (!COMMENT_ID.test(id)) return false;
  const old = await commentMeta(env, id);
  if (old?.tg) await draftGone(env, old);  // a redraft replaces an old Telegram draft, so only the review page shows it
  const meta = {
    user: String(b.user || '').slice(0, 40), comment: String(b.comment || '').slice(0, 2200), reply: String(b.reply || '').slice(0, 1000),
    failed: !!b.failed, kind: String(b.kind || (b.skip ? 'skipped' : 'waiting')).slice(0, 12), made: Date.now(),
    likes: Number(b.likes) || 0,
    caption: String(b.caption || '').slice(0, 2200), posted: String(b.posted || '').slice(0, 10), when: String(b.when || '').slice(0, 19),  // for the drafter
    post: String(b.post || '').slice(0, 160), link: /^https:\/\/www\.instagram\.com\//.test(String(b.link || '')) ? String(b.link) : '',
    thread: Array.isArray(b.thread) ? b.thread.slice(-12).map((t) => ({ by: String(t.by || '').slice(0, 40), text: String(t.text || '').slice(0, 2200) })) : [],
  };
  await env.DB.prepare('INSERT INTO social_images (id, data, created) VALUES (?1, ?2, ?3) ON CONFLICT (id) DO UPDATE SET data = ?2, created = ?3')
    .bind(`c${id}-meta`, new TextEncoder().encode(JSON.stringify(meta)), Date.now()).run();
  return true;
}
/* Comments waiting for the scheduled Claude task: new ones, ones the owner wants redone, and drafts written under older rules */
async function commentQueue(env, rules) {
  return (await allComments(env)).filter((m) => !m.done && (m.kind === 'queued' || (m.kind === 'waiting' && (m.redo || (m.rules || '') !== rules))))
    .sort((x, y) => (y.redo ? 1 : 0) - (x.redo ? 1 : 0) || (y.likes || 0) - (x.likes || 0) || y.made - x.made);
}
/* Max, 27 Dec 2026: a comment that says we're wrong is checked again from scratch before any reply. The drafter says what it found
   (verdict) and how (check, with its sources) for the review page, and drafts no reply when it can't be sure ('unsure'). */
const VERDICTS = ['right', 'wrong', 'partly', 'unsure'];
const VERDICT = { right: 'Checked: we were right', partly: 'Checked: they have a point', wrong: 'Checked: we got it wrong, so fix the post too', unsure: 'Couldn\'t confirm either way, so no draft yet: your call' };
/* A finished draft. It is dropped if the owner has dealt with the comment meanwhile. Returns whether it is new to the owner. */
async function commentDraft(env, b) {
  const id = String(b.id || ''), meta = COMMENT_ID.test(id) ? await commentMeta(env, id) : null, verdict = VERDICTS.includes(b.verdict) ? b.verdict : '';
  const reply = verdict === 'unsure' ? '' : String(b.reply || '').trim().slice(0, 1000);
  if (!meta || !['queued', 'waiting'].includes(meta.kind) || (!reply && b.skip !== true && verdict !== 'unsure')) return { saved: false };
  if (await env.DB.prepare('SELECT id FROM social_images WHERE id = ?1').bind(`c${id}-done`).first()) return { saved: false };
  const next = { ...meta, reply, priority: verdict ? 1 : [1, 2, 3].includes(b.priority) ? b.priority : null, verdict, check: verdict ? String(b.check || '').slice(0, 900) : '',
    kind: b.skip === true && !verdict ? 'skipped' : 'waiting', rules: String(b.rules || '').slice(0, 12), made: Date.now(), note: '', redo: false };
  await env.DB.prepare('UPDATE social_images SET data = ?2, created = ?3 WHERE id = ?1').bind(`c${id}-meta`, new TextEncoder().encode(JSON.stringify(next)), Date.now()).run();
  return { saved: true, fresh: meta.kind === 'queued' && b.skip !== true };
}
/* Max, 26 Dec 2026: the review page in priority levels. The drafter rates each comment; without a rating, a rough guess. */
const PRIORITY = { 1: 'Reply first', 2: 'Worth a reply', 3: 'Low priority' };
function priorityOf(m) {
  if ([1, 2, 3].includes(m.priority)) return m.priority;
  const text = String(m.comment || ''), words = text.split(/\s+/).filter((w) => /[a-z0-9]/i.test(w)).length;
  if ((m.likes || 0) >= 3 || text.includes('?') || (m.thread || []).some((t) => t.by === 'wheresmyenergyfrom')) return 1;
  return words <= 4 ? 3 : 2;
}
const saveCommentMeta = (env, id, meta) => env.DB.prepare('UPDATE social_images SET data = ?2 WHERE id = ?1').bind(`c${id}-meta`, new TextEncoder().encode(JSON.stringify(meta))).run();

/* The review page: every waiting draft with its whole comment thread. The owner ticks, crosses, edits, or asks for a new draft.
   Telegram gets one message per batch with a Review button, not one per comment (Max, 23 Dec 2026: per-comment was overload). */
const reviewKey = async (env) => (await sha(`review|${env.SOCIAL_KEY}`)).slice(0, 24);
const REVIEW_SETTING = 'comment_digest_tg';
/* every comment the relay holds (the last 3 days of drafting), with whether its done marker is set */
async function allComments(env) {
  const since = Date.now() - 3 * 86400000;
  const [metas, done] = await Promise.all([
    env.DB.prepare("SELECT id, data FROM social_images WHERE id LIKE 'c%-meta' AND created >= ?1").bind(since).all(),
    env.DB.prepare("SELECT id FROM social_images WHERE id LIKE 'c%-done'").all(),
  ]);
  const gone = new Set(done.results.map((r) => r.id.slice(1, -5)));
  return metas.results.map((r) => { const id = r.id.slice(1, -5); return { id, done: gone.has(id), ...JSON.parse(new TextDecoder().decode(new Uint8Array(r.data))) }; });
}
const pick = (all, kind) => all.filter((m) => m.kind === kind && (m.reply || m.verdict === 'unsure' || kind === 'answered') && !m.done)
  .sort((x, y) => (y.likes || 0) - (x.likes || 0) || y.made - x.made);
/* Max, 27 Dec 2026: "we learn as we progress". Every choice on the review page is kept for good in comment_log (the drafts
   themselves go after 3 days): what Claude drafted next to what went out, skips (not this reply, or no reply needed) and notes.
   Each drafting round reads the latest as examples. */
const LOG_TABLE = 'CREATE TABLE IF NOT EXISTS comment_log (id TEXT NOT NULL, at INTEGER NOT NULL, act TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (id, at))';
async function logDecision(env, id, act, meta, extra = {}) {
  await env.DB.prepare(LOG_TABLE).run();
  const data = { user: meta.user, comment: String(meta.comment || '').slice(0, 600), post: meta.post || '', link: meta.link || '', likes: meta.likes || 0,
    thread: (meta.thread || []).slice(-3), drafted: meta.drafted || meta.reply || '', rules: meta.rules || '', priority: meta.priority || null,
    verdict: meta.verdict || '', check: String(meta.check || '').slice(0, 400), ...extra };
  await env.DB.prepare('INSERT OR REPLACE INTO comment_log (id, at, act, data) VALUES (?1, ?2, ?3, ?4)').bind(id, Date.now(), act, JSON.stringify(data)).run();
}
async function commentLog(env, since = 0, limit = 500) {
  await env.DB.prepare(LOG_TABLE).run();
  const { results } = await env.DB.prepare('SELECT id, at, act, data FROM comment_log WHERE at >= ?1 ORDER BY at DESC LIMIT ?2').bind(since, limit).all();
  return results.map((r) => ({ id: r.id, at: r.at, act: r.act, ...JSON.parse(r.data) }));
}
/* The owner's latest choices, for the drafter: replies posted untouched, edits, skips, notes, and drafts still on the page a day
   after the owner last dealt with others (Max: if he hasn't posted one, he has most likely read it and it wasn't right). */
async function commentLessons(env) {
  const log = await commentLog(env, Date.now() - 30 * 86400000, 400), take = (f, n) => log.filter(f).slice(0, n);
  const last = log.length ? log[0].at : 0;
  const left = last ? (await allComments(env)).filter((m) => m.kind === 'waiting' && m.reply && !m.done && !m.redo && m.made < last - 3600000 && m.made < Date.now() - 86400000)
    .sort((x, y) => x.made - y.made).slice(0, 8).map((m) => ({ id: m.id, user: m.user, comment: String(m.comment || '').slice(0, 600), drafted: m.reply })) : [];
  return {
    untouched: take((r) => r.act === 'posted' && r.posted === r.drafted, 8),
    edited: take((r) => r.act === 'posted' && r.posted !== r.drafted, 12),
    wrong: take((r) => r.act === 'wrong', 8),
    noreply: take((r) => r.act === 'noreply', 12),
    notes: take((r) => r.act === 'note' && r.note, 8),
    left,
  };
}
/* the counter at the top of the review page (Max, 23 Dec 2026) */
function commentCounts(all) {
  const n = { queued: 0, review: 0, posting: 0, replied: 0, skipped: 0, answered: 0, ignored: 0, disputes: 0 };
  for (const m of all) {
    if (m.kind === 'queued') n.queued++;
    else if (m.kind === 'waiting' && (m.reply || m.verdict === 'unsure')) { n[m.done ? 'posting' : 'review']++; if (m.verdict && !m.done) n.disputes++; }
    else if (m.kind === 'approved') n.replied++;
    else if (m.kind === 'dismissed' || (m.kind === 'skipped' && (m.reply || m.done))) n.skipped++;  // before 24 Dec the owner's skips were also stored as 'skipped'; Claude's own spam skips have no draft and no done marker
    else if (m.kind === 'answered' && !m.done) n.answered++;
    else if (m.kind === 'skipped') n.ignored++;  // spam or bots Claude left alone
  }
  return n;
}
async function commentDigest(env, morning = false) {
  await env.DB.prepare('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)').run();
  const c = commentCounts(await allComments(env)), n = c.review;
  const before = await env.DB.prepare('SELECT value FROM settings WHERE key = ?1').bind(REVIEW_SETTING).first();
  if (before) await draftGone(env, { tg: Number(before.value), user: 'Reviewed' });  // the older digest goes, so the newest is the only one
  if (!n && !morning) { await env.DB.prepare('DELETE FROM settings WHERE key = ?1').bind(REVIEW_SETTING).run(); return true; }
  const text = `💬 ${morning ? 'Morning: ' : ''}${n} to review${c.disputes ? ` (${c.disputes} ${c.disputes === 1 ? 'says' : 'say'} we're wrong)` : ''} · ${c.replied} replied · ${c.skipped} skipped${c.queued ? ` · ${c.queued} waiting for a draft` : ''}`;
  const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, text, reply_markup: { inline_keyboard: [[{ text: 'Review', url: `${RELAY_URL}/social/review?k=${await reviewKey(env)}` }]] } }),
  });
  const tg = r.ok ? (await r.json().catch(() => ({})))?.result?.message_id : 0;
  if (tg) await env.DB.prepare('INSERT OR REPLACE INTO settings (key, value) VALUES (?1, ?2)').bind(REVIEW_SETTING, String(tg)).run();
  return r.ok;
}
/* Max, 1 Jan 2027: "can you automatically like helpful comments as well?" social/comments.py sends every recent comment and reply
   on our posts (like_seen), other people's replies in a thread included. The drafter decides each one once: a like_only ITEM for
   the ones we won't reply to (like_queue), or "like" on a reply draft. The next comments.yml run likes the chosen ones (like_todo),
   at most LIKE_RUN a run and LIKE_DAY a day. Liking needs the instagram_manage_engagement permission on the key: until it has it,
   Instagram refuses, liking waits a day with no message (like_done), and the review page says so. A like not sent within
   LIKE_LATE of the choice is dropped rather than sent late. Every decision is kept for good, so nothing is offered twice. */
const LIKE_TABLE = 'CREATE TABLE IF NOT EXISTS comment_likes (id TEXT PRIMARY KEY, at INTEGER NOT NULL, state TEXT NOT NULL, data TEXT NOT NULL)';
const SETTINGS_TABLE = 'CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)';
const LIKE_DAY = 20, LIKE_RUN = 5, LIKE_LATE = 3 * 86400000, LIKE_PAUSE = 'likes_paused';
const likeData = (x) => ({ user: String(x.user || '').slice(0, 40), text: String(x.text || '').slice(0, 600), post: String(x.post || '').slice(0, 160),
  link: /^https:\/\/www\.instagram\.com\//.test(String(x.link || '')) ? String(x.link) : '', when: String(x.when || '').slice(0, 19),
  thread: Array.isArray(x.thread) ? x.thread.slice(-3).map((t) => ({ by: String(t?.by || '').slice(0, 40), text: String(t?.text || '').slice(0, 300) })) : [] });
async function likeSeen(env, items) {
  await env.DB.prepare(LIKE_TABLE).run();
  const got = (Array.isArray(items) ? items : []).filter((x) => x && COMMENT_ID.test(String(x.id || ''))).slice(0, 100);
  if (!got.length) return { added: 0 };
  const { results } = await env.DB.prepare('SELECT id FROM comment_likes WHERE id IN (SELECT value FROM json_each(?1))').bind(JSON.stringify(got.map((x) => String(x.id)))).all();
  const known = new Set(results.map((r) => r.id)), now = Date.now();
  let added = 0;
  for (const x of got) {
    if (known.has(String(x.id))) continue;
    known.add(String(x.id));
    await env.DB.prepare("INSERT OR IGNORE INTO comment_likes (id, at, state, data) VALUES (?1, ?2, 'new', ?3)").bind(String(x.id), now, JSON.stringify(likeData(x))).run();
    added++;
  }
  return { added };
}
/* comments for the drafter to like or leave: undecided, seen in the last two days, and not waiting for a reply (those are decided
   with their draft) */
async function likeQueue(env) {
  await env.DB.prepare(LIKE_TABLE).run();
  const [{ results }, all] = await Promise.all([
    env.DB.prepare("SELECT id, data FROM comment_likes WHERE state = 'new' AND at >= ?1 ORDER BY at DESC LIMIT 300").bind(Date.now() - 2 * 86400000).all(),
    allComments(env)]);
  const drafting = new Set(all.map((m) => m.id));
  return results.filter((r) => !drafting.has(r.id)).slice(0, 30).map((r) => ({ id: r.id, ...JSON.parse(r.data) }));
}
async function likeDecide(env, b) {
  const id = String(b.id || '');
  if (!COMMENT_ID.test(id)) return { saved: false };
  await env.DB.prepare(LIKE_TABLE).run();
  const [row, meta] = await Promise.all([env.DB.prepare('SELECT state, data FROM comment_likes WHERE id = ?1').bind(id).first(), commentMeta(env, id)]);
  if (row && row.state !== 'new') return { saved: false, state: row.state };  // each comment is decided once
  const data = row ? JSON.parse(row.data) : meta ? likeData({ user: meta.user, text: meta.comment, post: meta.post, link: meta.link, when: meta.when }) : null;
  if (!data) return { saved: false };
  const state = b.like === true && !meta?.verdict ? 'like' : 'no';  // never a like on a comment that says we're wrong
  await env.DB.prepare('INSERT OR REPLACE INTO comment_likes (id, at, state, data) VALUES (?1, ?2, ?3, ?4)').bind(id, Date.now(), state, JSON.stringify(data)).run();
  return { saved: true, state };
}
async function likePause(env) {
  await env.DB.prepare(SETTINGS_TABLE).run();
  const row = await env.DB.prepare('SELECT value FROM settings WHERE key = ?1').bind(LIKE_PAUSE).first();
  try { return row ? JSON.parse(row.value) : null; } catch (e) { return null; }
}
/* the likes for this run: oldest choice first, none while Instagram is refusing, and none past the day's limit */
async function likeTodo(env) {
  await env.DB.prepare(LIKE_TABLE).run();
  const now = Date.now(), pause = await likePause(env);
  if (pause && Number(pause.until) > now) return { ids: [], paused: true };
  await env.DB.prepare("UPDATE comment_likes SET state = 'late' WHERE state = 'like' AND at < ?1").bind(now - LIKE_LATE).run();
  const done = (await env.DB.prepare("SELECT COUNT(*) AS n FROM comment_likes WHERE state = 'liked' AND at >= ?1").bind(now - 86400000).first())?.n || 0;
  const room = Math.min(LIKE_RUN, LIKE_DAY - done);
  if (room <= 0) return { ids: [] };
  const { results } = await env.DB.prepare("SELECT id FROM comment_likes WHERE state = 'like' ORDER BY at LIMIT ?1").bind(room).all();
  return { ids: results.map((r) => r.id) };
}
async function likeDone(env, b) {
  const id = String(b.id || '');
  if (b.blocked === true) {  // the key can't like (yet): try again in a day, quietly
    await env.DB.prepare(SETTINGS_TABLE).run();
    await env.DB.prepare('INSERT OR REPLACE INTO settings (key, value) VALUES (?1, ?2)').bind(LIKE_PAUSE, JSON.stringify({ until: Date.now() + 86400000, why: String(b.error || '').slice(0, 200) })).run();
    return;
  }
  if (!COMMENT_ID.test(id)) return;
  await env.DB.prepare(LIKE_TABLE).run();
  const row = await env.DB.prepare('SELECT data FROM comment_likes WHERE id = ?1').bind(id).first();
  if (!row) return;
  const data = JSON.parse(row.data);
  if (b.ok !== true) data.error = String(b.error || '').slice(0, 200);
  await env.DB.prepare('UPDATE comment_likes SET state = ?2, at = ?3, data = ?4 WHERE id = ?1').bind(id, b.ok === true ? 'liked' : 'failed', Date.now(), JSON.stringify(data)).run();
  if (b.ok === true) { await env.DB.prepare(SETTINGS_TABLE).run(); await env.DB.prepare('DELETE FROM settings WHERE key = ?1').bind(LIKE_PAUSE).run(); }  // liking works, so any refusal is over
}
/* for the review page: what we liked in the last 3 days, and whether Instagram is refusing likes */
async function likesLately(env) {
  try {
    await env.DB.prepare(LIKE_TABLE).run();
    const [{ results }, pause] = await Promise.all([
      env.DB.prepare("SELECT id, data FROM comment_likes WHERE state = 'liked' AND at >= ?1 ORDER BY at DESC LIMIT 60").bind(Date.now() - 3 * 86400000).all(),
      likePause(env)]);
    return { liked: results.map((r) => ({ id: r.id, ...JSON.parse(r.data) })), refused: !!pause };
  } catch (e) { return { liked: [], refused: false }; }
}
async function reviewPage(url, env) {
  const k = url.searchParams.get('k') || '';
  if (k !== await reviewKey(env)) return alertPage('That link is not right', 'Use the Review button in the newest Telegram.');
  const [all, likes] = await Promise.all([allComments(env), likesLately(env)]), list = pick(all, 'waiting'), answered = pick(all, 'answered'), n = commentCounts(all);
  const stat = (v, label) => `<div class="st"><b>${v}</b>${label}</div>`;
  const liked = likes.liked.length ? ` · Claude liked ${likes.liked.length}` : '', held = likes.refused ? ' · likes wait for Instagram\'s OK' : '';
  const counter = `<div class="stats">${stat(n.review, 'to review')}${n.queued ? stat(n.queued, 'no draft yet') : ''}${stat(n.replied, 'replied')}${n.posting ? stat(n.posting, 'posting') : ''}${stat(n.skipped, 'skipped')}${stat(n.answered, 'answered')}</div><div class="since">Last 3 days${n.ignored ? ` · Claude left ${n.ignored} alone` : ''}${liked}${held}</div>`;
  const bubble = (t, mine) => `<div class="b${mine ? ' me' : ''}"><b>${escapeHtml(t.by)}</b> ${escapeHtml(t.text)}</div>`;
  const card = (m) => `<section data-id="${m.id}">
<div class="post">${escapeHtml(m.post || 'Instagram post')}${m.link ? ` · <a href="${escapeHtml(m.link)}">open</a>` : ''}${m.likes ? ` · ♥ ${m.likes}` : ''}</div>
${(m.thread && m.thread.length ? m.thread : [{ by: m.user, text: m.comment }]).map((t) => bubble(t, t.by === 'wheresmyenergyfrom')).join('')}
${m.thread && m.thread.length ? bubble({ by: m.user, text: m.comment }, false) : ''}
${m.verdict ? `<div class="chk ${m.verdict}"><b>${VERDICT[m.verdict]}</b>${m.check ? `<br>${linkify(escapeHtml(m.check))}` : ''}</div>` : ''}
<label class="l">Your reply</label><textarea rows="4">${escapeHtml(m.reply)}</textarea>
<div class="row"><button class="ok" data-act="post">✓ Post</button><button class="no" data-act="skip">✗ Not right</button><button class="nr" data-act="noreply">No reply</button></div>
<div class="row"><input class="note" placeholder="How should Claude change it?"><button class="re" data-act="redraft">↻ New draft</button></div>
<div class="msg">${m.redo ? 'A new draft is coming at the next round.' : ''}</div></section>`;
  const disputes = list.filter((m) => m.verdict), rest = list.filter((m) => !m.verdict);  // the ones that say we're wrong come first
  const cards = (disputes.length ? `<h2 class="pri p1">Says we're wrong (${disputes.length})</h2>${disputes.map(card).join('')}` : '') + [1, 2, 3].map((p) => { const these = rest.filter((m) => priorityOf(m) === p); return these.length ? `<h2 class="pri p${p}">${PRIORITY[p]} (${these.length})</h2>${these.map(card).join('')}` : ''; }).join('');
  const likedList = likes.liked.map((m) => `<div class="b"><b>${escapeHtml(m.user)}</b> ${escapeHtml(m.text)}${m.link ? ` · <a href="${escapeHtml(m.link)}">open</a>` : ''}</div>`).join('');
  const done = answered.map((m) => `<section class="done">
<div class="post">${escapeHtml(m.post || 'Instagram post')}${m.link ? ` · <a href="${escapeHtml(m.link)}">open</a>` : ''} · you had the last word</div>
${(m.thread || []).map((t) => bubble(t, t.by === 'wheresmyenergyfrom')).join('')}</section>`).join('');
  const html = `<!doctype html><html lang="en-GB"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Comments to review</title>
<style>body{margin:0;background:#dfeae6;font-family:${FONT};color:#10302a}main{max-width:560px;margin:0 auto;padding:16px 12px 60px}
h1{font-size:22px;margin:4px 0 14px;display:flex;justify-content:space-between;align-items:center}
section{background:#fff;border-radius:16px;padding:16px;margin:0 0 14px}.post{font-size:13px;color:#4c6a62;margin-bottom:10px}.post a{color:#06704b}
.b{background:#eef4f1;border-radius:12px;padding:9px 11px;margin:6px 0;font-size:15px;line-height:1.4;white-space:pre-wrap}.b.me{background:#dff3ea;margin-left:24px}
.l{display:block;font-size:13px;font-weight:700;color:#06704b;margin:12px 0 4px}textarea,input.note{width:100%;box-sizing:border-box;font:inherit;font-size:16px;border:1px solid #b9cdc5;border-radius:10px;padding:9px}
.row{display:flex;gap:8px;margin-top:8px}.row input{flex:1}
button{font:inherit;font-size:16px;font-weight:700;border:0;border-radius:999px;padding:11px 16px;cursor:pointer}.ok{background:#06704b;color:#fff;flex:1}.no{background:#f3d9d4;color:#7a2416;flex:1}.nr{background:#e5eeea;color:#10302a;flex:1}.row button{padding:11px 8px;white-space:nowrap}.re,.top{background:#e5eeea;color:#10302a}
.stats{display:flex;gap:6px;margin:0 0 4px}.st{flex:1;min-width:0;background:#fff;border-radius:12px;padding:7px 4px;font-size:11px;line-height:1.2;color:#4c6a62;text-align:center}.st b{display:block;font-size:20px;color:#10302a}.pri{font-size:16px;margin:22px 4px 10px}.pri.p1{color:#b4441f}.pri.p2{color:#10302a}.pri.p3{color:#4c6a62}
.since{font-size:12px;color:#4c6a62;margin:0 4px 14px}
.chk{background:#eef4f1;border-radius:12px;padding:9px 11px;margin:10px 0 0;font-size:14px;line-height:1.45;overflow-wrap:anywhere}.chk.wrong{background:#fde7e1}.chk.unsure{background:#fff3d6}.chk a{color:#06704b}
.msg{font-size:14px;color:#06704b;margin-top:8px}section.done{opacity:.45}
details.liked{background:#fff;border-radius:16px;padding:12px 16px;margin:26px 0 14px}details.liked summary{font-size:15px;font-weight:700;color:#4c6a62;cursor:pointer}details.liked a{color:#06704b}</style>
<body><main><h1><span>Comments</span><button class="top" onclick="location.reload()">↻ Refresh</button></h1>${counter}
${cards || '<section>Nothing waiting. Claude drafts replies at about 7am, noon, 5pm and 9pm.</section>'}
${done ? `<h2 style="font-size:16px;color:#4c6a62;margin:26px 4px 10px">Answered, nobody has replied since (${answered.length})</h2>${done}` : ''}
${likedList ? `<details class="liked"><summary>Comments Claude liked (${likes.liked.length})</summary>${likedList}</details>` : ''}</main>
<script>document.querySelectorAll('section[data-id] button').forEach((b)=>b.onclick=async()=>{const s=b.closest('section'),m=s.querySelector('.msg'),act=b.dataset.act;
s.querySelectorAll('button').forEach((x)=>x.disabled=true);m.textContent='…';
try{const r=await fetch('/social/review/act?k=${k}',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:s.dataset.id,act,text:s.querySelector('textarea').value,note:s.querySelector('.note').value})});
const d=await r.json();m.textContent=d.message;if(r.ok&&act!=='redraft')s.classList.add('done');if(!r.ok||act==='redraft')s.querySelectorAll('button').forEach((x)=>x.disabled=false);}
catch(e){m.textContent='No connection. Try again.';s.querySelectorAll('button').forEach((x)=>x.disabled=false);}});</script></body></html>`;
  return new Response(html, { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}
async function reviewAct(request, url, env) {
  const say = (status, message) => new Response(JSON.stringify({ message }), { status, headers: { 'Content-Type': 'application/json' } });
  if ((url.searchParams.get('k') || '') !== await reviewKey(env)) return say(403, 'That link is not right.');
  const b = await request.json().catch(() => ({}));
  const id = String(b.id || ''), meta = COMMENT_ID.test(id) ? await commentMeta(env, id) : null;
  if (!meta) return say(404, 'That comment has gone. Refresh.');
  if (await env.DB.prepare('SELECT id FROM social_images WHERE id = ?1').bind(`c${id}-done`).first()) return say(409, 'Already done. Refresh.');
  const mark = () => env.DB.prepare('INSERT INTO social_images (id, data, created) VALUES (?1, ?2, ?3)').bind(`c${id}-done`, new Uint8Array([1]), Date.now()).run();
  if (b.act === 'skip' || b.act === 'noreply') {  // Max, 27 Dec 2026: "not right" (this reply) and "no reply" (this kind of comment) teach different things
    const why = b.act === 'noreply' ? 'noreply' : 'wrong';
    await saveCommentMeta(env, id, { ...meta, kind: 'dismissed', why });  // skipped by the owner, counted apart from spam Claude ignored
    await mark();
    await logDecision(env, id, why, meta);
    if (meta.tg) await draftGone(env, meta);
    return say(200, why === 'noreply' ? 'Left without a reply. Claude learns to leave comments like this.' : "Skipped. Claude learns this reply wasn't right.");
  }
  if (b.act === 'redraft') {
    await saveCommentMeta(env, id, { ...meta, note: String(b.note || '').slice(0, 500), redo: true });  // the scheduled Claude task takes it next time
    if (String(b.note || '').trim()) await logDecision(env, id, 'note', meta, { note: String(b.note).trim().slice(0, 500) });
    return say(200, 'Claude will redo it at the next round: about 7am, noon, 5pm or 9pm. For a quick change, edit the box and tap Post.');
  }
  if (b.act !== 'post') return say(400, 'Unknown button.');
  const text = String(b.text || '').trim().slice(0, 1000);
  if (!text) return say(400, 'The reply is empty.');
  const drafted = meta.drafted || meta.reply;  // what Claude wrote, kept beside what went out, even if a first try failed
  await saveCommentMeta(env, id, { ...meta, reply: text, drafted });  // posts exactly what the box held, edits and all
  await mark();
  if (!await rebuild(env, 'comments.yml', { reply_to: id })) {  // GitHub didn't take it: free the button rather than claim it's posting
    await env.DB.prepare('DELETE FROM social_images WHERE id = ?1').bind(`c${id}-done`).run();
    return say(502, 'GitHub did not answer. Tap Post again in a minute.');
  }
  await logDecision(env, id, 'posted', { ...meta, drafted }, { posted: text });
  return say(200, 'Posting your reply. It leaves this list once it\'s on Instagram.');
}
/* Once a reply is on Instagram its draft leaves Telegram, so the chat shows only what's still to do. Telegram lets a bot delete its
   messages for 48 hours; an older one is cut down to a tick instead. */
async function draftGone(env, meta) {
  const tg = (method, body) => fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/${method}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, message_id: meta.tg, ...body }) });
  if ((await tg('deleteMessage', {})).ok) return true;
  return (await tg('editMessageText', { text: `✅ ${meta.user}` })).ok;
}
/* opening the link only shows a button, so a link checker can't post anything */
async function commentApprove(request, url, env) {
  const id = url.searchParams.get('id') || '', k = url.searchParams.get('k') || '';
  if (!COMMENT_ID.test(id) || k !== await commentKey(id, env)) return alertPage('That link is not right', 'Ask Claude for a new one.');
  const meta = await commentMeta(env, id);
  if (!meta || !meta.reply) return alertPage('That draft has gone', 'Drafts are kept for three days. Reply on Instagram instead.');
  const done = await env.DB.prepare('SELECT id FROM social_images WHERE id = ?1').bind(`c${id}-done`).first();
  if (done) return alertPage('Already replied', `Your reply to ${escapeHtml(meta.user)} has gone to Instagram.`);
  if (request.method === 'GET') return alertPage(`Reply to ${escapeHtml(meta.user)}?`, escapeHtml(meta.reply), 'Yes, reply');
  await env.DB.prepare('INSERT INTO social_images (id, data, created) VALUES (?1, ?2, ?3)').bind(`c${id}-done`, new Uint8Array([1]), Date.now()).run();
  if (!await rebuild(env, 'comments.yml', { reply_to: id })) {  // GitHub didn't take it: free the button rather than claim it's replying
    await env.DB.prepare('DELETE FROM social_images WHERE id = ?1').bind(`c${id}-done`).run();
    return alertPage("Couldn't start the reply", 'GitHub did not answer. Tap Reply again in a minute.');
  }
  return alertPage('Replying now', "Its draft leaves Telegram once the reply is on Instagram.");
}

/* email from the site's own address (Max, 27 Dec 2026: "I don't want to send it from my personal email", then that Claude may
   send for them "after a check of course"). Each email is one Max saw on a card in their Claude thread, with its address, and
   said send to; the private repo's Mail workflow passes it here, so no email shows in this public repo's logs. Replies come
   back to the same address through Resend's receiving, as a webhook that carries only an id: the email is then fetched from
   Resend with our own key, so a made-up call can't plant one. Max gets one Telegram line per reply, and the Mail workflow
   reads them in full. No address but the site's own is written in this public code. */
const MAIL_DOMAIN = 'wheresmyenergyfrom.co.uk';  // the bare domain (Max, 28 Dec: smarter than mail.), verified in Resend to send and
  // receive; the morning alerts still go from alerts@mail.
const MAIL_FROM = `Where's My Energy From? <hello@${MAIL_DOMAIN}>`;
const MAIL_PER_DAY = 20;
const MAIL_TABLE = 'CREATE TABLE IF NOT EXISTS mail (id TEXT PRIMARY KEY, at INTEGER NOT NULL, dir TEXT NOT NULL, peer TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, data TEXT NOT NULL)';
const MAIL_TO = /^[^\s@<>"',;:()[\]\\]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/i;
const RESEND_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const plainOf = (html) => String(html || '').replace(/<(script|style)[^>]*>[\s\S]*?<\/\1>/gi, '').replace(/<br\s*\/?>|<\/p>|<\/div>/gi, '\n').replace(/<[^>]+>/g, '')
  .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\n{3,}/g, '\n\n').trim();

async function mailSend(env, b) {
  const to = String(b.to || '').trim(), subject = String(b.subject || '').replace(/\s+/g, ' ').trim(), text = String(b.text || '').replace(/\r\n/g, '\n');
  if (!MAIL_TO.test(to) || !subject || subject.length > 200 || !text.trim() || text.length > 20000) return { status: 400, error: 'not a sendable email' };
  if (!env.RESEND_KEY) return { status: 503, error: 'not set up' };
  await env.DB.prepare(MAIL_TABLE).run();
  const key = String(b.key || '').slice(0, 100);
  if (key) {  // each approved email is sent once, however often the workflow is run again
    const done = await env.DB.prepare("SELECT id FROM mail WHERE dir = 'out' AND json_extract(data, '$.key') = ?1").bind(key).first();
    if (done) return { status: 200, id: done.id, again: true };
  }
  const day = await env.DB.prepare("SELECT COUNT(*) AS n FROM mail WHERE dir = 'out' AND at >= ?1").bind(Date.now() - 86400000).first();
  if ((day?.n || 0) >= MAIL_PER_DAY) return { status: 429, error: 'daily limit' };
  const from = env.MAIL_FROM || MAIL_FROM, thread = String(b.in_reply_to || '');
  const mail = { from, to: [to], subject, text, reply_to: env.MAIL_REPLY_TO || from.replace(/^.*<|>.*$/g, '') };
  if (/^<[^<>\s]+>$/.test(thread)) mail.headers = { 'In-Reply-To': thread, References: thread };  // an answer stays in the same conversation
  const r = await fetch('https://api.resend.com/emails', {
    method: 'POST', body: JSON.stringify(mail),
    headers: { Authorization: `Bearer ${env.RESEND_KEY}`, 'Content-Type': 'application/json', ...(key ? { 'Idempotency-Key': key } : {}) },
  });
  const out = await r.json().catch(() => ({}));
  if (!r.ok || !out.id) return { status: 502, error: `resend ${r.status}: ${String(out.message || out.name || '').slice(0, 200)}` };
  await env.DB.prepare('INSERT OR REPLACE INTO mail (id, at, dir, peer, subject, body, data) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)')
    .bind(String(out.id), Date.now(), 'out', to, subject, text, JSON.stringify({ from, key, in_reply_to: thread || undefined })).run();
  return { status: 200, id: out.id };
}

async function mailIn(request, env) {
  const b = await readJson(request, 20000);
  const id = String(b?.data?.email_id || '');
  if (b?.type !== 'email.received' || !RESEND_ID.test(id)) return new Response('ignored');
  if (!env.RESEND_KEY) return new Response('not set up', { status: 503 });
  await env.DB.prepare(MAIL_TABLE).run();
  if (await env.DB.prepare('SELECT id FROM mail WHERE id = ?1').bind(id).first()) return new Response('seen');  // Resend sends again when unsure
  if (!(await underLimit(env, 'mail-in', 3600000, 60))) return new Response('busy', { status: 429 });  // made-up ids can't use up the Resend key; Resend tries again later
  const r = await fetch(`https://api.resend.com/emails/receiving/${id}`, { headers: { Authorization: `Bearer ${env.RESEND_KEY}` } });
  if (r.status === 404) return new Response('unknown');  // no such email at Resend: nothing kept
  if (r.status === 401 || r.status === 403) {  // the key can only send: Max makes a full-access one, at most one nudge a day
    if (await underLimit(env, 'mail-key', 86400000, 1)) await telegram(env, "An email came in to the site's address, but the Resend key can't read it: it needs full access.");
    return new Response('key cannot read', { status: 502 });
  }
  if (!r.ok) return new Response('try again', { status: 502 });  // Resend tries the webhook again later
  const m = await r.json();
  const from = String(m.from || '').slice(0, 300), subject = String(m.subject || '(no subject)').replace(/\s+/g, ' ').slice(0, 300);
  const data = { to: m.to, message_id: m.message_id, created_at: m.created_at, attachments: (m.attachments || []).map((a) => a.filename), auth: m.authentication };
  const kept = await env.DB.prepare('INSERT OR IGNORE INTO mail (id, at, dir, peer, subject, body, data) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7) RETURNING id')
    .bind(id, Date.now(), 'in', from, subject, String(m.text || plainOf(m.html)).slice(0, 50000), JSON.stringify(data)).first();
  if (kept) await telegram(env, `Email to the site from ${from}: ${subject}`);
  return new Response('ok');
}

async function mailReady(env) {  // before anything is sent: can replies come in, and can the key read them?
  if (!env.RESEND_KEY) return { key: 'missing' };
  const r = await fetch('https://api.resend.com/domains', { headers: { Authorization: `Bearer ${env.RESEND_KEY}` } });
  if (r.status === 401 || r.status === 403) return { key: 'sending only' };  // can send, but can't read a reply
  if (!r.ok) return { key: 'unknown', status: r.status };
  const d = ((await r.json().catch(() => ({}))).data || []).find((x) => x.name === MAIL_DOMAIN);
  return { key: 'full', domain: MAIL_DOMAIN, found: !!d, status: d?.status, sending: d?.capabilities?.sending, receiving: d?.capabilities?.receiving };
}

async function mailList(env, b) {
  await env.DB.prepare(MAIL_TABLE).run();
  const since = Number(b.since) || Date.now() - 30 * 86400000;
  const { results } = await env.DB.prepare('SELECT id, at, dir, peer, subject, body, data FROM mail WHERE at >= ?1 ORDER BY at DESC LIMIT 50').bind(since).all();
  return results.map((r) => ({ ...r, data: JSON.parse(r.data || '{}') }));
}

const SPEND_KINDS = ['replies', 'posts', 'reels', 'archive'];
async function socialOp(request, env) {
  if (request.headers.get('X-Key') !== env.SOCIAL_KEY || !env.SOCIAL_KEY) return new Response('Not found', { status: 404 });
  const b = await readJson(request, 60000);
  const ok = (v) => new Response(JSON.stringify(v || { ok: true }), { headers: { 'Content-Type': 'application/json' } });
  if (!b) return new Response('bad request', { status: 400 });
  if (b.op === 'history') {
    const { results } = await env.DB.prepare('SELECT media_id, day, type, caption, novelty, posted, stats FROM social_posts ORDER BY posted DESC LIMIT 200').all();
    return ok({ posts: results.map((r) => ({ ...r, stats: r.stats ? JSON.parse(r.stats) : null })) });
  }
  if (b.op === 'log') { await env.DB.prepare('INSERT OR REPLACE INTO social_posts (media_id, day, type, caption, novelty, posted) VALUES (?1, ?2, ?3, ?4, ?5, ?6)').bind(String(b.media_id), String(b.day), String(b.type), String(b.caption).slice(0, 2200), Number(b.novelty) || 0, Date.now()).run(); return ok(); }
  if (b.op === 'stats') { await env.DB.prepare('UPDATE social_posts SET stats = ?2 WHERE media_id = ?1').bind(String(b.media_id), JSON.stringify(b.stats)).run(); return ok(); }
  if (b.op === 'telegram') {  // once: a key that sends this at most every 6 hours, for a job that runs every 30 minutes
    if (!b.once || await underLimit(env, `tg-${String(b.once).slice(0, 40)}`, 6 * 3600000, 1)) await alert(env, String(b.text));
    return ok();
  }
  if (b.op === 'trial_views') {  // Max, 27 Dec 2026: a trial Reel past the view count gets one Telegram, to tap Share to everyone (social/trials.py)
    const fresh = [], n = (v) => String(v).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    for (const r of (Array.isArray(b.reels) ? b.reels : []).slice(0, 8)) {
      const id = String(r.id || ''), link = String(r.link || '');
      if (!/^\d{6,30}$/.test(id) || !/^https:\/\/www\.instagram\.com\/[\w\/-]+$/.test(link)) continue;
      // slot 0 never comes round again, so the mark lasts (social_images forgets after 3 days): each Reel is told once
      if (await env.DB.prepare('INSERT INTO limits (key, slot, n) VALUES (?1, 0, 1) ON CONFLICT (key, slot) DO NOTHING RETURNING n').bind(`trial-${id}`).first()) {
        fresh.push({ id, link, title: String(r.title || 'Reel').replace(/\s+/g, ' ').slice(0, 60), views: Math.max(0, Math.round(Number(r.views)) || 0) });
      }
    }
    if (!fresh.length) return ok({ sent: 0 });
    const text = fresh.length === 1 ? `🎬 Trial Reel at ${n(fresh[0].views)} views: “${fresh[0].title}” If it's still under Trial reels on your profile, tap Share to everyone.`
      : `🎬 ${fresh.length} trial Reels passed ${n(Math.round(Number(b.min)) || 500)} views. If they're still under Trial reels on your profile, tap Share to everyone.`;
    const buttons = fresh.map((r) => [{ text: fresh.length === 1 ? 'Open the Reel' : `${r.title.slice(0, 40)} (${n(r.views)})`, url: r.link }]);
    const sent = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, text, disable_web_page_preview: true, reply_markup: { inline_keyboard: buttons } }) });
    if (sent.ok) return ok({ sent: fresh.length });
    for (const r of fresh) await env.DB.prepare('DELETE FROM limits WHERE key = ?1 AND slot = 0').bind(`trial-${r.id}`).run();  // not told: the next run tries again
    return new Response('not sent', { status: 502 });
  }
  if (b.op === 'trial_story') {  // Max, 29 Dec 2026 (card): a Story by itself when a trial Reel goes to everyone (social/trials.py)
    const id = String(b.id || '');
    if (!/^\d{6,30}$/.test(id)) return new Response('bad id', { status: 400 });
    if (b.undo) { await env.DB.prepare('DELETE FROM limits WHERE key = ?1 AND slot = 0').bind(`trial-story-${id}`).run(); return ok({ undone: true }); }  // the Story failed: the next run tries again
    // slot 0 never comes round again, so the mark lasts: each Reel gets one Story
    return ok({ first: !!(await env.DB.prepare('INSERT INTO limits (key, slot, n) VALUES (?1, 0, 1) ON CONFLICT (key, slot) DO NOTHING RETURNING n').bind(`trial-story-${id}`).first()) });
  }
  if (b.op === 'spend') {  // what one Claude request cost, in millionths of a dollar, added to today's total for that kind of work
    const micros = Math.round(Number(b.micros));
    if (!SPEND_KINDS.includes(b.kind) || !(micros > 0 && micros < 1e8)) return new Response('bad spend', { status: 400 });
    await env.DB.prepare("INSERT INTO hits (day, name, detail, n) VALUES (?1, 'spend', ?2, ?3) ON CONFLICT (day, name, detail) DO UPDATE SET n = n + ?3").bind(today(), b.kind, micros).run();
    return ok();
  }
  if (b.op === 'numbers') {  // the morning numbers line with a button to the private dashboard; not an alert, so no auto-fix run
    const url = String(b.url || '');
    if (!/^https:\/\/claude\.ai\//.test(url)) return new Response('bad url', { status: 400 });
    const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_TOKEN}/sendMessage`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT, text: String(b.text).slice(0, 300), disable_web_page_preview: true, reply_markup: { inline_keyboard: [[{ text: 'Numbers', url }]] } }) });
    return r.ok ? ok() : new Response('not sent', { status: 502 });
  }
  if (b.op === 'comment_history') return ok(await commentHistory(env));  // every comment and our replies, for a read-through in the private log
  if (b.op === 'reel_ready') return (await reelReady(env, b)) ? ok() : new Response('not sent', { status: 502 });
  if (b.op === 'reel_retry') { if (IMAGE_ID.test(String(b.name || ''))) await env.DB.prepare('DELETE FROM social_images WHERE id = ?1').bind(`${b.name}-done`).run(); return ok(); }  // Instagram turned it down: Post it works again
  if (b.op === 'reel_get') { const meta = IMAGE_ID.test(String(b.name || '')) ? await reelMeta(env, b.name) : null; return meta ? ok(meta) : new Response('not found', { status: 404 }); }
  if (b.op === 'comment_seen') { const meta = COMMENT_ID.test(String(b.id || '')) ? await commentMeta(env, String(b.id)) : null; return ok({ seen: !!meta, failed: !!meta?.failed, made: meta?.made || 0 }); }
  if (b.op === 'comment_ready') return (await commentReady(env, b)) ? ok() : new Response('not sent', { status: 502 });
  if (b.op === 'comment_get') { const meta = COMMENT_ID.test(String(b.id || '')) ? await commentMeta(env, String(b.id)) : null; return meta ? ok(meta) : new Response('not found', { status: 404 }); }
  if (b.op === 'comment_done') {  // the reply posted: take its draft off Telegram, and count it as the owner's
    const id = String(b.id || ''), meta = COMMENT_ID.test(id) ? await commentMeta(env, id) : null;
    if (!meta) return ok({ hidden: false });
    await env.DB.prepare('UPDATE social_images SET data = ?2 WHERE id = ?1').bind(`c${id}-meta`, new TextEncoder().encode(JSON.stringify({ ...meta, kind: String(b.kind || 'approved').slice(0, 12) }))).run();
    return ok({ hidden: !!(meta.tg && await draftGone(env, meta)) });
  }
  if (b.op === 'comment_queue') {
    const items = (await commentQueue(env, String(b.rules || ''))).slice(0, 40), said = {}, told = {}, week = Date.now() - 7 * 86400000;
    /* said: our replies on the same post this week, so the drafter doesn't repeat them. told: what we told this person this month,
       on any post (Max, 1 Jan 2027: a few regulars come back post after post with the same point, and 9 people wrote all 18
       "wind doesn't work" comments), so each point gets one answer. Newest first. */
    if (items.length) for (const r of await commentLog(env, Date.now() - 30 * 86400000, 1500)) {
      if (r.act !== 'posted') continue;
      if (r.link && r.at >= week) (said[r.link] = said[r.link] || []).push(r.posted);
      if (r.user) (told[r.user] = told[r.user] || []).push({ id: r.id, comment: String(r.comment || '').slice(0, 200), reply: r.posted });
    }
    return ok({ items: items.map(({ id, user, comment, likes, caption, posted, thread, note, reply, link }) => ({ id, user, comment, likes, caption, posted, thread, note, reply,
      said: (said[link] || []).slice(0, 6), told: (told[user] || []).filter((t) => t.id !== id).slice(0, 4).map((t) => ({ comment: t.comment, reply: t.reply })) })) });
  }
  if (b.op === 'comment_lessons') return ok(await commentLessons(env));
  if (b.op === 'comment_log') return ok({ rows: await commentLog(env, Number(b.since) || 0, 2000) });
  if (b.op === 'comment_draft') return ok(await commentDraft(env, b));
  if (b.op === 'comment_digest') return (await commentDigest(env, b.morning === true)) ? ok() : new Response('not sent', { status: 502 });
  if (b.op === 'like_seen') return ok(await likeSeen(env, b.items));
  if (b.op === 'like_queue') return ok({ likes: await likeQueue(env) });
  if (b.op === 'like_decide') return ok(await likeDecide(env, b));
  if (b.op === 'like_todo') return ok(await likeTodo(env));
  if (b.op === 'like_done') { await likeDone(env, b); return ok(); }
  if (b.op === 'comment_retry') { if (COMMENT_ID.test(String(b.id || ''))) await env.DB.prepare('DELETE FROM social_images WHERE id = ?1').bind(`c${b.id}-done`).run(); return ok(); }  // Instagram turned it down: Reply works again
  if (b.op === 'update') return ok({ text: await numbersUpdate(env, b.send !== true) }); // a preview unless told to send
  if (b.op === 'mail_send') { const r = await mailSend(env, b); return new Response(JSON.stringify(r), { status: r.status, headers: { 'Content-Type': 'application/json' } }); }
  if (b.op === 'mail_list') return ok({ mail: await mailList(env, b) });
  if (b.op === 'mail_ready') return ok(await mailReady(env));
  return new Response('unknown op', { status: 400 });
}

/* tell GitHub to rebuild; its own schedule has been unreliable. Does nothing until GITHUB_TOKEN is set. */
const STARTS = { 'social.yml': 'Instagram post', 'comments.yml': 'Comment replies' };  // what the alert names when GitHub won't start a run
async function rebuild(env, file = env.GH_WORKFLOW || 'build.yml', inputs) {
  if (!env.GITHUB_TOKEN || !env.GH_REPO) return false;
  const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/${file}/dispatches`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json', 'User-Agent': 'wheres-my-energy-relay', 'Content-Type': 'application/json' },
    body: JSON.stringify({ ref: env.GH_REF || 'main', ...(inputs ? { inputs } : {}) }),
  });
  if (!r.ok && await underLimit(env, 'rebuild-alert', 6 * 3600000, 1)) await alert(env, `${STARTS[file] || 'Site rebuild'} could not start.`);
  return r.ok;
}

/* start the dashboard's morning numbers fetch in the private repo at 07:30 UK. GitHub's own schedule for it ran 7 to 31
   hours late (Dec 2026), so it stays only as a backup. */
async function numbersFetch(env) {
  if (!env.GITHUB_TOKEN) return false;
  const r = await fetch(`https://api.github.com/repos/${env.ALERT_REPO || ALERT_REPO}/actions/workflows/numbers.yml/dispatches`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json', 'User-Agent': 'wheres-my-energy-relay', 'Content-Type': 'application/json' },
    body: JSON.stringify({ ref: 'main' }),
  });
  if (!r.ok) await alert(env, `Numbers dashboard: morning fetch could not start (GitHub ${r.status}).`);
  return r.ok;
}

/* is the public site up to date? Every half-hourly rebuild also reads the readings baked into the live page. If they are
   over 90 minutes old (three missed builds), say so on Telegram with what GitHub's last builds did, again every 6 hours
   while it lasts, and once more when it's fixed. The rebuild that runs alongside is the automatic retry. */
const SITE_STALE = 90 * 60000, SITE_REMIND = 6 * 3600000;
const ukTime = (ms) => new Date(ms).toLocaleString('en-GB', { timeZone: 'Europe/London', weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
async function lastBuilds(env) {
  if (!env.GITHUB_TOKEN || !env.GH_REPO) return '';
  try {
    const r = await fetch(`https://api.github.com/repos/${env.GH_REPO}/actions/workflows/${env.GH_WORKFLOW || 'build.yml'}/runs?per_page=6`, { headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json', 'User-Agent': 'wheres-my-energy-relay' } });
    const runs = (await r.json()).workflow_runs || [];
    if (!runs.length) return 'GitHub shows no recent builds, so they may not be starting.';
    const failed = runs.filter((x) => x.conclusion === 'failure');
    const line = `Last ${runs.length} builds: ${failed.length} failed, ${runs.filter((x) => x.conclusion === 'success').length} worked, ${runs.filter((x) => x.status !== 'completed').length} still running. Newest started ${ukTime(Date.parse(runs[0].created_at))}.`;
    return failed.length ? `${line}\nLatest failure: ${failed[0].html_url}` : line;
  } catch (e) { return `Couldn't read GitHub's builds (${e.message}).`; }
}
async function siteHealth(env) {
  await env.DB.prepare('CREATE TABLE IF NOT EXISTS site_health (id INTEGER PRIMARY KEY, stale_since INTEGER, alerted INTEGER)').run();
  let taken = null, problem = '';
  try {
    const r = await fetch(`${SITE_URL}/?health=${Date.now()}`, { headers: { 'Cache-Control': 'no-cache' } });
    const m = r.ok && (await r.text()).match(/"taken":"([^"]+)"/);
    taken = m ? Date.parse(m[1]) : null;
    if (!r.ok) problem = `The site answered ${r.status}.`;
    else if (!taken) problem = "The page loaded but had no readings in it.";
  } catch (e) { problem = `The site didn't load (${e.message}).`; }
  const row = await env.DB.prepare('SELECT stale_since, alerted FROM site_health WHERE id = 1').first();
  if (taken && Date.now() - taken <= SITE_STALE) {
    if (row) await env.DB.prepare('DELETE FROM site_health WHERE id = 1').run();
    if (row?.alerted) await alert(env, 'Fixed: site updating again.');
    return;
  }
  const since = row?.stale_since || Date.now();
  let alerted = row?.alerted || null;
  if (!alerted || Date.now() - alerted >= SITE_REMIND) {
    const text = (alerted ? 'Site still not updating' : 'Site stopped updating') + (taken ? ` since ${ukTime(taken)}.` : '.') + ' Retrying.';
    if (await alert(env, text)) alerted = Date.now();
  }
  await env.DB.prepare('INSERT OR REPLACE INTO site_health (id, stale_since, alerted) VALUES (1, ?1, ?2)').bind(since, alerted).run();
}

/* email alerts: one message each morning. Nothing is sent until the address owner confirms, and every email can unsubscribe, which deletes the row. */
const EMAIL = /^[^\s@]{1,64}@[^\s@]+\.[^\s@]{2,}$/;
const SITE_URL = 'https://www.wheresmyenergyfrom.co.uk';
const RELAY_URL = 'https://wheres-my-energy-relay.wheresmyenergy.workers.dev';
const ALERT_CRON = '30 6,7 * * *'; // Cloudflare's clock is UTC, so this covers 07:30 UK time in winter and summer
const SOCIAL_CRON = '15 7,8,11,12,19,20 * * *'; // covers each posting time in UK winter and summer; socialDue picks the real ones
const THREE_A_DAY_UNTIL = '2026-11-24'; // 08:15, 12:15 and 20:15 until then, afterwards 08:15 and 20:15
const NOON_REELS = ['2026-12-09', '2027-01-17']; // Max (8 Dec): 2 Reels + 1 post a day, so 12:15 runs again (a Reel); Max (20 Dec): until 17 Jan, so every Reel format gets 3 goes
function socialDue(now) {
  const [d, m, y] = ukDay.format(now).split('/'), hour = Number(ukHour.format(now)), day = `${y}-${m}-${d}`;
  return hour === 8 || hour === 20 || (hour === 12 && (day <= THREE_A_DAY_UNTIL || (day >= NOON_REELS[0] && day <= NOON_REELS[1])));
}
const DAILY_CAP = 95; // stays inside the email service's free daily limit, leaving room for confirmation emails
const SLOT = 1800000, LONDON = 'Europe/London';
const part = (options) => new Intl.DateTimeFormat('en-GB', { timeZone: LONDON, ...options });
const ukHour = part({ hour: 'numeric', hourCycle: 'h23' }), ukClock = part({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }), ukDay = part({ year: 'numeric', month: '2-digit', day: '2-digit' });

const FACTS = /*FACTS*/[]/*END*/; // from facts.json, filled in when the Worker is deployed
const dailyFact = () => FACTS[Math.floor(Date.now() / 86400000) % FACTS.length];
const factText = (f) => `Did you know? ${f.t}${f.u ? `\nSource: ${f.u}` : ''}`;
const factBlock = (f) => `<div style="margin-top:26px;background:#f2fbf7;border-radius:12px;padding:16px 18px"><div style="font-size:13px;font-weight:700;color:#06704b;padding-bottom:5px">Did you know?</div><div style="font-size:15px;line-height:1.5;color:#10302a">${escapeHtml(f.t)}</div>${f.u ? `<div style="padding-top:6px;font-size:12px"><a href="${f.u}" style="color:#4c6a62">Source: ${escapeHtml(f.s)}</a></div>` : ''}</div>`;

const stopLink = (token) => `${RELAY_URL}/alerts/stop?t=${token}`;

/* emails use tables and inline styles because mail apps ignore most modern CSS; no images, as many apps block them */
const FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif";
/* web links in already escaped text, such as the sources under a fact check, made clickable */
const linkify = (s) => s.replace(/https:\/\/[^\s<]+[^\s<.,;:)]/g, (u) => `<a href="${u}">${u.length > 50 ? `${u.slice(8, 48)}…` : u.slice(8)}</a>`);
const escapeHtml = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const capital = (s) => s[0].toUpperCase() + s.slice(1);
const emailButton = (href, label) => `<a href="${href}" style="display:inline-block;background:#06704b;color:#f2fbf7;font-family:${FONT};font-size:17px;font-weight:700;line-height:1;text-decoration:none;padding:17px 28px;border-radius:999px">${label}</a>`;
function emailShell(preview, inner, foot) {
  return `<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light"></head><body style="margin:0;padding:0;background:#dfeae6"><div style="display:none;max-height:0;overflow:hidden">${preview}</div><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#dfeae6"><tr><td align="center" style="padding:28px 14px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px"><tr><td style="padding:0 6px 16px;font-family:${FONT};font-size:15px;font-weight:700;color:#06704b">Where's my energy from?</td></tr><tr><td style="background:#ffffff;border-radius:18px;padding:30px 26px;font-family:${FONT};color:#10302a">${inner}</td></tr><tr><td style="padding:18px 6px 0;font-family:${FONT};font-size:13px;line-height:1.5;color:#4c6a62">${foot}</td></tr></table></td></tr></table></body></html>`;
}

async function sendEmails(env, mails) {
  const r = await fetch('https://api.resend.com/emails/batch', {
    method: 'POST',
    headers: { Authorization: `Bearer ${env.RESEND_KEY}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(mails.map((m) => ({ from: env.ALERT_FROM || "Where's My Energy From? <alerts@mail.wheresmyenergyfrom.co.uk>", ...m }))),
  });
  return r.ok;
}

async function regionOf(district) {
  const r = await fetch(`https://api.carbonintensity.org.uk/regional/postcode/${district}`, { headers: { Accept: 'application/json' } });
  if (!r.ok) return null;
  const row = (await r.json()).data[0];
  return row ? row.regionid : null;
}

async function alertSignup(request, env, headers) {
  if (!env.RESEND_KEY) return reply(503, headers, { error: 'not set up' });
  const body = await readJson(request);
  if (!body) return reply(400, headers, { error: 'bad request' });
  if (body.website) return reply(204, headers);
  const email = String(body.email || '').trim().toLowerCase();
  const district = String(body.d || '').toUpperCase();
  if (email.length > 200 || !EMAIL.test(email) || !DISTRICT.test(district)) return reply(400, headers, { error: 'bad details' });
  const signed = await env.DB.prepare('SELECT COUNT(*) AS n FROM subscribers WHERE confirmed = 1').first();
  if (signed && signed.n >= DAILY_CAP) {  // the free email plan can't send more each morning: say so instead of signing people up for nothing
    if (await underLimit(env, 'alerts-full', 86400000, 1)) await alert(env, `Email alerts full (${signed.n}). Ask Claude.`);
    return reply(409, headers, { error: 'full' });
  }
  const who = await sha(`${request.headers.get('CF-Connecting-IP') || ''}|${env.STATS_KEY}`);
  if (!await underLimit(env, `alerts:${who}`, 3600000, 5)) return reply(429, headers, { error: 'too many' });
  if (!await underLimit(env, `alerts-to:${await sha(`${email}|${env.STATS_KEY}`)}`, 86400000, 2)) return reply(204, headers); // nobody can use the form to flood someone's inbox
  const region = await regionOf(district);
  if (!region) return reply(400, headers, { error: 'unknown district' });
  const row = await env.DB.prepare('INSERT INTO subscribers (email, token, district, region, confirmed, created) VALUES (?1, ?2, ?3, ?4, 0, ?5) ON CONFLICT (email) DO UPDATE SET district = ?3, region = ?4 RETURNING token, confirmed')
    .bind(email, crypto.randomUUID().replaceAll('-', ''), district, region, Date.now()).first();
  if (row.confirmed) return reply(204, headers);
  const confirm = `${RELAY_URL}/alerts/confirm?t=${row.token}`;
  const ok = await sendEmails(env, [{
    to: [email], subject: 'Confirm your morning energy email',
    text: `Confirm to get one email each morning with the cleanest time to use electricity around ${district}:\n\n${confirm}\n\n${factText(dailyFact())}\n\nDidn't ask for this? Ignore this email and you won't hear from us again.`,
    html: emailShell('One tap to turn on your morning energy email.', `<h1 style="margin:0 0 12px;font-size:26px;line-height:1.2;font-weight:800">Confirm your morning email</h1><p style="margin:0 0 26px;font-size:17px;line-height:1.5;color:#4c6a62">Each morning we'll tell you the cleanest time to use electricity around <strong style="color:#10302a">${district}</strong>.</p>${emailButton(confirm, 'Yes, send me the email')}${factBlock(dailyFact())}`, "Didn't ask for this? Ignore this email and you won't hear from us again."),
  }]);
  return ok ? reply(204, headers) : reply(502, headers, { error: 'not delivered' });
}

function alertPage(heading, text, button) {
  const action = button ? `<form method="post" style="margin:0"><button style="font:inherit;font-size:17px;font-weight:700;color:#f2fbf7;background:#06704b;border:0;border-radius:999px;padding:17px 28px;cursor:pointer">${button}</button></form>` : emailButton(SITE_URL, 'Back to the site');
  const html = `<!doctype html><html lang="en-GB"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${heading}</title><body style="margin:0;background:#dfeae6;font-family:${FONT};color:#10302a"><main style="max-width:480px;margin:0 auto;padding:28px 14px"><div style="padding:0 6px 16px;font-size:15px;font-weight:700;color:#06704b">Where's my energy from?</div><div style="background:#fff;border-radius:18px;padding:30px 26px"><h1 style="margin:0 0 12px;font-size:26px;line-height:1.2;font-weight:800">${heading}</h1><p style="margin:0 0 26px;font-size:17px;line-height:1.5;color:#4c6a62">${text}</p>${action}${factBlock(dailyFact())}</div></main></body></html>`;
  return new Response(html, { headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

/* opening a link only shows a button: email scanners follow links automatically, and must not confirm or unsubscribe anyone */
async function alertConfirm(request, url, env) {
  if (request.method === 'GET') return alertPage('Turn on your morning email?', 'One email each morning. You can unsubscribe at any time.', 'Yes, turn it on');
  const done = await env.DB.prepare('UPDATE subscribers SET confirmed = 1 WHERE token = ?1').bind(url.searchParams.get('t') || '').run();
  return done.meta.changes ? alertPage("You're signed up", "You'll get your first email at about 07:30 on the next morning.") : alertPage('That link has expired', 'Please sign up again on the site.');
}

async function alertStop(request, url, env) {
  if (request.method === 'GET') return alertPage('Stop these emails?', 'This deletes your email address from our list.', 'Yes, unsubscribe me');
  await env.DB.prepare('DELETE FROM subscribers WHERE token = ?1').bind(url.searchParams.get('t') || '').run();
  return alertPage("You've been unsubscribed", 'Your email address has been deleted and you won\'t hear from us again.');
}

function bestWindow(rows, n, better) {
  let at = -1, score = null;
  for (let i = 0; i + n <= rows.length; i++) {
    const s = rows.slice(i, i + n).reduce((a, r) => a + r.g, 0);
    if (score === null || better(s, score)) { score = s; at = i; }
  }
  return at < 0 ? null : { from: rows[at].t, to: rows[at].t + n * SLOT, avg: score / n };
}

function whenWords(w, now) {
  const start = new Date(w.from);
  const day = ukDay.format(start) === ukDay.format(now) ? (Number(ukHour.format(start)) >= 18 ? 'tonight' : 'today') : 'tomorrow';
  return `${day}, ${ukClock.format(start)} to ${ukClock.format(new Date(w.to))}`;
}

function morningMail(sub, f, now, fact) {
  const wash = bestWindow(f.rows, 5, (a, b) => a < b), car = bestWindow(f.rows, 12, (a, b) => a < b), worst = bestWindow(f.rows, 5, (a, b) => a > b);
  const flat = worst.avg - wash.avg < Math.max(5, worst.avg * 0.05);
  const link = `${SITE_URL}/?pc=${sub.district}&ref=email`, stop = stopLink(sub.token);
  const lines = flat
    ? [`Power around ${sub.district} stays about as clean all day, so there's no need to plan around it today.`]
    : [`The cleanest times to use electricity around ${sub.district} in the next 24 hours:`, '', `Washing and other short jobs: ${whenWords(wash, now)}`, `Charging a car: ${whenWords(car, now)}`, `Try to avoid: ${whenWords(worst, now)}`];
  const row = (label, value, last) => `<tr><td style="padding:14px 0;${last ? '' : 'border-bottom:1px solid #dfeae6;'}"><div style="font-size:13px;font-weight:600;color:#4c6a62;padding-bottom:3px">${label}</div><div style="font-size:18px;font-weight:700;color:#10302a">${capital(value)}</div></td></tr>`;
  const inner = flat
    ? `<h1 style="margin:0 0 12px;font-size:26px;line-height:1.2;font-weight:800">Steady power today</h1><p style="margin:0 0 26px;font-size:17px;line-height:1.5;color:#4c6a62">Power around <strong style="color:#10302a">${sub.district}</strong> stays about as clean all day, so there's no need to plan around it.</p>`
    : `<p style="margin:0 0 6px;font-size:14px;font-weight:600;color:#4c6a62">Best time for washing and short jobs around ${sub.district}</p><h1 style="margin:0 0 14px;font-size:26px;line-height:1.2;font-weight:800">${capital(whenWords(wash, now))}</h1><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 24px">${row('Charging a car', whenWords(car, now))}${row('Try to avoid', whenWords(worst, now), true)}</table>`;
  return {
    to: [sub.email],
    html: emailShell(flat ? 'Power stays about as clean all day.' : `Cleanest power: ${whenWords(wash, now)}.`, inner + emailButton(link, 'See the full picture') + factBlock(fact), `An estimate from the national carbon forecast for ${escapeHtml(f.name)}.<br><a href="${stop}" style="color:#4c6a62">Unsubscribe</a>`),
    subject: flat ? `Power around ${sub.district} is steady today` : `Cleanest power around ${sub.district}: ${whenWords(wash, now)}`,
    text: `${lines.join('\n')}\n\nThe full picture: ${link}\n\n${factText(fact)}\n\nAn estimate from the national carbon forecast for ${f.name}.\n\nUnsubscribe: ${stop}`,
    headers: { 'List-Unsubscribe': `<${stop}>`, 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click' },
  };
}

/* every fourth day the fact is live: how the reader's area compares with the cleanest part of Britain this morning */
const RENEWABLE = ['wind', 'solar', 'hydro', 'biomass'];
function todaysFact(sub, slot, regions) {
  if (Math.floor(Date.now() / 86400000) % 4 !== 0) return dailyFact();
  const shares = slot.regions.filter((x) => x.regionid <= 14 && x.generationmix).map((x) => ({ id: x.regionid, name: x.shortname, pct: Math.round(x.generationmix.filter((m) => RENEWABLE.includes(m.fuel)).reduce((a, m) => a + m.perc, 0)) }));
  const top = shares.reduce((a, b) => (b.pct > a.pct ? b : a), { pct: -1 }), mine = shares.find((x) => x.id === sub.region);
  if (!mine || !regions[sub.region]) return dailyFact();
  if (top.id === mine.id) return { t: `This morning ${mine.name} is forecast to have the cleanest mix in Britain, with ${mine.pct}% of its power from renewables.` };
  return { t: `This morning ${top.name} is forecast to get ${top.pct}% of its power from renewables. ${mine.name} is forecast to get ${mine.pct}%.` };
}

async function morningEmails(env) {
  const now = new Date();
  if (Number(ukHour.format(now)) !== 7 || !env.RESEND_KEY) return;
  if (!await underLimit(env, 'alerts-sent', 86400000, 1)) return;
  await env.DB.prepare('DELETE FROM subscribers WHERE confirmed = 0 AND created < ?1').bind(Date.now() - 7 * 86400000).run();
  const { results } = await env.DB.prepare('SELECT email, token, district, region FROM subscribers WHERE confirmed = 1 ORDER BY created').all();
  if (!results.length) return;
  const problems = [];
  if (results.length > DAILY_CAP) problems.push(`${results.length - DAILY_CAP} alert emails skipped: over the daily limit.`);
  const from = new Date(Math.floor(Date.now() / SLOT) * SLOT).toISOString().slice(0, 16) + 'Z';
  const r = await fetch(`https://api.carbonintensity.org.uk/regional/intensity/${from}/fw24h`, { headers: { Accept: 'application/json' } });
  if (!r.ok) return alert(env, 'Morning emails not sent.');
  const regions = {}, feed = (await r.json()).data, firstSlot = feed[0];
  feed.forEach((slot) => slot.regions.forEach((x) => {
    (regions[x.regionid] = regions[x.regionid] || { name: x.shortname, rows: [] }).rows.push({ t: Date.parse(slot.from), g: x.intensity.forecast });
  }));
  const mails = results.slice(0, DAILY_CAP).filter((s) => regions[s.region] && regions[s.region].rows.length >= 12).map((s) => morningMail(s, regions[s.region], now, todaysFact(s, firstSlot, regions)));
  if (mails.length && !await sendEmails(env, mails)) problems.push('Morning emails refused by the email service.');
  if (problems.length) await alert(env, problems.join('\n'));
}

/* a calendar entry for the greenest time, as a real file: iPhone Safari ignores the page's own data: links, but opens this
   straight into "Add to Calendar". Nothing is stored. /ics?d=SW9&n=Brixton&s=<start ms>&e=<end ms> */
function ics(url) {
  const d = (url.searchParams.get('d') || '').toUpperCase(), s = Number(url.searchParams.get('s')), e = Number(url.searchParams.get('e'));
  const now = Date.now();
  if (!DISTRICT.test(d) || !Number.isFinite(s) || !Number.isFinite(e) || e <= s || e - s > 12 * 3600000 || s < now - 86400000 || s > now + 3 * 86400000) return new Response('Bad link', { status: 400 });
  const name = (url.searchParams.get('n') || d).replace(/[^\w '&-]/g, '').slice(0, 30).trim() || d;
  const z = (t) => new Date(t).toISOString().replace(/[-:]/g, '').replace(/\.\d+/, '');
  const link = `https://www.wheresmyenergyfrom.co.uk/?pc=${d}&ref=calendar`;
  const body = ['BEGIN:VCALENDAR', 'VERSION:2.0', "PRODID:-//Where's My Energy From//EN", 'METHOD:PUBLISH', 'BEGIN:VEVENT', `UID:${z(s)}-${d}@wheresmyenergyfrom.co.uk`, `DTSTAMP:${z(now)}`,
    `DTSTART:${z(s)}`, `DTEND:${z(e)}`, `SUMMARY:Greenest time for power in ${name}`, `DESCRIPTION:Good time to run the washing or charge up. See the latest: ${link}`, `URL:${link}`,
    'BEGIN:VALARM', 'TRIGGER:-PT10M', 'ACTION:DISPLAY', `DESCRIPTION:Greenest time for power in ${name} starts soon`, 'END:VALARM', 'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
  return new Response(body, { headers: { 'Content-Type': 'text/calendar; charset=utf-8', 'Content-Disposition': 'inline; filename="greenest-time.ics"', 'Cache-Control': 'no-store' } });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === 'GET' && url.pathname === '/stats') return stats(url, env);
    if (request.method === 'GET' && url.pathname === '/ics') return ics(url);
    if (request.method === 'GET' && url.pathname === '/dashboard') return dashboard(url, env);
    if (request.method === 'GET' && url.pathname.startsWith('/social/img/')) return socialServe(url, env);
    if (['GET', 'HEAD'].includes(request.method) && url.pathname.startsWith('/social/vid/')) return socialVideo(request, url, env, ctx);
    if (['GET', 'POST'].includes(request.method) && url.pathname === '/social/approve') return reelApprove(request, url, env);
    if (['GET', 'POST'].includes(request.method) && url.pathname === '/social/reply') return commentApprove(request, url, env);
    if (request.method === 'GET' && url.pathname === '/social/review') return reviewPage(url, env);
    if (request.method === 'POST' && url.pathname === '/social/review/act') return reviewAct(request, url, env);
    if (request.method === 'POST' && url.pathname === '/social/image') return socialImage(request, url, env);
    if (request.method === 'POST' && url.pathname === '/social') return socialOp(request, env);
    if (request.method === 'POST' && url.pathname === '/mail/in') return mailIn(request, env);
    if (['GET', 'POST'].includes(request.method) && url.pathname === '/alerts/confirm') return alertConfirm(request, url, env);
    if (['GET', 'POST'].includes(request.method) && url.pathname === '/alerts/stop') return alertStop(request, url, env);
    const headers = cors(request, env);
    if (!headers) return new Response('Not found', { status: 404 });
    if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers });
    if (request.method === 'POST' && url.pathname === '/count') return count(request, env, headers);
    if (request.method === 'POST' && url.pathname === '/hit') return hit(request, env, headers);
    if (request.method === 'POST' && url.pathname === '/contact') return contact(request, env, headers);
    if (request.method === 'POST' && url.pathname === '/alerts') return alertSignup(request, env, headers);
    return reply(404, headers, { error: 'not found' });
  },
  async scheduled(event, env, ctx) {
    if (event.cron === SOCIAL_CRON) {
      if (socialDue(new Date())) {
        ctx.waitUntil(rebuild(env, 'social.yml', { dry_run: '0' }));
        ctx.waitUntil(numbersUpdate(env).catch((e) => alert(env, 'Numbers update failed.')));
      }
      return;
    }
    if (event.cron === ALERT_CRON) {
      if (Number(ukHour.format(new Date())) === 7) {
        ctx.waitUntil(numbersFetch(env));
        ctx.waitUntil(rebuild(env, 'comments.yml', { morning: '1' }));  // the review link with the counts, next to the morning numbers
      }
      ctx.waitUntil(forgetAddresses(env).catch(() => {}));
      return ctx.waitUntil(morningEmails(env));
    }
    ctx.waitUntil(rebuild(env));
    ctx.waitUntil(rebuild(env, 'comments.yml'));  // queues new comments for the scheduled Claude task; GitHub's own timer for it ran hours late
    ctx.waitUntil(siteHealth(env).catch((e) => alert(env, 'Site health check failed.')));
  },
};
