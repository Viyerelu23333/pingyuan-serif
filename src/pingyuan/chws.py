"""Contextual half-width spacing (`chws` and `vchw`) built from `halt` / `vhal`.

Source Han Serif carries `halt` (horizontal half-width) and `vhal` (vertical
half-width) SinglePos lookups that classify every full-width punctuation glyph by
where its ink sits inside the cell:
  - horizontal `halt`: right-aligned (open brackets: XPla=-500, XAdv=-500),
    centred (middle dot, TC stops: XPla=-250, XAdv=-500), left-aligned (close
    brackets, SC/JP stops: XPla=0, XAdv=-500);
  - vertical `vhal`: bottom-aligned (open vertical brackets: YPla=+half, YAdv=-half),
    centred (YPla=+quarter, YAdv=-half), top-aligned (close vertical brackets,
    JP vertical stops: YPla=0, YAdv=-half).

Following W3C CLReq/JLReq and Google's east-asian-spacing (`chws_tool`) rules:
  1. A PairPos subtable (ValueFormat2 = 0, so the shaper cursor advances by 1
     glyph and chains of 3+ marks still work) trims trailing space on close
     brackets and stops when followed by another bracket or middle dot.
  2. A ChainingContextPos subtable (Format 3) invokes an unfeatured SinglePos
     sublookup (cloned from `halt` / `vhal` for open brackets only; kept out of
     FeatureList so TeX Live `luaotfload`'s node-mode fontloader does not hit
     its shared-feature-sublookup bug) on an open bracket immediately preceded
     by an open bracket, a centred middle dot or a centred stop (`「『《`, `」・「`,
     TC / HK `。「`).
"""
import copy
import unicodedata
from fontTools.ttLib.tables import otTables as ot
from . import procs

# Stops, commas, colons, semicolons and middle dots eligible for contextual spacing
# (quotes, hyphens and bars in `halt`/`vhal` are excluded). Exclamation and question
# marks count as stops only where they sit at the start of the cell (SC); centred
# ones (JP, KR, TC, HK) are left alone, as in Google's east-asian-spacing.
_STOP_CPS = frozenset((
    0x3001, 0x3002, 0xFF0C, 0xFF0E,
    0xFE10, 0xFE11, 0xFE12, 0xFE50, 0xFE51, 0xFE52,
))
_EXCL_CPS = frozenset((0xFF01, 0xFF1F, 0xFE15, 0xFE16))
_MID_CPS = frozenset((
    0x003A, 0x003B, 0x30FB, 0xFF1A, 0xFF1B, 0xFE13, 0xFE14, 0xFE54, 0xFE55,
    0x00B7, 0x2027,                # middle dots used as 间隔号 / 間隔號
))


def _unicode_origin(font):
    """Map every glyph (including GSUB `vert`/`locl` targets and cmap-14 UVS glyphs)
    back to a representative Unicode code point."""
    origin = {}
    for u, g in sorted(font.getBestCmap().items()):
        # a glyph several code points share takes a punctuation one if it has one
        # (JP / KR map ʻ U+02BB and ‘ U+2018 to one glyph)
        if g not in origin or (_kind_of_cp(origin[g]) is None and _kind_of_cp(u) is not None):
            origin[g] = u
    for t in font['cmap'].tables:
        if t.format == 14:
            for _, lst in t.uvsDict.items():
                for u, g in lst:
                    if g:
                        origin.setdefault(g, u)
    if 'GSUB' in font and hasattr(font['GSUB'], 'table'):
        edges = []
        for lk in font['GSUB'].table.LookupList.Lookup:
            for st in procs.subtables(lk):
                if getattr(st, 'mapping', None):
                    edges.extend(st.mapping.items())
        changed = True
        while changed:
            changed = False
            for a, b in edges:
                if a in origin and b not in origin:
                    origin[b] = origin[a]
                    changed = True
    return origin


def _kind_of_cp(u):
    """'open' | 'close' | 'stop' | 'mid' | 'excl' | None."""
    if u is None:
        return None
    if u in _STOP_CPS:
        return 'stop'
    if u in _EXCL_CPS:
        return 'excl'
    if u in _MID_CPS:
        return 'mid'
    cat = unicodedata.category(chr(u))
    if cat == 'Ps':
        return 'open'
    if cat == 'Pe':
        return 'close'
    # Corner/quote marks used as CJK open/close brackets (`‘ “ ’ ” 〝 〞 〟`)
    if u in (0x2018, 0x201C, 0x301D):
        return 'open'
    if u in (0x2019, 0x201D, 0x301E, 0x301F):
        return 'close'
    return None


def _make_coverage(glyphs, glyph_order_idx):
    cov = ot.Coverage()
    cov.glyphs = sorted(set(glyphs), key=lambda g: glyph_order_idx[g])
    return cov


def _make_classdef(mapping):
    cd = ot.ClassDef()
    cd.classDefs = dict(mapping)
    return cd


def _make_val(attr, amount):
    v = ot.ValueRecord()
    setattr(v, attr, int(round(amount)))
    return v


def _build_pair_lookup(glyph_order_idx, c1_map, c2_map, matrix, val_attr, vfmt1):
    """LookupType 2 (PairPos Format 2, class-based) with ValueFormat2 = 0."""
    cov_glyphs = [g for g in c1_map]
    st = ot.PairPos()
    st.Format = 2
    st.Coverage = _make_coverage(cov_glyphs, glyph_order_idx)
    # In PairPos Format 2, ClassDef1 only needs classes for glyphs in Coverage
    # (class 0 may be used for the first group, or 1..N). Using 1..N avoids class-0 ambiguity.
    st.ClassDef1 = _make_classdef(c1_map)
    st.ClassDef2 = _make_classdef(c2_map)
    st.ValueFormat1 = vfmt1
    st.ValueFormat2 = 0
    n1 = max(c1_map.values()) + 1
    n2 = max(c2_map.values()) + 1
    st.Class1Count = n1
    st.Class2Count = n2
    st.Class1Record = []
    for i in range(n1):
        r1 = ot.Class1Record()
        r1.Class2Record = []
        for j in range(n2):
            r2 = ot.Class2Record()
            amt = matrix.get((i, j), 0)
            r2.Value1 = _make_val(val_attr, amt) if amt else ot.ValueRecord()
            r2.Value2 = None
            r1.Class2Record.append(r2)
        st.Class1Record.append(r1)
    lk = ot.Lookup()
    lk.LookupType = 2
    lk.LookupFlag = 0
    lk.SubTable = [st]
    lk.SubTableCount = 1
    return lk


def _build_single_open_lookup(glyph_order_idx, open_records):
    """Unfeatured LookupType 1 (SinglePos) for `open_lead` glyphs."""
    has_dev = any(
        getattr(v, a, None) is not None
        for _, v in open_records.values()
        for a in ('XPlaDevice', 'YPlaDevice', 'XAdvDevice', 'YAdvDevice')
    )
    subtables = []
    if not has_dev:
        by_val = {}
        for g, (vfmt, v) in open_records.items():
            key = (vfmt, getattr(v, 'XPlacement', None), getattr(v, 'YPlacement', None),
                   getattr(v, 'XAdvance', None), getattr(v, 'YAdvance', None))
            by_val.setdefault(key, (vfmt, v, []))[2].append(g)
        for vfmt, proto, glyphs in by_val.values():
            st = ot.SinglePos()
            st.Format = 1
            st.Coverage = _make_coverage(glyphs, glyph_order_idx)
            st.ValueFormat = vfmt
            st.Value = copy.deepcopy(proto)
            subtables.append(st)
    else:
        cov = _make_coverage(open_records.keys(), glyph_order_idx)
        vfmt = 0
        vals = []
        for g in cov.glyphs:
            vf, v = open_records[g]
            vfmt |= vf
            vals.append(copy.deepcopy(v))
        st = ot.SinglePos()
        st.Format = 2
        st.Coverage = cov
        st.ValueFormat = vfmt
        st.Value = vals
        st.ValueCount = len(vals)
        subtables.append(st)
    lk = ot.Lookup()
    lk.LookupType = 1
    lk.LookupFlag = 0
    lk.SubTable = subtables
    lk.SubTableCount = len(subtables)
    return lk


def _build_chain_open_lookup(glyph_order_idx, backtrack_glyphs, open_glyphs, open_single_lookup_idx):
    """LookupType 8 (ChainContextPos Format 3): after (open | centred middle dot | centred
    stop), apply SinglePos to open."""
    st = ot.ChainContextPos()
    st.Format = 3
    st.BacktrackGlyphCount = 1
    st.BacktrackCoverage = [_make_coverage(backtrack_glyphs, glyph_order_idx)]
    st.InputGlyphCount = 1
    st.InputCoverage = [_make_coverage(open_glyphs, glyph_order_idx)]
    st.LookAheadGlyphCount = 0
    st.LookAheadCoverage = []
    rec = ot.PosLookupRecord()
    rec.SequenceIndex = 0
    rec.LookupListIndex = open_single_lookup_idx
    st.PosCount = 1
    st.PosLookupRecord = [rec]
    lk = ot.Lookup()
    lk.LookupType = 8
    lk.LookupFlag = 0
    lk.SubTable = [st]
    lk.SubTableCount = 1
    return lk


def _extract_half_groups(table, lookup_indices, origin, vertical):
    """Classify glyphs in `halt` or `vhal` into:
      close_trail : close brackets with full half-em trailing space
      stop_trail  : stops/commas with full half-em trailing space
      stop_cent   : centred stops/commas (quarter-em trailing space, e.g. TC 。 ，)
      mid_cent    : centred middle dots / colons (`・ ： ；`)
      open_lead   : open brackets with full half-em leading space
    Returns (groups_dict, half_amount, open_records) or None."""
    if not lookup_indices:
        return None
    groups = {'close_trail': set(), 'stop_trail': set(), 'stop_cent': set(),
              'mid_cent': set(), 'open_lead': set()}
    open_records = {}
    half_abs = None
    for li in sorted(lookup_indices):
        for st in procs.subtables(table.LookupList.Lookup[li]):
            if st.LookupType != 1:
                continue
            cov = st.Coverage.glyphs
            vals = [st.Value] * len(cov) if st.Format == 1 else st.Value
            for g, v in zip(cov, vals):
                if v is None:
                    continue
                kind = _kind_of_cp(origin.get(g))
                if kind is None:
                    continue
                adv = getattr(v, 'YAdvance' if vertical else 'XAdvance', 0) or 0
                pla = getattr(v, 'YPlacement' if vertical else 'XPlacement', 0) or 0
                if adv >= 0:
                    continue
                h = -adv
                if half_abs is None:
                    half_abs = h
                # Determine alignment inside cell from placement vs advance:
                # horizontal: pla == 0 -> left (trailing space), pla ~ -h/2 -> centred, pla ~ -h -> right (leading space)
                # vertical  : pla == 0 -> top (trailing space), pla ~ +h/2 -> centred, pla ~ +h -> bottom (leading space)
                ratio = (-pla / h) if not vertical else (pla / h)
                if ratio >= 0.75:
                    if kind == 'open':
                        groups['open_lead'].add(g)
                        open_records.setdefault(g, (st.ValueFormat, v))
                elif ratio <= 0.25:
                    if kind == 'close':
                        groups['close_trail'].add(g)
                    elif kind in ('stop', 'mid', 'excl'):
                        groups['stop_trail'].add(g)
                else:
                    if kind == 'stop':
                        groups['stop_cent'].add(g)
                    elif kind == 'mid':
                        groups['mid_cent'].add(g)
    if not half_abs:
        return None
    return groups, half_abs, open_records


def _register_feature(table, feat_tag, ref_tags, new_lookup_indices):
    """Add `feat_tag` (`chws` or `vchw`) to FeatureList and link it into every
    LangSys that currently enables any of `ref_tags` (`halt`/`palt` or `vhal`/`vpal`)."""
    # Remove any pre-existing feature records for feat_tag first
    existing = {i for i, fr in enumerate(table.FeatureList.FeatureRecord) if fr.FeatureTag == feat_tag}
    if existing:
        for idx_f in existing:
            table.FeatureList.FeatureRecord[idx_f].Feature.LookupListIndex = list(new_lookup_indices)
            table.FeatureList.FeatureRecord[idx_f].Feature.LookupCount = len(new_lookup_indices)
        return

    # Insert new FeatureRecord in alphabetical tag order (OpenType spec requirement)
    fr = ot.FeatureRecord()
    fr.FeatureTag = feat_tag
    fr.Feature = ot.Feature()
    fr.Feature.FeatureParams = None
    fr.Feature.LookupListIndex = list(new_lookup_indices)
    fr.Feature.LookupCount = len(new_lookup_indices)

    records = table.FeatureList.FeatureRecord
    ins_at = len(records)
    for idx, r in enumerate(records):
        if r.FeatureTag > feat_tag:
            ins_at = idx
            break
    records.insert(ins_at, fr)
    table.FeatureList.FeatureCount = len(records)

    # Shift existing FeatureIndex references >= ins_at in all ScriptList LangSys records,
    # and attach ins_at wherever ref_tags were present.
    ref_indices = {i for i, r in enumerate(records) if r.FeatureTag in ref_tags}

    def update_langsys(ls):
        if ls is None:
            return
        if ls.ReqFeatureIndex != 0xFFFF and ls.ReqFeatureIndex >= ins_at:
            ls.ReqFeatureIndex += 1
        shifted = [fi + 1 if fi >= ins_at else fi for fi in ls.FeatureIndex]
        if any(fi in ref_indices for fi in shifted) and ins_at not in shifted:
            shifted.append(ins_at)
        ls.FeatureIndex = sorted(shifted)   # in order, as feaLib writes them
        ls.FeatureCount = len(shifted)

    for sr in table.ScriptList.ScriptRecord:
        update_langsys(sr.Script.DefaultLangSys)
        for lsr in sr.Script.LangSysRecord:
            update_langsys(lsr.LangSys)
    # FeatureVariations refer to features by index too
    fv = getattr(table, 'FeatureVariations', None)
    for rec in (fv.FeatureVariationRecord if fv is not None else ()):
        for sub in rec.FeatureTableSubstitution.SubstitutionRecord:
            if sub.FeatureIndex >= ins_at:
                sub.FeatureIndex += 1


def _pos_lookup_records(lk):
    for st in procs.subtables(lk):
        if st.LookupType in (7, 8):
            if st.Format == 1:
                sets = getattr(st, 'PosRuleSet', None) or getattr(st, 'ChainPosRuleSet', None) or []
                for rs in sets:
                    if rs:
                        for r in (getattr(rs, 'PosRule', None) or getattr(rs, 'ChainPosRule', None) or []):
                            yield from (r.PosLookupRecord or [])
            elif st.Format == 2:
                sets = getattr(st, 'PosClassSet', None) or getattr(st, 'ChainPosClassSet', None) or []
                for cs in sets:
                    if cs:
                        for r in (getattr(cs, 'PosClassRule', None) or getattr(cs, 'ChainPosClassRule', None) or []):
                            yield from (r.PosLookupRecord or [])
            elif st.Format == 3:
                yield from (st.PosLookupRecord or [])


def _strip_existing_chws(table):
    """Remove any lookups owned exclusively by pre-existing `chws`/`vchw` features
    so `apply()` is idempotent."""
    chws_tags = {'chws', 'vchw'}
    owned, other = set(), set()
    for fr in table.FeatureList.FeatureRecord:
        (owned if fr.FeatureTag in chws_tags else other).update(fr.Feature.LookupListIndex)
    if not owned:
        return
    lookups = table.LookupList.Lookup
    for li in list(owned):
        if li < len(lookups):
            owned.update(r.LookupListIndex for r in _pos_lookup_records(lookups[li]))
    changed = True
    while changed:
        changed = False
        for li in list(other):
            if li < len(lookups):
                for r in _pos_lookup_records(lookups[li]):
                    if r.LookupListIndex not in other:
                        other.add(r.LookupListIndex)
                        changed = True
    drop = owned - other
    for fr in table.FeatureList.FeatureRecord:
        if fr.FeatureTag in chws_tags:
            fr.Feature.LookupListIndex = []
            fr.Feature.LookupCount = 0
    if not drop:
        return
    remap = {}
    new_lookups = []
    for i, lk in enumerate(lookups):
        if i not in drop:
            remap[i] = len(new_lookups)
            new_lookups.append(lk)
    table.LookupList.Lookup = new_lookups
    table.LookupList.LookupCount = len(new_lookups)
    for fr in table.FeatureList.FeatureRecord:
        fr.Feature.LookupListIndex = [remap[i] for i in fr.Feature.LookupListIndex if i in remap]
        fr.Feature.LookupCount = len(fr.Feature.LookupListIndex)
    for lk in new_lookups:
        for r in _pos_lookup_records(lk):
            if r.LookupListIndex in remap:
                r.LookupListIndex = remap[r.LookupListIndex]


def apply(font):
    """Build and attach `chws` and `vchw` GPOS lookups from the font's (already
    metric-scaled) `halt` and `vhal` tables. Returns (n_chws_lookups, n_vchw_lookups)."""
    if 'GPOS' not in font or not hasattr(font['GPOS'], 'table'):
        return 0, 0
    table = font['GPOS'].table
    if not table.FeatureList or not table.LookupList:
        return 0, 0
    _strip_existing_chws(table)
    feats = {}
    for fr in table.FeatureList.FeatureRecord:
        feats.setdefault(fr.FeatureTag, set()).update(fr.Feature.LookupListIndex)

    origin = _unicode_origin(font)
    glyph_order_idx = {g: i for i, g in enumerate(font.getGlyphOrder())}
    added = []

    for feat_tag, ref_tag, ref_all, vertical, val_attr, vfmt1 in (
        ('chws', 'halt', ('halt', 'palt'), False, 'XAdvance', 0x0004),
        ('vchw', 'vhal', ('vhal', 'vpal'), True, 'YAdvance', 0x0008),
    ):
        ext = _extract_half_groups(table, feats.get(ref_tag), origin, vertical)
        if ext is None:
            added.append(0)
            continue
        groups, half, open_records = ext
        lks_new = []

        # 1. PairPos lookup for trailing-space glyphs:
        #   Class1: 1 = close_trail, 2 = stop_trail
        #   Class2: 1 = close_trail | open_lead, 2 = stop_trail, 3 = mid_cent | stop_cent
        # Centred stops (TC / HK 。，) are not trimmed: they keep their full width,
        # as in Google's east-asian-spacing; an opening bracket after them still is.
        c1 = {}
        for g in groups['close_trail']:
            c1[g] = 1
        for g in groups['stop_trail']:
            c1.setdefault(g, 2)

        c2 = {}
        for g in groups['close_trail'] | groups['open_lead']:
            c2[g] = 1
        for g in groups['stop_trail']:
            if g not in c2:
                c2[g] = 2
        for g in groups['mid_cent'] | groups['stop_cent']:
            if g not in c2:
                c2[g] = 3

        if c1 and c2:
            matrix = {
                # close_trail before (close/open, stop_trail, mid/stop_cent) -> -half
                (1, 1): -half,
                (1, 2): -half,
                (1, 3): -half,
                # stop_trail before (close/open, mid/stop_cent) -> -half (never squeeze
                # two stops together; before a middle dot its quarter em remains: 。・)
                (2, 1): -half,
                (2, 3): -half,
            }
            lk_pair = _build_pair_lookup(glyph_order_idx, c1, c2, matrix, val_attr, vfmt1)
            table.LookupList.Lookup.append(lk_pair)
            lks_new.append(len(table.LookupList.Lookup) - 1)

        # 2. ChainContextPos lookup for consecutive open brackets (`「『`), `・` + open (`・「`)
        # and a centred stop + open (TC `。「`)
        backtrack = groups['open_lead'] | groups['mid_cent'] | groups['stop_cent']
        if backtrack and groups['open_lead'] and open_records:
            lk_single = _build_single_open_lookup(glyph_order_idx, open_records)
            table.LookupList.Lookup.append(lk_single)
            open_single_li = len(table.LookupList.Lookup) - 1
            lk_chain = _build_chain_open_lookup(glyph_order_idx, backtrack, groups['open_lead'], open_single_li)
            table.LookupList.Lookup.append(lk_chain)
            lks_new.append(len(table.LookupList.Lookup) - 1)

        table.LookupList.LookupCount = len(table.LookupList.Lookup)
        if lks_new:
            _register_feature(table, feat_tag, ref_all, lks_new)
        added.append(len(lks_new))

    return tuple(added)
