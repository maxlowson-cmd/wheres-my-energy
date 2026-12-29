"""Reel covers: a headline of a few words over a photo or a bold colour, so the profile grid reads like a row of different
headlines instead of the same big number over the same map (Max, 13 Dec 2026: "they look exactly the same as you scroll").

The grid shows the middle 3:4 of a 9:16 cover, so everything that matters sits inside that band. make() returns JPEG bytes.

Max, 25 Dec 2026: "Do you think the feed looks quite dark?" Covers used to dim the whole photo to a quarter of its brightness
behind the words. Now the photo keeps its full brightness, only the words get a soft shade and a faint shadow, and a frame
too dark to brighten (a night shot, or one of our dark maps) becomes a bold colour card instead."""
import io, pathlib, random
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageStat

W, H = 1080, 1920
GRID_TOP, GRID_BOTTOM = (H - 1440) // 2, (H + 1440) // 2  # what the profile grid shows
FONTS = pathlib.Path(__file__).resolve().parent.parent / 'fonts'
INK, DARK = (255, 255, 255), (15, 33, 29)
SHADE = .45  # the most the soft shade behind the words darkens the photo
TOO_DARK = 50  # a frame whose grid part averages below this (of 255) gets a colour card instead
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
    """The biggest headline size at which the words fit in `most` lines. It never drops a word: when even `small` is too big it
    goes smaller still, and at worst takes an extra line, because a cut title reads worse than a small one (Max, 27 Dec)."""
    for size in list(range(big, small - 1, -6)) + list(range(small - 6, max(small // 2, 24) - 1, -6)):
        f = font(size)
        lines = wrap(draw, text, f, width)
        if len(lines) <= most and all(draw.textlength(l, font=f) <= width for l in lines):
            return f, lines
    return f, lines


def fill(img, fx=.5):
    """Scale and crop a picture to fill the cover, centred on fx (0 to 1 across it) when its subject isn't in the middle."""
    img = img.convert('RGB')
    k = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    x, y = int(min(max(img.width * fx - W / 2, 0), img.width - W)), (img.height - H) // 2
    return img.crop((x, y, x + W, y + H))


def too_dark(img):
    """True for a picture the grid would show as a near-black tile, however it's lit up."""
    return ImageStat.Stat(img.convert('L').crop((0, GRID_TOP, W, GRID_BOTTOM)).resize((90, 120))).mean[0] < TOO_DARK


def shade_words(img, d, f, lines, lh, top, kicker, bar, hand, pad=96):
    """A soft shade only where the words sit, and a faint shadow under the white letters, so they read on a bright photo."""
    widest = max(d.textlength(l, font=f) for l in lines)
    box = Image.new('L', (W // 4, H // 4), 0)  # drawn and blurred at quarter size, then stretched: the same soft edge for far less work
    ImageDraw.Draw(box).rounded_rectangle(((pad - 70) // 4, (top - (130 if kicker else 40)) // 4, min(W, pad + widest + 90) // 4,
                                           (top + lh * len(lines) + 30) // 4), 15, fill=255)
    box = box.filter(ImageFilter.GaussianBlur(22)).point(lambda v: int(v * SHADE)).resize((W, H), Image.BILINEAR)
    black = Image.new('RGB', (W, H), (0, 0, 0))
    img = Image.composite(black, img, box)
    shadow = Image.new('L', (W, H), 0)
    sd = ImageDraw.Draw(shadow)
    for n, line in enumerate(lines):
        if not (bar and n == len(lines) - 1):
            sd.text((pad + 3, top + n * lh + 5), line, font=f, fill=150)
    sd.text((pad + 2, GRID_BOTTOM - 87), '@wheresmyenergyfrom', font=hand, fill=150)
    return Image.composite(black, img, shadow.filter(ImageFilter.GaussianBlur(9)))


def make(headline, background=None, colour='green', kicker='', seed=0, told=None):
    """headline: 3-6 words. background: a photo or video frame (path or PIL image), or None for a bold colour card.
    colour: a fuel name (or 'green') for the highlight bar / card. kicker: a small label above the headline.
    told: a dict that gets 'card': True when the cover came out as a colour card (no background, or one too dark to use)."""
    rnd = random.Random(seed)
    accent = FUEL.get(colour, FUEL['green'])
    if background is not None:
        img = fill(background if isinstance(background, Image.Image) else Image.open(background))
        background = None if too_dark(img) else background
    if told is not None:
        told['card'] = background is None
    if background is not None:
        img = ImageEnhance.Color(img).enhance(1.08)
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
    bar = background is not None and rnd.random() < .7  # the last line on a coloured bar, like a headline sticker
    hand = font(38, 600, 'Figtree.ttf')
    if background is not None:
        img = shade_words(img, d, f, lines, lh, top, kicker, bar, hand)
        d = ImageDraw.Draw(img)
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
        if bar and n == len(lines) - 1:
            w = d.textlength(line, font=f)
            d.rounded_rectangle((pad - 20, y + lh * .08, pad + w + 20, y + lh * .98), 18, fill=accent)
            d.text((pad, y), line, font=f, fill=DARK)
        else:
            d.text((pad, y), line, font=f, fill=ink, stroke_width=0)
    d.text((pad, GRID_BOTTOM - 90), '@wheresmyenergyfrom', font=hand, fill=ink)
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=90)
    return out.getvalue()


YELLOW = (255, 210, 74)  # the Stories' "Search your area" panel


def reel_story(cover):
    """A Story for a trial Reel that has just gone to everyone. Max, 29 Dec 2026: sharing one to everyone posts no Story, and
    he chose (card) one that goes out by itself. Instagram's API can't post the app's own Reel share, the one that opens the
    Reel when tapped (it allows no stickers), so this is a picture of it: the Reel's cover as a card on a soft copy of itself,
    a NEW REEL label, and a panel saying where to watch it. Everything sits between y 250 and 1700, clear of Instagram's own
    buttons. cover: the Reel's cover, JPEG bytes. Returns JPEG bytes."""
    src = fill(Image.open(io.BytesIO(cover)))
    img = ImageEnhance.Brightness(src.resize((W // 8, H // 8)).filter(ImageFilter.GaussianBlur(6)).resize((W, H), Image.BILINEAR)).enhance(.6)
    cw, ch = 600, 1067  # 9:16, like the Reel
    x, y = (W - cw) // 2, 356
    shadow = Image.new('L', (W, H), 0)
    ImageDraw.Draw(shadow).rounded_rectangle((x - 4, y + 14, x + cw + 4, y + ch + 26), 40, fill=170)
    img = Image.composite(Image.new('RGB', (W, H), (0, 0, 0)), img, shadow.filter(ImageFilter.GaussianBlur(26)))
    mask = Image.new('L', (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw - 1, ch - 1), 34, fill=255)
    img.paste(src.resize((cw, ch), Image.LANCZOS), (x, y), mask)
    d = ImageDraw.Draw(img)
    k = font(44, 700, 'Figtree.ttf')
    kw = d.textlength('NEW REEL', font=k)
    d.rounded_rectangle(((W - kw) / 2 - 28, 262, (W + kw) / 2 + 28, 330), 34, fill=YELLOW)
    d.text((W / 2, 312), 'NEW REEL', font=k, fill=DARK, anchor='ms')
    m = 72
    d.rounded_rectangle((m - 12, 1458, W - m + 12, 1680), 36, fill=YELLOW)
    d.text((m + 28, 1546), 'Watch it on our page', font=font(66), fill=DARK, anchor='ls')
    d.text((m + 28, 1610), 'Tap our name at the top', font=font(36, 600, 'Figtree.ttf'), fill=DARK, anchor='ls')
    d.text((m + 28, 1656), 'wheresmyenergyfrom.co.uk', font=font(30, 700, 'Figtree.ttf'), fill=(52, 66, 62), anchor='ls')
    ax, ay = W - m - 54, 1580  # an arrow up to our name, as on the other Stories
    d.line((ax + 22, ay + 22, ax - 22, ay - 22), fill=DARK, width=9)
    d.line((ax - 22, ay - 22, ax - 22, ay + 10), fill=DARK, width=9)
    d.line((ax - 22, ay - 22, ax + 10, ay - 22), fill=DARK, width=9)
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=90)
    return out.getvalue()
