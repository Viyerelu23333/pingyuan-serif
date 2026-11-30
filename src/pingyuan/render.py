"""Comparison images and HTML specimens."""
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

_LABEL_CANDIDATES = [
    '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    'C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simsun.ttc',
    '/System/Library/Fonts/PingFang.ttc',
]


def label_font(size):
    for p in _LABEL_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size, index=2 if 'Noto' in p else 0)
            except Exception:
                continue
    return ImageFont.load_default()


def _font(path, size, wght=None):
    f = ImageFont.truetype(str(path), size)
    if wght is not None:
        try:
            f.set_variation_by_axes([wght])
        except Exception:
            pass                       # static font
    return f


# baseline from the top of a cell, in em: Source Han Serif's ideographic em box
# runs from 880 down to -120, so the originals fit the cell too (0.80 cut their tops)
BASELINE = 0.88


def grid(out, text, wght, rows, size=190):
    """One row per font: [(label, path), ...]."""
    LAB = label_font(24)
    LW = 330
    W = LW + size * len(text) + 20
    H = (size + 16) * len(rows) + 20
    c = Image.new('L', (W, H), 255); d = ImageDraw.Draw(c)
    for i, (lab, path) in enumerate(rows):
        f = _font(path, size, wght)
        y = 10 + i * (size + 16)
        d.text((10, y + size / 2), lab, font=LAB, fill=90, anchor='lm')
        for j, ch in enumerate(text):
            d.text((LW + j * size, y + BASELINE * size), ch, font=f, fill=0, anchor='ls')
        d.line([(LW, y + size + 8), (W - 10, y + size + 8)], fill=225)
    c.save(out)


COLORS = [(230, 25, 75), (245, 130, 48), (60, 180, 75), (0, 130, 200), (145, 30, 180), (40, 40, 40), (128, 128, 128)]


def stack(out, text, wght, layers, mode='line', size=480, per_row=4):
    """Overlay several versions of each glyph in one cell (translucent fill or outlines)."""
    import numpy as np
    LAB = label_font(26)
    pad = 20
    nrows = (len(text) + per_row - 1) // per_row
    W = max(min(per_row, len(text)) * (size + pad) + pad, 1300)
    GH = nrows * (size + pad)
    H = GH + pad + 60 + 40 * ((len(layers) + 2) // 3)
    canvas = np.ones((H, W, 3), float)
    for j, ch in enumerate(text):
        x0, y0 = pad + (j % per_row) * (size + pad), pad + (j // per_row) * (size + pad)
        cell = np.ones((size, size, 3), float)
        for i, (_, path) in enumerate(layers):
            m = Image.new('L', (size, size), 0)
            ImageDraw.Draw(m).text((0, BASELINE * size), ch, font=_font(path, size, wght), fill=255, anchor='ls')
            if mode == 'line':
                e = m.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 60 else 0)
                a = np.asarray(e).astype(float)[..., None] / 255 * 0.95
            else:
                a = np.asarray(m).astype(float)[..., None] / 255 * 0.30
            col = np.array(COLORS[i % len(COLORS)], float) / 255
            cell = cell * (1 - a) + col * a
        canvas[y0:y0 + size, x0:x0 + size] = cell
    img = Image.fromarray((np.clip(canvas, 0, 1) * 255).astype('uint8'))
    d = ImageDraw.Draw(img)
    for j in range(len(text)):
        x0, y0 = pad + (j % per_row) * (size + pad), pad + (j // per_row) * (size + pad)
        d.rectangle([x0, y0, x0 + size - 1, y0 + size - 1], outline=(225, 225, 225))
    ly = pad + GH + 10
    for i, (name, _) in enumerate(layers):
        lx, yy = pad + (i % 3) * 420, ly + (i // 3) * 40
        d.rectangle([lx, yy + 6, lx + 28, yy + 26], fill=COLORS[i % len(COLORS)])
        d.text((lx + 38, yy + 2), name, font=LAB, fill=(60, 60, 60))
    img.save(out)


def crop(out, ch, wght, box, fonts, zoom=2.0):
    """Close-up of one region (font units, y up): box = (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = box
    LAB = label_font(22)
    W, H = int((x1 - x0) * zoom), int((y1 - y0) * zoom)
    im = Image.new('L', ((W + 20) * len(fonts) + 20, H + 50), 255); d = ImageDraw.Draw(im)
    for i, (lab, path) in enumerate(fonts):
        tile = Image.new('L', (W, H), 255)
        ImageDraw.Draw(tile).text((-x0 * zoom, y1 * zoom), ch, font=_font(path, int(1000 * zoom), wght), fill=0, anchor='ls')
        X = 20 + i * (W + 20)
        im.paste(tile, (X, 40)); d.rectangle([X, 40, X + W - 1, 40 + H - 1], outline=200)
        d.text((X, 8), lab, font=LAB, fill=90)
    im.save(out)


TEMPLATE = Path(__file__).with_name('specimen.html')


def specimen(out_html, font, reference, wght=400, png=None, pdf=None):
    """Write the A4 body-text specimen as HTML (open it in any browser); with
    playwright installed also export PNG / PDF."""
    import html as html_
    from fontTools.ttLib import TTFont
    tt = TTFont(font, lazy=True)
    nm = tt['name']
    from . import regions
    name_en = nm.getName(16, 3, 1, 0x409) or nm.getName(1, 3, 1, 0x409)
    # the local name in whichever region's language the font has
    name_zh = next((n for lid in regions.LANGUAGE.values()
                    for n in (nm.getName(16, 3, 1, lid) or nm.getName(1, 3, 1, lid),) if n), None) or name_en
    name_en, name_zh = str(name_en), str(name_zh)
    tt.close()
    html = TEMPLATE.read_text(encoding='utf-8')
    html = (html.replace('FONT_F', Path(font).resolve().as_uri())
                .replace('FONT_O', Path(reference).resolve().as_uri()).replace('WGHT', str(wght))
                .replace('NAME_ZH', html_.escape(str(name_zh))).replace('NAME_EN', html_.escape(str(name_en))))
    Path(out_html).write_text(html, encoding='utf-8')
    if png or pdf:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            exe = os.environ.get('CHROME')
            b = pw.chromium.launch(executable_path=exe, args=['--allow-file-access-from-files']) if exe \
                else pw.chromium.launch(args=['--allow-file-access-from-files'])
            pg = b.new_page(viewport={'width': 794, 'height': 1123}, device_scale_factor=2.5)
            pg.goto(Path(out_html).resolve().as_uri()); pg.evaluate('document.fonts.ready'); pg.wait_for_timeout(1200)
            if png:
                pg.screenshot(path=png, full_page=True)
            if pdf:
                pg.pdf(path=pdf, format='A4', print_background=True, prefer_css_page_size=True)
            b.close()
