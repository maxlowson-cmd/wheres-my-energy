"""Re-post a post or Reel that failed today, once a fix lands on main (Max, 15 Dec 2026).

Runs from catchup.yml on every push to main. It posts again only when exactly one posting run failed today (UK) and
nothing went out in that slot, and only when the next scheduled post is more than an hour away. Otherwise it does nothing.
"""
import datetime as dt, json, os, sys, urllib.request
from zoneinfo import ZoneInfo

import agent

UK = ZoneInfo('Europe/London')
REPO = os.environ.get('GITHUB_REPOSITORY', 'maxlowson-cmd/wheres-my-energy')
WHEN = {'am': (8, 15), 'noon': (12, 15), 'pm': (20, 15)}
NAME = {'am': '8:15 post', 'noon': '12:15 Reel', 'pm': '8:15pm Reel'}
GAP = dt.timedelta(hours=1)


def gh(path, body=None):
    req = urllib.request.Request(f'https://api.github.com/repos/{REPO}/{path}', data=json.dumps(body).encode() if body else None, method='POST' if body else 'GET',
                                 headers={'Authorization': f"Bearer {os.environ['GH_TOKEN']}", 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b'{}')


def schedule(day):
    """Today's posting slots, as the relay dispatches them: 08:15 and 20:15 every day, 12:15 on Reel-at-noon days."""
    slots = ['am'] + (['noon'] if agent.reel_noon(day) else []) + ['pm']
    return {s: dt.datetime(day.year, day.month, day.day, *WHEN[s], tzinfo=UK) for s in slots}


def decide(runs, history, now):
    """The slot to post again, or None with the reason. `runs` are social.yml runs on main (GitHub's shape)."""
    today = now.astimezone(UK).date()
    failed = [r for r in runs if r.get('event') == 'workflow_dispatch' and r.get('conclusion') in ('failure', 'timed_out')
              and dt.datetime.fromisoformat(r['created_at'].replace('Z', '+00:00')).astimezone(UK).date() == today]
    if len(failed) != 1:  # more than one failure (or a failed catch-up): leave it to Max
        return None, f'{len(failed)} failed posting runs today'
    slot = agent.slot_name(dt.datetime.fromisoformat(failed[0]['created_at'].replace('Z', '+00:00')))
    times = schedule(today)
    if slot not in times:
        return None, f'{slot} is not a posting slot today'
    day = now.astimezone(dt.timezone.utc).strftime('%Y-%m-%d')
    if any(r.get('day') == day and agent.posted_slot(r) == slot for r in history):
        return None, f'the {slot} slot already has a post'
    nxt = min((t for t in times.values() if t > now), default=None)
    if nxt and nxt - now < GAP:
        return None, f'the next post is at {nxt:%H:%M}, under an hour away'
    return slot, 'ok'


def main():
    now = dt.datetime.now(UK)
    runs = gh('actions/workflows/social.yml/runs?branch=main&per_page=30').get('workflow_runs', [])
    slot, why = decide(runs, agent.relay('history').get('posts', []), now)
    print('catch-up:', slot or 'nothing', '-', why)
    if not slot:
        return
    gh('actions/workflows/social.yml/dispatches', {'ref': 'main', 'inputs': {'dry_run': '0', 'slot': slot}})
    agent.relay_soft('telegram', text=f"Fix is in: posting today's missed {NAME[slot]} now.")


if __name__ == '__main__':
    sys.exit(main())
