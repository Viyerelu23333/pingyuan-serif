"""End-to-end builds on small subsets of Source Han Serif (tests/fixtures, made by
make_fixtures.py): the whole pipeline (outlines, spacing, metrics, names, chws,
packing) and the release checks, in a few seconds and without the full fonts."""
import json
import os
import shutil
from pathlib import Path

import pytest
from pingyuan import Error
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont, TTCollection

from pingyuan import build, cli, compress, release
from fixture_build import SRC, SRC_TC, P, build_one as _build

def _bounds(font, ch, loc=None):
    gs = font.getGlyphSet(location=loc) if loc else font.getGlyphSet()
    b = BoundsPen(gs); gs[font.getBestCmap()[ord(ch)]].draw(b)
    return b.bounds


def _outline(font, ch):
    gs = font.getGlyphSet(); r = RecordingPen()
    gs[font.getBestCmap()[ord(ch)]].draw(r)
    return r.value


# ------------------------------------------------------------------ release checks
@pytest.mark.parametrize('w', ['Regular', 'Heavy', 'VF'])
def test_release_checks(built, w):
    """every per-font check of qa-release passes (names, OFL, metrics, spacing,
    chws, vertical metrics, round dots ...)"""
    pytest.importorskip('uharfbuzz')
    R = release.Report()
    font, src = TTFont(built[w]), TTFont(SRC[w])
    release.check_font(R, w, font, src, P, 'SC', w == 'VF', 'ExtraLight' if w == 'VF' else w)
    release.check_kerning(R, w, built[w], SRC[w], 0, P, w == 'VF')
    assert not R.failed, R.failed


def test_vf_matches_static(built):
    """the variable font at 400 / 900 looks like the static weights and has their
    advances (release check)"""
    pytest.importorskip('freetype'); pytest.importorskip('scipy'); pytest.importorskip('uharfbuzz')
    R = release.Report()
    release.vf_vs_static(R, built['VF'], {w: built[w] for w in ('Regular', 'Heavy')},
                         src={w: SRC[w] for w in ('Regular', 'Heavy')}, src_vf=SRC['VF'], region='SC')
    assert not R.failed, R.failed
    assert sum('advances' in r[1] for r in R.rows) == 2


def test_release_run_report(built, tmp_path):
    """qa-release end to end (only Regular has its own source here, so the Heavy
    checks against it fail): the report records what it was made from"""
    pytest.importorskip('freetype'); pytest.importorskip('scipy'); pytest.importorskip('uharfbuzz')
    d = tmp_path / 'fonts'; d.mkdir()
    for w in ('Regular', 'VF'):
        shutil.copy(built[w], d / built[w].name)
    release.run(d, SRC['Regular'], SRC['VF'], P, region='SC', ots=False, workers=1)
    rep = json.loads((d / 'report.json').read_text(encoding='utf-8'))
    assert rep['version'] == P.version and len(rep['config_sha256']) == 16
    assert set(rep['fonts']) == {built['Regular'].name, built['VF'].name}
    failed = {(r[0], r[1]) for r in rep['checks'] if r[2] == 'FAIL'}
    assert failed == {('-', 'fonts present')}, failed


def test_vf_vs_static_catches_advance(built, tmp_path):
    pytest.importorskip('freetype'); pytest.importorskip('scipy'); pytest.importorskip('uharfbuzz')
    f = TTFont(built['Heavy']); g = f.getBestCmap()[ord('m')]
    a, lsb = f['hmtx'][g]; f['hmtx'][g] = (a + 20, lsb)
    f.save(tmp_path / 'h.otf')
    R = release.Report()
    release.vf_vs_static(R, built['VF'], {'Heavy': tmp_path / 'h.otf'}, src={'Heavy': SRC['Heavy']},
                         src_vf=SRC['VF'], region='SC')
    assert [r[1] for r in R.failed] == ['VF@900 advances = static Heavy'] and g in R.failed[0][3]


@pytest.mark.parametrize('ch', ['━', '心', '电'])
def test_vf_heavy_stems_like_static(built, ch):
    """stems are detected per master: at 900 the variable font keeps the same
    strokes as the static Heavy (a thick box-drawing line, the base of 心 / 电),
    within what already differs between the two sources"""
    vf, st = TTFont(built['VF']), TTFont(built['Heavy'])
    svf, sst = TTFont(SRC['VF']), TTFont(SRC['Heavy'])
    loc = {'wght': 900}
    diff = lambda a, b: max(abs(x - y) for x, y in zip(a, b))
    assert diff(_bounds(vf, ch, loc), _bounds(st, ch)) <= diff(_bounds(svf, ch, loc), _bounds(sst, ch)) + 3


@pytest.mark.parametrize('w,wght', [('Regular', 400), ('Heavy', 900)])
def test_tone_marks_vf_like_static(built, w, wght):
    """GPOS mark anchors (tone marks on bopomofo) follow the glyphs' own mapping;
    the variable font gets the weight deltas for them and places the marks like
    the static font"""
    hb = pytest.importorskip('uharfbuzz')

    def shape(path, var, text):
        f = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
        if var:
            f.set_variations({'wght': var})
        b = hb.Buffer(); b.add_str(text); b.guess_segment_properties()
        hb.shape(f, b, {})
        return [(p.x_offset, p.y_offset, p.x_advance) for p in b.glyph_positions]
    for text in ('ㄓ\u0301', 'ㄨ\u030c', 'ㄥ\u0307'):
        a, b = shape(built[w], None, text), shape(built['VF'], wght, text)
        assert all(abs(x - y) <= 2 for pa, pb in zip(a, b) for x, y in zip(pa, pb)), (text, a, b)


def test_vertical_tone_marks_follow_the_outlines(built):
    """Source Han Serif attaches bopomofo tone marks for vertical text with a
    MarkBase lookup under 'vert': its anchors move like the horizontal ones (they
    were left in place, the tone 112 units above the squashed letter)"""
    hb = pytest.importorskip('uharfbuzz')
    path = str(built['Regular'])
    tt = TTFont(path); gs = tt.getGlyphSet(); order = tt.getGlyphOrder()

    def rel(text, direction):
        f = hb.Font(hb.Face(hb.Blob.from_file_path(path)))
        b = hb.Buffer(); b.add_str(text); b.direction = direction; b.script = 'Bopo'
        hb.shape(f, b, {})
        x = y = 0; c = []
        for inf, pos in zip(b.glyph_infos, b.glyph_positions):
            bp = BoundsPen(gs); gs[order[inf.codepoint]].draw(bp); x0, y0, x1, y1 = bp.bounds
            c.append((x + pos.x_offset + (x0 + x1) / 2, y + pos.y_offset + (y0 + y1) / 2))
            x += pos.x_advance; y += pos.y_advance
        return c[1][0] - c[0][0], c[1][1] - c[0][1]
    for text in ('ㄓ\u0301', 'ㄨ\u030c'):
        h, v = rel(text, 'ltr'), rel(text, 'ttb')       # the source places them alike
        assert abs(h[0] - v[0]) <= 2 and abs(h[1] - v[1]) <= 2, (text, h, v)


def test_base_variable_like_static(built):
    """BASE: the variable font at the Heavy end has the static Heavy's baselines
    (the weight deltas of icfb / icft are squashed too); rotated Latin's romn on
    the vertical axis moves towards the middle"""
    from fontTools.varLib import instancer
    vf = instancer.instantiateVariableFont(TTFont(built['VF']), {'wght': 900})

    def coords(f, axis):
        a = getattr(f['BASE'].table, axis)
        tags = a.BaseTagList.BaselineTag
        return dict(zip(tags, (c.Coordinate for c in a.BaseScriptList.BaseScriptRecord[0].BaseScript.BaseValues.BaseCoord)))
    h, s = coords(vf, 'HorizAxis'), coords(TTFont(built['Heavy']), 'HorizAxis')
    assert all(abs(h[t] - s[t]) <= 1 for t in s), (h, s)
    src = coords(TTFont(SRC['Regular']), 'VertAxis')
    new = coords(TTFont(built['Regular']), 'VertAxis')
    assert new['romn'] == round(500 + P.squash * (src['romn'] - 500)) and new['icft'] == src['icft']


# ------------------------------------------------------------------ geometry
def test_latin_on_baseline_and_cap_height(built):
    """Latin letters sit on the baseline and reach the squashed cap / x height:
    a stem at the bottom or top (E L T Z arms) is placed by its outer edge, and
    the width correction does not push a flat serif across those lines"""
    for w in ('Regular', 'Heavy'):
        f, s = TTFont(built[w]), TTFont(SRC[w])
        for ch in 'EHLTZxzＥ':
            b, sb = _bounds(f, ch), _bounds(s, ch)
            assert round(b[1]) == round(sb[1] * P.squash), (w, ch, b, sb)
            assert abs(b[3] - sb[3] * P.squash) <= 1, (w, ch, b, sb)
        # R's left foot, though its leg dips lower further right
        assert min(y for x, y in _points(f, 'R') if x < 300) == 0, w
        # under an accent (another contour) the letter is placed like E
        e = _contour_bounds(f, 'E')[0]
        assert any(abs(c[1] - e[1]) <= 1 and c[0] == 0 for c in _contour_bounds(f, 'É')), w
        # the width correction does not lift r's ear above n's arch
        assert abs(_bounds(f, 'r')[3] - _bounds(f, 'n')[3]) <= 1, w


def _points(f, ch):
    r = RecordingPen(); f.getGlyphSet()[f.getBestCmap()[ord(ch)]].draw(r)
    return [pt for _, a in r.value for pt in a]


def _contour_bounds(f, ch):
    r = RecordingPen(); f.getGlyphSet()[f.getBestCmap()[ord(ch)]].draw(r)
    out, pts = [], []
    for op, a in r.value:
        pts += a
        if op == 'closePath':
            out.append((round(min(y for _, y in pts)), round(max(y for _, y in pts)))); pts = []
    return out


@pytest.mark.parametrize('w', ['Regular', 'Heavy', 'VF'])
def test_cap_and_x_height(built, w):
    f = TTFont(built[w]); loc = {'wght': 250} if w == 'VF' else None
    assert f['OS/2'].sCapHeight == round(_bounds(f, 'H', loc)[3])
    assert f['OS/2'].sxHeight == round(_bounds(f, 'x', loc)[3])


def test_squash(built):
    f, s = TTFont(built['Regular']), TTFont(SRC['Regular'])
    for ch in '永國三':
        b, sb = _bounds(f, ch), _bounds(s, ch)
        assert 0.76 < (b[3] - b[1]) / (sb[3] - sb[1]) < 0.86, ch          # flattened, with inner space
        assert abs((b[2] - b[0]) - (sb[2] - sb[0])) < 0.1 * (sb[2] - sb[0]), ch   # width about the same
    b = _bounds(f, '。')
    assert abs((b[2] - b[0]) / (b[3] - b[1]) - 1) < 0.05                 # dot punctuation stays round


def test_box_drawing_tiles(built):
    """rule glyphs stay on the em box edges so they join their neighbours"""
    for w in ('Regular', 'Heavy'):
        f = TTFont(built[w])
        top, bot = (round(P.squash * y) for y in (P.em_box[1], P.em_box[0]))
        b = _bounds(f, '│')
        assert (round(b[1]), round(b[3])) == (bot, top), w
        b = _bounds(f, '─')
        assert (round(b[0]), round(b[2])) == (0, f['hmtx'][f.getBestCmap()[ord('─')]][0]), w


def test_box_lines_keep_thickness(built):
    """━ keeps the thickness of ┃ (120) in every weight, like ─ and │ (40)"""
    for w, loc in (('Regular', None), ('Heavy', None), ('VF', {'wght': 250}), ('VF', {'wght': 900})):
        f = TTFont(built[w])
        h, v = _bounds(f, '━', loc), _bounds(f, '┃', loc)
        assert round(h[3] - h[1]) == round(v[2] - v[0]), (w, loc)


def _ring(font, ch, loc=None):
    """width / height of the first contour (the ring of ℃)"""
    gs = font.getGlyphSet(location=loc) if loc else font.getGlyphSet()
    r = RecordingPen(); gs[font.getBestCmap()[ord(ch)]].draw(r)
    pts = []
    for op, a in r.value:
        pts += a
        if op == 'closePath':
            break
    xs, ys = [x for x, _ in pts], [y for _, y in pts]
    return (max(xs) - min(xs)) / (max(ys) - min(ys))


def test_degree_ring_round(built):
    for w, loc in (('Regular', None), ('Heavy', None), ('VF', {'wght': 900})):
        assert abs(_ring(TTFont(built[w]), '℃', loc) - 1) < 0.06, (w, loc)


def test_deterministic(built, tmp_path):
    """the same source and parameters give the same font, byte for byte (head aside)"""
    again = _build('Regular', tmp_path / 'again.otf')
    a, b = TTFont(built['Regular']), TTFont(again)
    for tag in a.keys():
        if tag not in ('head', 'GlyphOrder'):
            assert a.reader[tag] == b.reader[tag], tag
    ha, hb_ = a.reader['head'], b.reader['head']
    assert ha[:8] + ha[12:28] + ha[36:] == hb_[:8] + hb_[12:28] + hb_[36:]   # head but its checksum and date


def _same_tables(a, b, skip=('head', 'GlyphOrder')):
    a, b = TTFont(a), TTFont(b)
    for tag in a.keys():
        if tag not in skip:
            assert a.reader[tag] == b.reader[tag], tag


@pytest.mark.parametrize('method', ['fork', 'spawn'])
@pytest.mark.parametrize('w', ['Regular', 'VF'])
def test_worker_pool(built, tmp_path, monkeypatch, w, method):
    """the worker pool (fork on Linux/macOS, spawn on Windows) builds the same font"""
    import multiprocessing as mp
    if method not in mp.get_all_start_methods():
        pytest.skip(f'no {method}')
    monkeypatch.setenv('PINGYUAN_MIN_POOL', '0')
    monkeypatch.setenv('PINGYUAN_START', method)
    out = tmp_path / 'pool.otf'
    if w == 'VF':
        build.build_variable(build.open_font(SRC[w]), out, P, workers=2, region='SC')
    else:
        build.build_static(build.open_font(SRC[w]), out, P, workers=2, region='SC')
    _same_tables(built[w], out)


def test_save_makes_folder(tmp_path):
    """build-static into a folder that does not exist yet; no half-written file"""
    out = tmp_path / 'new' / 'dir' / 'x.otf'
    _build('Regular', out)
    assert out.exists() and not list(out.parent.glob('*.part'))


# ------------------------------------------------------------------ command line
def test_cli_set(built, tmp_path):
    """--set reaches the build: kana without inner-space expansion, han unchanged"""
    out = tmp_path / 'k.otf'
    cli.main(['build-static', str(SRC['Regular']), str(out), '--region', 'SC', '--workers', '1',
              '--set', 'zhonggong.kana=0'])
    a, b = TTFont(built['Regular']), TTFont(out)
    assert _outline(a, '永') == _outline(b, '永')
    assert _outline(a, 'あ') != _outline(b, 'あ')
    wa, wb = _bounds(a, 'あ'), _bounds(b, 'あ')
    assert wb[2] - wb[0] < wa[2] - wa[0]


def test_cli_bad_set():
    with pytest.raises(SystemExit):
        cli.main(['build-static', str(SRC['Regular']), 'x.otf', '--set', 'zhonggong_kana'])
    with pytest.raises(SystemExit, match='unknown parameter in --set: no_such'):     # a message, not a traceback
        cli.main(['build-static', str(SRC['Regular']), 'x.otf', '--set', 'no_such=1'])


def _region_sources(tmp_path, regions=('SC', 'TC')):
    """super OTCs like Source Han Serif's from the fixtures: every region the same
    glyphs, the regions of a weight sharing one CFF; the variable regions name the
    glyphs of their shared CFF2 differently (post table), as the real VF OTC does"""
    st = tmp_path / 'src.ttc'
    coll = TTCollection()
    coll.fonts = [_named(SRC[w], f'Noto Serif CJK {r}') for w in ('Regular', 'Heavy') for r in regions]
    coll.save(st, shareTables=True)
    for f in coll.fonts:
        f.close()
    vf = tmp_path / 'src-vf.ttc'
    vf_fonts = []
    for k, r in enumerate(regions):
        p0 = tmp_path / f'_vf_{r}0.otf'
        _named(SRC['VF'], f'Noto Serif CJK {r}').save(p0)
        if k == 0:
            vf_fonts.append(TTFont(p0))
            continue
        b = TTFont(p0, lazy=True)
        order = b.getGlyphOrder()
        post = b['post']
        post.formatType = 2.0; post.extraNames = []; post.mapping = {}
        b.setGlyphOrder([g if i == 0 else f'g{k}_{i:05d}' for i, g in enumerate(order)])
        p1 = tmp_path / f'_vf_{r}.otf'
        b.save(p1)
        b.close()
        vf_fonts.append(TTFont(p1))
    coll = TTCollection(); coll.fonts = vf_fonts
    coll.save(vf, shareTables=True)
    for f in vf_fonts:
        f.close()
    return st, vf


def test_release_end_to_end(tmp_path):
    """`release` from the two super OTCs: every folder filled, the five-region
    collection shares its outlines, the checks pass (for the weights asked for),
    and --resume skips finished steps"""
    pytest.importorskip('cffsubr'); pytest.importorskip('brotli'); pytest.importorskip('freetype')
    from pingyuan import dist
    st, vf = _region_sources(tmp_path)
    out = tmp_path / 'release'
    kw = dict(region='SC,TC', weights=['Regular', 'Heavy'], workers=1, hint=False, qa_workers=1)
    try:
        import fontbakery  # noqa: F401
        fb = True
    except ImportError:
        fb = False
    # interrupted while subroutinizing: OTF stays as the build left it (a half-done
    # folder would split the regions of a weight on --resume), --resume finishes
    real = compress.run
    sums = {}

    def broken(src_dir, out=None, **k):
        sums.update({f.name: f.read_bytes() for f in Path(src_dir).glob('*.otf')})
        real(src_dir, out=out, **k)
        raise KeyboardInterrupt
    compress.run = broken
    try:
        with pytest.raises(KeyboardInterrupt):
            dist.run(st, vf, out, P, fontbakery=fb, **kw)
    finally:
        compress.run = real
    assert sums and {f.name: f.read_bytes() for f in (out / 'OTF').glob('*.otf')} == sums
    assert dist.run(st, vf, out, P, fontbakery=fb, resume=True, **kw) == 0
    assert not list((out / '.steps').glob('stage-*'))
    assert '0 fail' in (out / 'QA' / 'packages.md').read_text(encoding='utf-8')
    ps = P.ps_name
    names = {f.name for f in (out / 'OTF').iterdir()}
    assert names == {f'{ps}{r}-{w}.otf' for r in ('SC', 'TC') for w in ('Regular', 'Heavy')} | \
        {f'{ps}{r}VF.otf' for r in ('SC', 'TC')}
    assert {f.name for f in (out / 'WOFF2').iterdir()} == {n.replace('.otf', '.woff2') for n in names}
    assert {f.name for f in (out / 'OTC').iterdir()} == {f'{ps}SC.ttc', f'{ps}TC.ttc', f'{ps}.ttc', f'{ps}-VF.ttc'}
    sums = (out / 'SHA256SUMS').read_text().splitlines()
    assert len(sums) == 16 and (out / 'OFL.txt').exists() and (out / 'FONTLOG.txt').exists()
    for r in ('SC', 'TC'):
        rep = json.loads((out / 'QA' / r / 'report.json').read_text(encoding='utf-8'))
        assert [c[1] for c in rep['checks'] if c[2] == 'FAIL'] == []
    c = TTCollection(out / 'OTC' / f'{ps}.ttc', lazy=True)
    assert len({f.reader.tables['CFF '].offset for f in c.fonts}) == 2
    before = (out / 'OTF' / f'{ps}SC-Regular.otf').stat().st_mtime
    assert dist.run(st, vf, out, P, resume=True, **kw) == 0           # every step done: nothing redone
    assert (out / 'OTF' / f'{ps}SC-Regular.otf').stat().st_mtime == before
    if fb:
        assert (out / 'QA' / 'SC' / 'fontbakery-static.txt').read_text().strip() == ''
    # a WOFF2 that is not its OTF is caught
    w = out / 'WOFF2'
    shutil.copyfile(w / f'{ps}SC-Heavy.woff2', w / f'{ps}SC-Regular.woff2')
    R = release.check_packages(out, P, ots=False)
    assert [r[0] for r in R.failed] == [f'{ps}SC-Regular.woff2']
    # a collection short of a face
    sup = out / 'OTC' / f'{ps}.ttc'
    c = TTCollection(sup); c.fonts = c.fonts[:-1]; c.save(sup, shareTables=True)
    R = release.check_packages(out, P, ots=False)
    assert (f'{ps}.ttc', 'every font of its kind in it') in [(r[0], r[1]) for r in R.failed]
    # and a missing one
    (w / f'{ps}SC-Regular.woff2').unlink(); (out / 'OTC' / f'{ps}TC.ttc').unlink()
    R = release.check_packages(out, P, ots=False)
    assert ('packages', 'every WOFF2 and collection there') in [(r[0], r[1]) for r in R.failed]
    assert 'OTC/PingyuanSerifTC.ttc' in R.failed[0][3] and 'WOFF2/PingyuanSerifSC-Regular.woff2' in R.failed[0][3]
    with pytest.raises(Error, match='already holds'):          # no silent mixing of releases
        dist.run(st, vf, out, P, **kw)
    with pytest.raises(Error, match='other parameters'):
        dist.run(st, vf, out, P, resume=True, **dict(kw, weights=['Regular']))


def test_variation_index_maps(built):
    """HVAR / VVAR index maps point at real delta rows: NO_VARIATION_INDEX is not
    allowed there (AFDKO tx reports every such glyph; varLib avoids it too)"""
    f = TTFont(built['VF'])
    for tag, maps in (('HVAR', ('AdvWidthMap', 'LsbMap', 'RsbMap')), ('VVAR', ('AdvHeightMap', 'TsbMap', 'BsbMap'))):
        t = f[tag].table
        for name in maps:
            m = getattr(t, name, None)
            assert m is not None and m.mapping, (tag, name)              # the maps are there
            for g, vi in m.mapping.items():
                vd = t.VarStore.VarData
                assert (vi >> 16) < len(vd) and (vi & 0xFFFF) < len(vd[vi >> 16].Item), (tag, name, g, hex(vi))


def test_side_bearing_variations(built):
    """HVAR / VVAR carry the side-bearing variations: default + delta = the Heavy
    master's own side bearings, for every glyph with ink"""
    import math
    from pingyuan import fontmeta
    f = TTFont(built['VF'])
    order = f.getGlyphOrder()
    h, v = f['HVAR'].table, f['VVAR'].table
    d = {n: fontmeta._map_deltas(h, n, order, n == 'AdvWidthMap') for n in ('AdvWidthMap', 'LsbMap', 'RsbMap')}
    e = {n: fontmeta._map_deltas(v, n, order, n == 'AdvHeightMap') for n in ('AdvHeightMap', 'VOrgMap', 'TsbMap', 'BsbMap')}
    assert h.LsbMap is not None and v.TsbMap is not None
    hm, vm, vo = f['hmtx'], f['vmtx'], f['VORG']
    g1 = f.getGlyphSet(location={'wght': 1.0}, normalized=True)
    n = 0
    for g in order:
        b = BoundsPen(g1); g1[g].draw(b)
        if not b.bounds:
            continue
        x0, y0, x1, y1 = b.bounds
        adv, lsb = hm[g]; vadv, tsb = vm[g]
        oy = vo.VOriginRecords.get(g, vo.defaultVertOriginY)
        assert lsb + d['LsbMap'][g] == math.floor(x0), g
        assert abs((adv + d['AdvWidthMap'][g] - x1) - (adv - b0x1(f, g) + d['RsbMap'][g])) <= 1, g
        assert abs((oy + e['VOrgMap'][g] - y1) - (tsb + e['TsbMap'][g])) <= 1, g
        b0 = BoundsPen(f.getGlyphSet()); f.getGlyphSet()[g].draw(b0)
        bsb0 = b0.bounds[1] - (oy - vadv)
        bsb1 = y0 - (oy + e['VOrgMap'][g] - vadv - e['AdvHeightMap'][g])
        assert abs(bsb1 - (bsb0 + e['BsbMap'][g])) <= 1, g
        n += 1
    assert n > 400


def b0x1(f, g):
    b = BoundsPen(f.getGlyphSet()); f.getGlyphSet()[g].draw(b)
    return b.bounds[2]


def test_vf_reuse_across_regions(tmp_path):
    """a region of the variable OTC built from the glyphs of another (they share one
    CFF2) is the same font as one built on its own"""
    _, vf = _region_sources(tmp_path)
    rec = {}
    build.build_variable(build.open_font(vf, face='SC'), tmp_path / 'sc.otf', P, workers=1, region='SC', record=rec)
    assert rec
    build.build_variable(build.open_font(vf, face='TC'), tmp_path / 'tc-reuse.otf', P, workers=1, region='TC',
                         reuse=rec)
    build.build_variable(build.open_font(vf, face='TC'), tmp_path / 'tc.otf', P, workers=1, region='TC')
    _same_tables(tmp_path / 'tc.otf', tmp_path / 'tc-reuse.otf')


def test_vf_reuse_rebuilds_glyphs_seen_differently(tmp_path):
    """regions sharing a CFF2 but not an advance (any variable OTC whose hmtx is not
    the same glyph index for glyph index): that glyph is built again, not reused"""
    fonts = [_named(SRC['VF'], f'Noto Serif CJK {r}') for r in ('SC', 'TC')]
    adv, lsb = fonts[1]['hmtx']['uni6C38']
    fonts[1]['hmtx']['uni6C38'] = (adv + 100, lsb)   # 永: the expansion centred elsewhere
    vf = tmp_path / 'src-vf.ttc'
    coll = TTCollection(); coll.fonts = fonts
    coll.save(vf, shareTables=True)
    c = TTCollection(vf, lazy=True)
    assert c.fonts[0].reader.tables['CFF2'].offset == c.fonts[1].reader.tables['CFF2'].offset
    assert c.fonts[0].reader.tables['hmtx'].offset != c.fonts[1].reader.tables['hmtx'].offset
    c.close()
    rec = {}
    build.build_variable(build.open_font(vf, face='SC'), tmp_path / 'sc.otf', P, workers=1, region='SC', record=rec)
    build.build_variable(build.open_font(vf, face='TC'), tmp_path / 'tc-reuse.otf', P, workers=1, region='TC',
                         reuse=rec)
    build.build_variable(build.open_font(vf, face='TC'), tmp_path / 'tc.otf', P, workers=1, region='TC')
    _same_tables(tmp_path / 'tc.otf', tmp_path / 'tc-reuse.otf')
    sc, tc = TTFont(tmp_path / 'sc.otf'), TTFont(tmp_path / 'tc.otf')
    cs = lambda f: f['CFF2'].cff.topDictIndex[0].CharStrings['uni6C38'].bytecode
    assert cs(sc) != cs(tc)                     # the advance does change the glyph


def test_super_otc(tmp_path):
    """every region of a weight shares one CFF (one CFF2 for the variable fonts) in
    the five-region collection; each face keeps its own names and tables"""
    ttc, _ = _region_sources(tmp_path)
    d = tmp_path / 'out'
    build.build_static_batch(ttc, d, P, region='SC,TC', weights=['Regular', 'Heavy'], workers=1)
    for r in ('SC', 'TC'):
        vf = _named(SRC['VF'], f'Noto Serif CJK {r}'); vf.save(tmp_path / f'vf{r}.otf')
        build.build_variable(build.open_font(tmp_path / f'vf{r}.otf'), d / f'{P.ps_name}{r}VF.otf', P,
                             workers=1, region=r)
    for variable, n in ((False, 4), (True, 2)):
        out, rep = compress.pack_super_otc(d, P, variable=variable)
        assert all(not odd for _, _, odd in rep), rep
        c = TTCollection(out, lazy=True)
        assert len(c.fonts) == n
        tag = 'CFF2' if variable else 'CFF '
        offs = [f.reader.tables[tag].offset for f in c.fonts]
        assert len(set(offs)) == n // 2                       # one per weight
        names = [f['name'].getDebugName(6) for f in c.fonts]
        assert names[0].startswith(f'{P.ps_name}SC') and names[1].startswith(f'{P.ps_name}TC')
        if not variable:
            cff = c.fonts[0]['CFF '].cff
            assert cff.fontNames == [f'{P.ps_name}-Regular']
            assert all(fd.FontName.startswith(f'{P.ps_name}-Regular-') for fd in cff.topDictIndex[0].FDArray)
        for f in c.fonts:                                    # every face draws
            gs = f.getGlyphSet(); gs[f.getBestCmap()[ord('永')]].draw(RecordingPen())


def test_cli_bad_value_and_weight(tmp_path):
    with pytest.raises(SystemExit, match='squash'):
        cli.main(['build-static', str(SRC['Regular']), 'x.otf', '--set', 'squash=oops'])
    with pytest.raises(SystemExit, match='ExtraLight'):
        cli.main(['build-batch', str(SRC['Regular']), str(tmp_path), '--weights', 'Nope'])


# ------------------------------------------------------------------ packaging
def test_pack_otc(built, tmp_path):
    for w in ('Regular', 'Heavy'):
        shutil.copy(built[w], tmp_path)
    dst = compress.pack_otc(tmp_path, tmp_path / 'x.ttc', region='SC', ps_name=P.ps_name)
    fonts = TTCollection(dst).fonts
    assert [f['name'].getDebugName(17) or f['name'].getDebugName(2) for f in fonts] == ['Regular', 'Heavy']


def test_compress(built, tmp_path):
    pytest.importorskip('cffsubr')
    shutil.copy(built['Regular'], tmp_path)
    compress.run(tmp_path, check=True)
    a, b = TTFont(built['Regular']), TTFont(tmp_path / built['Regular'].name)
    cff = b['CFF '].cff
    assert len(cff.GlobalSubrs) > 0                          # subroutinized, not copied
    assert (tmp_path / built['Regular'].name).stat().st_size < built['Regular'].stat().st_size
    for g in a.getGlyphOrder():
        ra, rb = RecordingPen(), RecordingPen()
        a.getGlyphSet()[g].draw(ra); b.getGlyphSet()[g].draw(rb)
        assert ra.value == rb.value, g


def test_compress_shared_regions(tmp_path):
    """two regions of a weight with the same outlines: subroutinized once, the
    other region takes the table under its own names, outlines unchanged"""
    pytest.importorskip('cffsubr')
    d = tmp_path / 'f'
    for r in ('SC', 'TC'):
        build.build_static(build.open_font(SRC['Regular']), d / f'{P.ps_name}{r}-Regular.otf', P, workers=1, region=r)
    raw = {r: TTFont(d / f'{P.ps_name}{r}-Regular.otf') for r in ('SC', 'TC')}
    out = tmp_path / 'o'
    compress.run(d, out, workers=2, p=P)
    a, b = TTFont(out / f'{P.ps_name}SC-Regular.otf'), TTFont(out / f'{P.ps_name}TC-Regular.otf')
    assert b['CFF '].cff.fontNames == [f'{P.ps_name}TC-Regular']
    assert all(fd.FontName.startswith(f'{P.ps_name}TC-') for fd in b['CFF '].cff.topDictIndex[0].FDArray)
    assert a['CFF '].cff.GlobalSubrs and len(a['CFF '].cff.GlobalSubrs) == len(b['CFF '].cff.GlobalSubrs)
    for g in raw['TC'].getGlyphOrder()[::7]:
        ra, rb = RecordingPen(), RecordingPen()
        raw['TC'].getGlyphSet()[g].draw(ra); b.getGlyphSet()[g].draw(rb)
        assert ra.value == rb.value, g


def test_pack_super_cli_out(tmp_path):
    """pack-otc --super --out FOLDER: the variable collection goes there too, and a
    folder with only variable fonts works"""
    d = tmp_path / 'f'
    for r in ('SC', 'TC'):
        vf = _named(SRC['VF'], f'Noto Serif CJK {r}'); vf.save(tmp_path / f'vf{r}.otf')
        build.build_variable(build.open_font(tmp_path / f'vf{r}.otf'), d / f'{P.ps_name}{r}VF.otf', P,
                             workers=1, region=r)
    cli.main(['pack-otc', str(d), '--super', '--out', str(tmp_path / 'otc')])
    assert [f.name for f in (tmp_path / 'otc').iterdir()] == [f'{P.ps_name}-VF.ttc']


def test_woff2(built, tmp_path):
    pytest.importorskip('brotli')
    shutil.copy(built['Regular'], tmp_path)
    compress.to_woff2(tmp_path)
    w = TTFont(tmp_path / (built['Regular'].stem + '.woff2'))
    assert w.flavor == 'woff2' and w.getGlyphOrder() == TTFont(built['Regular']).getGlyphOrder()


def test_qa_outline_runs():
    """qa-outline maps the fixture with the build's own map_points (static and
    variable): no straight edge turned slanted, no kink at a smooth joint, no
    reversed segment, no curve handle out of proportion (steps of a few units
    between touching edges remain for review)."""
    from pingyuan import qa
    for w, ts in (('Regular', (P.t_for_weight(400),)), ('VF', (0.0, 1.0))):
        res = qa.outline(build.open_font(SRC[w]), P, ts)
        assert res
        bad = [(r['g'], i) for r in res for i in r['issues'] if i[0] in ('flip', 'tilt_h', 'tilt_v', 'kink', 'curve')]
        assert not bad, bad


# ------------------------------------------------------------------ regions
NAME_CHECKS = ('typographic family / style', 'legacy family (nameID 1)', 'PostScript name',
               'localised names (1, 2, 4, 16, 17)', 'no Reserved Font Name "Source" (OFL)')


@pytest.mark.parametrize('region', ['JP', 'KR', 'TC', 'HK'])
def test_rename_region_names(built, tmp_path, region):
    """`pingyuan rename` writes the family, PostScript and localised names of a region"""
    from pingyuan import regions
    out = tmp_path / 'r.otf'
    cli.main(['rename', str(built['Regular']), str(out), '--region', region])
    R = release.Report()
    font = TTFont(out)
    release.check_font(R, region, font, TTFont(SRC['Regular']), P, region, False, 'Regular')
    bad = [r for r in R.rows if r[1] in NAME_CHECKS and r[2] != 'pass']
    assert not bad, bad
    n = release._names(font)
    assert n[(16, regions.LANGUAGE[region])].startswith(P.local_names[region])
    assert n[(6, 0x409)] == f'{P.ps_name}{region}-Regular'


def _squeeze(path, text, vertical=False, lang='zh-Hans'):
    hb = pytest.importorskip('uharfbuzz')
    f = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    tag = 'vchw' if vertical else 'chws'

    def adv(on):
        b = hb.Buffer(); b.add_str(text)
        b.direction = 'ttb' if vertical else 'ltr'; b.script = 'Hani'; b.language = lang
        hb.shape(f, b, {tag: on})
        return sum((-g.y_advance if vertical else g.x_advance) for g in b.glyph_positions)
    return adv(False) - adv(True)


def test_chws_sc_and_tc(built, tmp_path):
    """contextual spacing from halt / vhal, in SC (stops in the corner) and TC
    (centred stops), each shaped in its own language (a bare 'zh' would give the
    TC font SC's stops through locl): bracket pairs and a stop before an opening
    bracket lose half an em (vertically the scaled half); a stop before a closing
    bracket too in SC, while TC's centred stops (and ！) have no empty half to
    lose; two stops in a row are never squeezed"""
    tc = tmp_path / 'tc.otf'
    build.build_static(build.open_font(SRC_TC), tc, P, workers=1, region='TC')
    half = int(round(500 * P.vertical_advance))
    for path, lang, centred in ((built['Regular'], 'zh-Hans', False), (tc, 'zh-Hant', True)):
        for text in ('「『', '」（', '」「', '。「'):
            assert _squeeze(path, text, lang=lang) == 500, (path.name, text)
        for text in ('！」', '。」', '。・'):         # ・ keeps its quarter em after a stop
            assert _squeeze(path, text, lang=lang) == (0 if centred else 500), (path.name, text)
        assert _squeeze(path, '「『', vertical=True, lang=lang) == half
        for text in ('。。', '。、', '，。'):
            assert _squeeze(path, text, lang=lang) == 0, (path.name, text)
    # the release check shapes each region in its own language too
    R = release.Report()
    release.check_kerning(R, 'Regular', tc, SRC_TC, 0, P, False, 'TC')
    row = next(r for r in R.rows if r[1] == 'chws / vchw shaping (HarfBuzz)')
    assert row[2] == 'pass' and 'zh-Hant, centred' in row[3], row


def _palt_margins(path, ch, wght=None):
    """left and right ink margins of ch set alone with palt (no chws)"""
    import uharfbuzz as hb
    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    if wght is not None:
        font.set_variations({'wght': wght})
    buf = hb.Buffer(); buf.add_str(ch); buf.guess_segment_properties()
    hb.shape(font, buf, {'palt': True, 'chws': False})
    pos = buf.glyph_positions[0]
    tt = TTFont(path); g = tt.getGlyphOrder()[buf.glyph_infos[0].codepoint]
    x0, _, x1, _ = _bounds(tt, ch, {'wght': wght} if wght else None)
    assert g == tt.getBestCmap()[ord(ch)]
    return round(x0 + pos.x_offset), round(pos.x_advance - x1 - pos.x_offset)


@pytest.mark.parametrize('w, wght', [('Regular', None), ('Heavy', None), ('VF', 250), ('VF', 900)])
def test_palt_keeps_ink_margins(built, w, wght):
    """proportional kana keep the source's ink margins although inner-space
    expansion widened them (る about 13 units a side in Regular); the variable font
    at its masters too"""
    pytest.importorskip('uharfbuzz')
    for ch in 'あるのはぱパ':
        src = _palt_margins(SRC[w], ch, wght)
        assert abs(src[0] - _palt_margins(built[w], ch, wght)[0]) <= 1, ch
        assert abs(src[1] - _palt_margins(built[w], ch, wght)[1]) <= 1, ch


def _vpal_space(path, ch, wght=None):
    """space above and below the ink of ch set alone vertically with vpal"""
    import uharfbuzz as hb
    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    if wght is not None:
        font.set_variations({'wght': wght})
    buf = hb.Buffer(); buf.add_str(ch); buf.direction = 'ttb'; buf.script = 'Hira'
    hb.shape(font, buf, {'vpal': True, 'vert': True})
    pos, info = buf.glyph_positions[0], buf.glyph_infos[0]
    e = font.get_glyph_extents(info.codepoint)
    top = -(pos.y_offset + e.y_bearing)
    return top, -pos.y_advance - top + e.height


@pytest.mark.parametrize('w, wght', [('Regular', None), ('Heavy', None), ('VF', 250), ('VF', 900)])
def test_vpal_scales_space(built, w, wght):
    """vertical proportional kana: the space vpal leaves above and below the ink
    is the source's scaled like the vertical advance (scaling the vpal values left
    it about as large as in the source, against an advance of 0.85)"""
    pytest.importorskip('uharfbuzz')
    for ch in 'あるのはぱパ':
        src, out = _vpal_space(SRC[w], ch, wght), _vpal_space(built[w], ch, wght)
        for a, b in zip(src, out):
            assert abs(a * P.vertical_advance - b) <= 1.5, (ch, src, out)


def _named(path, family):
    f = TTFont(path)
    for r in f['name'].names:
        r.string = r.toUnicode().replace('Fixture Serif SC', family).replace('FixtureSerifSC', family.replace(' ', ''))
    return f


@pytest.mark.parametrize('workers, method', [(1, None), (2, 'fork'), (2, 'spawn')])
def test_build_batch_regions(built, tmp_path, monkeypatch, workers, method):
    """build-batch over two regions that share their glyphs (one CFF per weight,
    as in the Source Han Serif super OTC): the same fonts as build-static, and the
    second region costs no extra glyph processing; in one process or a pool"""
    import multiprocessing as mp
    if method and method not in mp.get_all_start_methods():
        pytest.skip(f'no {method}')
    monkeypatch.setenv('PINGYUAN_MIN_POOL', '0')
    if method:
        monkeypatch.setenv('PINGYUAN_START', method)
    fonts = [_named(SRC[w], f'Noto Serif CJK {r}') for r in ('SC', 'TC') for w in ('Regular', 'Heavy')]
    ttc = tmp_path / 'src.ttc'
    coll = TTCollection(); coll.fonts = fonts
    coll.save(ttc, shareTables=True)
    out = tmp_path / 'out'
    build.build_static_batch(ttc, out, P, region='SC,TC', weights=['Regular', 'Heavy'], workers=workers)
    for w in ('Regular', 'Heavy'):
        a, b = TTFont(built[w]), TTFont(out / f'{P.ps_name}SC-{w}.otf')
        for tag in a.keys():
            if tag not in ('head', 'GlyphOrder', 'name'):
                assert a.reader[tag] == b.reader[tag], (w, tag)
        c = TTFont(out / f'{P.ps_name}TC-{w}.otf')
        for g in a.getGlyphOrder():
            ra, rc = RecordingPen(), RecordingPen()
            a.getGlyphSet()[g].draw(ra); c.getGlyphSet()[g].draw(rc)
            assert ra.value == rc.value, (w, g)


def test_face_flags_match_glyphs_by_index(tmp_path):
    """the variable super OTC names the glyphs of its shared CFF2 differently per
    region (post table): face_flags matches the regions glyph by glyph index"""
    _, ttc = _region_sources(tmp_path)
    order = TTFont(SRC['VF']).getGlyphOrder()
    m = {g: (g if i == 0 else f'g1_{i:05d}') for i, g in enumerate(order)}
    fa = build.open_font(ttc, face='SC'); fb = build.open_font(ttc, face='TC')
    fa._pingyuan_subsetted = fb._pingyuan_subsetted = False
    assert fb.getGlyphOrder() == [m[g] for g in order] != fa.getGlyphOrder()
    assert build._rename_flags(build.face_flags(fa, P), m) == build.face_flags(fb, P)


@pytest.mark.skipif(not os.path.isdir('/proc/self/fd'), reason='needs /proc')
def test_in_place_saves_release_the_file(tmp_path, monkeypatch):
    """Windows cannot replace a file this process still holds open: compressing in
    place (a region taking the subroutinized table of its weight) must close the
    font it read before moving the new file in. Checked here through /proc."""
    pytest.importorskip('cffsubr')
    from pingyuan import files
    real = files.os.replace

    def replace(a, b):
        held = {os.path.realpath(os.readlink(f'/proc/self/fd/{fd}')) for fd in os.listdir('/proc/self/fd')
                if os.path.exists(f'/proc/self/fd/{fd}')}
        assert os.path.realpath(b) not in held, f'{b} still open'
        real(a, b)
    monkeypatch.setattr(files.os, 'replace', replace)
    d = tmp_path / 'f'
    for r in ('SC', 'TC'):
        build.build_static(build.open_font(SRC['Regular']), d / f'{P.ps_name}{r}-Regular.otf', P, workers=1, region=r)
    compress.run(d, workers=1, p=P)                          # in place, as release does
    assert TTFont(d / f'{P.ps_name}TC-Regular.otf')['CFF '].cff.fontNames == [f'{P.ps_name}TC-Regular']


def test_same_outlines_checks_heavy_master(built, tmp_path):
    """the subroutinizing check looks at both masters of a variable font: one that
    differs only at the Heavy end is caught"""
    from dataclasses import replace
    other = tmp_path / 'vf.otf'
    build.build_variable(build.open_font(SRC['VF']), other, replace(P, curve_compensation=(0.15, 0.1)),
                         workers=1, region='SC')
    bad = compress._same_outlines(built['VF'], other, step=1)
    assert bad and bad.endswith('(Heavy master)')


def test_weight_aliases(tmp_path):
    """Normal / Black are the Regular / Heavy fonts"""
    st, _ = _region_sources(tmp_path, regions=('SC',))
    build.build_static_batch(st, tmp_path / 'o', P, region='SC', weights=['Normal', 'Regular'], workers=1)
    assert [f.name for f in (tmp_path / 'o').iterdir()] == [f'{P.ps_name}SC-Regular.otf']


def test_single_face_file_is_not_another_weight(tmp_path):
    """a single-face source is only itself: asked for another weight or region
    (build-batch over one .otf, build-static --weight) it is refused, not turned
    into a fake weight"""
    f = _named(SRC['Regular'], 'Noto Serif CJK SC'); f.save(tmp_path / 'sc.otf')
    assert build.open_font(tmp_path / 'sc.otf', face='SC Regular')
    for face in ('SC Bold', 'TC Regular'):
        with pytest.raises(Error, match='holds SC Regular'):
            build.open_font(tmp_path / 'sc.otf', face=face)
    with pytest.raises(Error, match='--weight 900'):
        build.build_static(build.open_font(tmp_path / 'sc.otf'), tmp_path / 'x.otf', P, weight=900, workers=1)


def test_cli_missing_file_is_a_message(tmp_path):
    with pytest.raises(SystemExit, match='not found: .*nope.otf'):
        cli.main(['build-static', str(tmp_path / 'nope.otf'), str(tmp_path / 'x.otf')])
    with pytest.raises(SystemExit, match='not found: .*nope.toml'):
        cli.main(['build-static', str(SRC['Regular']), str(tmp_path / 'x.otf'), '--config', str(tmp_path / 'nope.toml')])


def test_release_resume_and_clean_together(tmp_path):
    from pingyuan import dist
    with pytest.raises(Error, match='give one of them'):
        dist.run(SRC['Regular'], None, tmp_path / 'r', P, region='SC', resume=True, clean=True)


def test_single_file_without_face(tmp_path):
    """a single .otf given without --face is what its name says (TC here):
    the command line does not ask for SC Regular by default"""
    _named(SRC['Regular'], 'Noto Serif CJK TC').save(tmp_path / 'tc.otf')
    cli.main(['build-static', str(tmp_path / 'tc.otf'), str(tmp_path / 'x.otf'), '--sample', '永ABC'])
    assert 'TC' in TTFont(tmp_path / 'x.otf')['name'].getDebugName(1)


def test_build_batch_refuses_a_variable_source(tmp_path):
    _, vf = _region_sources(tmp_path)
    with pytest.raises(Error, match='variable font'):
        build.build_static_batch(vf, tmp_path / 'out', P, region='SC', weights=['Regular'], workers=1)


def test_compress_variable_regions_named_differently(tmp_path):
    """the variable fonts of two regions whose glyphs are named differently: the
    subroutinized CFF2 of one goes to the other as bytes (decompiled under the
    first one's names it does not fit: "CFF2 CharStrings must form a glyph-order
    prefix"), and the variable super OTC shares it"""
    pytest.importorskip('cffsubr')
    _, ttc = _region_sources(tmp_path)
    out = tmp_path / 'out'; out.mkdir()
    for r in ('SC', 'TC'):
        build.build_variable(build.open_font(ttc, face=r), out / f'{P.ps_name}{r}VF.otf', P, workers=1, region=r)
    compress.run(out, include_vf=True, check=True, p=P)
    a, b = (TTFont(out / f'{P.ps_name}{r}VF.otf') for r in ('SC', 'TC'))
    assert a.reader['CFF2'] == b.reader['CFF2'] and len(a['CFF2'].cff.GlobalSubrs) > 0
    assert a.getGlyphOrder() != b.getGlyphOrder()
    path, rep = compress.pack_super_otc(out, P, variable=True)
    assert rep[0][1] == ['SC', 'TC']


def _advances(path, text, lang, script, wght=None):
    import uharfbuzz as hb
    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    if wght is not None:
        font.set_variations({'wght': wght})
    buf = hb.Buffer(); buf.add_str(text); buf.guess_segment_properties(); buf.language = lang; buf.script = script
    hb.shape(font, buf, {})
    return [p.x_advance for p in buf.glyph_positions]


@pytest.mark.parametrize('w, wght', [('Regular', None), ('Heavy', None), ('VF', 250), ('VF', 900)])
def test_latin_figures_and_korean_space(built, w, wght):
    """Latin text gets the source's tabular figures by locl: they stay tabular (one
    common advance, narrowed like the rest); the Korean word space, also a locl
    form, keeps its advance next to the hangul"""
    pytest.importorskip('uharfbuzz')
    src, out = _advances(SRC[w], '0123456789', 'en', 'Latn', wght), _advances(built[w], '0123456789', 'en', 'Latn', wght)
    assert len(set(src)) == 1 and len(set(out)) == 1, out
    assert out[0] < src[0]
    src, out = _advances(SRC[w], '한 글', 'ko', 'Hang', wght), _advances(built[w], '한 글', 'ko', 'Hang', wght)
    assert out == src and src[1] > _advances(SRC[w], 'a b', 'en', 'Latn', wght)[1]


# ------------------------------------------------------------------ generic invariants
@pytest.mark.parametrize('kind', ['Regular', 'VF'])
def test_identity_transform(tmp_path, kind):
    """Metamorphic identity: with every scale at 1.0, thickening/expansion/rounding
    off and chws off, outlines, metrics, VORG, BASE (both masters) and shaping stay
    at the source (catches sign, centre-point and formula errors generically)"""
    from dataclasses import replace
    id_p = replace(
        P, squash=1.0, hstem_thickness=(1.0, 1.0), zhonggong_x=(0.0, 0.0), zhonggong_y=(0.0, 0.0),
        curve_compensation=(0.0, 0.0), latin_curve_compensation=(0.0, 0.0),
        kana_curve_compensation=(0.0, 0.0), hangul_curve_compensation=(0.0, 0.0),
        round_corners=False, latin_spacing=1.0, latin_width=1.0, face_width=1.0,
        symbol_scale=1.0, rigid_scale=1.0, ring_scale=1.0, latin_ring_scale=(1.0, 1.0),
        vertical_advance=1.0, line_metrics=1.0, chws=False,
    )
    out = tmp_path / f'id_{kind}.otf'
    src_f = build.open_font(SRC[kind])
    try:
        if kind == 'VF':
            build.build_variable(src_f, out, id_p, workers=1, region='SC')
        else:
            build.build_static(src_f, out, id_p, workers=1, region='SC')
    finally:
        src_f.close()
    a, b = TTFont(SRC[kind]), TTFont(out)
    try:
        order = a.getGlyphOrder()
        assert [g for g in order if a['hmtx'][g][0] != b['hmtx'][g][0]] == []
        assert [g for g in order if a['vmtx'][g][0] != b['vmtx'][g][0]] == []
        va = {g: a['VORG'].VOriginRecords.get(g, a['VORG'].defaultVertOriginY) for g in order}
        vb = {g: b['VORG'].VOriginRecords.get(g, b['VORG'].defaultVertOriginY) for g in order}
        assert va == vb
        for tbl, attrs in (('OS/2', ('sTypoAscender', 'sTypoDescender', 'sTypoLineGap', 'usWinAscent', 'usWinDescent')),
                           ('hhea', ('ascent', 'descent', 'lineGap')),
                           ('post', ('underlinePosition',))):
            for attr in attrs:
                assert getattr(a[tbl], attr) == getattr(b[tbl], attr), (tbl, attr)
        for wght in ([None] if kind != 'VF' else [250, 900]):
            assert release._base_coords(a, wght) == release._base_coords(b, wght), wght
        locs = [None] if kind != 'VF' else [{'wght': 0.0}, {'wght': 1.0}]
        for loc in locs:
            ga = a.getGlyphSet(location=loc, normalized=True) if loc else a.getGlyphSet()
            gb = b.getGlyphSet(location=loc, normalized=True) if loc else b.getGlyphSet()
            for g in order:
                ba, bb = BoundsPen(ga), BoundsPen(gb)
                ga[g].draw(ba); gb[g].draw(bb)
                assert (ba.bounds is None) == (bb.bounds is None), (g, loc)
                if ba.bounds:
                    assert max(abs(x - y) for x, y in zip(ba.bounds, bb.bounds)) <= 1.0, (g, loc, ba.bounds, bb.bounds)
    finally:
        a.close(); b.close()
    hb = pytest.importorskip('uharfbuzz')
    fa = hb.Font(hb.Face(hb.Blob.from_file_path(str(SRC[kind]))))
    fb = hb.Font(hb.Face(hb.Blob.from_file_path(str(out))))
    for wght in ([None] if kind != 'VF' else [250, 400, 900]):
        if wght is not None:
            fa.set_variations({'wght': wght}); fb.set_variations({'wght': wght})
        for txt, dr, scr, lg, ft in (
            ('AV To Wa', 'ltr', 'Latn', 'en', {'kern': True}),
            ('0123456789', 'ltr', 'Latn', 'en', {}),
            ('あるのはぱパ', 'ltr', 'Hira', 'ja', {'palt': True}),
            ('あるのはぱパ', 'ttb', 'Hira', 'ja', {'vpal': True, 'vert': True}),
            ('ㄓ\u0301ㄨ\u030c', 'ltr', 'Bopo', 'zh-Hant', {}),
            ('ㄓ\u0301ㄨ\u030c', 'ttb', 'Bopo', 'zh-Hant', {'vert': True}),
            ('한 글', 'ltr', 'Hang', 'ko', {}),
        ):
            def run_hb(hf):
                buf = hb.Buffer(); buf.add_str(txt); buf.direction = dr; buf.script = scr; buf.language = lg
                hb.shape(hf, buf, ft)
                return [(p.x_advance, p.y_advance, p.x_offset, p.y_offset) for p in buf.glyph_positions]
            ra, rb = run_hb(fa), run_hb(fb)
            assert all(abs(x - y) <= 1 for pa, pb in zip(ra, rb) for x, y in zip(pa, pb)), (kind, wght, txt, ra, rb)


@pytest.mark.parametrize('kind', ['Regular', 'Heavy', 'VF'])
def test_outline_invariants(built, kind):
    """Across every glyph (both masters for VF): ink/blank conservation, blank
    advances unchanged, signed Bezier area keeps sign & sane ratio, vertical bounds
    stay inside the squashed envelope"""
    from fontTools.pens.areaPen import AreaPen
    from pingyuan import categories, spacing
    sf, bf = TTFont(SRC[kind]), TTFont(built[kind])
    try:
        order = bf.getGlyphOrder()
        cm = bf.getBestCmap()
        spaces = {cm[u] for u in spacing.SPACES if u in cm}
        rigid_set = categories.rigid_glyphs(sf)
        locs = [None] if kind != 'VF' else [{'wght': 0.0}, {'wght': 1.0}]
        for loc in locs:
            sgs = sf.getGlyphSet(location=loc, normalized=True) if loc else sf.getGlyphSet()
            bgs = bf.getGlyphSet(location=loc, normalized=True) if loc else bf.getGlyphSet()
            for g in order:
                sb, bb = BoundsPen(sgs), BoundsPen(bgs)
                sgs[g].draw(sb); bgs[g].draw(bb)
                assert (sb.bounds is None) == (bb.bounds is None), (kind, loc, g)
                if bb.bounds is None:
                    if loc is None and g not in spaces:
                        assert bf['hmtx'][g][0] == sf['hmtx'][g][0], (kind, g)
                    continue
                dev, tol = release.y_deviation(sb.bounds, bb.bounds, P, g in rigid_set)
                assert dev <= tol, (kind, loc, g, dev, tol)
                sa, ba = AreaPen(sgs), AreaPen(bgs)
                sgs[g].draw(sa); bgs[g].draw(ba)
                if abs(sa.value) > 100:
                    assert sa.value * ba.value > 0, (kind, loc, g, sa.value, ba.value)
                    assert 0.55 <= ba.value / sa.value <= 1.25, (kind, loc, g, ba.value / sa.value)
    finally:
        sf.close(); bf.close()


def test_classification_consistent_across_weights():
    """Every glyph keeps the same category and spacing bucket across weights and VF
    (catches width/height-threshold flips at one weight, such as @ at Heavy 1000)"""
    from pingyuan import categories, spacing
    sigs = {}
    for kind in ('Regular', 'Heavy', 'VF'):
        f = build.open_font(SRC[kind])
        try:
            cats = categories.classify(f, P)
            tight, spaces = spacing.glyphs(f, cats)
            sigs[kind] = [(cats[g], g in tight, g in spaces) for g in f.getGlyphOrder()]
        finally:
            f.close()
    assert sigs['Regular'] == sigs['Heavy'] == sigs['VF']


def test_release_closes_files(built, tmp_path):
    """Cross-platform (Windows + Linux) file-handle leak guard: release.run
    (including vf_vs_static), check_packages and render.specimen close every opened
    font before returning, so the directory can be deleted at once without GC"""
    pytest.importorskip('freetype'); pytest.importorskip('scipy'); pytest.importorskip('uharfbuzz')
    import warnings
    from pingyuan import render
    work = tmp_path / 'work'
    otf = work / 'OTF'; otf.mkdir(parents=True)
    for w in ('Regular', 'VF'):
        shutil.copy(built[w], otf / built[w].name)
    import gc
    gc.collect()                           # earlier tests' garbage is not ours
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always', ResourceWarning)
        release.run(otf, SRC['Regular'], SRC['VF'], P, region='SC', ots=False, workers=1, weights=['Regular'])
        release.check_packages(work, P, ots=False, woff2=False)
        render.specimen(work / 'spec.html', otf / built['Regular'].name, SRC['Regular'])
        gc.collect()                       # an unclosed TTFont sits in a reference cycle
    shutil.rmtree(work)                    # Windows raises PermissionError if any TTFont was left open
    leaks = [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)]
    assert not leaks, leaks


def test_blank_advance_check_does_not_trust_spacing(built, monkeypatch):
    """the Korean word space narrowed by a spacing.glyphs that wrongly counts it as
    Latin: the advance check that trusts spacing.glyphs passes it, the blank-glyph
    check (independent of it) does not"""
    from pingyuan import spacing
    font, src = TTFont(built['Regular']), TTFont(SRC['Regular'])
    adv, lsb = font['hmtx']['cid63015']
    font['hmtx']['cid63015'] = (round(adv * 0.95), lsb)
    real = spacing.glyphs
    monkeypatch.setattr(spacing, 'glyphs', lambda f, c: (real(f, c)[0] | {'cid63015'}, real(f, c)[1]))
    R = release.Report()
    release.check_font(R, 'Regular', font, src, P, 'SC', False, 'Regular')
    assert [r[1] for r in R.failed] == ['blank glyphs keep advance; no ink lost']
