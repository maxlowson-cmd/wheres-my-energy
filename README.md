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

Keys never live in this repo. Every tool reads them through `tools/keys.py` (a GitHub secret or environment variable first, then the PC's key files) and never prints them. [OPERATIONS.md](OPERATIONS.md) lists what runs where and every secret's name.

| File | What it does |
|---|---|
| `tools/fixer.py` | Every-4-hours health check, run on GitHub by `fixer.yml` (works with the PC off): retries failed builds and posts, restarts a stale site, one-line Telegram |
| `tools/keys.py` | Finds each key: environment variable first, then the PC's key files |
| `tools/dashboard_feed.py` | Morning numbers for the private dashboard, with Google figures from `google_feed.py`; run by the private data repo's workflow (`numbers/numbers.yml`) |
| `tools/dash_ping.py` | One-line Telegram through the relay |
| `tools/build_alert.py` | Telegram when site builds start or stop failing |
| `tools/update_ig_token.py` | Check a new Instagram token, then `--store` it as the agent's GitHub secret |
| `tools/deploy_relay.py` | Put `worker/worker.js` live as the relay, or `--check` how live differs; run from GitHub by `relay.yml`. `--instagram` also updates its token |
| `tools/dry2.py` | Run the Instagram agent on GitHub without posting and fetch what it would have made |
| `tools/fetch_world.py` | Refresh `social/world.json` (January and August) |
| `tools/reel_test.py` | Make test Reels on GitHub without posting and download them with a contact sheet |
| `tools/reel_samples.py` | Draw every Reel format in every look offline (from `tests/reel_fixture.py`), with a contact sheet each and one MP4 per format |

## Tests

`python -m unittest discover -s tests -v` builds the page offline from made-up data and checks every Reel format in every look, the finished video, the soundtrack's beat and what happens after Post it. GitHub runs them on every pull request (`tests.yml`).

## Reel voiceovers

The teaching Reels (journey, price, coal, cuppa, the year in lines, seven years) have a voiceover written in each format's `voice` lines in `template.html`. `social/voice.py` reads them with ElevenLabs when the `ELEVENLABS_API_KEY` secret is set (voice: `ELEVENLABS_VOICE`, default George), and with the free Piper voice otherwise. The Reel slows down until every line finishes before the next scene, and the music drops under the voice. `REEL_VOICE=0` turns voiceovers off.

## Reel music

MP3s saved in `social/music` take turns as Reel soundtracks, cut to their beat. Until there are some, `social/soundtrack.py` makes an original backing track for each Reel (a different key and tempo each time), so no Reel goes out silent.

## Publishing

Merging to `main` publishes: the site rebuilds within 30 minutes. Claude works on branches and opens pull requests.

The old PC route still works: work on `main` in `wheres-my-energy-v2` and commit, then publish through `../wheres-my-energy`:
`git pull --rebase origin main && git fetch ../wheres-my-energy-v2 main && git rebase FETCH_HEAD && git push origin main`.
The monthly bot commits to main, so pull those first (`git pull --rebase origin main`).
