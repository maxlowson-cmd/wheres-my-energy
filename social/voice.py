"""Voiceovers for Reels. ElevenLabs when the ELEVENLABS_API_KEY secret is set (a natural British voice); otherwise Piper,
a free voice that runs on the machine (its model is downloaded once per run). say(text, path) writes a WAV and returns
its length in seconds, or None when no voice could be made, so a Reel never fails for want of a voice."""
import json, os, pathlib, subprocess, urllib.request, wave

ELEVEN_VOICE = os.environ.get('ELEVENLABS_VOICE') or 'JBFqnCBsd6RMkjVDRZzb'  # George: warm, British, calm
ELEVEN_MODEL = 'eleven_multilingual_v2'
PIPER_VOICE = 'en_GB-cori-high'  # a clear British voice from the Piper voices collection
PIPER_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/cori/high/'
CACHE = pathlib.Path(os.environ.get('WME_VOICE_CACHE') or pathlib.Path.home() / '.cache' / 'wme-voice')


def eleven(text, out):
    key = os.environ.get('ELEVENLABS_API_KEY')
    if not key:
        return False
    req = urllib.request.Request(f'https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}?output_format=mp3_44100_128', method='POST',
                                 data=json.dumps({'text': text, 'model_id': ELEVEN_MODEL, 'voice_settings': {'stability': .45, 'similarity_boost': .8, 'style': .25}}).encode(),
                                 headers={'xi-api-key': key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
    with urllib.request.urlopen(req, timeout=60) as r:
        mp3 = r.read()
    tmp = out.with_suffix('.mp3')
    tmp.write_bytes(mp3)
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error', '-i', str(tmp), '-ar', '44100', '-ac', '1', str(out)], check=True)
    return True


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
    with wave.open(str(out), 'wb') as w:
        voice.synthesize_wav(text, w)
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
