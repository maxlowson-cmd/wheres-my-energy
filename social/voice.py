"""Voiceovers for Reels. ElevenLabs when the ELEVENLABS_API_KEY secret is set (a natural British voice); otherwise Piper,
a free voice that runs on the machine (its model is downloaded once per run). say(text, path) writes a WAV and returns
its length in seconds, or None when no voice could be made, so a Reel never fails for want of a voice."""
import base64, json, os, pathlib, subprocess, urllib.request, wave

ELEVEN_VOICE = os.environ.get('ELEVENLABS_VOICE') or 'JBFqnCBsd6RMkjVDRZzb'  # George: warm, British, calm
ELEVEN_MODEL = 'eleven_multilingual_v2'
PIPER_VOICE = 'en_GB-cori-high'  # a clear British voice from the Piper voices collection
PIPER_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/'
CACHE = pathlib.Path(os.environ.get('WME_VOICE_CACHE') or pathlib.Path.home() / '.cache' / 'wme-voice')


SPEED = 1.12  # short-form explainers talk briskly; a slow voice is a reason to scroll on


def eleven(text, out):
    """ElevenLabs, with the time each character is spoken, saved beside the WAV as words (for the on-screen captions)."""
    key = os.environ.get('ELEVENLABS_API_KEY')
    if not key:
        return False
    req = urllib.request.Request(f'https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}/with-timestamps?output_format=mp3_44100_128', method='POST',
                                 data=json.dumps({'text': text, 'model_id': ELEVEN_MODEL, 'voice_settings': {'stability': .3, 'similarity_boost': .8, 'style': .55, 'speed': SPEED}}).encode(),
                                 headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        got = json.loads(r.read())
    tmp = out.with_suffix('.mp3')
    tmp.write_bytes(base64.b64decode(got['audio_base64']))
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error', '-i', str(tmp), '-ar', '44100', '-ac', '1', str(out)], check=True)
    a = got.get('alignment') or {}
    if a.get('characters'):
        words_file(out).write_text(json.dumps(words_from(a['characters'], a['character_start_times_seconds'], a['character_end_times_seconds'])))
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
        voice.synthesize_wav(text, w)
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
                print('voice', engine.__name__, f'{length(out):.1f}s', text[:40])
                return length(out)
        except Exception as e:
            print('voice', engine.__name__, 'failed:', str(e)[:120])
    return None


def which():
    return 'elevenlabs' if os.environ.get('ELEVENLABS_API_KEY') else 'piper'
