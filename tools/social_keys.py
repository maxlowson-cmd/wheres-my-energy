"""Social tokens for the hand-run tools (dry2, reel_test, update_ig_token), through tools/keys.py: an environment variable
first, then the PC's key files. Never prints them. Each returns a list, best first, as the tools expect."""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import keys


def meta():
    return [keys.get('INSTAGRAM_TOKEN')]


def github():
    return [keys.get('GH_PAT')]


def claude():
    return [keys.get('ANTHROPIC_API_KEY')]
