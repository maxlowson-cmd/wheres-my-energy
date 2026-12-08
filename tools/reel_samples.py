"""Draw every Reel format in every look from the offline fixture page (tests/reel_fixture.py) and save a contact sheet of
frames for each, plus one finished MP4 per format with the made-up soundtrack. No network, nothing posted.
Usage: python tools/reel_samples.py [out folder]   (default tools/preview/samples)"""
import base64, io, os, pathlib, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'social')]
os.environ.setdefault('SOCIAL_KEY', 'samples')
import reel_fixture, agent
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'tools' / 'preview' / 'samples')
out.mkdir(parents=True, exist_ok=True)
url = reel_fixture.build_page(pathlib.Path(tempfile.mkdtemp()) / 'site')
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get('WME_CHROMIUM') or None)
    ctx = browser.new_context(viewport={'width': 1080, 'height': 1400})
    ctx.route('**/*', lambda r: r.continue_() if r.request.url.startswith(('file:', 'data:')) else r.abort())
    page = ctx.new_page()
    page.goto(url, wait_until='load')
    page.wait_for_function('window.WMESocial', timeout=60000)
    agent.use_local_fonts(page)
    for fmt in agent.REEL_FORMATS:
        for style in agent.REEL_STYLES:
            info = page.evaluate('([f, b, s]) => WMESocial.reel(f, b, s)', [fmt, .5, style])
            n = info['frames']
            picks = [round(n * k / 10) + 8 for k in range(10)]
            sheet = Image.new('RGB', (5 * 276, 2 * 500), (128, 128, 128))
            for k, i in enumerate(picks):
                im = Image.open(io.BytesIO(base64.b64decode(page.evaluate('i => WMESocial.reelFrame(i)', min(i, n - 1)).split(',', 1)[1]))).resize((270, 480))
                sheet.paste(im, ((k % 5) * 276 + 3, (k // 5) * 500 + 3))
                ImageDraw.Draw(sheet).text(((k % 5) * 276 + 8, (k // 5) * 500 + 484), f'{min(i, n - 1) / 30:.1f}s', fill=(255, 255, 255))
            sheet.save(out / f'reel_{fmt}_{style}.png')
            print('sheet', fmt, style)
            if style == agent.REEL_STYLES[agent.REEL_FORMATS.index(fmt) % len(agent.REEL_STYLES)]:
                (out / f'reel_{fmt}_{style}.txt').write_text(agent.no_sources(info['caption'] + page.evaluate('WMESocial.signoff')), encoding='utf8')
    browser.close()
for n, fmt in enumerate(agent.REEL_FORMATS):  # one finished video per format, each in a different look and with a different made-up track
    os.environ['REEL_FORMAT'], os.environ['REEL_STYLE'] = fmt, agent.REEL_STYLES[n % len(agent.REEL_STYLES)]
    agent.MUSIC = pathlib.Path(tempfile.mkdtemp())
    video, caption, info = agent.make_reel([{'type': 'reel'}] * n, url=url)
    (out / f'reel_{fmt}_{info["style"]}.mp4').write_bytes(video)
    print('video', fmt, info['style'], len(video), 'bytes', info['bpm'], 'bpm')
