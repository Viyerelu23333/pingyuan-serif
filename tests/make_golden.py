"""Regenerate tests/golden/glyphs.json from the source fonts (run only when an output
change is intended):  python tests/make_golden.py STATIC_SRC VF.otf[.ttc]

STATIC_SRC may be either a folder with SourceHanSerifSC-<Style>.otf or the static
super-OTC SourceHanSerif.ttc. Stores, per test case, the source outline(s), the
glyph's flags as the builders compute them, and the output of glyph.process.
test_golden.py replays them without needing any font."""
import json, sys
from pathlib import Path
from fontTools.pens.recordingPen import RecordingPen
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
from pingyuan import build, config, glyph   # noqa: E402

# one character per code path: han (dense, counters, enclosed), kana with handakuten,
# hangul, punctuation, rigid dots, ellipsis dots, symbols (incl. circled math),
# box drawing / blocks (rule), Latin (ring, counters), degree, letterlike
CHARS = '永國書愛目三回ぱパ한「（。、，・…○①⊕┼▀─ÅAgeQHn1.$°℃@'
CASES = [('Regular', 400), ('Heavy', 900)]


def case(name, g, recs, ts, adv, p, F):
    kw = dict(rule=g in F['rule'], rigid=g in F['rigid'], rings=g in F['rings'],
              latin_rings=g in F['latin_rings'], dots=g in F['dots'], cat=F['cats'].get(g),
              narrow=None if g not in F['narrow'] else (p.latin_width, adv / 2.0 if F['narrow'][g] else 0.0))
    res = glyph.process(recs, ts, adv, p, **kw)
    return dict(name=name, glyph=g, ts=list(ts), adv=adv, flags=kw,
                src=[r.value for r in recs], out=None if res is None else res[0])


def main(static_src, vf):
    p = config.load(ROOT / 'config' / 'default.toml')
    out = []
    sp = Path(static_src)
    for style, w in CASES:
        font = build.open_font(sp, face=f'SC {style}') if sp.is_file() else \
               build.open_font(sp / f'SourceHanSerifSC-{style}.otf')
        F = build._glyph_flags(font, p); cm = font.getBestCmap(); gs = font.getGlyphSet(); t = p.t_for_weight(w)
        for ch in CHARS:
            g = cm[ord(ch)]; r = RecordingPen(); gs[g].draw(r)
            out.append(case(f'{style} {ch}', g, [r], (t,), font['hmtx'][g][0], p, F))
        font.close()
    font = build.open_font(vf, face='SC')
    F = build._glyph_flags(font, p); cm = font.getBestCmap()
    gss = [font.getGlyphSet(location={'wght': v}, normalized=True) for v in (0.0, 1.0)]
    for ch in CHARS[:9] + 'Å°':
        g = cm[ord(ch)]; recs = []
        for gs in gss:
            r = RecordingPen(); gs[g].draw(r); recs.append(r)
        out.append(case(f'VF {ch}', g, recs, (0.0, 1.0), font['hmtx'][g][0], p, F))
    font.close()
    Path(__file__).with_name('golden').joinpath('glyphs.json').write_text(
        json.dumps(out, ensure_ascii=False, default=sorted), encoding='utf-8')
    print(len(out), 'cases')


if __name__ == '__main__':
    main(*sys.argv[1:3])
