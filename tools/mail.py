"""Email from the site's own address. Run only by the private repo's Mail workflow, so no email shows in a public log.

Max, 27 Dec 2026: emails go from the site's address, never their own, and only after they have seen each one, with its address,
on a card in their Claude thread and said send. Replies to the site's address arrive at the relay (/mail/in).

    python mail.py ready    says whether replies can come in (receiving on, and a Resend key that can read them); run it before
                            the first send
    python mail.py inbox    prints the last 30 days of email, in and out, in full: the private log is where Claude reads replies
    python mail.py send     sends the one email in $EMAIL, a JSON object {to, subject, text, key, in_reply_to}; key (any
                            short name for that email) makes a rerun harmless: the relay sends each key only once
"""
import datetime as dt, json, os, pathlib, sys, urllib.error, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import dash_ping, keys

FIELDS = ('to', 'subject', 'text', 'key', 'in_reply_to')


def relay(op, **body):
    req = urllib.request.Request(dash_ping.RELAY, data=json.dumps({'op': op, **body}).encode(), method='POST',
                                 headers={'X-Key': keys.get('SOCIAL_KEY'), 'Content-Type': 'text/plain', 'User-Agent': 'wme-mail/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'{}')
        except ValueError:
            return e.code, {'error': f'HTTP {e.code}'}


def problems(mail):
    """The problems with an email before it goes, or [] when it can be sent."""
    if not isinstance(mail, dict):
        return ['not a JSON object']
    wrong = [f'no {k}' for k in ('to', 'subject', 'text', 'key') if not str(mail.get(k) or '').strip()]
    to = str(mail.get('to') or '')
    if to and (',' in to or ';' in to or to.count('@') != 1):
        wrong.append('one address only')
    return wrong + [f'unknown field {k}' for k in mail if k not in FIELDS]


def send(raw):
    try:
        mail = json.loads(raw or '')
    except ValueError:
        mail = None
    wrong = problems(mail)
    if wrong:
        print('not sent:', ', '.join(wrong))
        return False
    status, out = relay('mail_send', **{k: mail[k] for k in FIELDS if mail.get(k)})
    if status == 200:
        print('already sent before, not sent again:' if out.get('again') else 'sent:', out.get('id'), 'to', mail['to'])
        return True
    print('not sent:', status, out.get('error'))
    return False


def ready():
    status, out = relay('mail_ready')
    if status != 200:
        print('not checked:', status, out.get('error'))
        return False
    key = out.get('key')
    print('Resend key:', {'full': 'can send and read replies', 'sending only': "can send but can't read replies: make a "
          'Full access key in Resend and save it as RESEND_KEY in Cloudflare'}.get(key, key))
    if key == 'full':
        print(f"{out['domain']}:", 'sending', out.get('sending'), '| receiving', out.get('receiving'), '| status', out.get('status')
              if out.get('found') else 'not in Resend')
    good = key == 'full' and out.get('receiving') == 'enabled'
    print('ready: replies will come in' if good else 'not ready: replies would bounce or go unread')
    return good


def inbox():
    status, out = relay('mail_list')
    if status != 200:
        print('inbox not read:', status, out.get('error'))
        return False
    mail = out.get('mail') or []
    for m in reversed(mail):
        when = dt.datetime.fromtimestamp(m['at'] / 1000, dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        print('=' * 72)
        print(('IN   from ' if m['dir'] == 'in' else 'OUT  to ') + m['peer'], '|', when, '| id', m['id'])
        print('Subject:', m['subject'])
        if (m.get('data') or {}).get('message_id'):
            print('Message-ID:', m['data']['message_id'], '(answer with in_reply_to set to this)')
        if (m.get('data') or {}).get('attachments'):
            print('Attachments:', ', '.join(m['data']['attachments']))
        print()
        print(m['body'])
    print('=' * 72)
    print(len(mail), 'emails in the last 30 days')
    return True


if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'inbox'
    ok = {'send': lambda: send(os.environ.get('EMAIL', '')), 'inbox': inbox, 'ready': ready}.get(mode, lambda: print('mode is ready, inbox or send'))()
    sys.exit(0 if ok else 1)
