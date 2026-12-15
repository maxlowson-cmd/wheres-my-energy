"""Short original backing tracks, made from scratch, for Reels when social/music has no chosen tracks.

Reels with sound reach more people than silent ones, and a silent Reel reads as unfinished. Nothing is sampled, so there
is no licence to worry about. Tracks saved into social/music always win over these.

There are four styles, each with its own drums, instruments and feel:
  house      four-on-the-floor kick, off-beat open hats, pumping chords, a plucked hook
  lofi       laid-back swung beat, warm electric piano, round bass, a little vinyl crackle
  synthwave  big snare, running 16th-note arpeggio, pulsing bass, wide pad
  pop        bouncy kick pattern, claps, shaker, bell melody, chord stabs
`n` picks the style, key, chords, tempo and melody, so two Reels rarely sound alike.
"""
import math, pathlib, wave
import numpy as np

RATE = 44100
STYLES = ('house', 'lofi', 'synthwave', 'pop')
TEMPO = {'house': (120, 124, 126, 122), 'lofi': (100, 104, 98, 102), 'synthwave': (110, 114, 108, 116), 'pop': (118, 124, 112, 128)}
TEMPOS = tuple(sorted({b for v in TEMPO.values() for b in v}))  # every tempo used, for tests
# chord progressions as scale-degree triads in a minor key (0 = the key's root), four bars each
PROGRESSIONS = (
    ((0, 3, 7), (-4, 0, 3), (-9, -5, -2), (-2, 2, 5)),   # i  VI  III  VII
    ((0, 3, 7), (-2, 2, 5), (-4, 0, 3), (-5, -2, 2)),    # i  VII VI   v
    ((-4, 0, 3), (-2, 2, 5), (0, 3, 7), (0, 3, 7)),      # VI VII i    i
    ((0, 3, 7), (5, 8, 12), (-4, 0, 3), (-2, 2, 5)),     # i  iv  VI   VII
)
ROOTS = (57, 55, 60, 52, 53, 50, 58)  # A3 G3 C4 E3 F3 D3 Bb3
PENTA = (0, 3, 5, 7, 10, 12, 15)      # minor pentatonic, for melodies that can't clash


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _t(n):
    return np.arange(n) / RATE


def _env(n, attack, decay):
    t = _t(n)
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


def lowpass(x, cutoff, order=2):
    """A gentle low-pass, done in the frequency domain so it's fast without scipy."""
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    spec /= np.sqrt(1 + (f / cutoff) ** (2 * order))
    return np.fft.irfft(spec, len(x))


def highpass(x, cutoff):
    return x - lowpass(x, cutoff, 1)


# ---- sounds -------------------------------------------------------------------------------------------------------
def kick(punch=1.0, length=.45):
    t = _t(int(length * RATE))
    f = 44 + 120 * punch * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / RATE) * np.exp(-t * (6.5 / length * .45))


def snare(rng, tone=185, length=.22, body=.5):
    n = int(length * RATE)
    noise = highpass(rng.standard_normal(n), 1200) * _env(n, .001, length * .3)
    return noise * .8 + np.sin(2 * np.pi * tone * _t(n)) * _env(n, .001, .05) * body


def clap(rng):
    n = int(.18 * RATE)
    burst = np.zeros(n)
    for k, d in enumerate((0, .011, .022)):  # three quick hands
        s = int(d * RATE)
        m = n - s
        burst[s:] += rng.standard_normal(m) * _env(m, .001, .012 if k < 2 else .06)
    return highpass(burst, 900) * .7


def hat(rng, length=.05, open_=False):
    n = int((.22 if open_ else length) * RATE)
    return highpass(rng.standard_normal(n), 7000) * _env(n, .001, .09 if open_ else length * .45)


def saw(f, n, voices=3, detune=.007):
    t = _t(n)
    out = np.zeros(n)
    for v in range(voices):
        ff = f * (1 + detune * (v - (voices - 1) / 2))
        out += 2 * ((t * ff + v / voices) % 1) - 1
    return out / voices


def square(f, n):
    return np.sign(np.sin(2 * np.pi * f * _t(n))) * .7


def epiano(f, n):
    t = _t(n)
    tone = np.sin(2 * np.pi * f * t) + .35 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 6) + .15 * np.sin(2 * np.pi * 7 * f * t) * np.exp(-t * 22)
    return tone * _env(n, .004, .9) * (1 + .12 * np.sin(2 * np.pi * 4.5 * t))


def bell(f, n):
    t = _t(n)
    return (np.sin(2 * np.pi * f * t) + .5 * np.sin(2 * np.pi * 2.76 * f * t) * np.exp(-t * 5)) * _env(n, .002, .35)


def pluck(f, n):
    return lowpass(saw(f, n, 2, .004), 2500) * _env(n, .002, .16)


def sub(f, n, decay=.25):
    t = _t(n)
    return np.sin(2 * np.pi * f * t) * _env(n, .006, decay)


# ---- arranging ----------------------------------------------------------------------------------------------------
class Mix:
    def __init__(self, seconds, beat):
        self.n, self.beat = int(seconds * RATE), beat
        self.parts = {}

    def put(self, part, at_beats, sound, gain=1.0):
        buf = self.parts.setdefault(part, np.zeros(self.n))
        at = int(at_beats * self.beat * RATE)
        if at >= self.n or at < 0:
            return
        end = min(self.n, at + len(sound))
        buf[at:end] += sound[:end - at] * gain

    def get(self, part):
        return self.parts.get(part, np.zeros(self.n))


def melody(rng, bars, steps=8):
    """A short pentatonic hook, repeated with a small change every other bar."""
    motif = [int(rng.integers(0, 5)) if rng.random() < .7 else None for _ in range(steps)]
    motif[0] = 0
    out = []
    for b in range(bars):
        m = list(motif)
        if b % 2 == 1:
            k = int(rng.integers(steps // 2, steps))
            m[k] = int(rng.integers(2, 7))
        out.append(m)
    return out


def make(n=0, seconds=20.0):
    """Returns (samples as float32 stereo array, bpm)."""
    rng = np.random.default_rng(7919 * n + 13)
    style = STYLES[n % len(STYLES)]
    bpm = TEMPO[style][(n // len(STYLES)) % len(TEMPO[style])]
    prog = PROGRESSIONS[(n // 3) % len(PROGRESSIONS)]
    root = ROOTS[(n * 3 + n // 5) % len(ROOTS)]
    beat = 60 / bpm
    mx = Mix(seconds, beat)
    bars = int(seconds / (4 * beat)) + 1
    hook = melody(rng, bars)
    b_len = int(4 * beat * RATE)
    for bar in range(bars):
        chord, at = prog[bar % 4], bar * 4
        notes = [root + s for s in chord]
        if style == 'house':
            for q in range(4):
                mx.put('drums', at + q, kick(1.0), .95)
                mx.put('duck', at + q, np.exp(-_t(int(beat * RATE)) / (beat * .3)))
                mx.put('drums', at + q + .5, hat(rng, open_=True), .22)
            for q in (1, 3):
                mx.put('drums', at + q, clap(rng), .5)
            for q in range(4):
                mx.put('bass', at + q + .5, lowpass(saw(hz(notes[0] - 12), int(beat * .45 * RATE), 2), 500) * _env(int(beat * .45 * RATE), .004, .12), .7)
            mx.put('keys', at, sum(saw(hz(x + 12), b_len, 4, .009) for x in notes) / 3 * _env(b_len, .2, 6), .3)
            for s, deg in enumerate(hook[bar]):
                if deg is not None:
                    mx.put('lead', at + s / 2, pluck(hz(root + 12 + PENTA[deg]), int(.4 * RATE)), .35)
        elif style == 'lofi':
            swing = .58  # the off-beat lands late: the lazy feel
            for q, g in ((0, 1.0), (2.5, .8)):
                mx.put('drums', at + q, kick(.6, .5), g * .9)
            for q in (1, 3):
                mx.put('drums', at + q, snare(rng, 200, .25, .35), .45)
            for q in range(4):
                for half, g in ((0, .16), (swing, .1)):
                    mx.put('drums', at + q + half, hat(rng, .04), g)
            for x in notes + [root + prog[bar % 4][0] + 10]:  # a seventh on top makes it jazzy
                mx.put('keys', at, epiano(hz(x + 12), b_len), .22)
                mx.put('keys', at + 2.5, epiano(hz(x + 12), int(beat * 1.5 * RATE)), .12)
            mx.put('bass', at, sub(hz(notes[0] - 12), int(beat * 1.8 * RATE), .6), .55)
            mx.put('bass', at + 2.5, sub(hz(notes[0] - 12 + (7 if bar % 2 else 0)), int(beat * 1.2 * RATE), .4), .45)
            for s, deg in enumerate(hook[bar]):
                if deg is not None and s % 2 == 0:
                    mx.put('lead', at + s / 2 + (swing - .5 if s % 2 else 0), epiano(hz(root + 24 + PENTA[deg]), int(.6 * RATE)), .12)
        elif style == 'synthwave':
            for q in (0, 2):
                mx.put('drums', at + q, kick(1.1, .5), .95)
                mx.put('duck', at + q, np.exp(-_t(int(beat * RATE)) / (beat * .4)))
            for q in (1, 3):
                mx.put('drums', at + q, snare(rng, 170, .5, .6), .55)
            for q in range(8):
                mx.put('drums', at + q / 2, hat(rng, .03), .12)
            arp = [notes[0], notes[1], notes[2], notes[1] + 12]
            for s in range(16):
                mx.put('lead', at + s / 4, lowpass(square(hz(arp[s % 4] + 12), int(beat / 4 * RATE)), 1800 + 900 * math.sin(bar + s / 4)) * _env(int(beat / 4 * RATE), .002, .08), .2)
            for s in range(8):
                mx.put('bass', at + s / 2, lowpass(saw(hz(notes[0] - 12), int(beat / 2 * .8 * RATE), 2), 350) * _env(int(beat / 2 * .8 * RATE), .003, .14), .65)
            mx.put('keys', at, lowpass(sum(saw(hz(x), b_len, 5, .012) for x in notes) / 3, 1400) * _env(b_len, .5, 8), .28)
        else:  # pop
            for q in (0, 1.5, 2):
                mx.put('drums', at + q, kick(.9, .4), .9)
            for q in (1, 3):
                mx.put('drums', at + q, clap(rng), .55)
            for s in range(16):
                mx.put('drums', at + s / 4, hat(rng, .025), .07 + .05 * (s % 2))
            for q in range(4):
                mx.put('keys', at + q + .5, sum(pluck(hz(x + 12), int(.3 * RATE)) for x in notes) / 3, .45)
            mx.put('bass', at, sub(hz(notes[0] - 12), int(beat * 1.4 * RATE), .35), .6)
            mx.put('bass', at + 1.5, sub(hz(notes[0] - 12), int(beat * 1.4 * RATE), .35), .5)
            mx.put('bass', at + 3, sub(hz(notes[0]), int(beat * .9 * RATE), .25), .4)
            for s, deg in enumerate(hook[bar]):
                if deg is not None:
                    mx.put('lead', at + s / 2, bell(hz(root + 24 + PENTA[deg]), int(.5 * RATE)), .18)
    duck = np.clip(mx.get('duck'), 0, 1)
    side = 1 - .6 * duck
    drums, bass, keys, lead = mx.get('drums'), mx.get('bass'), mx.get('keys') * side, mx.get('lead')
    if style == 'lofi':
        keys, lead = lowpass(keys, 2600), lowpass(lead, 3000)
        drums = lowpass(drums, 6000) + (rng.random(mx.n) < .0004) * rng.standard_normal(mx.n) * .15  # vinyl crackle
    bass = bass * side
    mid = drums + bass + .7 * keys + lead
    delay = int(beat * .75 * RATE)  # a little echo on the hook, panned, for width
    echo = np.zeros(mx.n)
    echo[delay:] = lead[:-delay] * .35
    left, right = mid + .25 * keys + echo, mid - .1 * keys + np.roll(echo, delay // 3)
    total = mx.n
    fade = np.minimum(1, np.minimum(np.arange(total), total - np.arange(total)) / (.02 * RATE))
    out = np.stack([left, right], axis=1) * fade[:, None]
    out = np.tanh(out / max(1e-9, np.abs(out).max()) * 1.6)  # glue it together, like a bus compressor
    out *= .89 / max(1e-9, np.abs(out).max())
    return out.astype(np.float32), bpm


def _sweep(n, f0, f1, rng):
    """Noise through a band that slides from f0 to f1 Hz: the air of a whoosh or riser."""
    noise = rng.standard_normal(n)
    out, step = np.zeros(n), 2048
    for s in range(0, n, step):
        f = f0 + (f1 - f0) * s / max(n - 1, 1)
        seg = noise[s:s + step]
        out[s:s + len(seg)] = highpass(lowpass(seg, f * 1.6), f * .6)
    return out / (np.abs(out).max() or 1)


def whoosh(rng, length=.45):
    n = int(length * RATE)
    t = np.linspace(0, 1, n)
    return _sweep(n, 600, 4500, rng) * np.sin(np.pi * t) ** 2 * .55


def riser(rng, length=1.4):
    n = int(length * RATE)
    t = np.linspace(0, 1, n)
    tone = np.sin(2 * np.pi * np.cumsum(220 + 660 * t ** 2) / RATE) * .25
    return (_sweep(n, 300, 6000, rng) * .6 + tone) * t ** 2.2 * .6


def hit(length=1.2):
    t = _t(int(length * RATE))
    boom = np.sin(2 * np.pi * np.cumsum(90 * np.exp(-t * 3) + 38) / RATE) * np.exp(-t * 3.2)
    return np.tanh(boom * 1.8) * .8


SFX = pathlib.Path(__file__).resolve().parent / 'sfx'
# how loud each kind of sound peaks in the effects track (it goes under the voice and over the music)
LEVEL = {'hook': .55, 'cut': .42, 'rise': .45, 'reveal': .7, 'ask': .45}


def _wav(path):
    with wave.open(str(path), 'rb') as w:
        x = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(float) / 32768
        if w.getnchannels() == 2:
            x = x.reshape(-1, 2).mean(1)
    return x


def bank():
    """The sound-effect bank (social/sfx, rendered by tools/make_sfx.py with earshot from public-domain recordings):
    {role: [{file, peak, ...}]}. Empty when the folder is missing, and the made-in-code sounds stand in."""
    try:
        import json
        return json.loads((SFX / 'sfx.json').read_text())
    except (OSError, ValueError):
        return {}


def _pick(sounds, role, rng):
    """One sound for a role and the second of it that should land on the moment (its loudest point)."""
    kinds = sounds.get(role) or []
    if not kinds:
        return None, 0
    k = kinds[int(rng.integers(len(kinds)))]
    x = _wav(SFX / k['file'])
    return x / (np.abs(x).max() or 1) * LEVEL[role], loudest(x)


def loudest(x, window=.01):
    """The second at which a sound is loudest (10 ms windows, so one sharp sample doesn't decide it)."""
    w = int(window * RATE)
    if len(x) < 2 * w:
        return 0.0
    env = np.convolve(x ** 2, np.ones(w) / w, 'same')
    return int(np.argmax(env)) / RATE


def effects(path, seconds, cuts, reveal=None, seed=0, hook=None, ask=None, voices=()):
    """A track of sound effects for a voiced Reel, each one's loudest moment landing on its moment: a power switch on the
    first frame (hook), a whoosh on each scene cut, a riser that builds into a hit as the payoff lands (reveal), and a pop
    as the end question appears (ask). Real recorded sounds from the bank, else made in code. voices: (start, wav) pairs,
    so no effect drowns a spoken word. Writes a mono 16-bit WAV as long as the Reel and returns its path; the check's
    report is in path.with_suffix('.json')."""
    import json
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE) + RATE
    sounds, placed = bank(), []
    def lay(role, at, made=None):
        x, peak = _pick(sounds, role, rng)
        if x is None:
            if made is None:
                return
            x, peak = made()
        if role == 'hook':
            at = max(at, peak)  # the switch's click right on the first frame
        placed.append({'role': role, 'at': round(at, 3), 'start': int(round((at - peak) * RATE)), 'x': x})
    if hook is not None:
        lay('hook', hook)
    for at in cuts:
        lay('cut', at, lambda: (whoosh(rng), .225))
    if reveal is not None:
        lay('rise', reveal, lambda: (riser(rng), 1.4))
        lay('reveal', reveal, lambda: (hit(), 0.0))
    if ask is not None:
        lay('ask', ask)
    out, report = mix(n, placed, voices)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes((out * 32767).astype('<i2').tobytes())
    pathlib.Path(path).with_suffix('.json').write_text(json.dumps(report))
    print('sfx', report['summary'])
    return path


def _voice_level(n, voices, w):
    """The spoken voice's loudness in each window of w samples, as encode_reel lays it in (x1.6)."""
    lvl = np.zeros(n // w + 1)
    for at, wav_path in voices:
        try:
            v = _wav(wav_path)
        except (OSError, wave.Error, EOFError):
            continue
        s = int(at * RATE)
        for i in range(0, len(v) - w, w):
            k = (s + i) // w
            if 0 <= k < len(lvl):
                lvl[k] = max(lvl[k], np.sqrt(np.mean(v[i:i + w] ** 2)) * 1.6)
    return lvl


def mix(n, placed, voices=(), window=.05):
    """Lay the effects, then listen back the way earshot checks a cut (github.com/Leonxlnx/earshot): does each sound's
    loudest moment fall on its moment (within 40 ms; a video frame is 33 ms), and does it drown a spoken word? An
    effect louder than the words under it (once a word is under way) is turned down until it sits 6 dB below them.
    Returns (track, report)."""
    w = int(window * RATE)
    voice = _voice_level(n, voices, w)
    out, off, misses, quieter = np.zeros(n), [], [], 0
    for e in placed:
        x, s = e['x'], e['start']
        a, b = max(0, s), min(n, s + len(x))
        if b <= a:
            continue
        seg, g = x[a - s:b - s], 1.0
        for i in range(0, len(seg) - w, w):
            k = (a + i) // w
            v = voice[k] if k < len(voice) else 0
            if v < .03 or k == 0 or voice[k - 1] < .03:  # a gap, or the very start of a line (the whoosh leads the voice in)
                continue
            fx = np.sqrt(np.mean(seg[i:i + w] ** 2)) * .9
            if fx > v * .5:
                g = min(g, v * .5 / fx)
        if g < 1:
            quieter += 1
        out[a:b] += seg * g
        got = a / RATE + loudest(seg)
        off.append(abs(got - e['at']))
        if off[-1] > .04:
            misses.append(f"{e['role']} at {e['at']:.2f}s peaks at {got:.2f}s")
    top = float(np.abs(out).max())
    if top > .98:
        out *= .98 / top
    summary = f"{len(placed)} sounds, worst timing {1000 * max(off, default=0):.0f} ms, {quieter} turned down under the voice" + (f", MISSED: {'; '.join(misses)}" if misses else '')
    return out, {'sounds': [{'role': e['role'], 'at': e['at']} for e in placed], 'worst_ms': round(1000 * max(off, default=0)),
                 'misses': misses, 'quieter': quieter, 'summary': summary}


def write(path, n=0, seconds=20.0):
    """Write the track as a 16-bit WAV. Returns its bpm."""
    samples, bpm = make(n, seconds)
    pcm = (np.clip(samples, -1, 1) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return bpm


if __name__ == '__main__':
    import sys
    out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else 'soundtrack.wav')
    k = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    print(out, STYLES[k % len(STYLES)], write(out, k), 'bpm')
