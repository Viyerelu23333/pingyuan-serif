"""Tighter spacing (and narrower letters) for proportional Latin.

The glyphs only lose height in the squash, so the sidebearings, designed for the
full height, read loose next to the shorter letters. `latin_spacing` scales the
left and right sidebearings of proportional Latin / Greek / Cyrillic glyphs (and the
word space) by the same factor, and the `kern` values with them, so the spacing
keeps its proportions. Full-width and half-width forms (fwid/hwid/twid/qwid) keep
their fixed widths. In the variable font each master is measured on its own, and
HVAR and the kerning variations are rebuilt to match.

`latin_width` narrows the same glyphs: glyph.process scales them horizontally
about x = 0 (vertical stems keep their width), so here the advance is taken as
advance x w before the sidebearings are tightened, and the kerning and the word
space are scaled by latin_spacing x latin_width. Tabular figures are narrowed
about their middle and keep their advance.
"""
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.varLib.cff import CFF2CharStringMergePen

from . import procs
from . import Error
from . import categories

FIXED_WIDTH_FEATURES = ('fwid', 'hwid', 'twid', 'qwid', 'tnum')
SPACES = (0x0020, 0x00A0)
# Non-Latin / fixed-grid blocks whose glyphs must never be respaced as proportional
# Latin even when their advance is not 1000 (half-width CJK punctuation/kana,
# two-/three-em dashes, box drawing, CJK symbols & tone marks).
NON_RESP_RANGES = (
    (0x23BA, 0x25FF), (0x2E3A, 0x2E3B), (0x2E80, 0x9FFF),
    (0xAC00, 0xD7FF), (0xF900, 0xFAFF), (0xFE10, 0xFE6F),
    (0xFF00, 0xFFEF), (0x1B000, 0x3FFFF),
)


def _feature_lookups(font, tags):
    if 'GSUB' not in font:
        return []
    g = font['GSUB'].table
    return sorted({i for fr in g.FeatureList.FeatureRecord if fr.FeatureTag in tags for i in fr.Feature.LookupListIndex})


def _gsub_targets(font, tags):
    out = set()
    for st in categories.gsub_subtables(font, _feature_lookups(font, tags)):
        if getattr(st, 'mapping', None):
            out.update(st.mapping.values())
    return out


def _non_resp_glyphs(font):
    cm = font.getBestCmap()
    out = {g for u, g in cm.items() if any(a <= u <= b for a, b in NON_RESP_RANGES)}
    if 'GSUB' not in font or not out:
        return out
    mapped = set(cm.values())
    subs = {}
    for st in categories.gsub_subtables(font):
        if getattr(st, 'mapping', None):
            for a, b in st.mapping.items():
                subs.setdefault(a, set()).add(b)
    todo = list(out)
    while todo:
        for b in subs.get(todo.pop(), ()):
            if b not in out and b not in mapped:
                out.add(b)
                todo.append(b)
    return out


def glyphs(font, cats):
    """-> (glyphs whose sidebearings are tightened, word-space glyphs)."""
    hm = font['hmtx']
    fixed = _gsub_targets(font, FIXED_WIDTH_FEATURES) | _non_resp_glyphs(font)
    cm = font.getBestCmap()
    spaces = {cm[u] for u in SPACES if u in cm}
    gs = font.getGlyphSet()
    out = set()
    for g, c in cats.items():
        adv = hm[g][0]
        if c != categories.LATIN or adv <= 0 or g in fixed or g in spaces:
            continue
        # other blank glyphs keep their advance: in Source Han Serif the Korean word
        # space (cid63015, 310, reached by locl / calt), set between hangul that is
        # not narrowed
        b = BoundsPen(gs); gs[g].draw(b)
        if b.bounds is None:
            continue
        out.add(g)
    return out, spaces


def narrowed(font, cats, p):
    """-> {glyph: centred?} of the Latin glyphs `latin_width` narrows: the respaced
    proportional ones (scaled about x = 0, their advance shrinks with them) and the
    tabular figures (scaled about their middle, the advance stays)."""
    if p.latin_width == 1.0:
        return {}
    tight, _ = glyphs(font, cats)
    out = dict.fromkeys(tight, False)
    hm = font['hmtx']
    for g in _gsub_targets(font, ('tnum',)):
        if cats.get(g) == categories.LATIN and g not in out and 0 < hm[g][0]:
            out[g] = True
    return out


# Math signs and currency signs that the source draws on one common tabular advance
# (+ < = > ~ ^ ¬ at 580, $ ¢ £ ¤ ¥ ₩ ₫ € at 550 in Source Han Serif Regular, so
# formulas and price columns line up): each group loses one common advance, centred.
MATH_CODEPOINTS = (0x2B, 0x3C, 0x3D, 0x3E, 0x5E, 0x7E, 0xAC, 0xB1, 0xD7, 0xF7,
                   0x2212, 0x2213, 0x2215, 0x2219, 0x221E, 0x2260, 0x2264, 0x2265)
CURRENCY_CODEPOINTS = (0x24, 0xA2, 0xA3, 0xA4, 0xA5, 0x20A9, 0x20AB, 0x20AC, 0x20B9, 0x20BA, 0x20BD)


def locl_figures(font):
    """the unencoded locl forms of 0-9: in Source Han Serif the tabular figures
    cid63060-63069 (550, the currency signs' advance) that Latin, Greek and
    Cyrillic text gets in place of the proportional ones."""
    cm = font.getBestCmap()
    digits = {cm[u] for u in range(0x30, 0x3A) if u in cm}
    out = set()
    for st in categories.gsub_subtables(font, _feature_lookups(font, ('locl',))):
        for a, b in (getattr(st, 'mapping', None) or {}).items():
            if a in digits:
                out.add(b)
    return sorted(out - set(cm.values()))


def _equal_width_groups(font, tight):
    """[glyphs, ...] of math / currency signs (in `tight`) sharing an advance; the
    locl figures join the currency signs (price columns)."""
    cm = font.getBestCmap(); hm = font['hmtx']
    res = []
    for codepoints, extra in ((MATH_CODEPOINTS, ()), (CURRENCY_CODEPOINTS, locl_figures(font))):
        groups = {}
        for g in [cm.get(u) for u in codepoints] + list(extra):
            if g in tight:
                groups.setdefault(hm[g][0], []).append(g)
        res.extend(gs for gs in groups.values() if len(gs) > 1)
    return res


def _group_overrides(groups, recs, advs, k, gs):
    """one common advance loss per group: the median of what the members would
    lose on their own; every member is shifted by half of it (stays centred)."""
    out = {}
    for members in groups:
        loss = []
        for g in members:
            b = _bounds(recs[g], gs)
            if b:
                loss.append((b[0] + advs[g] - b[2]) * (1 - k))
        if not loss:
            continue
        loss.sort(); r = loss[len(loss) // 2]
        for g in members:
            out[g] = (-r / 2.0, advs[g] - r)
    return out


def _group_overrides_src(groups, recs, advs, src_x, w, k, gs):
    """the same for narrowed glyphs, from the source sidebearings (see
    _narrow_metrics): the common advance is the median of what the members would
    get on their own, and every member keeps its source offset from the middle
    (x w)."""
    out = {}
    for members in groups:
        info = []
        for g in members:
            b = _bounds(recs[g], gs)
            if b and g in src_x:
                info.append((g, b, _narrow_metrics(b, src_x[g], advs[g], w, k)[1]))
        if not info:
            continue
        info.sort(key=lambda r: r[2])
        common = info[len(info) // 2][2]
        for g, b, _ in info:
            off = ((src_x[g][0] + src_x[g][1]) - advs[g]) / 2.0 * w
            out[g] = (common / 2.0 + off - (b[0] + b[2]) / 2.0, common)
    return out


def _bounds(ops, gs):
    bp = BoundsPen(gs)
    for op, args in ops:
        getattr(bp, op)(*args)
    return bp.bounds


def _record(glyph):
    r = RecordingPen(); glyph.draw(r); return r.value


def _shifted(ops, dx):
    r = RecordingPen()
    tp = TransformPen(r, (1, 0, 0, 1, dx, 0))
    for op, args in ops:
        getattr(tp, op)(*args)
    return r.value


def source_x(gs, names):
    """{glyph: (xMin, xMax)} in the source, for the narrowed glyphs: their
    sidebearings are taken from here (x latin_width x latin_spacing), because
    the vertical stems keep their width, so the narrowed ink is a little wider
    than w x the source ink and the outline alone would give too tight a fit."""
    out = {}
    for g in names:
        b = BoundsPen(gs); gs[g].draw(b)
        if b.bounds:
            out[g] = (b.bounds[0], b.bounds[2])
    return out


def _narrow_metrics(b, src, adv, w, k):
    """(dx, new advance) from the source sidebearings scaled by w, then tightened
    by k (positive ones only, as in _new_metrics)"""
    lsb, rsb = src[0] * w, (adv - src[1]) * w
    lsb = lsb * k if lsb > 0 else lsb
    rsb = rsb * k if rsb > 0 else rsb
    return lsb - b[0], lsb + (b[2] - b[0]) + rsb


def _new_metrics(ops, adv, k, gs):
    b = _bounds(ops, gs)
    if b is None:
        return 0.0, adv, None
    x0, x1 = b[0], b[2]
    lsb, rsb = x0, adv - x1
    # Only positive whitespace sidebearings are tightened; negative overhangs
    # (e.g. 'ff' ligature hooks) must not be pushed outward to widen the glyph.
    dl = lsb * (1.0 - k) if lsb > 0.0 else 0.0
    dr = rsb * (1.0 - k) if rsb > 0.0 else 0.0
    return -dl, adv - dl - dr, b


# ---------------------------------------------------------------- kerning
def _kern_lookups(font):
    if 'GPOS' not in font:
        return []
    g = font['GPOS'].table
    lis = sorted({i for fr in g.FeatureList.FeatureRecord if fr.FeatureTag == 'kern' for i in fr.Feature.LookupListIndex})
    return [g.LookupList.Lookup[i] for i in lis]


def _pairs(st, tight):
    """(value, both glyphs respaced?) for every pair of a PairPos subtable."""
    if st.Format == 1:
        for g1, ps in zip(st.Coverage.glyphs, st.PairSet):
            for r in ps.PairValueRecord:
                yield r.Value1, g1 in tight and r.SecondGlyph in tight
        return
    cd1, cd2 = st.ClassDef1.classDefs, st.ClassDef2.classDefs
    m1, m2 = {}, {}
    for g in st.Coverage.glyphs:
        m1.setdefault(cd1.get(g, 0), []).append(g)
    for g, c in cd2.items():
        m2.setdefault(c, []).append(g)
    t1 = {c: all(g in tight for g in gs) for c, gs in m1.items()}
    t2 = {c: c != 0 and all(g in tight for g in gs) for c, gs in m2.items()}
    for i, c1 in enumerate(st.Class1Record):
        for j, c2 in enumerate(c1.Class2Record):
            yield c2.Value1, t1.get(i, False) and t2.get(j, False)


def _split_classes(st, tight):
    """In a class-pair subtable, a class that mixes respaced glyphs with others
    (in Source Han Serif: - ‐ — with the fixed-width ⸺ ⸻, © with 🄯, ™ with 🅪 🅫)
    would keep the whole class unscaled. The others move to a class of their own
    with a copy of the values, so the respaced ones can be scaled."""
    import copy
    n = 0
    cd1, cd2 = st.ClassDef1.classDefs, st.ClassDef2.classDefs
    m1 = {}
    for g in st.Coverage.glyphs:
        m1.setdefault(cd1.get(g, 0), []).append(g)
    for c, gs in sorted(m1.items()):
        other = [g for g in gs if g not in tight]
        if other and len(other) < len(gs):
            new = len(st.Class1Record)
            st.Class1Record.append(copy.deepcopy(st.Class1Record[c]))
            for g in other:
                cd1[g] = new
            n += 1
    st.Class1Count = len(st.Class1Record)
    m2 = {}
    for g, c in cd2.items():
        m2.setdefault(c, []).append(g)
    for c, gs in sorted(m2.items()):
        other = [g for g in gs if g not in tight]
        if c and other and len(other) < len(gs):
            new = st.Class2Count
            for c1 in st.Class1Record:
                c1.Class2Record.append(copy.deepcopy(c1.Class2Record[c]))
            st.Class2Count = new + 1
            for g in other:
                cd2[g] = new
            n += 1
    return n


def _scale_kerning(font, k, tight):
    """scale the XAdvance of the kern pairs between respaced glyphs (not the kana
    pairs that share the same lookups), and their variation deltas."""
    from .fontmeta import _DeltaScaler
    deltas = _DeltaScaler(font)
    n = 0
    for lk in _kern_lookups(font):
        for st in procs.subtables(lk):
            if st.LookupType != 2:
                continue
            if st.Format == 2:
                _split_classes(st, tight)
            for v, ok in _pairs(st, tight):
                if v is None or not ok:
                    continue
                if getattr(v, 'XAdvance', None):
                    v.XAdvance = int(round(v.XAdvance * k)); n += 1
                deltas(getattr(v, 'XAdvDevice', None), k)
    deltas.finish()
    return n


# ---------------------------------------------------------------- static
def apply_static(font, cats, p, bboxes=None, src_x=None, shifts=None):
    # the outlines are already narrowed by w (glyph.process) about x = 0; the box
    # (advance) narrows with them, then the sidebearings are tightened by k
    k, w = p.latin_spacing, p.latin_width
    if k == 1.0 and w == 1.0:
        return 0
    tight, spaces = glyphs(font, cats)
    gs = font.getGlyphSet(); hm = font['hmtx']
    css = font['CFF '].cff.topDictIndex[0].CharStrings
    groups = _equal_width_groups(font, tight)
    members = [g for grp in groups for g in grp]
    recs = {g: _record(gs[g]) for g in members}
    if src_x:
        fixed = _group_overrides_src(groups, recs, {g: hm[g][0] for g in members}, src_x, w, k, gs)
    else:
        fixed = _group_overrides(groups, recs, {g: hm[g][0] * w for g in members}, k, gs)
    for g in sorted(tight):
        adv = hm[g][0] * w
        ops = _record(gs[g])
        dx, nadv, b = _new_metrics(ops, adv, k, gs)
        if src_x and g in src_x and b:
            dx, nadv = _narrow_metrics(b, src_x[g], hm[g][0], w, k)
        if g in fixed:
            dx, nadv = fixed[g]
        nadv = round(nadv)
        rdx = round(dx)
        if shifts is not None:
            shifts[g] = rdx
        old = css[g]; priv = old.private
        width = None if nadv == priv.defaultWidthX else nadv - priv.nominalWidthX
        pen = T2CharStringPen(width, None)
        for op, args in _shifted(ops, rdx):
            getattr(pen, op)(*args)
        cs = pen.getCharString(private=priv, globalSubrs=old.globalSubrs)
        cs.compile()
        old.setBytecode(cs.bytecode)
        hm[g] = (nadv, round(b[0] + rdx) if b else hm[g][1])
        if bboxes is not None:
            bboxes[g] = (b[0] + rdx, b[1], b[2] + rdx, b[3]) if b else None
    for g in spaces:
        nadv = round(hm[g][0] * k * w)
        old = css[g]; priv = old.private
        width = None if nadv == priv.defaultWidthX else nadv - priv.nominalWidthX
        cs = T2CharStringPen(width, None).getCharString(private=priv, globalSubrs=old.globalSubrs)
        cs.compile()
        old.setBytecode(cs.bytecode)
        hm[g] = (nadv, 0)
        if bboxes is not None:
            bboxes[g] = None
    _scale_kerning(font, k * w, tight | spaces)
    return len(tight)


def _initial_var_advs(font, order):
    """Fast [master0_adv, master1_adv] from hmtx + HVAR without decompiling 65k CFF2 glyphs."""
    hm = font['hmtx']
    out = {g: [hm[g][0], hm[g][0]] for g in order}
    if 'HVAR' not in font:
        return out
    t = font['HVAR'].table
    store = t.VarStore
    if not store or not store.VarRegionList.Region:
        return out
    amap = t.AdvWidthMap
    for gid, g in enumerate(order):
        vi = gid if amap is None else amap.mapping.get(g)
        if vi is None:
            continue
        vd = store.VarData[vi >> 16]
        inner = vi & 0xFFFF
        if inner < len(vd.Item) and vd.Item[inner]:
            out[g][1] += vd.Item[inner][0]
    return out


# ---------------------------------------------------------------- variable
def apply_variable(font, cats, p, bboxes=None, src_x=None, shifts=None):
    """two-master CFF2 font: adjust each master, then rebuild hmtx + HVAR.
    src_x: source_x() of each master."""
    k, w = p.latin_spacing, p.latin_width
    if k == 1.0 and w == 1.0:
        return 0
    from fontTools.varLib.models import VariationModel
    tight, spaces = glyphs(font, cats)
    locs = ({'wght': 0.0}, {'wght': 1.0})
    gss = [font.getGlyphSet(location=l, normalized=True) for l in locs]
    order = font.getGlyphOrder()
    advs = _initial_var_advs(font, order)
    css = font['CFF2'].cff.topDictIndex[0].CharStrings
    model = VariationModel([{}, {'wght': 1.0}], axisOrder=['wght'])
    lsbs = {}
    groups = _equal_width_groups(font, tight)
    members = [g for grp in groups for g in grp]
    fixed = []
    for m, gs in enumerate(gss):
        recs = {g: _record(gs[g]) for g in members}
        if src_x:
            fixed.append(_group_overrides_src(groups, recs, {g: advs[g][m] for g in members}, src_x[m], w, k, gs))
        else:
            fixed.append(_group_overrides(groups, recs, {g: advs[g][m] * w for g in members}, k, gs))
    done_n = 0
    failed = []
    for g in sorted(tight):
        outs, new, rdx0, b0, rdxs = [], [], 0, None, []
        for m, gs in enumerate(gss):
            ops = _record(gs[g])
            dx, nadv, b = _new_metrics(ops, advs[g][m] * w, k, gs)
            if src_x and g in src_x[m] and b:
                dx, nadv = _narrow_metrics(b, src_x[m][g], advs[g][m], w, k)
            if g in fixed[m]:
                dx, nadv = fixed[m][g]
            rdx = round(dx)
            rdxs.append(rdx)
            if m == 0:
                rdx0, b0 = rdx, b
            outs.append(_shifted(ops, rdx)); new.append(round(nadv))
        try:
            pen = CFF2CharStringMergePen([], g, 2, 0)
            for m, ops in enumerate(outs):
                if m:
                    pen.restart(m)
                for op, args in ops:
                    getattr(pen, op)(*args)
            old = css[g]
            cs = pen.getCharString(private=old.private, globalSubrs=old.globalSubrs, var_model=model, optimize=True)
            cs.compile(isCFF2=True)
        except Exception as e:                       # noqa: BLE001 - reported below
            failed.append(f'{g} ({type(e).__name__}: {e})')
            continue
        old.setBytecode(cs.bytecode)
        advs[g] = new
        if shifts is not None:
            shifts[g] = rdxs
        if b0 is not None:
            lsbs[g] = round(b0[0] + rdx0)
        if bboxes is not None:
            bboxes[g] = (b0[0] + rdx0, b0[1], b0[2] + rdx0, b0[3]) if b0 else None
        done_n += 1
    if failed:
        # the outline is already narrowed: leaving the old advance would not match it
        raise Error(f'{len(failed)} Latin glyphs could not be respaced in the variable font: '
                         + '; '.join(failed[:5]))
    for g in spaces:
        advs[g] = [round(a * k * w) for a in advs[g]]
        if bboxes is not None:
            bboxes[g] = None
    _rebuild_hvar(font, advs, order, lsbs)
    _scale_kerning(font, k * w, tight | spaces)
    return done_n


def _rebuild_hvar(font, advs, order, lsbs):
    from fontTools.varLib.varStore import OnlineVarStoreBuilder
    from fontTools.varLib import builder
    hm = font['hmtx']
    sb = OnlineVarStoreBuilder(['wght'])
    sb.setSupports([{'wght': (0.0, 1.0, 1.0)}])
    mapping = {}
    for g in order:
        a0, a1 = advs[g]
        a0, a1 = round(a0), round(a1)
        if hm[g][0] != a0:
            hm[g] = (a0, hm[g][1])
        mapping[g] = sb.storeDeltas([a1 - a0])
    store = sb.finish()
    varidx_map = store.optimize(use_NO_VARIATION_INDEX=False)     # index maps may not use it (as varLib)
    mapping = {g: varidx_map[v] for g, v in mapping.items()}
    hvar = font['HVAR'].table
    hvar.VarStore = store
    hvar.AdvWidthMap = builder.buildVarIdxMap([mapping[g] for g in order], order)
    hvar.LsbMap = hvar.RsbMap = None
    # left sidebearings of the default master
    for g, lsb in lsbs.items():
        if hm[g][1] != lsb:
            hm[g] = (hm[g][0], lsb)
