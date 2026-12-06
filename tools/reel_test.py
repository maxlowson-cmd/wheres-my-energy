"""Make test Reels on GitHub without posting, download them, and save a contact sheet of frames for each.
Usage: python tools/reel_test.py <commit> [format[:style] ...]   (formats: two homes guess race day clock; styles: dark light sunrise)
Saves tools/preview/reel_<format>.mp4 and tools/preview/reel_<format>_frames.png. Prints statuses only."""
import io, json, pathlib, subprocess, sys, time, urllib.error, urllib.request, zipfile
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import social_keys as K
import imageio_ffmpeg
from PIL import Image

R = 'https://api.github.com/repos/maxlowson-cmd/wheres-my-energy'
H = {'Authorization': f'Bearer {K.github()[0]}', 'Accept': 'application/vnd.github+json', 'User-Agent': 'wme-test/1.0'}
OUT = HERE / 'preview'
OUT.mkdir(exist_ok=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


op = urllib.request.build_opener(NoRedirect)


def api(path, method='GET', body=None, raw=False):
    req = urllib.request.Request(R + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=H)
    try:
        with op.open(req, timeout=120) as r:
            d = r.read()
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 307):
            raise
        with urllib.request.urlopen(e.headers['Location'], timeout=180) as r:
            d = r.read()
    return d if raw else (json.loads(d) if d else None)


sha, formats = sys.argv[1], sys.argv[2:] or ['two', 'guess', 'day']
for _ in range(60):
    b = api('/actions/workflows/build.yml/runs?per_page=1')['workflow_runs'][0]
    if b['head_sha'].startswith(sha) and b['status'] == 'completed':
        break
    time.sleep(15)
print('site build', b['conclusion'])
ff = imageio_ffmpeg.get_ffmpeg_exe()
for spec in formats:
    fmt, _, style = spec.partition(':')
    before = api('/actions/workflows/social.yml/runs?per_page=1')['total_count']
    api('/actions/workflows/social.yml/dispatches', 'POST', {'ref': 'main', 'inputs': {'dry_run': '1', 'reel': '1', 'reel_format': fmt, 'reel_style': style}})
    run = None
    for _ in range(90):
        time.sleep(10)
        d = api('/actions/workflows/social.yml/runs?per_page=1')
        if d['total_count'] > before and d['workflow_runs'][0]['status'] == 'completed':
            run = d['workflow_runs'][0]
            break
    print(fmt, 'run', run and run['conclusion'])
    job = api(f"/actions/runs/{run['id']}/jobs")['jobs'][0]
    log = api(f"/actions/jobs/{job['id']}/logs", raw=True).decode(errors='replace')
    for line in log.splitlines():
        if 'reel' in line.lower() and ('made' in line or 'not' in line) or 'Traceback' in line or 'Error' in line[29:60]:
            print('  ', line[29:][:220])
    arts = api(f"/actions/runs/{run['id']}/artifacts")['artifacts']
    if not arts:
        continue
    z = zipfile.ZipFile(io.BytesIO(api(f"/actions/artifacts/{arts[0]['id']}/zip", raw=True)))
    if 'reel.mp4' not in z.namelist():
        print('  no video')
        continue
    tag = f'{fmt}_{style}' if style else fmt
    mp4 = OUT / f'reel_{tag}.mp4'
    mp4.write_bytes(z.read('reel.mp4'))
    info = subprocess.run([ff, '-i', str(mp4)], capture_output=True, text=True).stderr
    dur = [l.strip() for l in info.splitlines() if 'Duration' in l]
    print('  ', mp4.name, mp4.stat().st_size, dur[0][:40] if dur else '')
    frames = []
    for s in [0.5, 1.2, 2.0, 3.4, 4.5, 6.0, 7.5, 9.0, 10.5, 11.8]:
        png = OUT / f'_f{s}.png'
        subprocess.run([ff, '-y', '-loglevel', 'error', '-ss', str(s), '-i', str(mp4), '-frames:v', '1', '-vf', 'scale=270:-1', str(png)], check=False)
        if png.exists():
            frames.append(Image.open(png).convert('RGB'))
    cols = 5
    sheet = Image.new('RGB', (cols * 276, ((len(frames) + cols - 1) // cols) * 486), (128, 128, 128))
    for n, im in enumerate(frames):
        sheet.paste(im, ((n % cols) * 276, (n // cols) * 486))
    sheet.save(OUT / f'reel_{tag}_frames.png')
    for p in OUT.glob('_f*.png'):
        p.unlink()
