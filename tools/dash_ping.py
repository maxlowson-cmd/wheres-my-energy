"""Telegram through the relay, for problems a script can see itself. Keys come from tools/keys.py (SOCIAL_KEY; GH_PAT for the
PC-only fixer run) and are never printed."""
import json, pathlib, sys, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import keys

KEYS = keys.CLAUDE  # the PC's Claude folder; the fixer keeps its PC state file there
RELAY = 'https://wheres-my-energy-relay.wheresmyenergy.workers.dev/social'


def telegram(text):
    """Best effort: a Telegram that can't be sent is printed, never raised, so it can't hide the real problem."""
    try:
        req = urllib.request.Request(RELAY, data=json.dumps({'op': 'telegram', 'text': text}).encode(), method='POST',
                                     headers={'X-Key': keys.get('SOCIAL_KEY'), 'Content-Type': 'text/plain', 'User-Agent': 'wme-dashboard/1.0'})
        return urllib.request.urlopen(req, timeout=30).status
    except (Exception, SystemExit) as e:
        print('telegram not sent:', type(e).__name__)


def github_token():
    return keys.get('GH_PAT')
