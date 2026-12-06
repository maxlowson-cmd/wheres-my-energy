"""One place that finds each key, so every tool runs the same on GitHub Actions, in a cloud session or on the PC.

Order: an environment variable first (GitHub secrets arrive this way), then the old key file in the Claude folder above the
code, if this is the PC. Values are never printed. See OPERATIONS.md for where each secret lives.

    import keys
    keys.get('SOCIAL_KEY')          -> str, or raises KeyMissing naming the secret to set
    keys.get('SOCIAL_KEY', None)    -> str, or None when it isn't anywhere
"""
import os, pathlib, re, zipfile

CLAUDE = pathlib.Path(__file__).resolve().parent.parent.parent  # the PC's Claude folder, outside the code


class KeyMissing(SystemExit):
    pass


def _file_text(name):
    p = CLAUDE / name
    if not p.exists():
        return None
    if p.suffix == '.pages':  # Apple Pages files: the text sits inside the zip's .iwa parts
        with zipfile.ZipFile(p) as z:
            return b''.join(z.read(n) for n in z.namelist() if n.endswith('.iwa')).decode('latin-1')
    return p.read_text(encoding='utf8', errors='ignore')


def _longest(pattern, *names):
    for name in names:
        text = _file_text(name)
        found = re.findall(pattern, text or '')
        if found:
            return max(found, key=len)
    return None


# How each secret is found on the PC when no environment variable holds it.
_PC = {
    'SOCIAL_KEY': lambda: (_file_text('wme-social-key.txt') or '').strip() or None,
    'STATS_URL': lambda: _longest(r'https://\S+', 'wme-stats-url.txt'),
    'GOOGLE_SERVICE_ACCOUNT': lambda: _file_text('wme-search-console.json'),
    'INSTAGRAM_TOKEN': lambda: _longest(r'(?:EA|IG)[A-Za-z0-9_-]{80,}', 'Meta-Token.txt', 'Meta-Token.pages'),
    'GH_PAT': lambda: _longest(r'(?:github_pat_|ghp_)[A-Za-z0-9_]{30,}', 'Git-Token.pages'),
    'ANTHROPIC_API_KEY': lambda: _longest(r'sk-ant-[A-Za-z0-9_-]{40,}', 'Claude-Token.pages'),
    'CLOUDFLARE_API_TOKEN': lambda: _longest(r'[A-Za-z0-9_-]{38,70}', 'wme-cloudflare-token.txt', 'wme-cloudflare-token.pages'),
}
_MISSING = object()


def get(name, default=_MISSING):
    value = os.environ.get(name, '').strip()
    if not value and name in _PC:
        try:
            value = (_PC[name]() or '').strip()
        except OSError:
            value = ''
    if value:
        return value
    if default is _MISSING:
        raise KeyMissing(f'{name} is not set: add it as a GitHub secret (see OPERATIONS.md)')
    return default
