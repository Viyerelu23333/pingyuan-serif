"""Release checks: everything a finished set of fonts must pass before it ships.

    python -m pingyuan qa-release DIR --src SHS.ttc --src-vf SHS-VF.ttc [--prev OLD_DIR]

DIR holds PingyuanSerif<R>-<Weight>.otf and PingyuanSerif<R>VF.otf. Every font is
checked on its own (structure, names, metrics) and against its Source Han Serif
face (code points, advances, Latin respacing, kerning, round dots); with --prev
every glyph is compared with the previous release; the variable font is compared
with the static weights. Writes report.md and report.json (the checks, with a
hash of the parameters, the sources and the fonts checked), and changes.png with
--prev; the exit status is 1 when a check fails, so it can gate a CI release.
"""
import json
import math
import os
import statistics as st
from collections import Counter

from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont

from . import Error
from . import build, categories, procs, regions, spacing

WEIGHTS = ['ExtraLight', 'Light', 'Regular', 'Medium', 'SemiBold', 'Bold', 'Heavy']
WCLASS = {s: w for w, s in build.STYLE_FOR_WEIGHT.items()}
RIBBI = ('Regular', 'Italic', 'Bold', 'Bold Italic')
DOTS = categories.DOT_CODEPOINTS
ROUND = (0x3002, 0xFF61, 0x30FB)                   # 。｡・ : every contour a circle
LATIN_PAIRS = ['AV', 'AW', 'AT', 'Av', 'LT', 'LV', 'P.', 'Te', 'To', 'Tr', 'Ty', 'Va', 'Vo', 'Wa', 'Yo', 'r,', 'y.', 'F,']
SAMPLE = ('永之心水道战国和的一是不了人我在有他这为大来以个中上们到说时要就出会可也你对生能而子那得于着下自之年过发后作里用'
          'あいうえおかがさざたなはばぱまやらわをんアイウエオカガサタナハバパマヤラワヲンぁっゃー'
          '、。，．：；！？「」『』（）《》〈〉【】…‥·—'
          'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
          '가나다라마바사아자차카타파하한글○■①※→')


class Report:
    def __init__(self):
        self.rows = []            # (font, check, status, detail)

    def add(self, font, check, ok, detail='', warn=False):
        status = 'pass' if ok else ('warn' if warn else 'FAIL')
        self.rows.append((font, check, status, detail))
        return ok

    @property
    def failed(self):
        return [r for r in self.rows if r[2] == 'FAIL']

    def markdown(self, extra):
        out = ['# Release QA', '']
        n = Counter(r[2] for r in self.rows)
        out.append(f"{n['pass']} pass, {n['warn']} warn, {n['FAIL']} fail")
        out.append('')
        out.append('| font | check | status | detail |')
        out.append('|---|---|---|---|')
        for f, c, s, d in self.rows:
            out.append(f'| {f} | {c} | {"**FAIL**" if s == "FAIL" else s} | {d} |')
        out += [''] + extra
        return '\n'.join(out) + '\n'


# ------------------------------------------------------------------ helpers
def _glyphset(font, loc=None):
    if 'CFF2' in font:
        return font.getGlyphSet(location=loc or {'wght': 0.0}, normalized=True)
    return font.getGlyphSet()


def _bounds(gs, g):
    bp = BoundsPen(gs); gs[g].draw(bp); return bp.bounds


def _rec(gs, g):
    r = RecordingPen(); gs[g].draw(r); return r.value


def _contours(ops):
    out, cur = [], []
    for op, args in ops:
        if op == 'moveTo':
            cur = [args[0]]
        elif op in ('closePath', 'endPath'):
            out.append(cur); cur = []
        else:
            cur += list(args)
    return out


NAME_IDS_RFN = (1, 2, 3, 4, 6, 16, 17, 18, 21, 22, 25)   # names a user or system sees as the font's name


def _font_names(font, n):
    """every name of the font: name table records that name it (incl. fvar
    instances), and the names inside the CFF / CFF2 table."""
    ids = set(NAME_IDS_RFN)
    if 'fvar' in font:
        for inst in font['fvar'].instances:
            ids.add(inst.subfamilyNameID)
            if inst.postscriptNameID not in (None, 0xFFFF):
                ids.add(inst.postscriptNameID)
    ids |= set(_stat_name_ids(font))
    out = [v for (i, _), v in n.items() if i in ids]
    tag = 'CFF ' if 'CFF ' in font else 'CFF2' if 'CFF2' in font else None
    if tag:
        cff = font[tag].cff
        out += [str(x) for x in getattr(cff, 'fontNames', [])]
        td = cff.topDictIndex[0]
        out += [str(getattr(td, k)) for k in ('FullName', 'FamilyName', 'CIDFontName') if hasattr(td, k)]
        out += [str(getattr(fd, 'FontName', '')) for fd in getattr(td, 'FDArray', [])]
    return out


def _stat_name_ids(font):
    if 'STAT' not in font:
        return []
    st = font['STAT'].table
    ids = [st.ElidedFallbackNameID] if getattr(st, 'ElidedFallbackNameID', None) else []
    ids += [a.AxisNameID for a in st.DesignAxisRecord.Axis] if st.DesignAxisRecord else []
    ids += [v.ValueNameID for v in st.AxisValueArray.AxisValue] if st.AxisValueArray else []
    return ids


def _stat_check(font, n):
    """STAT (style names in application menus): a wght axis, every named
    instance has an axis value with the same name, every name it uses exists."""
    if 'STAT' not in font:
        return False, 'no STAT table'
    st = font['STAT'].table
    axes = [a.AxisTag for a in st.DesignAxisRecord.Axis] if st.DesignAxisRecord else []
    if 'wght' not in axes:
        return False, f'axes {axes}'
    missing = [i for i in _stat_name_ids(font) if (i, 0x409) not in n]
    if missing:
        return False, f'name IDs without an English name: {missing}'
    vals = {}
    for v in st.AxisValueArray.AxisValue if st.AxisValueArray else []:
        if v.Format == 4 or axes[v.AxisIndex] != 'wght':
            continue
        x = v.NominalValue if v.Format == 2 else v.Value
        vals[x] = n[(v.ValueNameID, 0x409)]
    bad = [n.get((i.subfamilyNameID, 0x409)) for i in font['fvar'].instances
           if vals.get(i.coordinates.get('wght')) != n.get((i.subfamilyNameID, 0x409))]
    if bad:
        return False, f'instances without a matching axis value: {bad}'
    return True, f'{len(vals)} weights, elided {n.get((st.ElidedFallbackNameID, 0x409))}'


def _names(font):
    nm = font['name']
    return {(r.nameID, r.langID): r.toUnicode() for r in nm.names if r.platformID == 3}


# ------------------------------------------------------------------ single font
def check_font(R, label, font, src, p, region, variable, style, out_sig=None):
    gs = _glyphset(font)
    order = font.getGlyphOrder()
    # every glyph draws, with finite bounds
    bad, bboxes = [], {}
    for g in order:
        try:
            b = _bounds(gs, g)
        except Exception as e:            # noqa: BLE001 - any decompile/draw error
            bad.append(f'{g}: {e}'[:80]); continue
        if b is not None and not all(math.isfinite(v) for v in b):
            bad.append(f'{g}: nan')
        bboxes[g] = b
    R.add(label, 'glyphs draw', not bad, f'{len(order)} glyphs' + (f'; {len(bad)} broken: {bad[:3]}' if bad else ''))
    sorder = src.getGlyphOrder()
    R.add(label, 'glyph order = source', order == sorder,
          f'{len(order)} vs {len(sorder)}' + ('' if order == sorder or len(order) != len(sorder) else
                                              f'; first difference at {next(i for i, (a, b) in enumerate(zip(order, sorder)) if a != b)}'))
    cm, scm = font.getBestCmap(), src.getBestCmap()
    moved = [u for u in set(cm) & set(scm) if cm[u] != scm[u]]
    R.add(label, 'cmap = source', cm == scm, f'{len(cm)} code points' +
          ('' if set(cm) == set(scm) else f'; missing {len(set(scm) - set(cm))}, extra {len(set(cm) - set(scm))}') +
          (f'; {len(moved)} mapped to other glyphs (U+{min(moved):04X} ...)' if moved else ''))
    uvs = lambda f: {(sel, u, g) for t in f['cmap'].tables if t.format == 14
                     for sel, l in t.uvsDict.items() for u, g in l}
    a, b = uvs(font), uvs(src)
    R.add(label, 'variation sequences (cmap 14) = source', a == b,
          f'{len(a)} sequences' + ('' if a == b else f'; {len(b - a)} missing or changed, {len(a - b)} extra'))

    # names
    n = _names(font)
    en = lambda i: n.get((i, 0x409), '')
    vf = ' VF' if variable else ''
    fam = f'{p.family} {region}{vf}'
    R.add(label, 'nameID 2 is RIBBI', en(2) in RIBBI, en(2))
    R.add(label, 'typographic family / style', en(16) == fam and en(17) == style, f'{en(16)} / {en(17)}')
    want1 = fam if style in ('Regular', 'Bold') else f'{fam} {style}'
    R.add(label, 'legacy family (nameID 1)', en(1) == want1, en(1))
    ps = f"{p.ps_name}{region}{'VF' if variable else ''}-{style}"
    R.add(label, 'PostScript name', en(6) == ps, en(6))
    lang = regions.LANGUAGE[region]
    local = p.local_names.get(region)
    loc_ok = local is None or all((i, lang) in n for i in (1, 2, 4, 16, 17)) and n.get((16, lang), '').startswith(local)
    R.add(label, 'localised names (1, 2, 4, 16, 17)', loc_ok, n.get((16, lang), '-'))
    rfn = [v for v in _font_names(font, n) if 'Source' in v]
    R.add(label, 'no Reserved Font Name "Source" (OFL)', not rfn, ', '.join(rfn[:2]))
    R.add(label, 'version', en(5).startswith(f'Version {p.version}') and abs(font['head'].fontRevision - float(p.version)) < 5e-4, en(5).split(';')[0])
    R.add(label, 'vendor', font['OS/2'].achVendID.strip() == 'NONE', font['OS/2'].achVendID)
    # upright only (no italics, as Source Han Serif): an application slants the
    # Regular / Bold itself for (bold) italic
    it = (font['OS/2'].fsSelection & 1, font['head'].macStyle & 2, font['post'].italicAngle,
          getattr(font['hhea'], 'caretSlopeRun', 0))
    R.add(label, 'upright (no ITALIC bit, italicAngle 0)', it == (0, 0, 0, 0),
          f'fsSelection ITALIC {it[0]}, macStyle italic {it[1] >> 1}, italicAngle {it[2]}, caretSlopeRun {it[3]}')
    if not variable:
        os2 = font['OS/2']
        R.add(label, 'weight class', os2.usWeightClass == WCLASS[style], str(os2.usWeightClass))
        bold, reg = bool(os2.fsSelection & 32), bool(os2.fsSelection & 64)
        # REGULAR goes with nameID 2 = Regular, i.e. every weight but Bold
        R.add(label, 'fsSelection / macStyle', bold == (style == 'Bold') and reg == (style != 'Bold') and
              bool(font['head'].macStyle & 1) == (style == 'Bold'), bin(os2.fsSelection))
        td = font['CFF '].cff.topDictIndex[0]
        cid_ver = getattr(td, 'CIDFontVersion', None)
        R.add(label, 'CFF CIDFontVersion', cid_ver is None or abs(cid_ver - float(p.version)) < 5e-4, str(cid_ver))
    else:
        inst = [(n.get((i.subfamilyNameID, 0x409)), n.get((i.postscriptNameID, 0x409))) for i in font['fvar'].instances]
        okp = all(pn and pn.startswith(f'{p.ps_name}{region}VF-') for _, pn in inst)
        R.add(label, 'named instances', okp and len(inst) == 7, ', '.join(s or '?' for s, _ in inst))
        R.add(label, 'STAT style names', *_stat_check(font, n))
        R.add(label, 'fsSelection REGULAR (nameID 2 Regular)', en(2) == 'Regular' and font['OS/2'].fsSelection & 0x61 == 0x40,
              bin(font['OS/2'].fsSelection))

    # metrics
    hm = font['hmtx']
    off = [g for g, b in bboxes.items() if b is not None and hm[g][1] != math.floor(b[0])]
    R.add(label, 'hmtx lsb = xMin', not off, f'{len(off)} glyphs off' if off else 'all')
    ink = [b for b in bboxes.values() if b]
    xmin, ymin = min(b[0] for b in ink), min(b[1] for b in ink)
    xmax, ymax = max(b[2] for b in ink), max(b[3] for b in ink)
    h = font['head']
    R.add(label, 'head bbox', (h.xMin, h.yMin, h.xMax, h.yMax) == (math.floor(xmin), math.floor(ymin), math.ceil(xmax), math.ceil(ymax)),
          f'{h.xMin} {h.yMin} {h.xMax} {h.yMax}')
    avg = font['OS/2'].xAvgCharWidth
    advs = [a for a, _ in hm.metrics.values() if a > 0]
    R.add(label, 'xAvgCharWidth', abs(avg - round(sum(advs) / len(advs))) <= 1, str(avg))

    # against the source
    sgs = _glyphset(src); shm = src['hmtx']
    cats = categories.classify(src, p)
    tight, spaces = spacing.glyphs(src, cats)
    if out_sig is not None:
        import hashlib
        h_cls = hashlib.sha256()
        for g in sorder:
            h_cls.update(f'{cats[g]}:{int(g in tight)}:{int(g in spaces)}\n'.encode())
        out_sig.update(n=len(sorder), digest=h_cls.hexdigest()[:16])
    other = [g for g in order if g in shm.metrics and g not in tight and g not in spaces and hm[g][0] != shm[g][0]]
    # Independent codepoint-level guard: halfwidth CJK (U+FF00..FFEF), CJK/Kana/Hangul,
    # box drawing, and two-/three-em dashes must never change advance width.
    bad_cp = [f'U+{u:04X}' for u, g in cm.items()
              if any(a <= u <= b for a, b in spacing.NON_RESP_RANGES) and hm[g][0] != shm[g][0]]
    R.add(label, 'advances unchanged (non-Latin)', not other and not bad_cp,
          f'{len(other)} glyphs, {len(bad_cp)} codepoints changed: {(other + bad_cp)[:5]}' if (other or bad_cp) else '')
    # no glyph with ink in the source becomes empty, and blank glyphs other than the
    # word spaces keep their advance. Independent of spacing.glyphs on purpose: the
    # check above trusts its `tight`, and an uncoded blank (the Korean word space
    # cid63015) put there by mistake would pass it
    lost_ink, bad_blank = [], []
    for g in order:
        if bboxes.get(g) is None:
            if g in sgs and _bounds(sgs, g) is not None:
                lost_ink.append(g)
            elif g in shm.metrics and g not in spaces and hm[g][0] != shm[g][0]:
                bad_blank.append(f'{g}({shm[g][0]}->{hm[g][0]})')
    R.add(label, 'blank glyphs keep advance; no ink lost', not lost_ink and not bad_blank,
          '; '.join(x for x in (f'lost ink: {lost_ink[:4]}' if lost_ink else '',
                                f'blank advance changed: {bad_blank[:4]}' if bad_blank else '') if x))
    ratios, off = [], []
    kw = p.latin_spacing * p.latin_width
    # the math and currency signs that share an advance are set to the group's
    # width (checked below), not to their own side bearings x kw
    grouped = {g for grp in spacing._equal_width_groups(src, tight) for g in grp}
    s_boxes = {}
    for g in tight:
        b, sb = bboxes.get(g), _bounds(sgs, g)
        s_boxes[g] = sb
        den = (sb[0] + shm[g][0] - sb[2]) if b and sb else 0
        if den > 20:
            ratios.append((b[0] + hm[g][0] - b[2]) / den)
        if b and sb and g not in grouped:
            # every glyph, each side with room (an overhang, as j's hook, is not scaled):
            # a unit of rounding allowed
            for new, old in ((b[0], sb[0]), (hm[g][0] - b[2], shm[g][0] - sb[2])):
                if old > 10 and abs(new / old - kw) > 0.05 + 1.0 / old:
                    off.append(f'{g} x{new / old:.2f}')
                    break
    med = st.median(ratios) if ratios else 0
    R.add(label, f'Latin sidebearings x{kw:g}', abs(med - kw) < 0.02 and not off,
          f'median x{med:.3f} over {len(ratios)} glyphs' + (f'; {len(off)} off: {", ".join(off[:5])}' if off else ''))
    # math signs, currency signs and the Latin (locl) figures that share one advance
    # in the source still share one
    figures = spacing.locl_figures(src)
    for grp_label, gl in (('math signs keep a common width', [cm.get(u) for u in spacing.MATH_CODEPOINTS]),
                          ('currency signs and figures keep a common width',
                           [cm.get(u) for u in spacing.CURRENCY_CODEPOINTS] + figures)):
        shared = {}
        for g in gl:
            if g and g in tight:
                shared.setdefault(shm[g][0], set()).add(hm[g][0])
        split = {a: sorted(v) for a, v in shared.items() if len(v) > 1}
        R.add(label, grp_label, not split, f'{split}' if split else '')
    # generic tabular-family guard: any GSUB SingleSubst lookup (locl/tnum/hwid/fwid/twid/qwid)
    # where >=5 respaced outputs share one source advance must keep one advance
    tab_split = []
    if 'GSUB' in src:
        gt = src['GSUB'].table
        l2f = {}
        for fr in gt.FeatureList.FeatureRecord:
            if fr.FeatureTag in ('locl', 'tnum', 'hwid', 'fwid', 'twid', 'qwid'):
                for li in fr.Feature.LookupListIndex:
                    l2f.setdefault(li, set()).add(fr.FeatureTag)
        for li in sorted(l2f):
            outs = {v for st_ in procs.subtables(gt.LookupList.Lookup[li])
                    for v in (getattr(st_, 'mapping', None) or {}).values() if v in tight}
            by_a = {}
            for g in outs:
                by_a.setdefault(shm[g][0], set()).add(hm[g][0])
            for sa, built_a in by_a.items():
                if sum(1 for g in outs if shm[g][0] == sa) >= 5 and len(built_a) > 1:
                    tab_split.append(f'L{li}({"/".join(sorted(l2f[li]))}) {sa}->{sorted(built_a)}')
    R.add(label, 'GSUB equal-width groups stay equal', not tab_split, ', '.join(tab_split[:3]))
    if getattr(p, 'chws', True) and 'GPOS' in font:
        nl = {}
        for fr in font['GPOS'].table.FeatureList.FeatureRecord:
            nl[fr.FeatureTag] = nl.get(fr.FeatureTag, 0) + len(fr.Feature.LookupListIndex)
        R.add(label, 'chws / vchw features', bool(nl.get('chws')) and bool(nl.get('vchw')),
              ', '.join(f'{t} {nl[t]} lookups' for t in ('chws', 'vchw') if t in nl))
    vm, svm = font['vmtx'], src['vmtx']
    voff = [g for g in order if g in svm.metrics and vm[g][0] != int(round(svm[g][0] * p.vertical_advance))]
    R.add(label, f'vertical advances x{p.vertical_advance}', not voff, f'{len(voff)} off' if voff else '')
    # vhea ascent / descent are half the column width (horizontal): unchanged
    vh, svh = font['vhea'], src['vhea']
    R.add(label, 'vhea ascent / descent = source', (vh.ascent, vh.descent) == (svh.ascent, svh.descent),
          f'{vh.ascent}/{vh.descent} (source {svh.ascent}/{svh.descent})')
    k = p.line_metrics
    want = [('OS/2', a) for a in ('sTypoAscender', 'sTypoDescender', 'sTypoLineGap', 'usWinAscent', 'usWinDescent')] + \
        [('hhea', a) for a in ('ascent', 'descent', 'lineGap')] + [('post', 'underlinePosition')]
    lm_bad = [f'{t}.{a} {getattr(font[t], a)}' for t, a in want
              if getattr(font[t], a) != int(round(getattr(src[t], a) * k))]
    if 'CFF ' in font:
        td = font['CFF '].cff.topDictIndex[0]
        if td.UnderlinePosition != font['post'].underlinePosition - int(round(font['post'].underlineThickness / 2)):
            lm_bad.append(f'CFF UnderlinePosition {td.UnderlinePosition}')
    R.add(label, f'line metrics x{k:g}', not lm_bad,
          ', '.join(lm_bad[:4]) or f"typo {font['OS/2'].sTypoAscender}/{font['OS/2'].sTypoDescender}, "
                                   f"hhea {font['hhea'].ascent}/{font['hhea'].descent}")

    # round dots: every dot contour square-ish
    worst = 0.0
    for u in DOTS + ROUND:
        g = cm.get(u)
        if not g:
            continue
        for c in _contours(_rec(gs, g)):
            xs = [x for x, _ in c]; ys = [y for _, y in c]
            w, hh = max(xs) - min(xs), max(ys) - min(ys)
            if hh:
                worst = max(worst, abs(w / hh - 1))
    R.add(label, 'round dots (。・ … ‥ ⋯ ︙)', worst < 0.05, f'max aspect deviation {worst:.3f}')
    # vertical bounding-box envelope over tight, rigid and sample glyphs: catches
    # runaway offsets, mis-scaled marks or inverted anchors without naming glyphs
    rigid_set = categories.rigid_glyphs(src)
    probe_g = tight | rigid_set | {cm[ord(ch)] for ch in SAMPLE if ord(ch) in cm}
    y_bad = []
    for g in sorted(probe_g):
        b = bboxes.get(g)
        sb = s_boxes.get(g) if g in s_boxes else (_bounds(sgs, g) if g in sgs else None)
        if not b or not sb:
            continue
        dev, tol = y_deviation(sb, b, p, g in rigid_set)
        if dev > tol:
            y_bad.append(f'{g}({dev:.0f}u>{tol:.0f})')
    R.add(label, 'vertical bounds follow squash', not y_bad,
          f'{len(probe_g)} glyphs checked' + (f'; {len(y_bad)} out: {", ".join(y_bad[:5])}' if y_bad else ''))


def y_deviation(src_box, box, p, rigid):
    """-> (how far a glyph's bottom or top is from the squashed source's, what is
    allowed): the inner-space expansion, held strokes and rounding move them a
    little, a dot kept round (rigid_scale) more"""
    lin = lambda y: p.squash_center + p.squash * (y - p.squash_center)
    sh = src_box[3] - src_box[1]
    tol = max(45.0, (abs(p.rigid_scale - p.squash) + 0.03) * sh + 15.0) if rigid else max(45.0, 0.08 * sh)
    return max(abs(box[1] - lin(src_box[1])), abs(box[3] - lin(src_box[3]))), tol


def check_kerning(R, label, path, src_path, src_index, p, variable, region='SC'):
    try:
        import uharfbuzz as hb
    except ImportError:          # the shaping checks are part of the release: not passed silently
        R.add(label, 'kerning, chws (HarfBuzz)', False, 'uharfbuzz not installed: pip install uharfbuzz'); return

    def font(path, idx, w):
        f = hb.Font(hb.Face(hb.Blob.from_file_path(str(path)), idx))
        if w:
            f.set_variations({'wght': w})
        return f

    def kern(f, t):
        out = []
        for on in (True, False):
            b = hb.Buffer(); b.add_str(t); b.guess_segment_properties()
            hb.shape(f, b, {} if on else {'kern': False}); out.append(b.glyph_positions[0].x_advance)
        return out[0] - out[1]
    ws = (250, 600, 900) if variable else (None,)
    rs = []
    for w in ws:
        a, b = font(path, 0, w), font(src_path, src_index, w)
        rs += [kern(a, t) / kern(b, t) for t in LATIN_PAIRS if kern(b, t)]
    if rs:
        kw = p.latin_spacing * p.latin_width
        R.add(label, f'Latin kerning x{kw:g}', all(abs(r - kw) < 0.06 for r in rs),
              f'{min(rs):.3f}-{max(rs):.3f} over {len(rs)} pairs')
    if getattr(p, 'chws', True):
        f0 = font(path, 0, 400 if variable else None)
        lang = regions.BCP47.get(region, 'zh-Hans')

        def shape(txt, feat, vert=False):
            buf = hb.Buffer(); buf.add_str(txt)
            buf.direction = 'ttb' if vert else 'ltr'
            buf.script = 'Hani'; buf.language = lang          # the region's own punctuation (locl)
            hb.shape(f0, buf, feat)
            return buf

        def total_adv(txt, feat, vert=False):
            return sum((-g.y_advance if vert else g.x_advance) for g in shape(txt, feat, vert).glyph_positions)

        # a centred stop (TC, HK) has no empty half to give up before a closing bracket
        b = shape('。', {})
        e = f0.get_glyph_extents(b.glyph_infos[0].codepoint)
        adv = b.glyph_positions[0].x_advance
        centred = abs(e.x_bearing + e.width / 2 - adv / 2) < 0.15 * adv
        dh1 = total_adv('「『', {'chws': False}) - total_adv('「『', {'chws': True})
        dh2 = total_adv('。」', {'chws': False}) - total_adv('。」', {'chws': True})
        dh3 = total_adv('。「', {'chws': False}) - total_adv('。「', {'chws': True})
        dv1 = total_adv('「『', {'vchw': False}, True) - total_adv('「『', {'vchw': True}, True)
        dv2 = total_adv('」「', {'vchw': False}, True) - total_adv('」「', {'vchw': True}, True)    # the pair lookup
        want_v = int(round(500 * p.vertical_advance))
        ok_c = (dh1 == 500 and (dh2 == 0 if centred else dh2 in (250, 500)) and dh3 == 500 and dv1 == want_v and dv2 == want_v)
        R.add(label, 'chws / vchw shaping (HarfBuzz)', ok_c,
              f'{lang}{", centred stops" if centred else ""}: chws -({dh1},{dh2},{dh3}), vchw -({dv1},{dv2})')


# ------------------------------------------------------------------ comparisons
def _raster(face, gid, px):
    import freetype
    import numpy as np
    face.load_glyph(gid, freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_RENDER)
    b = face.glyph.bitmap
    img = np.zeros((px * 2, px * 2), bool)
    if b.rows and b.width:
        from .qa import _blit
        a = np.array(b.buffer, np.uint8).reshape(b.rows, b.pitch)[:, :b.width] > 127
        _blit(img, a, px - face.glyph.bitmap_top + px // 3, face.glyph.bitmap_left + px // 3)
    return img


def _max_edt(mask):
    """Exact max of scipy.ndimage.distance_transform_edt(mask), computed on the
    1px-padded bounding box of True pixels (100-500x faster than full 600x600)."""
    import numpy as np
    from scipy import ndimage
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return 0.0
    y0 = max(0, int(ys.min()) - 1)
    y1 = min(mask.shape[0], int(ys.max()) + 2)
    x0 = max(0, int(xs.min()) - 1)
    x1 = min(mask.shape[1], int(xs.max()) + 2)
    sub = mask[y0:y1, x0:x1]
    # Pad by 1 False pixel on any side that touched the image border so border behavior matches
    if y0 == 0 or y1 == mask.shape[0] or x0 == 0 or x1 == mask.shape[1]:
        sub = np.pad(sub, ((1 if y0 == 0 else 0, 1 if y1 == mask.shape[0] else 0),
                           (1 if x0 == 0 else 0, 1 if x1 == mask.shape[1] else 0)),
                     mode='constant', constant_values=False)
    return float(ndimage.distance_transform_edt(sub).max())


def _bytecode(css, g):
    """raw charstring bytes (without decompiling the program where possible)."""
    cs = css[g]
    if getattr(cs, 'bytecode', None) is None:
        cs.compile()
    return cs.bytecode


def compare_prev(R, label, new_path, old_path, px=300, variable=False):
    """per code point: identical / within 2 units / changed; raster size of the changes."""
    import freetype
    A, B = TTFont(old_path, lazy=True), TTFont(new_path, lazy=True)
    try:
        locs = ({'wght': 0.0}, {'wght': 1.0}) if variable else (None,)
        ca, cb = A.getBestCmap(), B.getBestCmap()
        common = sorted(set(ca) & set(cb))
        changed, small = set(), 0
        # Fast raw charstring bytecode pre-skip when neither font uses subroutines
        fast_raw = False
        if not variable and 'CFF ' in A and 'CFF ' in B:
            ta = A['CFF '].cff.topDictIndex[0]; tb = B['CFF '].cff.topDictIndex[0]
            sub_a = len(A['CFF '].cff.GlobalSubrs) + sum(len(getattr(fd.Private, 'Subrs', ())) for fd in getattr(ta, 'FDArray', ()))
            sub_b = len(B['CFF '].cff.GlobalSubrs) + sum(len(getattr(fd.Private, 'Subrs', ())) for fd in getattr(tb, 'FDArray', ()))
            fast_raw = (sub_a == 0 and sub_b == 0)
            css_a, css_b = ta.CharStrings, tb.CharStrings
        for loc in locs:
            ga, gb = _glyphset(A, loc), _glyphset(B, loc)
            for u in common:
                gna, gnb = ca[u], cb[u]
                if fast_raw and _bytecode(css_a, gna) == _bytecode(css_b, gnb):
                    continue
                ra, rb = _rec(ga, gna), _rec(gb, gnb)
                if ra == rb:
                    continue
                if [o for o, _ in ra] == [o for o, _ in rb]:
                    d = max((max(abs(x0 - x1), abs(y0 - y1)) for (_, a), (_, b) in zip(ra, rb)
                             for (x0, y0), (x1, y1) in zip(a, b)), default=0)
                    if d <= 2:
                        small += 1; continue
                changed.add(u)
        adv = [u for u in common if A['hmtx'][ca[u]][0] != B['hmtx'][cb[u]][0]]
        order_a = A.getGlyphOrder(); order_b = B.getGlyphOrder()
    finally:
        A.close(); B.close()
    blobs = []
    if changed:
        fa, fb = freetype.Face(str(old_path)), freetype.Face(str(new_path))
        fa.set_char_size(px * 64); fb.set_char_size(px * 64)
        ia = {g: i for i, g in enumerate(order_a)}; ib = {g: i for i, g in enumerate(order_b)}
        for u in sorted(changed):
            x = _raster(fa, ia[ca[u]], px) ^ _raster(fb, ib[cb[u]], px)
            blobs.append((_max_edt(x), u))
    blobs.sort(reverse=True)
    top = ' '.join(f'{chr(u)}({d:.0f}px)' for d, u in blobs[:12])
    R.add(label, 'vs previous release', not changed,
          f'{len(common)} code points: {len(changed)} changed, {small} within 2 units, {len(adv)} advances changed. '
          f'Largest: {top}', warn=bool(changed))
    return [u for _, u in blobs[:36]]


ADV_TOL, ADV_TOL_REL = 8, 0.015     # VF vs static advance play: units, share of the advance


def _advance_diffs(vf, static, w):
    """{glyph: VF advance at the weight of `static` - static advance}: glyph by
    glyph when both have the same glyph set, else by code point"""
    gs = vf.getGlyphSet(location={'wght': WCLASS[w]})
    hm = static['hmtx']
    if vf.getGlyphOrder() == static.getGlyphOrder():
        pairs = [(g, g) for g in static.getGlyphOrder()]
    else:
        vcm = vf.getBestCmap()
        pairs = [(g, vcm[u]) for u, g in static.getBestCmap().items() if u in vcm]
    return {g: round(gs[v].width) - hm[g][0] for g, v in pairs}


def _base_coords(font, wght=None):
    """{(axis, tag): coordinate} of BASE (at `wght` for a variable font via fvar/avar)."""
    if 'BASE' not in font:
        return {}
    t = font['BASE'].table
    store = getattr(t, 'VarStore', None)
    inst = None
    if wght is not None and 'fvar' in font and store is not None:
        from fontTools.varLib.models import normalizeValue, piecewiseLinearMap
        from fontTools.varLib.varStore import VarStoreInstancer
        ax = next((a for a in font['fvar'].axes if a.axisTag == 'wght'), None)
        if ax is not None:
            norm = normalizeValue(wght, (ax.minValue, ax.defaultValue, ax.maxValue))
            if 'avar' in font and 'wght' in font['avar'].segments:
                norm = piecewiseLinearMap(norm, font['avar'].segments['wght'])
            inst = VarStoreInstancer(store, font['fvar'].axes, {'wght': norm})
    out = {}
    for ax_name in ('HorizAxis', 'VertAxis'):
        ax = getattr(t, ax_name, None)
        if ax is None or not ax.BaseScriptList or not ax.BaseTagList:
            continue
        tags = ax.BaseTagList.BaselineTag
        bv = ax.BaseScriptList.BaseScriptRecord[0].BaseScript.BaseValues
        if bv is None:
            continue
        for tag, coord in zip(tags, bv.BaseCoord):
            val = float(coord.Coordinate)
            dev = getattr(coord, 'DeviceTable', None)
            if inst is not None and dev is not None and getattr(dev, 'DeltaFormat', None) == 0x8000:
                val += inst[(dev.StartSize << 16) + dev.EndSize]
            out[(ax_name, tag)] = round(val)
    return out


def _vf_static_shaping(vf_path, st_path, wght, region, vf_cm, st_cm, src_vf_path=None, svf_idx=0,
                       src_st_path=None, sst_idx=0):
    """Compare HarfBuzz shaping of VF@wght vs static across scripts and features,
    discounting any difference already present between the two sources."""
    try:
        import uharfbuzz as hb
    except ImportError:
        return ['uharfbuzz not installed']
    lang = regions.BCP47.get(region or 'SC', 'zh-Hans')
    probes = (
        ('kern', 'AV AW To Va Yo', 'ltr', 'Latn', 'en', {'kern': True}, True),
        ('locl figs', '0123456789', 'ltr', 'Latn', 'en', {}, True),
        ('palt', 'あるのはぱパ', 'ltr', 'Hira', 'ja', {'palt': True, 'chws': False}, True),
        ('vpal', 'あるのはぱパ', 'ttb', 'Hira', 'ja', {'vpal': True, 'vert': True}, True),
        ('chws', '「『。」。「', 'ltr', 'Hani', lang, {'chws': True}, False),
        ('vchw', '「『」「', 'ttb', 'Hani', lang, {'vchw': True, 'vert': True}, False),
        ('mark H', 'ㄓ\u0301ㄨ\u030cㄥ\u0307', 'ltr', 'Bopo', 'zh-Hant', {}, True),
        ('mark V', 'ㄓ\u0301ㄨ\u030c', 'ttb', 'Bopo', 'zh-Hant', {'vert': True}, True),
        ('ko space', '한 글', 'ltr', 'Hang', 'ko', {}, True),
    )

    def mk_font(path, idx, var_w):
        f = hb.Font(hb.Face(hb.Blob.from_file_path(str(path)), idx))
        if var_w is not None:
            f.set_variations({'wght': var_w})
        return f

    def shape(hf, txt, dr, scr, lg, feat):
        buf = hb.Buffer(); buf.add_str(txt); buf.direction = dr; buf.script = scr; buf.language = lg
        hb.shape(hf, buf, feat)
        return [(p.x_advance, p.y_advance, p.x_offset, p.y_offset) for p in buf.glyph_positions]

    fv = mk_font(vf_path, 0, wght)
    fs = mk_font(st_path, 0, None)
    fsv = mk_font(src_vf_path, svf_idx, wght) if src_vf_path else None
    fss = mk_font(src_st_path, sst_idx, None) if src_st_path else None
    bad = []
    for name, txt, dr, scr, lg, feat, use_src in probes:
        if not all(ord(c) in vf_cm and ord(c) in st_cm for c in txt):
            continue
        bv, bs = shape(fv, txt, dr, scr, lg, feat), shape(fs, txt, dr, scr, lg, feat)
        if len(bv) != len(bs):
            bad.append(f'{name}: len {len(bv)}!={len(bs)}')
            continue
        if use_src and fsv is not None and fss is not None:
            sv, ss = shape(fsv, txt, dr, scr, lg, feat), shape(fss, txt, dr, scr, lg, feat)
            if len(sv) == len(bv) and len(ss) == len(bs):
                mx = max((abs((a - b) - (c - d))
                          for pa, pb, pc, pd in zip(bv, bs, sv, ss)
                          for a, b, c, d in zip(pa, pb, pc, pd)), default=0)
            else:
                mx = max((abs(a - b) for pa, pb in zip(bv, bs) for a, b in zip(pa, pb)), default=0)
        else:
            mx = max((abs(a - b) for pa, pb in zip(bv, bs) for a, b in zip(pa, pb)), default=0)
        if mx > 6:
            bad.append(f'{name} ({mx}u)')
    return bad


def vf_vs_static(R, vf_path, static_paths, px=300, src=None, src_vf=None, region=None, cjk=(1000,)):
    """the variable font against the static fonts at their weights: ink and shape
    of a sample, and the advance of every glyph. The source's own VF and statics
    differ by a unit here and there; only a difference the build adds counts."""
    import freetype
    import numpy as np
    V = freetype.Face(str(vf_path)); V.set_char_size(px * 64)
    rows = []
    vf_tt = TTFont(vf_path, lazy=True)
    svf = build.open_font(src_vf, face=region) if src_vf else None
    svf_idx = max(getattr(svf, '_pingyuan_src', (None, 0))[1], 0) if svf is not None else 0
    vf_cm = vf_tt.getBestCmap()
    try:
        for w, path in static_paths.items():
            wght = WCLASS[w]
            sf = TTFont(path, lazy=True)
            d = _advance_diffs(vf_tt, sf, w)
            adv = {g: sf['hmtx'][g][0] for g in d}
            st_cm = sf.getBestCmap()
            b_st = _base_coords(sf)
            sf.close()
            sst_path, sst_idx, b_sst = None, 0, {}
            if svf is not None:
                sst_path = src[w] if isinstance(src, dict) else src
                sst = build.open_font(src[w]) if isinstance(src, dict) else build.open_font(src, face=f'{region} {w}')
                sst_idx = max(getattr(sst, '_pingyuan_src', (None, 0))[1], 0)
                ds = _advance_diffs(svf, sst, w)
                b_sst = _base_coords(sst)
                sst.close()
            else:
                ds = {}
            # Latin is respaced from its ink, which the build does not change linearly
            # with the weight: a few units of play
            diff = {g: v - ds.get(g, 0) for g, v in d.items()}
            # a full-width glyph keeps its advance along the axis: no play at all
            bad = sorted((g for g, v in diff.items()
                          if abs(v) > (0 if adv[g] in cjk else max(ADV_TOL, ADV_TOL_REL * adv[g]))),
                         key=lambda g: -abs(diff[g]))
            small = sum(1 for v in diff.values() if v)
            R.add('VF', f'VF@{wght} advances = static {w}', not bad,
                  f'{len(d)} glyphs, {small} off by a few units' +
                  (f'; {len(bad)} differ: ' + ', '.join(f'{g} {diff[g]:+d}' for g in bad[:5]) if bad else ''))
            sh_bad = _vf_static_shaping(vf_path, path, wght, region, vf_cm, st_cm,
                                        src_vf if svf is not None else None, svf_idx, sst_path, sst_idx)
            b_vf = _base_coords(vf_tt, wght)
            b_svf = _base_coords(svf, wght) if svf is not None else {}
            for k_b in set(b_vf) & set(b_st):
                net_b = (b_vf[k_b] - b_st[k_b]) - (b_svf.get(k_b, 0) - b_sst.get(k_b, 0))
                if abs(net_b) > 2:
                    sh_bad.append(f'BASE {k_b[0]}.{k_b[1]} ({net_b:+d}u)')
            R.add('VF', f'VF@{wght} shaping & BASE = static {w}', not sh_bad,
                  ', '.join(sh_bad[:5]) if sh_bad else 'ok')
            V.set_var_design_coords((wght,))
            S = freetype.Face(str(path)); S.set_char_size(px * 64)
            ink, mx = [], []
            for ch in dict.fromkeys(SAMPLE):
                gi_s, gi_v = S.get_char_index(ord(ch)), V.get_char_index(ord(ch))
                if not gi_s or not gi_v:
                    continue
                a, b = _raster(S, gi_s, px), _raster(V, gi_v, px)
                if a.sum():
                    ink.append(b.sum() / a.sum())
                x = a ^ b
                mx.append(_max_edt(x))
            med = float(np.median(ink))
            rows.append(f'{w} ink x{med:.3f}, max {max(mx):.0f}px@{px}')
            R.add('VF', f'VF@{wght} vs static {w}', abs(med - 1) < 0.03 and max(mx) < px * 0.02, rows[-1])

    finally:                      # Windows: a font left open locks its file
        vf_tt.close()
        if svf is not None:
            svf.close()

def sheet(out, chars, old_path, new_path, px=160):
    """old vs new overlay: grey both, red added, blue removed."""
    if not chars:
        return None
    import freetype
    import numpy as np
    from PIL import Image
    fa, fb = freetype.Face(str(old_path)), freetype.Face(str(new_path))
    fa.set_char_size(px * 64); fb.set_char_size(px * 64)
    cols = 9; cw = px + 20
    img = Image.new('RGB', (cols * cw, ((len(chars) + cols - 1) // cols) * cw), 'white')
    for i, u in enumerate(chars):
        a = _raster(fa, fa.get_char_index(u), px); b = _raster(fb, fb.get_char_index(u), px)
        sl = (slice(px // 4, px // 4 + px + 20), slice(px // 4, px // 4 + px + 20))
        a, b = a[sl], b[sl]
        rgb = np.full(a.shape + (3,), 255, np.uint8)
        rgb[a & b] = (40, 40, 40); rgb[b & ~a] = (225, 45, 45); rgb[a & ~b] = (40, 120, 230)
        img.paste(Image.fromarray(rgb), ((i % cols) * cw, (i // cols) * cw))
    img.save(out)


def _check_one_font(args):
    w, path_s, variable, src, src_vf, p, region, prev, out_s, ots = args
    path = Path(path_s); out = Path(out_s)
    print(f'checking {path.name}', flush=True)
    R_sub = Report()
    extra_sub = []
    if ots:
        try:
            import ots as ots_mod
            ots_tmp = out / f'.ots.{w}.tmp'
            r = ots_mod.sanitize(str(path), str(ots_tmp), capture_output=True)
            ots_tmp.unlink(missing_ok=True)
            R_sub.add(w, 'OpenType Sanitizer', r.returncode == 0, (r.stderr or b'').decode()[-120:].strip())
        except ImportError:
            R_sub.add(w, 'OpenType Sanitizer', True, 'skipped (pip install opentype-sanitizer)', warn=True)
    font = TTFont(path, lazy=True)
    s_path = src_vf if variable else src
    sfont = build.open_font(s_path, face=region if variable else f'{region} {w}')
    sig = {}
    try:
        sidx = getattr(sfont, '_pingyuan_src', (None, 0))[1]
        style = 'ExtraLight' if variable else w
        check_font(R_sub, w, font, sfont, p, region, variable, style, out_sig=sig)
    finally:
        font.close()
        sfont.close()
    check_kerning(R_sub, w, path, s_path, max(sidx, 0), p, variable, region)
    if prev:
        old = Path(prev) / path.name           # prev: the OTF folder (run() takes a release folder too)
        if old.exists():
            top = compare_prev(R_sub, w, path, old, variable=variable)
            if w == 'Regular' and top:
                sheet(out / 'changes.png', top, old, path)
                extra_sub.append(f'Regular: largest changes against the previous release in `changes.png` '
                                 f'(red added, blue removed): {"".join(chr(u) for u in top)}')
        else:
            R_sub.add(w, 'vs previous release', True, f'no {old.name} in {prev}', warn=True)
    return R_sub.rows, extra_sub, (w, sig.get('n'), sig.get('digest'))


def _sha(path, n=1 << 20):
    """sha-256 of a file's first and last MiB and its size: enough to tell two
    builds or sources apart without reading 500 MB"""
    import hashlib
    path = Path(path); size = path.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with open(path, 'rb') as f:
        h.update(f.read(n))
        if size > n:
            f.seek(max(n, size - n)); h.update(f.read(n))
    return h.hexdigest()[:16]


def _provenance(p, src, src_vf, fonts):
    """what the report is about: the parameters, the sources and the fonts checked"""
    import hashlib
    from dataclasses import asdict
    from . import __version__
    conf = json.dumps(asdict(p), sort_keys=True, default=str)
    return {'pingyuan': __version__, 'version': p.version,
            'config_sha256': hashlib.sha256(conf.encode()).hexdigest()[:16],
            'sources': {str(Path(x).name): _sha(x) for x in (src, src_vf) if x and Path(x).exists()},
            'fonts': {Path(path).name: _sha(path) for _, path, _ in fonts}}


# ------------------------------------------------------------------ packages
def _same_font(a, b, step=97):
    """'' when the font b (a WOFF2 or a face of a collection) is a: every table the
    same (head apart from its checksum, flags and date modified; the outline table, which a five-region
    collection renames, at least drawing the same every step-th glyph), else
    what differs"""
    skip = {'GlyphOrder', 'DSIG'}
    ta, tb = set(a.reader.keys()) - skip, set(b.reader.keys()) - skip
    if ta != tb:
        return f'tables {", ".join(sorted(ta ^ tb))}'
    for tag in sorted(ta):
        da, db = a.reader[tag], b.reader[tag]
        if tag == 'head':                   # the checksum, flags (bit 11 is set in WOFF2), modified (otf2otc)
            cut = lambda d: d[:8] + d[12:16] + d[18:28] + d[36:]
            da, db = cut(da), cut(db)
        if da == db:
            continue
        if tag not in ('CFF ', 'CFF2'):
            return tag
        locs = [None, {'wght': 1.0}] if tag == 'CFF2' else [None]
        for loc in locs:
            ga = a.getGlyphSet(location=loc, normalized=True) if loc else a.getGlyphSet()
            gb = b.getGlyphSet(location=loc, normalized=True) if loc else b.getGlyphSet()
            for g in a.getGlyphOrder()[::step]:
                if _rec(ga, g) != _rec(gb, g):
                    return f'{tag}: {g}'
    return ''


def check_packages(out, p, ots=True, woff2=True):
    """what goes out besides OTF: none missing (a WOFF2 for every OTF unless
    woff2=False, a collection per region, and with several regions the
    all-region ones); each WOFF2 and each face of each collection must be its
    font in OTF; the all-region collections must share one outline table per
    weight; OTS where installed. -> Report"""
    from fontTools.ttLib import TTCollection
    from .files import otf_files
    from .share import region_of
    out = Path(out); R = Report()
    by_ps = {}
    otfs = otf_files(out / 'OTF')
    for f in otfs:
        t = TTFont(f, lazy=True)
        by_ps[t['name'].getDebugName(6)] = f
        t.close()
    ps = p.ps_name
    rs = sorted({region_of(f, ps) for f in otfs} - {None})
    want = [out / 'OTC' / f'{ps}{r}.ttc' for r in rs if any(f.name.startswith(f'{ps}{r}-') for f in otfs)]
    if len(rs) > 1:
        want.append(out / 'OTC' / f'{ps}.ttc')
        if any(f.stem.endswith('VF') for f in otfs):
            want.append(out / 'OTC' / f'{ps}-VF.ttc')
    if woff2:
        want += [out / 'WOFF2' / (f.stem + '.woff2') for f in otfs]
    statics = [f for f in otfs if not f.stem.endswith('VF')]
    faces = {f'{ps}{r}.ttc': sum(f.name.startswith(f'{ps}{r}-') for f in statics) for r in rs}
    faces[f'{ps}.ttc'] = len(statics)
    faces[f'{ps}-VF.ttc'] = len(otfs) - len(statics)
    missing = [f'{x.parent.name}/{x.name}' for x in want if not x.exists()]
    R.add('packages', 'every WOFF2 and collection there', not missing,
          ', '.join(missing[:5]) + (f' (+{len(missing) - 5})' if len(missing) > 5 else '') or f'{len(want)} files')

    def sanitize(path):
        if not ots:
            return
        try:
            import ots as ots_mod
        except ImportError:
            R.add(path.name, 'OpenType Sanitizer', True, 'skipped (pip install opentype-sanitizer)', warn=True)
            return
        tmp = path.with_name(f'.ots.{path.name}.tmp')
        r = ots_mod.sanitize(str(path), str(tmp), capture_output=True)
        tmp.unlink(missing_ok=True)
        R.add(path.name, 'OpenType Sanitizer', r.returncode == 0, (r.stderr or b'').decode()[-120:].strip())

    for w in sorted((out / 'WOFF2').glob('*.woff2')) if (out / 'WOFF2').exists() else ():
        base = out / 'OTF' / (w.stem + '.otf')
        if not base.exists():
            R.add(w.name, 'WOFF2 = its OTF', False, f'no {base.name}')
            continue
        a, b = TTFont(base, lazy=True), TTFont(w, lazy=True)
        try:
            bad = _same_font(a, b)
        finally:
            a.close(); b.close()
        R.add(w.name, 'WOFF2 = its OTF', not bad, bad)
        sanitize(w)
    for c in sorted((out / 'OTC').glob('*.ttc')) if (out / 'OTC').exists() else ():
        coll = TTCollection(c, lazy=True)
        try:
            bad, offs, styles = [], set(), set()
            for f in coll.fonts:
                ps = f['name'].getDebugName(6)
                base = by_ps.get(ps)
                if base is None:
                    bad.append(f'{ps}: not in OTF')
                    continue
                a = TTFont(base, lazy=True)
                try:
                    d = _same_font(a, f)
                finally:
                    a.close()
                if d:
                    bad.append(f'{ps}: {d}')
                offs.add(f.reader.tables['CFF2' if 'CFF2' in f.reader else 'CFF '].offset)
                styles.add(ps.rsplit('-', 1)[-1] if '-' in ps else 'VF')
            R.add(c.name, 'each face = its OTF', not bad, '; '.join(bad[:3]) or f'{len(coll.fonts)} faces')
            n = faces.get(c.name)
            if n is not None:
                R.add(c.name, 'every font of its kind in it', len(coll.fonts) == n, f'{len(coll.fonts)} of {n} faces')
            if c.stem in (p.ps_name, f'{p.ps_name}-VF'):
                R.add(c.name, 'one outline table per weight', len(offs) == len(styles),
                      f'{len(offs)} outline tables, {len(styles)} weights')
        finally:
            coll.close()
        sanitize(c)
    return R


# ------------------------------------------------------------------ driver
def run(dirpath, src, src_vf, p, region='SC', prev=None, out=None, ots=True, workers=None, weights=None,
        variable=True):
    """weights: the static weights the set should have (default all seven);
    variable: a variable font belongs to it"""
    if prev is not None and (Path(prev) / 'OTF').is_dir():
        prev = Path(prev) / 'OTF'                    # a release folder, as `release` writes it
    if prev is not None and not any(Path(prev).glob('*.otf')):
        raise Error(f'--prev {prev}: no fonts there (give the previous release or its OTF folder)')
    d = Path(dirpath); out = Path(out or d)
    out.mkdir(parents=True, exist_ok=True)
    R = Report(); extra = []
    base = f'{p.ps_name}{region}'
    statics = {w: d / f'{base}-{w}.otf' for w in WEIGHTS if (d / f'{base}-{w}.otf').exists()}
    vf = d / f'{base}VF.otf' if (d / f'{base}VF.otf').exists() else d / f'{base}-VF.otf'
    fonts = [(w, path, False) for w, path in statics.items()] + ([('VF', vf, True)] if vf.exists() else [])
    want = list(weights or WEIGHTS)
    R.add('-', 'fonts present', sorted(statics) == sorted(want) and vf.exists() == bool(variable),
          ', '.join(w for w, _, _ in fonts))
    jobs = [(w, str(path), variable, str(src), str(src_vf), p, region,
             str(prev) if prev else None, str(out), ots)
            for w, path, variable in fonts]
    n_workers = min(len(jobs), max(1, workers if workers is not None else (os.cpu_count() or 1)))
    if n_workers <= 1:
        results = [_check_one_font(j) for j in jobs]
    else:
        with procs.executor(n_workers) as ex:
            results = list(ex.map(_check_one_font, jobs))
    sigs = []
    for rows, ex_lines, sig in results:
        R.rows.extend(rows)
        extra.extend(ex_lines)
        if sig[2] is not None:
            sigs.append(sig)
    if len(sigs) > 1 and len({n for _, n, _ in sigs}) == 1:
        by_d = {}
        for w, _, dig in sigs:
            by_d.setdefault(dig, []).append(w)
        R.add('-', 'classification consistent across weights', len(by_d) == 1,
              f'{sigs[0][1]} glyphs across {len(sigs)} fonts' if len(by_d) == 1 else
              'divergent: ' + '; '.join(f'{d}: {",".join(ws)}' for d, ws in by_d.items()))
    if vf.exists() and statics:
        print('variable vs static', flush=True)
        vf_vs_static(R, vf, statics, src=src, src_vf=src_vf, region=region, cjk=tuple(p.cjk_widths))
    (out / 'report.md').write_text(R.markdown(extra), encoding='utf-8')
    (out / 'report.json').write_text(json.dumps(_provenance(p, src, src_vf, fonts) | {'checks': R.rows},
                                                ensure_ascii=False, indent=1), encoding='utf-8')
    return R
