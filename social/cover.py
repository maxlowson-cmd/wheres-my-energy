"""Reel covers: a headline of a few words over a photo or a bold colour, so the profile grid reads like a row of different
headlines instead of the same big number over the same map (Max, 13 Dec 2026: "they look exactly the same as you scroll").

The grid shows the middle 3:4 of a 9:16 cover, so everything that matters sits inside that band. make() returns JPEG bytes."""
import io, pathlib, random
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

W, H = 1080, 1920
GRID_TOP, GRID_BOTTOM = (H - 1440) // 2, (H + 1440) // 2  # what the profile grid shows
FONTS = pathlib.Path(__file__).resolve().parent.parent / 'fonts'
INK, DARK = (255, 255, 255), (15, 33, 29)
FUEL = {'gas': (224, 115, 92), 'wind': (88, 166, 218), 'nuclear': (154, 130, 214), 'imports': (207, 147, 185), 'biomass': (157, 187, 95),
        'solar': (232, 187, 73), 'hydro': (76, 196, 186), 'coal': (95, 90, 84), 'other': (210, 203, 190), 'green': (79, 214, 162)}


def font(size, weight=800, face='Bricolage.ttf'):
    f = ImageFont.truetype(str(FONTS / face), size)
    try:
        axes = f.get_variation_axes()
        f.set_variation_by_axes([min(max(weight, a['minimum']), a['maximum']) if a['name'] in (b'Weight', 'Weight') else a['default'] for a in axes])
    except Exception:  # a static font: use it as it is
        pass
    return f


def wrap(draw, text, fnt, width):
    lines, cur = [], ''
    for w in text.split():
        t = f'{cur} {w}'.strip()
        if cur and draw.textlength(t, font=fnt) > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    return lines + ([cur] if cur else [])


def fit(draw, text, width, most=4, big=170, small=84):
    """The biggest headline size at which the words fit in `most` lines."""
    for size in range(big, small - 1, -6):
        f = font(size)
        lines = wrap(draw, text, f, width)
        if len(lines) <= most and all(draw.textlength(l, font=f) <= width for l in lines):
            return f, lines
    f = font(small)
    return f, wrap(draw, text, f, width)[:most]


def fill(img):
    """Scale and crop a picture to fill the cover."""
    img = img.convert('RGB')
    k = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    return img.crop((x, y, x + W, y + H))


def make(headline, background=None, colour='green', kicker='', seed=0):
    """headline: 3-6 words. background: a photo or video frame (path or PIL image), or None for a bold colour card.
    colour: a fuel name (or 'green') for the highlight bar / card. kicker: a small label above the headline."""
    rnd = random.Random(seed)
    accent = FUEL.get(colour, FUEL['green'])
    if background is not None:
        img = fill(background if isinstance(background, Image.Image) else Image.open(background))
        img = ImageEnhance.Brightness(img).enhance(.62)
        shade = Image.new('L', (1, H))
        for y in range(H):  # darker behind the words
            shade.putpixel((0, y), int(150 * max(0, 1 - abs(y - H * .5) / (H * .45))))
        img = Image.composite(Image.new('RGB', (W, H), (0, 0, 0)), img, shade.resize((W, H)))
        ink = INK
    else:
        img = Image.new('RGB', (W, H), accent)
        grain = Image.effect_noise((W // 4, H // 4), 18).resize((W, H)).filter(ImageFilter.GaussianBlur(2))
        img = Image.blend(img, Image.merge('RGB', (grain,) * 3), .06)
        ink = DARK if sum(accent) > 450 else INK
    d = ImageDraw.Draw(img)
    pad = 96
    f, lines = fit(d, headline, W - 2 * pad)
    lh = int(f.size * 1.02)
    block = lh * len(lines)
    top = (GRID_TOP + GRID_BOTTOM) // 2 - block // 2 + (30 if kicker else 0)
    if kicker:
        k = font(44, 700, 'Figtree.ttf')
        kw = d.textlength(kicker.upper(), font=k)
        y = top - 96
        if background is not None:
            d.rounded_rectangle((pad - 18, y - 12, pad + kw + 18, y + 58), 14, fill=accent)
            d.text((pad, y), kicker.upper(), font=k, fill=DARK)
        else:
            d.text((pad, y), kicker.upper(), font=k, fill=ink)
    for n, line in enumerate(lines):
        y = top + n * lh
        if background is not None and n == len(lines) - 1 and rnd.random() < .7:  # the last line on a coloured bar, like a headline sticker
            w = d.textlength(line, font=f)
            d.rounded_rectangle((pad - 20, y + lh * .08, pad + w + 20, y + lh * .98), 18, fill=accent)
            d.text((pad, y), line, font=f, fill=DARK)
        else:
            d.text((pad, y), line, font=f, fill=ink, stroke_width=0)
    hand = font(38, 600, 'Figtree.ttf')
    d.text((pad, GRID_BOTTOM - 90), '@wheresmyenergyfrom', font=hand, fill=ink)
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=90)
    return out.getvalue()
