"""A short electronic backing track, made from scratch, for Reels when social/music has no chosen tracks.

Reels with sound reach more people than silent ones, and a silent Reel reads as unfinished. This is the stand-in: a
four-on-the-floor kick, off-beat hats, a bass line and soft chords, with the chords ducking under the kick. It is original
(nothing sampled), so there is no licence to worry about. Tracks saved into social/music always win over it.
Each Reel gets a different key, chords and tempo, chosen by `n`, so back-to-back Reels don't sound the same.
"""
import math, pathlib, wave
import numpy as np

RATE = 44100
TEMPOS = (118, 124, 112, 128, 120)
# chord progressions as semitone offsets from the key's root (minor-ish, upbeat), four bars each
PROGRESSIONS = (
    ((0, 3, 7), (-4, 0, 3), (-9, -5, -2), (-2, 2, 5)),   # i  VI  III  VII
    ((0, 3, 7), (-2, 2, 5), (-4, 0, 3), (-5, -2, 2)),    # i  VII VI   v
    ((0, 4, 7), (-3, 0, 4), (-7, -3, 0), (-5, -1, 2)),   # I  vi  IV   V
)
ROOTS = (57, 55, 60, 52, 53)  # MIDI notes: A3, G3, C4, E3, F3


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _env(n, attack, decay):
    t = np.arange(n) / RATE
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


def _kick(n):
    t = np.arange(n) / RATE
    freq = 45 + 110 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t * 7.5)


def _hat(n, rng):
    noise = rng.standard_normal(n)
    noise = np.diff(noise, prepend=0)  # tilt towards the top end
    return noise * _env(n, .001, .03) * .25


def _saw(f, n, voices=3, detune=.006):
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for v in range(voices):
        ff = f * (1 + detune * (v - (voices - 1) / 2))
        out += 2 * ((t * ff + v / voices) % 1) - 1
    return out / voices


def _lowpass(x, cutoff):
    a = math.exp(-2 * math.pi * cutoff / RATE)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):  # one-pole; short tracks, so plain Python is fast enough
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def make(n=0, seconds=20.0):
    """Returns (samples as float32 stereo array, bpm)."""
    rng = np.random.default_rng(1000 + n)
    bpm = TEMPOS[n % len(TEMPOS)]
    prog = PROGRESSIONS[(n // len(TEMPOS) + n) % len(PROGRESSIONS)]
    root = ROOTS[(n * 2) % len(ROOTS)]
    beat = 60 / bpm
    total = int(seconds * RATE)
    drums, bass, pads, duck = (np.zeros(total) for _ in range(4))
    nb = int(seconds / beat) + 1
    kick, k_len = _kick(int(.45 * RATE)), int(.45 * RATE)
    for b in range(nb):
        at = int(b * beat * RATE)
        if at >= total:
            break
        end = min(total, at + k_len)
        drums[at:end] += kick[:end - at] * .9
        d_len = min(total - at, int(beat * RATE))
        duck[at:at + d_len] = np.maximum(duck[at:at + d_len], np.exp(-np.arange(d_len) / RATE / (beat * .28)))
        off = int((b + .5) * beat * RATE)  # the hat sits between the kicks
        if off < total:
            h = _hat(min(total - off, int(.08 * RATE)), rng)
            drums[off:off + len(h)] += h
        if b % 4 in (1, 3):  # a clap-ish noise burst on 2 and 4
            c = rng.standard_normal(min(total - at, int(.12 * RATE))) * _env(min(total - at, int(.12 * RATE)), .002, .05) * .18
            drums[at:at + len(c)] += c
    bar = 4 * beat
    for k in range(int(seconds / bar) + 1):
        chord = prog[k % 4]
        at = int(k * bar * RATE)
        if at >= total:
            break
        n_bar = min(total - at, int(bar * RATE))
        pad = sum(_saw(hz(root + 12 + s), n_bar, voices=4, detune=.008) for s in chord) / 3
        pads[at:at + n_bar] += pad * _env(n_bar, .25, bar * 2) * .32
        for e in range(8):  # bass: off-beat eighths on the chord's root
            if e % 2 == 0:
                continue
            s0 = at + int(e * beat / 2 * RATE)
            if s0 >= total:
                break
            ln = min(total - s0, int(beat / 2 * RATE * .9))
            bass[s0:s0 + ln] += _saw(hz(root - 12 + chord[0]), ln, voices=2) * _env(ln, .005, .12) * .5
    pads = _lowpass(pads, 1800)
    bass = _lowpass(bass, 420)
    side = 1 - .65 * duck
    mono = drums + (bass + pads) * side
    left = mono + .12 * pads * side  # a little width from the chords; drums and bass stay in the middle
    right = mono - .12 * pads * side
    fade = np.minimum(1, np.minimum(np.arange(total), total - np.arange(total)) / (.02 * RATE))
    out = np.stack([left, right], axis=1) * fade[:, None]
    out *= .89 / max(1e-9, np.abs(out).max())
    return out.astype(np.float32), bpm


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
    print(out, write(out, int(sys.argv[2]) if len(sys.argv) > 2 else 0), 'bpm')
