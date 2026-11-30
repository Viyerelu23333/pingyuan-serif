"""Regenerate tests/fixtures/ from Source Han Serif (run only when the fixtures
should change):  python tests/make_fixtures.py SourceHanSerif.ttc SourceHanSerif-VF.otf.ttc

Small subsets of the SC faces (static Regular and Heavy, and the variable font)
and of TC Regular (punctuation),
with every layout feature of the kept glyphs, so test_build.py can run the whole
build without the 300 MB sources. Subsetting is a modification under the SIL Open
Font License, so the Reserved Font Name "Source" is replaced by "Fixture"."""
import sys
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTCollection, TTFont

OUT = Path(__file__).resolve().parent / 'fixtures'
# one or more characters per code path the build distinguishes
TEXT = ('永國書愛目三回之人文心电鬱一'          # han: dense, counters, enclosed, hooks
        'ぱパあのはる'                          # kana, handakuten
        '한글'                                  # hangul
        'ㄓㄨㄥ˪˫\u0300\u0301\u030c\u0307'             # bopomofo with tone marks (GPOS mark)
        '「」『』（）。、，・…：；！？—'        # punctuation (halt / vhal / vert, chws)
        '○①⊕※→'                              # symbols
        '┼─━│┃▀'                              # box drawing, blocks
        'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'   # Latin with case pairs, kerning
        '.,0123456789fiÅå°℃ \u00a0'                             # ring, degree, (no-break) space
        'ÉéÇçＥｅ'                                              # accents above / below, full-width
        '@%½ﬃ±§')                                              # 1000 / 966 wide in one weight only; full width


def rename(font):
    for r in font['name'].names:
        s = r.toUnicode()
        t = s.replace('Source Han Serif', 'Fixture Serif').replace('SourceHanSerif', 'FixtureSerif')
        if t != s:
            r.string = t
    if 'CFF ' in font:
        cff = font['CFF '].cff
        cff.fontNames = [n.replace('SourceHanSerif', 'FixtureSerif') for n in cff.fontNames]
        td = cff.topDictIndex[0]
        for k in ('FullName', 'FamilyName', 'CIDFontName'):
            if hasattr(td, k):
                setattr(td, k, getattr(td, k).replace('Source Han Serif', 'Fixture Serif')
                        .replace('SourceHanSerif', 'FixtureSerif'))
        for fd in getattr(td, 'FDArray', None) or []:
            if hasattr(fd, 'FontName'):
                fd.FontName = fd.FontName.replace('SourceHanSerif', 'FixtureSerif')


def cut(font, out, text=TEXT):
    o = subset.Options()
    o.layout_features = ['*']; o.layout_scripts = ['*']
    o.name_IDs = ['*']; o.name_languages = ['*']; o.name_legacy = True
    o.notdef_outline = True; o.glyph_names = True; o.hinting = False
    o.desubroutinize = True; o.drop_tables = []; o.legacy_kern = True
    s = subset.Subsetter(o)
    s.populate(text=text)
    s.subset(font)
    rename(font)
    font.save(out)
    print(out.name, len(font.getGlyphOrder()), 'glyphs', out.stat().st_size // 1024, 'KB')


# Traditional Chinese: centred 。，、！？ (chws treats them differently from SC)
TEXT_TC = '永國書。，、！？：；「」『』（）…—・ AB'


def main(static_ttc, vf_ttc):
    OUT.mkdir(exist_ok=True)
    names = [f['name'].getDebugName(6) for f in TTCollection(static_ttc, lazy=True).fonts]
    cut(TTFont(static_ttc, fontNumber=names.index('SourceHanSerifTC-Regular')),
        OUT / 'FixtureSerifTC-Regular.otf', TEXT_TC)
    for path, want in ((static_ttc, {'SourceHanSerifSC-Regular': 'Regular', 'SourceHanSerifSC-Heavy': 'Heavy'}),
                       (vf_ttc, None)):
        names = [f['name'].getDebugName(6) for f in TTCollection(path, lazy=True).fonts]
        for i, ps in enumerate(names):
            style = want.get(ps) if want else ('VF' if 'SC' in ps else None)
            if style:
                cut(TTFont(path, fontNumber=i), OUT / f'FixtureSerifSC-{style}.otf')
                if not want:
                    break


if __name__ == '__main__':
    main(*sys.argv[1:3])
