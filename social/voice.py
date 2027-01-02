"""Voiceovers for Reels. ElevenLabs when the ELEVENLABS_API_KEY secret is set (a natural British voice); otherwise Piper,
a free voice that runs on the machine (its model is downloaded once per run). say(text, path) writes a WAV and returns
its length in seconds, or None when no voice could be made, so a Reel never fails for want of a voice."""
import re, base64, json, os, pathlib, subprocess, urllib.request, wave

VOICES = {  # Max, 22 Dec: "play around with different voices". Reels take turns (agent.voice_turn) and log |voice:<name>,
    'daniel': 'onwK4e9ZLuTAKqWW03F9',   # so views can be compared by voice. British newsreader
    'alice': 'Xb7hH8MSUJpSbSDYk0k2',    # clear British female
    'lily': 'pFZP5JQG7iQjIQuC4Bku',     # warm British female. Max, 24 Dec: "Make sure all reels have a British voice", so
    #   Charlie (Australian, IKne3meq5aSn9XLyUdCD) is out; every voice here must be British (tests/test_voice.py checks)
    'george': 'JBFqnCBsd6RMkjVDRZzb',   # warm, calm, British: the only voice from 7 to 22 Dec, so it goes last
}
ELEVEN_VOICE = os.environ.get('ELEVENLABS_VOICE') or VOICES['george']
SPOKE = []  # which engine voiced each line this run ('eleven' or 'piper'), so the Reel can log its voice


def use(name):
    """Speak with one of VOICES from now on (a test's ELEVENLABS_VOICE still wins)."""
    global ELEVEN_VOICE
    if name in VOICES and not os.environ.get('ELEVENLABS_VOICE'):
        ELEVEN_VOICE = VOICES[name]
    SPOKE.clear()


def spoken_by():
    """The voice that read this Reel: a VOICES name, 'piper' if every line fell back to it, or None if nothing was said."""
    if not SPOKE:
        return None
    if 'eleven' not in SPOKE:
        return 'piper'
    return next((n for n, v in VOICES.items() if v == ELEVEN_VOICE), 'other')
ELEVEN_MODEL = 'eleven_multilingual_v2'
PIPER_VOICE = 'en_GB-cori-high'  # a clear British voice from the Piper voices collection
PIPER_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/'
CACHE = pathlib.Path(os.environ.get('WME_VOICE_CACHE') or pathlib.Path.home() / '.cache' / 'wme-voice')


SPEED = 1.12  # short-form explainers talk briskly; a slow voice is a reason to scroll on


ONES = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS = 'zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()


def say_int(n):
    """164 -> 'one hundred and sixty-four' (British 'and'). Max, 17 Dec: the voice read 164 as 'one six four'."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ('-' + ONES[n % 10] if n % 10 else '')
    if n < 1000:
        return ONES[n // 100] + ' hundred' + (' and ' + say_int(n % 100) if n % 100 else '')
    for size, name in ((10 ** 9, 'billion'), (10 ** 6, 'million'), (1000, 'thousand')):
        if n >= size:
            rest = n % size
            return say_int(n // size) + ' ' + name + ('' if not rest else (' and ' if rest < 100 else ' ') + say_int(rest))


def say_number(tok):
    """'164' -> words; '2,800' -> 'two thousand eight hundred'; '8.3' -> 'eight point three'; years as people say them."""
    raw = tok.replace(',', '')
    whole, _, frac = raw.partition('.')
    n = int(whole)
    if not frac and ',' not in tok and len(whole) == 4 and 1100 <= n <= 2099 and not 2000 <= n <= 2009:
        hi, lo = divmod(n, 100)
        return say_int(hi) + (' hundred' if lo == 0 else ' ' + ('oh ' + ONES[lo] if lo < 10 else say_int(lo)))
    out = say_int(n)
    return out + (' point ' + ' '.join(ONES[int(d)] for d in frac) if frac else '')


NUM = re.compile(r'(?<![\w:.])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w:])|(?<![\w:.,])\d+(?:\.\d+)?(?![\w:]|,\d)')


WIND = re.compile(r"\b([Ww])ind(?=(?:s|'s|’s|y|ier|iest)?\b)")


def say_wind(word):
    """'wind' -> 'winnd', for the voice only. Max, 2 Jan 2027: it said "whined", as in winding a clock. ElevenLabs guesses
    between the two from the words around it and got "So wind farms" and "windiest" wrong; this spelling came out right 16
    times out of 16 with two voices, where plain "wind" still went wrong."""
    return WIND.sub(r'\1innd', word)


def spell(text):
    """Numbers in words for the voice, and for each spoken word which caption word it belongs to, so captions keep the digits."""
    parts, said = [], []
    for tok in text.split():
        dec = re.fullmatch(r'(\W*)(1[1-9]\d0|20[1-9]0)s(\W*)', tok)  # '1990s' -> 'nineteen nineties'
        m = NUM.search(tok.replace('%', ''))
        if dec:
            w = say_number(dec[2])
            words = (dec[1] + (w[:-1] + 'ies' if w.endswith('y') else w + 's') + dec[3]).split()
        elif m and m.group(0):
            tok_ = tok.replace('%', ' percent')
            m = NUM.search(tok_)
            words = (tok_[:m.start()] + say_number(m.group(0)) + tok_[m.end():]).split()
        else:
            words = [say_wind(tok)]
        said += words
        parts.append((tok, len(words)))
    return ' '.join(said), parts


def unspell(words, parts):
    """Merge the timed spoken words back into the caption's own words ('one hundred and sixty-four' -> '164')."""
    if sum(n for _, n in parts) != len(words):
        return words
    out, i = [], 0
    for tok, n in parts:
        chunk = words[i:i + n]
        out.append([chunk[0][0], chunk[-1][1], tok])
        i += n
    return out


def eleven(text, out):
    """ElevenLabs, with the time each character is spoken, saved beside the WAV as words (for the on-screen captions)."""
    key = os.environ.get('ELEVENLABS_API_KEY')
    if not key:
        return False
    spoken_text, parts = spell(text)
    req = urllib.request.Request(f'https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}/with-timestamps?output_format=mp3_44100_128', method='POST',
                                 data=json.dumps({'text': spoken_text, 'model_id': ELEVEN_MODEL, 'voice_settings': {'stability': .3, 'similarity_boost': .8, 'style': .55, 'speed': SPEED}}).encode(),
                                 headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        got = json.loads(r.read())
    tmp = out.with_suffix('.mp3')
    tmp.write_bytes(base64.b64decode(got['audio_base64']))
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error', '-i', str(tmp), '-ar', '44100', '-ac', '1', str(out)], check=True)
    a = got.get('alignment') or {}
    if a.get('characters'):
        words_file(out).write_text(json.dumps(unspell(words_from(a['characters'], a['character_start_times_seconds'], a['character_end_times_seconds']), parts)))
    return True


def words_from(chars, starts, ends):
    """[[start, end, word], ...] from per-character timings."""
    words, cur = [], None
    for ch, a, b in zip(chars, starts, ends):
        if ch.isspace():
            cur = None
            continue
        if cur is None:
            cur = [a, b, '']
            words.append(cur)
        cur[1], cur[2] = b, cur[2] + ch
    return words


def words_file(out):
    return pathlib.Path(out).with_suffix('.words.json')


def guess_words(text, secs):
    """No timings from the voice: share its length between the words by their letters (close enough for 2-3 word captions)."""
    ws = text.split()
    total = sum(len(w) + 1 for w in ws) or 1
    out, at = [], 0.0
    for w in ws:
        d = secs * (len(w) + 1) / total
        out.append([at, at + d, w])
        at += d
    return out


def words(text, out, secs):
    f = words_file(out)
    return json.loads(f.read_text()) if f.exists() else guess_words(text, secs)


def piper(text, out):
    try:
        from piper import PiperVoice
    except ImportError:
        return False
    CACHE.mkdir(parents=True, exist_ok=True)
    model = CACHE / f'{PIPER_VOICE}.onnx'
    for f in (model, model.with_suffix('.onnx.json')):
        if not f.exists():
            with urllib.request.urlopen(PIPER_URL + f.name, timeout=120) as r:
                f.write_bytes(r.read())
    voice = PiperVoice.load(str(model))
    raw = out.with_suffix('.raw.wav')
    with wave.open(str(raw), 'wb') as w:
        voice.synthesize_wav(spell(text)[0], w)
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error', '-i', str(raw), '-af', f'atempo={SPEED}', str(out)], check=True)
    return True


def length(path):
    with wave.open(str(path), 'rb') as w:
        return w.getnframes() / w.getframerate()


def say(text, out):
    out = pathlib.Path(out)
    for engine in (eleven, piper):
        try:
            if engine(text, out):
                if not words_file(out).exists():  # no timings: the captions still show the words as said, dates and all
                    words_file(out).write_text(json.dumps(guess_words(text, length(out))))
                SPOKE.append(engine.__name__)
                print('voice', engine.__name__, f'{length(out):.1f}s', text[:40])
                return length(out)
        except Exception as e:
            print('voice', engine.__name__, 'failed:', str(e)[:120])
    return None


def which():
    return 'elevenlabs' if os.environ.get('ELEVENLABS_API_KEY') else 'piper'
