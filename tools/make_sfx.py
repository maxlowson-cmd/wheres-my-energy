"""Render the Reels' sound-effect bank with earshot (github.com/Leonxlnx/earshot, MIT; what it renders is ours to use,
no credit needed, learned from public-domain recordings). Run once by hand, not in Actions:

    python -m venv /tmp/eshot && /tmp/eshot/bin/pip install "earshot @ git+https://github.com/Leonxlnx/earshot"
    python tools/make_sfx.py /tmp/eshot/bin/earshot

Writes social/sfx/<role>-<n>.wav and social/sfx/sfx.json, which records where each sound's loudest moment falls, so
soundtrack.effects() can land that moment exactly on a scene cut or a number appearing."""
import json, pathlib, subprocess, sys, tempfile
import imageio_ffmpeg

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'social' / 'sfx'

# role -> earshot design ids. cut: a scene changes. reveal: the payoff number lands. rise: builds into the reveal.
# hook: the very first frame, a power switch thrown (it's an energy page). ask: the end question appears.
BANK = {
    'cut': ['whoosh_fast/crisp', 'whoosh_fast/heavy', 'whoosh/airy', 'send/swoosh', 'dash/air', 'whoosh/stick'],
    'reveal': ['title/bag', 'title/door', 'logo/bag', 'thump/door', 'impact/punch', 'sub_drop/punch'],
    'rise': ['riser/build', 'riser/snatch', 'riser/dark', 'rise/breath', 'reverse_swell/cymbal', 'reverse_swell/short'],
    'hook': ['switch/industrial', 'switch/wall', 'switch/panel', 'toggle/rocker_on'],
    'ask': ['notify/pop', 'like/pop', 'receive/cork', 'tick/glass'],
}
KEEP = 1.2  # seconds kept after the loudest moment (long boom tails would sit under the next line of voice)
TAKES = 2  # two different takes of each, so the same Reel format doesn't sound identical every day


def main(earshot):
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob('*.wav'):
        old.unlink()
    made = {}
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    tmp = pathlib.Path(tempfile.mkdtemp())
    for role, ids in BANK.items():
        n = 0
        for sid in ids:
            for take in range(TAKES):
                name = f'{role}-{n:02d}.wav'
                res = subprocess.run([earshot, 'make', '--sound', sid, '--seed', str(take), '--mono', '--json', '-o', str(tmp / name)],
                                     capture_output=True, text=True, check=True)
                info = json.loads(res.stdout)['takes'][0]
                if not info['checks']['ok'] or (role == 'cut' and info['peak_s'] > .4):  # a whoosh must peak fast to sit on a cut
                    print('skip', sid, take, info['checks'], info['peak_s'])
                    continue
                keep = min(info['dur_s'], info['peak_s'] + KEEP)
                # 44.1 kHz 16-bit like the rest of the Reel's sound, cut short with a fade so the files stay small
                subprocess.run([ff, '-y', '-loglevel', 'error', '-i', str(tmp / name), '-t', f'{keep:.3f}',
                                '-af', f'afade=t=out:st={max(0, keep - .08):.3f}:d=0.08', '-ar', '44100', '-ac', '1', '-c:a', 'pcm_s16le', str(OUT / name)], check=True)
                info['dur_s'] = keep
                made.setdefault(role, []).append({'file': name, 'id': sid, 'seed': take, 'seconds': round(info['dur_s'], 3),
                                                  'peak': round(info['peak_s'], 3), 'lufs': round(info['lufs_max'], 1)})
                print(name, sid, take, f"{info['dur_s']:.2f}s peak {info['peak_s']:.2f}s")
                n += 1
    (OUT / 'sfx.json').write_text(json.dumps(made, indent=1) + '\n', newline='\r\n')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'earshot')
