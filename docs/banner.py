"""README title image: docs/banner-light.svg and docs/banner-dark.svg.

    python docs/banner.py FONT_DIR        (PingyuanSerifSC-<Weight>.otf in FONT_DIR)

The text is drawn as outlines (no font needed to view it), on a transparent
background, once in dark ink for light themes and once in light ink for dark
themes; README.md picks one with <picture> and prefers-color-scheme.
"""
import sys
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONT_DIR = Path(sys.argv[1])
OUT = Path(__file__).resolve().parent
WEIGHTS = ['ExtraLight', 'Light', 'Regular', 'Medium', 'SemiBold', 'Bold', 'Heavy']
W, H = 1280, 320
THEMES = {   # GitHub Primer foreground colours
    'light': ('#1f2328', '#59636e'),
    'dark': ('#f0f6fc', '#9198a1'),
}

_fonts = {}


def font(weight):
    if weight not in _fonts:
        path = FONT_DIR / f'PingyuanSerifSC-{weight}.otf'
        tt = TTFont(path)
        _fonts[weight] = (tt, hb.Font(hb.Face(path.read_bytes())), tt.getGlyphSet())
    return _fonts[weight]


def text(s, weight, size, x, y, tracking=0.0, lang=None):
    """SVG path data of s set at (x, baseline y), size in px; returns (d, advance).
    lang: a BCP 47 tag; the font's locl gives that region's forms (遠 宋 differ)."""
    tt, hbf, gs = font(weight)
    upm = tt['head'].unitsPerEm
    buf = hb.Buffer(); buf.add_str(s); buf.guess_segment_properties()
    if lang:
        buf.language = lang
    hb.shape(hbf, buf, {'kern': True, 'palt': False})
    k = size / upm
    pen = SVGPathPen(None)
    pos = 0.0
    for info, p in zip(buf.glyph_infos, buf.glyph_positions):
        g = tt.getGlyphName(info.codepoint)
        ox = x + (pos + p.x_offset) * k
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, ox, y - p.y_offset * k)))
        pos += p.x_advance + tracking * upm
    return pen.getCommands(), pos * k


def svg(fg, fg2):
    parts = []
    add = lambda d, c: parts.append(f'<path fill="{c}" d="{d}"/>')
    # left: the name
    add(text('平远宋', 'SemiBold', 168, 24, 166)[0], fg)
    add(text('Pingyuan Serif', 'Regular', 46, 28, 262, tracking=0.02)[0], fg2)
    # right: 永 in the seven weights, and a line of mixed text
    x0, step = 690, 80
    for i, w in enumerate(WEIGHTS):
        add(text('永', w, 74, x0 + i * step, 112)[0], fg)
    add(text('永東國書 あア 한글 Ag 0128', 'Regular', 33, x0 + 2, 196)[0], fg2)
    x = x0 + 2
    for s, lang in (('平遠宋', 'zh-Hant'), (' · ', None), ('平遠明朝', 'ja'), (' · ', None), ('평원명조', 'ko')):
        d, adv = text(s, 'Light', 25, x, 262, lang=lang)
        add(d, fg2)
        x += adv
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
            f'<title>平远宋 Pingyuan Serif</title>' + ''.join(parts) + '</svg>\n')


for name, (fg, fg2) in THEMES.items():
    (OUT / f'banner-{name}.svg').write_text(svg(fg, fg2), encoding='utf-8')
    print(OUT / f'banner-{name}.svg')
