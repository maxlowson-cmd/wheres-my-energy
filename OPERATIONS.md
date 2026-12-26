# Running Where's My Energy From? without the PC

Everything that runs the product lives in this repo, GitHub Actions, Cloudflare or claude.ai. The PC is optional.
No secret value is ever stored in this repo; this page only names them.

## What runs where

| Job | Where it runs | Code |
|---|---|---|
| Site build every 30 minutes, published to GitHub Pages | GitHub Actions (`build.yml`) | `build.py`, `refresh.py` |
| Monthly year figures | GitHub Actions (`monthly.yml`) | `fetch_year.py` |
| Instagram posts and Reels | GitHub Actions (`social.yml`), started by the relay's timers | `social/agent.py` |
| Health check every 4 hours | GitHub Actions (`fixer.yml`) | `tools/fixer.py` |
| Relay: counts, alerts, Telegram, post storage | Cloudflare Worker `wheres-my-energy-relay` with D1 `wheres-my-energy` | `worker/worker.js`, `worker/schema.sql`, `worker/wrangler.toml` |
| Relay deploy, or a check of what's live | GitHub Actions (`relay.yml`, run by hand) | `tools/deploy_relay.py` |
| Numbers dashboard figures, each morning | GitHub Actions in the **private** repo `wheres-my-energy-data` | `numbers/numbers.yml` (copy), `tools/dashboard_feed.py`, `tools/google_feed.py` |
| Numbers dashboard update | claude.ai scheduled task "Refresh WME numbers dashboard" | reads `numbers.json` from the private repo |
| Auto-fix loop: every problem alert the relay Telegrams also starts a run of `alerts.yml` in the **private** repo, named after the alert | Cloudflare relay + GitHub Actions in `wheres-my-energy-data` | `alert()` in `worker/worker.js`, `numbers/alerts.yml` (copy) |
| Auto-fix check, hourly: reads those alerts and any failed runs in both repos, re-runs or fixes them | claude.ai scheduled task "Auto-fix WME failures" | opens a PR for code fixes |

The dashboard figures go to a private repo because this repo is public: anything a workflow here saves can be read by anyone.

## Secrets

Every tool reads keys through `tools/keys.py`: an environment variable first, then the old key file on the PC if there is one.

| Secret | Set in | Used by | Where the value comes from |
|---|---|---|---|
| `SOCIAL_KEY` | this repo, and the private data repo | build alerts, fixer, Instagram agent, Telegram from the numbers fetch | Cloudflare relay's `SOCIAL_KEY` (PC copy: `wme-social-key.txt`) |
| `INSTAGRAM_TOKEN` | this repo | Instagram agent, fixer, relay deploy with `--instagram` | Meta developer app (PC copy: `Meta-Token.txt`) |
| `ANTHROPIC_API_KEY` | this repo | Instagram agent's wording | console.anthropic.com (PC copy: `Claude-Token.pages`) |
| `CLOUDFLARE_API_TOKEN` | this repo (**new**) | `relay.yml` | Cloudflare > My Profile > API Tokens, permission Workers Scripts: Edit on the account (PC copy: `wme-cloudflare-token.txt`) |
| `STATS_URL` | private data repo (**new**) | `dashboard_feed.py` | the relay's stats link with its `?key=` (PC copy: `wme-stats-url.txt`) |
| `GOOGLE_SERVICE_ACCOUNT` | private data repo (**new**) | `google_feed.py` | the whole service-account JSON file (PC copy: `wme-search-console.json`) |
| `DASH_REFRESHED` | this repo | nothing now | can be deleted: the PC refresh and its 11:30 watchdog are retired |

Cloudflare holds the relay's own secrets, unchanged: `TELEGRAM_TOKEN`, `TELEGRAM_CHAT`, `STATS_KEY`, `RESEND_KEY`, `GITHUB_TOKEN`, `INSTAGRAM_TOKEN`, `SOCIAL_KEY`.

Hand-run tools that still want a personal GitHub token (`update_ig_token.py --store`, `dry2.py`, `reel_test.py`) read `GH_PAT`, or the PC's `Git-Token.pages`.

## Changing things

Claude works on a branch and opens a pull request; merging it to `main` is the publish step, and the site rebuilds within 30 minutes.
The old PC route (edit in `wheres-my-energy-v2`, push through the `wheres-my-energy` clone) still works if you want it, and
the monthly bot commits to `main`, so pull before editing on the PC.

To change the relay: edit `worker/worker.js`, merge, then run **Relay** in the Actions tab with `deploy`. Run it with `check`
first if you aren't sure the repo matches what's live.

## Not in the repo, on purpose

- Built outputs (`site/`, `index.html`, `map.json` and friends): the build makes them.
- `tools/preview/` Reel test frames (about 140 MB).
- `social/music/*.mp3`: Pixabay tracks still to be added; until then Reels are silent.
- The D1 database id in `worker/wrangler.toml` is a placeholder. `deploy_relay.py` keeps the live bindings, so it doesn't
  need it; fill it in from the Cloudflare dashboard only if you ever deploy with `wrangler`.

## Organic followers (people who follow the account that it doesn't follow back)

Instagram's API gives totals only: `followers_count` and `follows_count`, never the lists. So:

- **Daily estimate.** The relay records both totals each morning (`hits` rows `followers` and `following`). The private
  data repo's `follows.json` holds the baseline: the day follow-for-follow stopped (2026-12-06, 68 followers). The
  dashboard shows followers gained since then. While "accounts you follow" stays flat, every new follower is one the
  account doesn't follow. Limits: it's net (unfollows hide new follows), it can't name anyone, and late follow-backs
  from accounts followed before the baseline are counted as organic.
- **Exact check, now and then.** Ask Instagram for a data download (Followers and following, JSON, All time), then
  `python tools/follow_check.py <download.zip> --save ../wheres-my-energy-data/follows.json` and commit `follows.json`
  in the private repo. It saves counts only, never usernames (`--names` prints them on screen).
- The relay change needs a deploy (`relay.yml`, mode deploy) before `following` appears.

## Claude spend

Each Claude request the Instagram agent makes adds its cost to the relay's `hits` table (name `spend`, detail `replies`,
`posts`, `reels` or `archive`, in millionths of a dollar). `spent()` in `social/agent.py` works it out from the token counts
in the answer and the prices beside it, so update `CLAUDE_PRICES` when the model or Anthropic's prices change. The morning
Telegram shows yesterday's total and split, and the numbers dashboard shows 30 days. It covers this project only: the
Console's usage page has the whole account. The relay needs a deploy (`relay.yml`, mode deploy) before anything is counted.

## Comment replies

Drafts are written on the owner's Claude subscription, not on paid credits (26 Dec 2026).

1. `comments.yml` (every 30 minutes) queues new comments on the relay. The review page's New draft button also queues.
2. The claude.ai scheduled task "Draft WME comment replies" starts `comment_drafts.yml` in the private data repo with
   mode `export`, which prints the queue and the rules (`VOICE` in `social/comments.py`) in its private log.
3. The task writes the drafts and starts the same workflow with mode `import`. `tools/comment_drafts.py` checks each one
   and puts it on the review page. Nothing posts without the owner's tick.

A change to `VOICE` redoes the waiting drafts at the next round.
