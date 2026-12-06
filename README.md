# Where's My Energy From?

Type a British address and see where your electricity is likely coming from right now, plus the greenest hours to use it.

`build.py` fetches fresh data and writes the public page to `site/index.html`. It uses only the Python standard library.

| File | Purpose |
|---|---|
| `template.html` | The page itself: layout, styling and browser code |
| `build.py` | Fetches the forecast, mix and prices, then assembles the page |
| `refresh.py` | Fetches running stations and national mix from Elexon |
| `model.py` | Builds the map data from the grid lines, stations and renewable sites |
| `regions.py` | Draws the 14 electricity regions |
| `fetch_year.py` | Recalculates `year.json`, run monthly by GitHub Actions |
| `fetch_outcodes.py`, `build_lookup.py` | One-off lookups for postcode locations and regions |
| `data/` | Grid lines, station locations, renewable sites, boundaries and postcodes |

`.github/workflows/build.yml` rebuilds and publishes the site every 30 minutes.

To refresh the source files in `data/`, download new copies from the sources listed on the site. The renewables register is updated quarterly.

## Tools

Keys never live in this folder: every tool reads them from the Claude folder above it and never prints them.

| File | What it does |
|---|---|
| `tools/fixer.py` | Every-4-hours health check, run on GitHub by `fixer.yml` (works with the PC off): retries failed builds and posts, restarts a stale site, one-line Telegram |
| `tools/dashboard_feed.py` | Morning numbers for the private dashboard (desktop task `wme-numbers-refresh`), with Google figures from `google_feed.py` |
| `tools/dash_ping.py`, `tools/dash_watch.py` | The dashboard's finish stamp and the 11:30 GitHub check that warns if it's missing |
| `tools/build_alert.py` | Telegram when site builds start or stop failing |
| `tools/update_ig_token.py` | Check a new Instagram token, then `--store` it as the agent's GitHub secret |
| `tools/deploy_relay.py` | Put `worker/worker.js` live as the relay (needs a working Cloudflare token); `--instagram` also updates its token |
| `tools/dry2.py` | Run the Instagram agent on GitHub without posting and fetch what it would have made |
| `tools/fetch_world.py` | Refresh `social/world.json` (January and August) |
| `tools/reel_test.py` | Make test Reels on GitHub without posting and download them with a contact sheet |
| `tools/reel_samples.py` | Draw every Reel format in every look offline (from `tests/reel_fixture.py`), with a contact sheet each and one MP4 per format |

## Tests

`python -m unittest discover -s tests -v` builds the page offline from made-up data and checks every Reel format in every look, the finished video, the soundtrack's beat and what happens after Post it. GitHub runs them on every pull request (`tests.yml`).

## Reel music

MP3s saved in `social/music` take turns as Reel soundtracks, cut to their beat. Until there are some, `social/soundtrack.py` makes an original backing track for each Reel (a different key and tempo each time), so no Reel goes out silent.

## Publishing

Work on `main` in this folder (`wheres-my-energy-v2`) and commit. Then publish through `../wheres-my-energy`:
`git pull --rebase origin main && git fetch ../wheres-my-energy-v2 main && git rebase FETCH_HEAD && git push origin main`.
This folder's pre-push guard stops it pushing to main directly. From 1 December the monthly bot commits to main, so pull those into this folder too before the next change (`git pull --rebase origin main`).
