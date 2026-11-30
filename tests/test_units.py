import pytest
import random
from dataclasses import asdict
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import RecordingPen
from pingyuan import config, regions
from pingyuan.outline import contours_from_rec, _compile_contour, _winding, ink_fn, RAY_DY
from test_golden import ROOT, CASES


def test_default_toml_matches_params():
    assert asdict(config.load(ROOT / 'config' / 'default.toml')) == asdict(config.Params())


def test_t_for_weight():
    p = config.Params()
    assert abs(p.t_for_weight(400) - 0.2100184621) < 1e-9
    assert p.t_for_weight(250) == 0.0 and p.t_for_weight(900) == 1.0


def test_unknown_key(tmp_path):
    f = tmp_path / 'x.toml'; f.write_text('[shape]\nsquashh = 0.8\n')
    with pytest.raises(KeyError):
        config.load(f)


def _cs(case):
    r = RecordingPen(); r.value = [(op, tuple(tuple(pt) for pt in a)) for op, a in case['src'][0]]
    return r, contours_from_rec(r)


def test_winding_matches_pointinsidepen():
    random.seed(1)
    for case in CASES[:12]:
        r, cs = _cs(case)
        for _ in range(200):
            x, y = random.uniform(-50, 1050), random.uniform(-150, 900)
            pen = PointInsidePen(None, (x, y + RAY_DY), evenOdd=False); r.replay(pen)   # rays are cast at y + RAY_DY
            assert (sum(_winding(_compile_contour(c), x, y) for c in cs) != 0) == pen.getResult()


def test_ink_matches_winding():
    random.seed(2)
    for case in CASES:
        if not case['src'][0]:
            continue
        _, cs = _cs(case)
        ink = ink_fn(cs); comp = [_compile_contour(c) for c in cs]
        for _ in range(300):
            x, y = random.uniform(-50, 1050), random.uniform(-150, 900)
            assert ink((x, y)) == (sum(_winding(cc, x, y) for cc in comp) != 0)


def test_crossings_robust_to_root_noise(monkeypatch):
    """a one-ulp change in the cubic solver's roots (another math library) must not
    change any ink decision at integer probe heights (see outline.RAY_DY)."""
    import math
    from pingyuan import outline
    solve = outline.solveCubic
    rng = random.Random(3)
    cases = [c for c in CASES if c['src'][0]][:20]
    pts = [(rng.randint(-20, 1020), rng.randint(-130, 890)) for _ in range(400)]
    base = []
    for c in cases:
        ink = ink_fn(_cs(c)[1]); base.append([ink(p) for p in pts])
    monkeypatch.setattr(outline, 'solveCubic', lambda *a: [r if r == 0.0 else math.nextafter(r, rng.choice((-1, 1)) * math.inf) for r in solve(*a)])
    for c, b in zip(cases, base):
        ink = ink_fn(_cs(c)[1])
        assert [ink(p) for p in pts] == b, c['name']


def test_enclosed_glyph_inner_corners_rounded():
    """Regression: enclosed components inside 囗/口 (e.g. 國, 回) must still get rounded corners."""
    by_name = {c['name']: c for c in CASES}
    for name in ('Regular 國', 'Regular 回'):
        c = by_name[name]
        r_src = RecordingPen(); r_src.value = [(op, tuple(tuple(pt) for pt in a)) for op, a in c['src'][0]]
        r_out = RecordingPen(); r_out.value = [(op, tuple(tuple(pt) for pt in a)) for op, a in c['out'][0]]
        cs_src = contours_from_rec(r_src)
        cs_out = contours_from_rec(r_out)
        src_curves = [sum(1 for t, _ in ct if t == 'curve') for ct in cs_src]
        out_curves = [sum(1 for t, _ in ct if t == 'curve') for ct in cs_out]
        # Inner component contours (e.g. 或 inside 國, inner 口 inside 回) must gain rounding curves
        gained = sum(1 for a, b in zip(src_curves, out_curves) if b > a)
        assert gained >= 2, f'{name}: only {gained} contours rounded ({src_curves} -> {out_curves})'


def test_degree_stays_round_while_aring_squashes():
    """Regression: ° and ⊕ stay circular, while Å uses latin_ring_scale (1.0, 0.9)."""
    by_name = {c['name']: c for c in CASES}
    for name in ('Regular °', 'Regular ⊕'):
        ops = by_name[name]['out'][0]
        pts = [pt for _, a in ops for pt in a]
        xs = [x for x, _ in pts]; ys = [y for _, y in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        assert abs(w / h - 1.0) < 0.04, f'{name}: expected circular, got {w}x{h}'

    # Å top ring contour should have width / height ~ 1.0 / 0.9 = 1.11
    r_a = RecordingPen()
    r_a.value = [(op, tuple(tuple(pt) for pt in a)) for op, a in by_name['Regular Å']['out'][0]]
    cs_a = contours_from_rec(r_a)
    ring_ratios = []
    for ct in cs_a:
        pts = [pt for _, a in ct for pt in a]
        xs = [x for x, _ in pts]; ys = [y for _, y in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if 80 <= w <= 260 and min(ys) > 400:
            ring_ratios.append(w / h)
    assert ring_ratios and all(1.05 <= r <= 1.18 for r in ring_ratios), ring_ratios


def test_corners_no_reversal_on_overlapping_trims():
    """Regression: corners.apply must not reverse segment direction when u_start >= u_end."""
    from pingyuan import corners as rc
    p = config.Params(round_tip=(40.0, 40.0), round_corner=(40.0, 40.0))
    # Short triangle where 0.35 * chord on a curved/hooked edge could cross
    segs = [
        ('line', [(100.0, 0.0)]),
        ('curve', [(90.0, 2.0), (10.0, 2.0), (0.0, 0.0)]),
        ('line', [(50.0, 80.0)]),
    ]
    st, out = rc.apply(segs, {0: 1.0, 1: 1.0, 2: 1.0}, 0.5, p)
    # Curve 1 ran from x=100 towards x=0; its trimmed middle segment must still run -x
    mid_curve = out[2]
    assert mid_curve[0] == 'curve'
    assert mid_curve[1][-1][0] < out[1][1][-1][0]


def test_chws_unfeatured_sublookup_and_idempotent():
    """Regression: chws ChainContextPos must invoke an unfeatured SinglePos lookup
    (not a top-level `halt` lookup, which triggers a TeX Live luaotfload bug),
    and calling chws.apply() twice must be idempotent."""
    from fontTools.ttLib import TTFont, newTable
    from fontTools.ttLib.tables import otTables as ot
    from pingyuan import chws

    f = TTFont()
    glyphs = ['.notdef', 'open', 'close', 'stop', 'mid']
    f.setGlyphOrder(glyphs)
    cmap = newTable('cmap'); cmap.tableVersion = 0
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    cs = CmapSubtable.newSubtable(4)
    cs.platformID, cs.platEncID, cs.language = 3, 1, 0
    cs.cmap = {0x300C: 'open', 0x300D: 'close', 0x3002: 'stop', 0x30FB: 'mid'}
    cmap.tables = [cs]
    f['cmap'] = cmap

    gpos = newTable('GPOS')
    t = gpos.table = ot.GPOS()
    t.Version = 0x00010000

    def single(gl, xpla, xadv, vfmt):
        st = ot.SinglePos(); st.Format = 1
        cov = ot.Coverage(); cov.glyphs = gl; st.Coverage = cov
        v = ot.ValueRecord()
        if xpla is not None: v.XPlacement = xpla
        if xadv is not None: v.XAdvance = xadv
        st.ValueFormat = vfmt; st.Value = v
        return st

    lk_halt = ot.Lookup(); lk_halt.LookupType = 1; lk_halt.LookupFlag = 0
    lk_halt.SubTable = [
        single(['open'], -500, -500, 0x5),
        single(['mid'], -250, -500, 0x5),
        single(['close', 'stop'], None, -500, 0x4),
    ]
    lk_halt.SubTableCount = 3
    t.LookupList = ot.LookupList(); t.LookupList.Lookup = [lk_halt]; t.LookupList.LookupCount = 1

    fr = ot.FeatureRecord(); fr.FeatureTag = 'halt'; fr.Feature = ot.Feature()
    fr.Feature.FeatureParams = None; fr.Feature.LookupListIndex = [0]; fr.Feature.LookupCount = 1
    t.FeatureList = ot.FeatureList(); t.FeatureList.FeatureRecord = [fr]; t.FeatureList.FeatureCount = 1

    sr = ot.ScriptRecord(); sr.ScriptTag = 'DFLT'; sr.Script = ot.Script()
    ls = ot.LangSys(); ls.LookupOrder = None; ls.ReqFeatureIndex = 0xFFFF
    ls.FeatureIndex = [0]; ls.FeatureCount = 1
    sr.Script.DefaultLangSys = ls; sr.Script.LangSysRecord = []; sr.Script.LangSysCount = 0
    t.ScriptList = ot.ScriptList(); t.ScriptList.ScriptRecord = [sr]; t.ScriptList.ScriptCount = 1
    f['GPOS'] = gpos

    assert chws.apply(f) == (2, 0)
    featured = {i for r in t.FeatureList.FeatureRecord for i in r.Feature.LookupListIndex}
    chws_lks = [r.Feature.LookupListIndex for r in t.FeatureList.FeatureRecord if r.FeatureTag == 'chws'][0]
    chain_lk = t.LookupList.Lookup[chws_lks[1]]
    sub_li = chain_lk.SubTable[0].PosLookupRecord[0].LookupListIndex
    assert sub_li not in featured
    assert t.LookupList.Lookup[sub_li].LookupType == 1

    n_before = len(t.LookupList.Lookup)
    assert chws.apply(f) == (2, 0)
    assert len(t.LookupList.Lookup) == n_before



def test_drop_degenerate_segments():
    from pingyuan.glyph import _drop_degenerate
    a = [('moveTo', ((0, 0),)), ('lineTo', ((0, 0),)), ('lineTo', ((100, 0),)),
         ('curveTo', ((101, 1), (99, 2), (100, 0))), ('lineTo', ((100, 100),)), ('closePath', ())]
    b = [('moveTo', ((0, 0),)), ('lineTo', ((5, 0),)), ('lineTo', ((100, 0),)),
         ('curveTo', ((101, 1), (99, 2), (100, 0))), ('lineTo', ((100, 100),)), ('closePath', ())]
    # the zero-length line is degenerate only in the first master: kept in both
    out = _drop_degenerate([a, b])
    assert [op for op, _ in out[0]] == ['moveTo', 'lineTo', 'lineTo', 'lineTo', 'closePath']
    assert [op for op, _ in out[1]] == ['moveTo', 'lineTo', 'lineTo', 'lineTo', 'closePath']
    assert _drop_degenerate([a])[0] == [a[0], a[2], a[4], a[5]]


def test_drop_spikes():
    from pingyuan.glyph import _drop_degenerate
    a = [('moveTo', ((0, 0),)), ('lineTo', ((100, 0),)), ('lineTo', ((110, 0),)), ('lineTo', ((100, 0),)),
         ('lineTo', ((100, 100),)), ('closePath', ())]
    assert [x for _, (x,) in _drop_degenerate([a])[0][:-1]] == [(0, 0), (100, 0), (100, 100)]


def test_versions_agree():
    import re
    from pingyuan import __version__
    v = config.load(ROOT / 'config' / 'default.toml').version
    assert v == config.Params().version == __version__
    assert re.search(r'^version = "([^"]+)"', (ROOT / 'pyproject.toml').read_text(encoding='utf-8'), re.M).group(1) == v
    assert f'Version {v}' in (ROOT / 'FONTLOG.txt').read_text(encoding='utf-8')


def test_set_override():
    p = config.override(config.Params(), ['strokes.curve_compensation=[0.15, 0.05]',
                                          'round.scope=cjk', 'zhonggong.kana=0.5'])
    assert p.curve_compensation == (0.15, 0.05) and p.round_scope == 'cjk' and p.zhonggong_kana == 0.5
    with pytest.raises(KeyError):
        config.override(config.Params(), ['no_such_thing=1'])


def test_section_prefix(tmp_path):
    f = tmp_path / 'x.toml'
    f.write_text('[round]\ntip = [1.0, 2.0]\n[zhonggong]\nkana = 0.5\nmax_stem = [80.0, 160.0]\n')
    p = config.load(f)
    assert p.round_tip == (1.0, 2.0) and p.zhonggong_kana == 0.5 and p.max_stem == (80.0, 160.0)
    f.write_text('[zhonggong]\nkana = 0.5\n[categories]\nzhonggong_kana = 0.4\n')
    with pytest.raises(KeyError):                     # the same parameter twice
        config.load(f)


def test_kern_class_split():
    """a kerning class mixing respaced glyphs with fixed-width ones is split, so
    the respaced pairs can be scaled and the others keep their value"""
    from fontTools.otlLib.builder import buildPairPosClassesSubtable, buildValue
    from pingyuan import spacing
    gm = {g: i for i, g in enumerate(['.notdef', 'a', 'dash3', 'b', 'c'])}
    st = buildPairPosClassesSubtable({(('a', 'dash3'), ('b', 'c')): (buildValue({'XAdvance': -100}), None)}, gm)
    assert spacing._split_classes(st, {'a', 'b'}) == 2
    pairs = list(spacing._pairs(st, {'a', 'b'}))
    assert sorted((v.XAdvance, ok) for v, ok in pairs if v is not None and getattr(v, 'XAdvance', 0)) == \
        [(-100, False)] * 3 + [(-100, True)]


def test_region_lists():
    assert regions.normalize('CN') == 'SC'
    assert regions.parse_list('all') == ['SC', 'TC', 'HK', 'JP', 'KR']
    assert regions.parse_list('sc, tw,J') == ['SC', 'TC', 'JP']


def _case(name):
    c = next(c for c in CASES if c['name'] == name)
    recs = []
    for s in c['src']:
        r = RecordingPen(); r.value = [(op, tuple(tuple(pt) for pt in a)) for op, a in s]; recs.append(r)
    kw = dict(c['flags'])
    if kw.get('narrow') is not None:
        kw['narrow'] = tuple(kw['narrow'])
    return c, recs, kw


def _xext(res):
    xs = [pt[0] for _, a in res[0][0] for pt in a]
    return min(xs), max(xs)


def test_face_width_without_kana_expansion():
    """Regression: face_width widens kana even with zhonggong.kana = 0 (it used to
    hang on the expansion strength)."""
    from dataclasses import replace
    from pingyuan import glyph
    c, recs, kw = _case('Regular ぱ')
    p0 = replace(config.Params(), zhonggong_kana=0.0)
    a0, a1 = _xext(glyph.process(recs, tuple(c['ts']), c['adv'], p0, **kw))
    b0, b1 = _xext(glyph.process(recs, tuple(c['ts']), c['adv'], replace(p0, face_width=1.1), **kw))
    assert (b1 - b0) / (a1 - a0) == pytest.approx(1.1, abs=0.02)


def test_latin_serif_stems_keep_width():
    """Regression: Source Han Serif draws the stems of H E B R ... as near-straight
    curves; they are stems all the same and keep their width when Latin is narrowed."""
    from pingyuan import glyph
    from pingyuan.outline import flat_points
    from pingyuan.stems import near_vertical
    c, recs, kw = _case('Regular H')
    cs = contours_from_rec(recs[0])
    assert len(near_vertical(cs, flat_points(cs))) >= 4
    css, Ps, Qs, _ = glyph.map_points(recs, tuple(c['ts']), c['adv'], config.Params(), **kw)

    def stem(P):
        # the left stem at mid-height of its lower half: x of its two sides
        xs = sorted(x for x, y in P if x < c['adv'] / 2 and 150 < y < 300)
        return xs[-1] - xs[0]
    assert stem(Qs[0]) == pytest.approx(stem(Ps[0]), abs=1.5)


def test_latin_at_cjk_width_stays_latin():
    """Regression: a Latin glyph that is as wide as an ideograph in one weight only
    is Latin there too: not full width (WIDE), not CJK in rounding or spacing."""
    from pingyuan import categories

    class Hm(dict):
        pass

    class Font:
        def __init__(self, cmap, adv):
            self.cmap, self.hm = cmap, Hm(adv)
        def getBestCmap(self):
            return self.cmap
        def __getitem__(self, k):
            return self.hm
        def __contains__(self, k):
            return False
        def getGlyphOrder(self):
            return list(self.hm)
    p = config.Params()
    # @ (Heavy), ½ % (Bold), ﬃ (Light) hit a CJK width in one weight of Source
    # Han Serif; ± and Ⅷ are full width in every weight
    f = Font({0x40: 'at', 0x25: 'pct', 0xBD: 'half', 0xFB03: 'ffi', 0xB1: 'pm', 0x2167: 'VIII',
              0x3B1: 'alpha'},
             {'at': (1000, 0), 'pct': (966, 0), 'half': (966, 0), 'ffi': (1000, 0), 'pm': (1000, 0),
              'VIII': (1000, 0), 'alpha': (600, 0)})
    cats = categories.classify(f, p)
    assert cats == {'at': 'latin', 'pct': 'latin', 'half': 'latin', 'ffi': 'latin', 'pm': 'wide',
                    'VIII': 'wide', 'alpha': 'latin'}
    assert categories.behaviour('latin', 1000, p)[0] == 0.0
    assert not categories.face('latin', 1000, p)


def test_rounded_corner_joins_curves_smoothly():
    """the rounding curve leaves a curved neighbour along the curve's own tangent
    (it used to aim its handle at the corner: a kink of up to ~25 degrees)"""
    import math
    from pingyuan import corners as rc
    from dataclasses import replace
    p = replace(config.Params(), round_corner=(40.0, 40.0))
    # a bowl that turns fast into the corner, then a straight edge
    segs = [('curve', [(100, 300), (400, 400), (400, 300)]), ('line', [(400, 0)]), ('line', [(0, 0)])]
    st, out = rc.apply(segs, {0: 0.0}, 0.5, p)
    starts = [st] + [s[1][-1] for s in out[:-1]]

    def ang(u, v):
        return abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])))
    for i in range(len(out)):
        (_, a), (_, b) = out[i], out[(i + 1) % len(out)]
        s, e = starts[i], a[-1]
        tin = (e[0] - ([s] + a)[-2][0], e[1] - ([s] + a)[-2][1])
        tout = (b[0][0] - e[0], b[0][1] - e[1])
        if i in (0, 1):                          # into and out of the rounding curve
            assert ang(tin, tout) < 0.5, (i, ang(tin, tout))


def test_unify_flags():
    """a glyph the regions see differently (！ mapped in four regions, reached
    through GSUB in SC) gets the flags most of them give it, in every region"""
    from pingyuan import build
    def F(cat, rigid=False):
        return {'rule': set(), 'rigid': {'a'} if rigid else set(), 'rings': set(), 'latin_rings': set(),
                'dots': set(), 'cats': {'a': cat, 'b': 'han'}, 'narrow': {}}
    Fs = [F('wide', True), F('punct'), F('punct'), F('punct', True), F('punct')]
    out = build._unify_flags(Fs, ['a', 'b'])
    assert all(o['cats'] == {'a': 'punct', 'b': 'han'} and o['rigid'] == set() for o in out)
    assert Fs[0]['cats']['a'] == 'wide'                 # the inputs stay as they were


@pytest.mark.parametrize('item', ['shape.squash=oops', 'zhonggong.radius=0', 'min_gap_ratio=-1',
                                  'round.scope=everything', 'curve_compensation=[1, 2, 3]',
                                  'round_corners=1', 'weight_axis=[900, 250]', 'version="1.0"',
                                  'avar={}', 'family=""', 'face_width=nan', 'squash=inf',
                                  'avar={"0" = 0, "1" = nan}'])
def test_bad_values_rejected(item):
    with pytest.raises(ValueError):
        config.override(config.Params(), [item])


def test_pair_from_one_number():
    assert config.override(config.Params(), ['curve_compensation=0.1']).curve_compensation == (0.1, 0.1)


def test_joint_next_to_unmeasured_curve_keeps_tangent():
    """Regression: the top of る's lower loop is a smooth joint between a curve the
    width correction measures and one it cannot (it runs into the tail). The
    joint's own sample bulged it off its measured neighbour and turned the
    unmeasured curve's handle down: a dent in the loop at high kana compensation.
    The source tangent there is flat and stays flat."""
    import math
    from dataclasses import replace
    from fontTools.ttLib import TTFont
    from fixture_build import SRC, P
    from pingyuan import glyph
    f = TTFont(SRC['Heavy'])
    r = RecordingPen()
    f.getGlyphSet()[f.getBestCmap()[ord('る')]].draw(r)
    p = replace(P, kana_curve_compensation=(0.15, 0.25))
    _, Ps, Qs, _ = glyph.map_points([r], (P.t_for_weight(900),), 1000, p, cat='kana')
    src, out = Ps[0], Qs[0]
    k = min(range(len(src)), key=lambda i: math.dist(src[i], (411, 158)))
    assert src[k - 1][1] == src[k][1] == src[k + 1][1]
    ys = [out[i][1] for i in (k - 1, k, k + 1)]
    assert max(ys) - min(ys) < 0.2


def test_offset_runs_into_pointed_tip():
    """Regression: the bottom edge of る's lower counter runs from a measured curve
    over a short unmeasured one into the counter's pointed tip. The tip stayed put
    while the edge before it rose: an S (a step) in the edge at high kana
    compensation. The tip slides along its other edge, the edge rises as a whole."""
    import math
    from dataclasses import replace
    from fontTools.ttLib import TTFont
    from fixture_build import SRC, P
    from pingyuan import glyph
    f = TTFont(SRC['Heavy'])
    r = RecordingPen()
    f.getGlyphSet()[f.getBestCmap()[ord('る')]].draw(r)
    p = replace(P, kana_curve_compensation=(0.15, 0.25))
    _, Ps, Qs, _ = glyph.map_points([r], (P.t_for_weight(900),), 1000, p, cat='kana')
    src, out = Ps[0], Qs[0]
    tip = min(range(len(src)), key=lambda i: math.dist(src[i], (513, 52)))
    joint = min(range(len(src)), key=lambda i: math.dist(src[i], (462, 50)))
    rise = [out[i][1] - src[i][1] for i in (tip, joint)]
    assert rise[1] - rise[0] == pytest.approx(0, abs=1.0)


def test_reference_mark_is_a_symbol():
    """※ is a mark like ○ ⊕ (scaled whole, not squashed and thickened like
    punctuation): it stays square"""
    from fontTools.pens.boundsPen import BoundsPen
    from fixture_build import SRC, P
    from pingyuan import build, categories, glyph
    assert categories.of_codepoint(0x203B) == categories.SYMBOL
    f = build.open_font(SRC['Regular'])
    g = f.getBestCmap()[0x203B]
    r = RecordingPen(); f.getGlyphSet()[g].draw(r)
    out = glyph.process([r], (P.t_for_weight(400),), f['hmtx'][g][0], P, cat=categories.classify(f, P)[g])
    b = BoundsPen(None)
    for op, args in out[0][0]:
        getattr(b, op)(*args)
    x0, y0, x1, y1 = b.bounds
    assert (x1 - x0) / (y1 - y0) == pytest.approx(1.0, abs=0.03)


def test_corner_radius_eases_into_tip():
    """the radius goes from the corner's to the tip's over a few degrees about
    tip_turn, not in a step (國 has corners of 99.7 and 100.3 degrees)"""
    import math
    from pingyuan import corners as rc
    p = config.Params()

    def kind(turn):
        a = math.radians(turn)              # two long edges meeting at the origin, turning left
        segs = [('line', [(0.0, 0.0)]), ('line', [(400.0 * math.cos(a), 400.0 * math.sin(a))]),
                ('line', [(-400.0, 0.0)])]
        return rc.select_corners(segs, p)[0]
    lo, hi = kind(p.tip_turn - 0.3), kind(p.tip_turn + 0.3)
    assert 0.4 < lo < hi < 0.6
    assert kind(p.tip_turn - 20) == 0.0 and kind(p.tip_turn + 20) == 1.0


def _o_strokes(value):
    """O: the stroke at the bottom, top, left and right (through the centre)"""
    cs, cur = [], None
    for op, a in value:
        if op == 'moveTo':
            cur = a[0]; c = [cur]; cs.append(c)
        elif op == 'lineTo':
            c.append(a[0]); cur = a[0]
        elif op == 'curveTo':
            p0, (p1, p2, p3) = cur, a
            for i in range(1, 33):
                t = i / 32; m = 1 - t
                c.append(tuple(m ** 3 * p0[k] + 3 * m * m * t * p1[k] + 3 * m * t * t * p2[k] + t ** 3 * p3[k]
                               for k in (0, 1)))
            cur = p3
    xs = [q[0] for c in cs for q in c]; ys = [q[1] for c in cs for q in c]
    cx, cy = (min(xs) + max(xs)) / 2 + 0.37, (min(ys) + max(ys)) / 2 + 0.37

    def cut(k, v):
        out = []
        for c in cs:
            for a, b in zip(c, c[1:] + c[:1]):
                if (a[k] - v) * (b[k] - v) < 0:
                    out.append(a[1 - k] + (v - a[k]) * (b[1 - k] - a[1 - k]) / (b[k] - a[k]))
        return sorted(out)
    v, h = cut(0, cx), cut(1, cy)
    return (v[1] - v[0], v[-1] - v[-2], h[1] - h[0], h[-1] - h[-2])


@pytest.mark.parametrize('w', ['Regular', 'Heavy'])
def test_latin_round_strokes_restored(w):
    """O: the squash takes 20% off its top and bottom, latin_curve_compensation (25%)
    gives it back; no contour may grow past its own top or bottom, so that side
    thickens inwards by the whole amount (it used to by half: 0.88-0.92), and the
    sides keep their width"""
    from fixture_build import SRC, P
    from pingyuan import build, glyph
    f = build.open_font(SRC[w]); F = build._glyph_flags(f, P)
    g = f.getBestCmap()[ord('O')]
    r = RecordingPen(); f.getGlyphSet()[g].draw(r)
    adv = f['hmtx'][g][0]; c = F['narrow'].get(g)
    out = glyph.process([r], (P.t_for_weight(400 if w == 'Regular' else 900),), adv, P, cat=F['cats'].get(g),
                        narrow=None if c is None else (P.latin_width, adv / 2 if c else 0.0))[0][0]
    ratios = [b / a for a, b in zip(_o_strokes(r.value), _o_strokes(out))]
    assert ratios == pytest.approx([1.0] * 4, abs=0.02), ratios


def test_split_extrema():
    """split_extrema: a rounded tip whose top lies inside its arc is split there,
    in every master at the same t (the same structure), the top on a point"""
    from pingyuan.glyph import _split_extrema
    m0 = [('moveTo', ((0.0, 0.0),)), ('curveTo', ((0.0, 30.0), (40.0, 30.0), (40.0, 0.0))), ('closePath', ())]
    m1 = [('moveTo', ((0.0, 0.0),)), ('curveTo', ((0.0, 40.0), (60.0, 40.0), (60.0, 0.0))), ('closePath', ())]
    a, b = _split_extrema([m0, m1], 1.0)
    assert [o for o, _ in a] == [o for o, _ in b] == ['moveTo', 'curveTo', 'curveTo', 'closePath']
    assert a[1][1][2] == pytest.approx((20.0, 22.5))          # the top, on a point
    assert _split_extrema([m0], 30.0)[0] == m0                 # bulging less than asked: left alone


def test_split_extrema_one_split_per_point():
    """x and y extremes at the same t (a spike out and back: both turn at t = 0.5):
    one split there, not a zero-length piece that would cancel the split"""
    from pingyuan.glyph import _split_extrema
    m = [('moveTo', ((0.0, 0.0),)), ('curveTo', ((40.0, 40.0), (40.0, 40.0), (0.0, 0.0))), ('closePath', ())]
    out = _split_extrema([m], 1.0)[0]
    assert [o for o, _ in out] == ['moveTo', 'curveTo', 'curveTo', 'closePath']
    assert out[1][1][2] == pytest.approx((30.0, 30.0))


def test_drop_backtracks_only_zigs():
    """a line of a unit or two running back against both neighbours goes; an
    ordinary corner and a line that would make an axis line lean stay"""
    from pingyuan.glyph import _drop_backtracks
    zig = [('moveTo', ((0, 0),)), ('lineTo', ((100, 0),)), ('lineTo', ((98, 0),)), ('lineTo', ((200, 0.4),)),
           ('lineTo', ((200, 100),)), ('closePath', ())]
    assert len(_drop_backtracks([zig])[0]) == len(zig) - 1
    corner = [('moveTo', ((0, 0),)), ('lineTo', ((100, 0),)), ('lineTo', ((102, -1),)), ('lineTo', ((102, -200),)),
              ('closePath', ())]
    assert _drop_backtracks([corner])[0] == corner            # 京: a turn, not a zig
    axis = [('moveTo', ((0, 0),)), ('lineTo', ((100, 10),)), ('lineTo', ((98, 9),)), ('lineTo', ((300, 9),)),
            ('closePath', ())]
    assert _drop_backtracks([axis])[0] == axis               # the flat line would lean


def test_glyph_of_several_code_points_takes_the_listed_block():
    """〈 is U+2329 (no block of its own) and U+3008 (CJK punctuation) on one glyph in
    Source Han Serif: it is punctuation like 《, whatever code point comes first"""
    from fontTools.ttLib import TTFont
    from pingyuan import categories
    f = TTFont(ROOT / 'tests' / 'fixtures' / 'FixtureSerifSC-Regular.otf')
    g = f.getBestCmap()[0x300C]                                    # 「
    for t in f['cmap'].tables:
        if t.isUnicode():
            t.cmap[0x2329] = g
    assert categories.classify(f, config.Params())[g] == categories.PUNCT


def test_workers_fit_the_memory(monkeypatch):
    """spawned workers start empty: no more of them than the memory takes; forked
    ones share the parent's memory"""
    from pingyuan import compress, dist, procs
    monkeypatch.setattr(compress, '_ram_gb', lambda: 8.0)
    monkeypatch.setattr(procs, 'start_method', lambda: 'spawn')
    assert dist._fit(20, dist._MEM_BUILD) == 10 and dist._fit(20, dist._MEM_VF) == 5
    assert dist._fit(4, dist._MEM_VF) == 4
    monkeypatch.setattr(procs, 'start_method', lambda: 'fork')
    assert dist._fit(20, dist._MEM_VF) == 20


def test_installed_package_finds_the_checkout_files(tmp_path, monkeypatch):
    """a non-editable install has no checkout above the package: config/default.toml,
    OFL.txt and FONTLOG.txt come from the current folder (release run in the checkout)"""
    from pingyuan import cli, dist
    site = tmp_path / 'site' / 'lib' / 'pingyuan'; site.mkdir(parents=True)
    repo = tmp_path / 'repo'; (repo / 'config').mkdir(parents=True)
    (repo / 'config' / 'default.toml').write_text('', encoding='utf-8')
    for n in ('OFL.txt', 'FONTLOG.txt'):
        (repo / n).write_text('', encoding='utf-8')
    monkeypatch.setattr(cli, 'DEFAULT_CONFIG', site.parent.parent / 'config' / 'default.toml')
    monkeypatch.setattr(dist, '__file__', str(site / 'dist.py'))
    monkeypatch.chdir(tmp_path)
    assert cli._default_config() is None
    monkeypatch.chdir(repo)
    assert cli._default_config() == repo / 'config' / 'default.toml'
    assert dist._root() == repo
