"""Font-level adjustments that go with the squashed outlines."""
import math
from collections import Counter
from fontTools.misc.arrayTools import intRect, unionRect
from fontTools.pens.boundsPen import BoundsPen
from . import procs
from . import Error
from . import regions, chws


def _lin(y, p):
    return p.squash_center + p.squash * (y - p.squash_center)


def vertical_metrics(font, glyphset, p, max_ys=None, bboxes=None):
    """Vertical advance * vertical_advance, vertical origin re-centred on the squashed
    glyph, top side bearings recomputed from exact Bezier yMax (matching Source Han
    Serif). vhea ascent / descent stay: they are half the column width."""
    vmtx, vorg = font['vmtx'], font['VORG']
    vs = p.vertical_advance
    old_default = vorg.defaultVertOriginY
    new = {}
    for g in font.getGlyphOrder():
        adv_v, _ = vmtx[g]
        oy = vorg.VOriginRecords.get(g, old_default)
        new_adv = int(round(adv_v * vs))
        noy = int(round(_lin(oy - adv_v / 2.0, p) + new_adv / 2.0))
        new[g] = noy
        if bboxes is not None and g in bboxes:
            b = bboxes[g]
            vmtx[g] = (new_adv, int(round(noy - b[3])) if b is not None else 0)
        elif max_ys is not None and g in max_ys:
            my = max_ys[g]
            vmtx[g] = (new_adv, int(round(noy - my)) if my is not None else 0)
        else:
            bp = BoundsPen(glyphset); glyphset[g].draw(bp)
            vmtx[g] = (new_adv, int(round(noy - bp.bounds[3])) if bp.bounds else 0)
    dflt = Counter(new.values()).most_common(1)[0][0]
    vorg.defaultVertOriginY = dflt
    vorg.VOriginRecords = {g: y for g, y in new.items() if y != dflt}
    vorg.numVertOriginYMetrics = len(vorg.VOriginRecords)
    vhea = font['vhea']
    # vhea ascent / descent are horizontal: half the column width either side of
    # the vertical centre line (+500 / -500). The advance width is unchanged, so
    # they are too; only the vertical advances shrink.
    vhea.advanceHeightMax = max(a for a, _ in vmtx.metrics.values())


class _DeltaScaler:
    """Scale the variation deltas behind VariationIndex devices (GPOS values and
    anchors in the variable font). Each (delta set, factor) gets a new row in the
    GDEF VarStore, so rows shared with values that must not change stay as they are."""

    def __init__(self, font, store=None):
        """store: another VarStore than GDEF's (BASE has its own)"""
        gdef = font['GDEF'].table if 'GDEF' in font else None
        self.store = store if store is not None else \
            getattr(gdef, 'VarStore', None) if gdef is not None else None
        self.new, self.memo = {}, {}

    def __call__(self, dev, k):
        if dev is None or self.store is None or k == 1.0 or getattr(dev, 'DeltaFormat', None) != 0x8000:
            return
        old = (dev.StartSize << 16) | dev.EndSize
        key = (old, k)
        if key not in self.memo:
            outer, inner = old >> 16, old & 0xFFFF
            src = self.store.VarData[outer]
            if outer not in self.new:
                from fontTools.ttLib.tables import otTables as ot
                vd = ot.VarData()
                vd.VarRegionIndex = list(src.VarRegionIndex); vd.VarRegionCount = len(vd.VarRegionIndex)
                vd.Item = []; vd.ItemCount = 0; vd.NumShorts = 0
                self.store.VarData.append(vd); self.store.VarDataCount = len(self.store.VarData)
                self.new[outer] = (len(self.store.VarData) - 1, vd)
            idx, vd = self.new[outer]
            vd.Item.append([int(round(d * k)) for d in src.Item[inner]]); vd.ItemCount = len(vd.Item)
            self.memo[key] = (idx << 16) | (len(vd.Item) - 1)
        nv = self.memo[key]
        dev.StartSize, dev.EndSize = nv >> 16, nv & 0xFFFF

    def finish(self):
        for _, vd in self.new.values():
            vd.calculateNumShorts()


def vvar(font, p):
    """Variable font: the per-glyph vertical advance and vertical origin deltas
    (VVAR) follow the same mapping as the default master (see vertical_metrics)."""
    if 'VVAR' not in font:
        return
    from fontTools.varLib.varStore import OnlineVarStoreBuilder
    from fontTools.varLib import builder
    t = font['VVAR'].table
    store = t.VarStore
    if not store.VarRegionList.Region:
        return                                       # no vertical metric varies
    if len(store.VarRegionList.Region) != 1:
        raise Error('expected a VVAR with exactly one variation region')
    order = font.getGlyphOrder()
    gid = {g: i for i, g in enumerate(order)}

    def delta(m, g, implicit):
        if m is None:
            if not implicit:
                return 0
            vi = gid[g]
        else:
            vi = m.mapping.get(g)
            if vi is None:
                return 0
        vd = store.VarData[vi >> 16]
        row = vd.Item[vi & 0xFFFF] if (vi & 0xFFFF) < len(vd.Item) else []
        return row[0] if row else 0

    vs, S = p.vertical_advance, p.squash
    sb = OnlineVarStoreBuilder(['wght'])
    sb.setSupports([{'wght': (0.0, 1.0, 1.0)}])
    adv_idx, org_idx = {}, {}
    for g in order:
        da = delta(t.AdvHeightMap, g, True)
        do = delta(t.VOrgMap, g, False)
        adv_idx[g] = sb.storeDeltas([int(round(da * vs))])
        if t.VOrgMap is not None:
            org_idx[g] = sb.storeDeltas([int(round(S * (do - da / 2.0) + vs * da / 2.0))])
    new = sb.finish()
    remap = new.optimize(use_NO_VARIATION_INDEX=False)     # index maps may not use it (as varLib)
    t.VarStore = new
    t.AdvHeightMap = builder.buildVarIdxMap([remap[adv_idx[g]] for g in order], order)
    if t.VOrgMap is not None:
        t.VOrgMap = builder.buildVarIdxMap([remap[org_idx[g]] for g in order], order)
    t.TsbMap = t.BsbMap = None


def _map_deltas(t, name, order, implicit):
    """{glyph: delta at the Heavy end} of one DeltaSetIndexMap of HVAR / VVAR (one
    variation region); implicit: no map = glyph index"""
    m = getattr(t, name, None)
    if m is None and not implicit:
        return dict.fromkeys(order, 0)
    gid = {g: i for i, g in enumerate(order)}
    vd = t.VarStore.VarData
    out = {}
    for g in order:
        vi = gid[g] if m is None else m.mapping.get(g)
        if vi is None or (vi >> 16) >= len(vd) or (vi & 0xFFFF) >= len(vd[vi >> 16].Item):
            out[g] = 0
            continue
        row = vd[vi >> 16].Item[vi & 0xFFFF]
        out[g] = row[0] if row else 0
    return out


def side_bearing_maps(font, b0s, b1s):
    """Variable font: HVAR gets the left / right side-bearing variations (LsbMap,
    RsbMap) and VVAR the top / bottom ones (TsbMap, BsbMap), from each glyph's box
    at the default and the Heavy master; the advance and vertical-origin deltas
    stay as they are. b0s / b1s: {glyph: (xMin, yMin, xMax, yMax) or None}; a
    glyph not in them is measured."""
    from fontTools.varLib.varStore import OnlineVarStoreBuilder
    from fontTools.varLib import builder
    order = font.getGlyphOrder()
    gs = [font.getGlyphSet(location={'wght': float(m)}, normalized=True) for m in (0, 1)]

    def box(g, m):
        bs = (b0s, b1s)[m]
        if g in bs:
            return bs[g]
        b = BoundsPen(gs[m]); gs[m][g].draw(b)
        return b.bounds

    boxes = {g: (box(g, 0), box(g, 1)) for g in order}

    def rebuild(t, maps):
        """maps: [(name, {glyph: delta})] -> one VarStore, a map each"""
        sb = OnlineVarStoreBuilder(['wght'])
        sb.setSupports([{'wght': (0.0, 1.0, 1.0)}])
        idx = [(name, {g: sb.storeDeltas([int(round(d[g]))]) for g in order}) for name, d in maps]
        store = sb.finish()
        remap = store.optimize(use_NO_VARIATION_INDEX=False)
        t.VarStore = store
        for name, ix in idx:
            setattr(t, name, builder.buildVarIdxMap([remap[ix[g]] for g in order], order))

    if 'HVAR' in font:
        t = font['HVAR'].table
        da = _map_deltas(t, 'AdvWidthMap', order, True)
        lsb, rsb = {}, {}
        for g in order:
            b0, b1 = boxes[g]
            ok = b0 is not None and b1 is not None
            lsb[g] = math.floor(b1[0]) - math.floor(b0[0]) if ok else 0
            rsb[g] = da[g] - (b1[2] - b0[2]) if ok else 0
        rebuild(t, [('AdvWidthMap', da), ('LsbMap', lsb), ('RsbMap', rsb)])
    if 'VVAR' in font:
        t = font['VVAR'].table
        if t.VarStore.VarRegionList.Region:
            dv = _map_deltas(t, 'AdvHeightMap', order, True)
            do = _map_deltas(t, 'VOrgMap', order, False)
            tsb, bsb = {}, {}
            for g in order:
                b0, b1 = boxes[g]
                ok = b0 is not None and b1 is not None
                tsb[g] = do[g] - (b1[3] - b0[3]) if ok else 0
                bsb[g] = (b1[1] - b0[1]) - (do[g] - dv[g]) if ok else 0
            maps = [('AdvHeightMap', dv), ('TsbMap', tsb), ('BsbMap', bsb)]
            if t.VOrgMap is not None:
                maps.append(('VOrgMap', do))
            rebuild(t, maps)


def fix_lsb(font, bboxes):
    """hmtx left side bearings = xMin of the new outlines (floor, as in the source)."""
    hm = font['hmtx']
    for g, b in bboxes.items():
        if b is not None:
            adv, lsb = hm[g]
            n = int(math.floor(b[0]))
            if n != lsb:
                hm[g] = (adv, n)


def _subtables(lk):
    return procs.subtables(lk)


def _anchor_pairs(st):
    """(anchor, glyph it belongs to) of a mark attachment subtable (types 4-6)"""
    out = list(zip((m.MarkAnchor for m in st.MarkArray.MarkRecord), st.MarkCoverage.glyphs))
    if st.LookupType == 4:
        out += [(a, g) for b, g in zip(st.BaseArray.BaseRecord, st.BaseCoverage.glyphs) for a in b.BaseAnchor if a]
    elif st.LookupType == 6:
        out += [(a, g) for b, g in zip(st.Mark2Array.Mark2Record, st.Mark2Coverage.glyphs) for a in b.Mark2Anchor if a]
    else:
        out += [(a, g) for la, g in zip(st.LigatureArray.LigatureAttach, st.LigatureCoverage.glyphs)
                for cr in la.ComponentRecord for a in cr.LigatureAnchor if a]
    return out


class _AnchorDeltas:
    """new weight deltas for anchors of the variable font (one row per delta pair
    in a new VarData of the GDEF VarStore, on the region of the Heavy master)"""

    def __init__(self, font):
        self.store, self.region = _gpos_store(font)
        self.vd = None

    def device(self, delta):
        from fontTools.ttLib.tables import otTables as ot
        if self.vd is None:
            vd = ot.VarData()
            vd.VarRegionIndex = [self.region]; vd.VarRegionCount = 1
            vd.Item = []; vd.ItemCount = 0; vd.NumShorts = 0
            self.store.VarData.append(vd); self.store.VarDataCount = len(self.store.VarData)
            self.vd, self.outer = vd, len(self.store.VarData) - 1
        self.vd.Item.append([int(delta)]); self.vd.ItemCount = len(self.vd.Item)
        dev = ot.Device()
        dev.DeltaFormat = 0x8000
        dev.StartSize, dev.EndSize = self.outer, len(self.vd.Item) - 1
        return dev

    def finish(self):
        if self.vd is not None:
            self.vd.calculateNumShorts()


def _feature_lookups(font, tag):
    out = set()
    if 'GPOS' in font:
        for fr in font['GPOS'].table.FeatureList.FeatureRecord:
            if fr.FeatureTag == tag:
                out.update(fr.Feature.LookupListIndex)
    return out


def _single_pos(font, tag):
    """the SinglePos subtables of a GPOS feature"""
    lookups = font['GPOS'].table.LookupList.Lookup
    for i in sorted(_feature_lookups(font, tag)):
        for st in _subtables(lookups[i]):
            if st.LookupType == 1:
                yield st


def _vert_metrics(font):
    """f(glyph, master) -> (vertical advance, vertical origin y) at master 0
    (default) or 1 (the Heavy end of the variable font, through VVAR)"""
    vmtx, vorg = font['vmtx'], font['VORG']
    t = font['VVAR'].table if 'VVAR' in font else None
    gid = {g: i for i, g in enumerate(font.getGlyphOrder())} if t is not None else {}

    def delta(m, g, implicit):
        if m is None:
            if not implicit:
                return 0
            vi = gid[g]
        else:
            vi = m.mapping.get(g)
            if vi is None:
                return 0
        if (vi >> 16) >= len(t.VarStore.VarData):     # NO_VARIATION_INDEX after optimize()
            return 0
        vd = t.VarStore.VarData[vi >> 16]
        row = vd.Item[vi & 0xFFFF] if (vi & 0xFFFF) < len(vd.Item) else []
        return row[0] if row else 0

    def f(g, m):
        adv = vmtx[g][0]
        oy = vorg.VOriginRecords.get(g, vorg.defaultVertOriginY)
        if m and t is not None and t.VarStore.VarRegionList.Region:
            adv += delta(t.AdvHeightMap, g, True)
            oy += delta(t.VOrgMap, g, False)
        return adv, oy
    return f


def _gpos_store(font):
    """the GDEF VarStore and the column of the Heavy master's region in it"""
    gdef = font['GDEF'].table if 'GDEF' in font else None
    store = getattr(gdef, 'VarStore', None) if gdef is not None else None
    region = None
    if store is not None:
        for i, r in enumerate(store.VarRegionList.Region):
            if r.VarRegionAxis and abs(r.VarRegionAxis[0].PeakCoord - 1.0) < 1e-6:
                region = i
                break
    return store, region


def _value_at(v, attr, dev_attr, store, region, m):
    """a GPOS value at master m (0 = default, 1 = the Heavy end)"""
    x = getattr(v, attr, 0) or 0
    dev = getattr(v, dev_attr, None)
    if m and dev is not None and getattr(dev, 'DeltaFormat', None) == 0x8000 and store is not None:
        vd = store.VarData[dev.StartSize]
        if region in vd.VarRegionIndex:
            x += vd.Item[dev.EndSize][vd.VarRegionIndex.index(region)]
    return x


def _ink(gs, g):
    b = BoundsPen(gs); gs[g].draw(b)
    return b.bounds


def proportional_source(font, glyphsets, cats, p):
    """What the proportional forms (palt, vpal) of the widened glyphs (the
    ideographs, kana and hangul that inner-space expansion and face_width
    change) look like in the source, per master, taken before the outlines
    change: {'palt': [{glyph: (xMin, xMax)}], 'vpal': {glyph: [(space above the
    ink, space below it)]}}. palt() and vpal() fit the new outlines to them."""
    from . import categories
    if 'GPOS' not in font:
        return None
    hm = font['hmtx']
    face = lambda g: categories.face(cats.get(g), hm[g][0], p)
    out = {'palt': None, 'vpal': None}
    gl = {g for st in _single_pos(font, 'palt') for g in st.Coverage.glyphs if face(g)}
    if gl:
        out['palt'] = []
        for gs in glyphsets:
            ext = {}
            for g in gl:
                b = _ink(gs, g)
                if b:
                    ext[g] = (b[0], b[2])
            out['palt'].append(ext)
    if 'vmtx' in font and 'VORG' in font:
        vm = _vert_metrics(font)
        store, region = _gpos_store(font)
        gaps = {}
        for st in _single_pos(font, 'vpal'):
            vals = [st.Value] * len(st.Coverage.glyphs) if st.Format == 1 else st.Value
            for g, v in zip(st.Coverage.glyphs, vals):
                if g in gaps or not face(g):
                    continue
                per = []
                for m, gs in enumerate(glyphsets):
                    b = _ink(gs, g)
                    if not b:
                        break
                    vadv, oy = vm(g, m)
                    pla = _value_at(v, 'YPlacement', 'YPlaDevice', store, region, m)
                    adv = _value_at(v, 'YAdvance', 'YAdvDevice', store, region, m)
                    top = oy - b[3] - pla                  # above the ink, after vpal
                    per.append((top, vadv + adv - top - (b[3] - b[1])))
                else:
                    gaps[g] = per
        out['vpal'] = gaps or None
    return out


class _ValueDeltas:
    """add weight deltas to GPOS values of the variable font: a value's own
    VariationIndex row plus the change at the Heavy master, in a new row"""

    def __init__(self, font):
        self.store, self.region = _gpos_store(font)
        self.vds = {}

    def _vd(self, regions):
        from fontTools.ttLib.tables import otTables as ot
        key = tuple(regions)
        if key not in self.vds:
            vd = ot.VarData()
            vd.VarRegionIndex = list(regions); vd.VarRegionCount = len(regions)
            vd.Item = []; vd.ItemCount = 0; vd.NumShorts = 0
            self.store.VarData.append(vd); self.store.VarDataCount = len(self.store.VarData)
            self.vds[key] = (len(self.store.VarData) - 1, vd)
        return self.vds[key]

    def add(self, dev, extra):
        """-> the device for dev's deltas + extra at the Heavy master"""
        from fontTools.ttLib.tables import otTables as ot
        if not extra or self.region is None:
            return dev
        if dev is not None and getattr(dev, 'DeltaFormat', None) == 0x8000:
            src = self.store.VarData[dev.StartSize]
            regions, row = list(src.VarRegionIndex), list(src.Item[dev.EndSize])
        else:
            regions, row = [], []
        if self.region not in regions:
            regions.append(self.region); row.append(0)
        row[regions.index(self.region)] += int(extra)
        outer, vd = self._vd(regions)
        vd.Item.append(row); vd.ItemCount = len(vd.Item)
        new = ot.Device()
        new.DeltaFormat = 0x8000
        new.StartSize, new.EndSize = outer, len(vd.Item) - 1
        return new

    def finish(self):
        for _, vd in self.vds.values():
            vd.calculateNumShorts()


def palt(font, src_ext, variable=False):
    """Proportional widths (palt) keep the ink margins Source Han Serif designed:
    where inner-space expansion or face_width moved a glyph's left or right ink
    edge, its palt placement and advance move with it, so proportional kana are
    not set tighter than the source (る grows about 13 units a side in Regular).
    src_ext: proportional_source() of the source, per master."""
    if not src_ext or 'GPOS' not in font:
        return 0
    from copy import deepcopy
    locs = [{'wght': float(m)} for m in range(len(src_ext))] if variable else [None]
    gss = [font.getGlyphSet(location=l, normalized=True) if l else font.getGlyphSet() for l in locs]
    d = {}                                            # glyph -> [(dL, dR) per master]
    for g in src_ext[0]:
        per = []
        for gs, ext in zip(gss, src_ext):
            b = BoundsPen(gs); gs[g].draw(b)
            if not b.bounds or g not in ext:
                break
            per.append((int(round(ext[g][0] - b.bounds[0])), int(round(b.bounds[2] - ext[g][1]))))
        else:
            if any(per_m != (0, 0) for per_m in per):
                d[g] = per
    if not d:
        return 0
    vd = _ValueDeltas(font) if variable and len(src_ext) > 1 else None
    n = 0
    for st in _single_pos(font, 'palt'):
        glyphs = st.Coverage.glyphs
        if not any(g in d for g in glyphs):
            continue
        if st.Format == 1:                            # one shared value: one per glyph now
            st.Value = [deepcopy(st.Value) for _ in glyphs]
            st.Format = 2
            st.ValueCount = len(glyphs)
        fmt = st.ValueFormat | 0x1 | 0x4
        for g, v in zip(glyphs, st.Value):
            if g not in d:
                continue
            (l0, r0) = d[g][0]
            v.XPlacement = (getattr(v, 'XPlacement', 0) or 0) + l0
            v.XAdvance = (getattr(v, 'XAdvance', 0) or 0) + l0 + r0
            if vd is not None:
                (l1, r1) = d[g][-1]
                if l1 != l0:
                    v.XPlaDevice = vd.add(getattr(v, 'XPlaDevice', None), l1 - l0); fmt |= 0x10
                if l1 + r1 != l0 + r0:
                    v.XAdvDevice = vd.add(getattr(v, 'XAdvDevice', None), (l1 + r1) - (l0 + r0)); fmt |= 0x40
            n += 1
        st.ValueFormat = fmt
        for v in st.Value:                            # every record carries every field of the format
            for a, bit in (('XPlacement', 0x1), ('XAdvance', 0x4)):
                if fmt & bit and not hasattr(v, a):
                    setattr(v, a, 0)
            for a, bit in (('XPlaDevice', 0x10), ('XAdvDevice', 0x40)):
                if fmt & bit and not hasattr(v, a):
                    setattr(v, a, None)
    if vd is not None:
        vd.finish()
    return n


def vpal(font, src, p, variable=False):
    """Vertical proportional spacing (vpal) of the widened glyphs: the space it
    leaves above and below the ink is the source's, scaled like the vertical
    advance (x vertical_advance). Scaling the vpal values instead left proportional
    vertical kana looser than in the source (the advance shrinks to 0.85, the ink
    to about 0.8, the space hardly at all). src: proportional_source()['vpal']."""
    if not src or 'GPOS' not in font:
        return 0
    from copy import deepcopy
    s = p.vertical_advance
    masters = range(len(next(iter(src.values())))) if variable else [0]
    gss = [font.getGlyphSet(location={'wght': float(m)}, normalized=True) if variable else font.getGlyphSet()
           for m in masters]
    vm = _vert_metrics(font)
    new = {}                                          # glyph -> [(YPlacement, YAdvance) per master]
    for g, per in src.items():
        vals = []
        for m, gs in zip(masters, gss):
            b = _ink(gs, g)
            if not b:
                break
            vadv, oy = vm(g, m)
            top, bot = s * per[m][0], s * per[m][1]
            vals.append((int(round(oy - b[3] - top)), int(round(top + (b[3] - b[1]) + bot - vadv))))
        else:
            new[g] = vals
    vd = _ValueDeltas(font) if variable and len(masters) > 1 else None
    n = 0
    for st in _single_pos(font, 'vpal'):
        glyphs = st.Coverage.glyphs
        if not any(g in new for g in glyphs):
            continue
        if st.Format == 1:
            st.Value = [deepcopy(st.Value) for _ in glyphs]
            st.Format = 2
            st.ValueCount = len(glyphs)
        fmt = st.ValueFormat | 0x2 | 0x8
        for g, v in zip(glyphs, st.Value):
            if g not in new:
                continue
            (pla0, adv0) = new[g][0]
            v.YPlacement, v.YAdvance = pla0, adv0
            if vd is not None:
                (pla1, adv1) = new[g][-1]
                v.YPlaDevice = vd.add(None, pla1 - pla0) if pla1 != pla0 else None
                v.YAdvDevice = vd.add(None, adv1 - adv0) if adv1 != adv0 else None
                fmt |= (0x20 if v.YPlaDevice is not None else 0) | (0x80 if v.YAdvDevice is not None else 0)
            n += 1
        st.ValueFormat = fmt
        for v in st.Value:
            for a, bit in (('YPlacement', 0x2), ('YAdvance', 0x8)):
                if fmt & bit and not hasattr(v, a):
                    setattr(v, a, 0)
            for a, bit in (('YPlaDevice', 0x20), ('YAdvDevice', 0x80)):
                if fmt & bit and not hasattr(v, a):
                    setattr(v, a, None)
    if vd is not None:
        vd.finish()
    return n


def gpos(font, p, anchor_maps=None):
    """Vertical-only positioning (vkrn/vpal/vhal/valt, and GPOS 'vert', which moves
    combining marks such as U+3099 or U+20DD back onto the previous glyph by one
    vertical advance) follows the vertical advance; mark anchors follow the outlines.
    anchor_maps: [f(glyph, x, y) -> (x', y')] per master (one for a static font):
    the glyph's own squash, inner-space expansion, Latin narrowing and respacing
    shift (Source Han Serif attaches tone marks to bopomofo). Without it anchors
    only get the plain squash in y."""
    if 'GPOS' not in font:
        return
    table = font['GPOS'].table
    feats = {}
    for fr in table.FeatureList.FeatureRecord:
        feats.setdefault(fr.FeatureTag, set()).update(fr.Feature.LookupListIndex)
    vert = set().union(*(feats.get(t, set()) for t in ('vkrn', 'vpal', 'vhal', 'valt', 'vert', 'vrt2')))
    mark = feats.get('mark', set()) | feats.get('mkmk', set())
    vs = p.vertical_advance
    deltas = _DeltaScaler(font)
    anchor_deltas = _AnchorDeltas(font) if anchor_maps and len(anchor_maps) > 1 else None
    seen = set()

    def scale(vr):
        if vr is None:
            return
        for a in ('YPlacement', 'YAdvance'):
            if getattr(vr, a, None):
                setattr(vr, a, int(round(getattr(vr, a) * vs)))
        # the variable font's weight-dependent part of the same values
        deltas(getattr(vr, 'YPlaDevice', None), vs)
        deltas(getattr(vr, 'YAdvDevice', None), vs)

    for i, lk in enumerate(table.LookupList.Lookup):
        for st in _subtables(lk):
            if i in vert:
                if st.LookupType == 1:
                    for v in ([st.Value] if st.Format == 1 else st.Value):
                        scale(v)
                elif st.LookupType == 2:
                    if st.Format == 1:
                        for ps in st.PairSet:
                            for pv in ps.PairValueRecord:
                                scale(pv.Value1); scale(pv.Value2)
                    else:
                        for c1 in st.Class1Record:
                            for c2 in c1.Class2Record:
                                scale(c2.Value1); scale(c2.Value2)
            # mark attachment, also where 'vert' carries it (the vertical tone marks
            # of bopomofo): the anchors follow the outlines either way
            if (i in mark or i in vert) and st.LookupType in (4, 5, 6):
                for a, g in _anchor_pairs(st):
                    if id(a) in seen:
                        continue
                    seen.add(id(a))
                    has_dev = getattr(a, 'XDeviceTable', None) or getattr(a, 'YDeviceTable', None)
                    if not anchor_maps or has_dev:
                        a.YCoordinate = int(round(_lin(a.YCoordinate, p)))
                        deltas(getattr(a, 'YDeviceTable', None), p.squash)
                        continue
                    pts = [m(g, a.XCoordinate, a.YCoordinate) for m in anchor_maps]
                    x0, y0 = (int(round(v)) for v in pts[0])
                    a.XCoordinate, a.YCoordinate = x0, y0
                    if len(pts) > 1 and anchor_deltas.region is not None:
                        x1, y1 = (int(round(v)) for v in pts[-1])
                        if (x1, y1) != (x0, y0):
                            a.Format = 3
                            a.XDeviceTable = anchor_deltas.device(x1 - x0) if x1 != x0 else None
                            a.YDeviceTable = anchor_deltas.device(y1 - y0) if y1 != y0 else None
    deltas.finish()
    if anchor_deltas is not None:
        anchor_deltas.finish()


def base(font, p):
    """BASE: the horizontal axis's baselines follow the squash (the variable
    font's deltas too). On the vertical axis the coordinates are across the
    line, which is not squashed (icfb / icft / ideo stay), except where rotated
    Latin goes: its squashed height is centred as the original was (romn moves
    towards the middle of the em)."""
    if 'BASE' not in font:
        return
    t = font['BASE'].table
    store = getattr(t, 'VarStore', None)                 # BASE 1.1: its own deltas
    deltas = _DeltaScaler(font, store) if store is not None else None
    mid = p.cjk_widths[0] / 2.0
    for axis, horiz in ((t.HorizAxis, True), (getattr(t, 'VertAxis', None), False)):
        if axis is None or axis.BaseScriptList is None:
            continue
        tags = axis.BaseTagList.BaselineTag if axis.BaseTagList else []
        for rec in axis.BaseScriptList.BaseScriptRecord:
            bv = rec.BaseScript.BaseValues
            if bv is None:
                continue
            for tag, coord in zip(tags, bv.BaseCoord):
                if horiz:
                    coord.Coordinate = int(round(_lin(coord.Coordinate, p)))
                elif tag == 'romn':
                    coord.Coordinate = int(round(mid + p.squash * (coord.Coordinate - mid)))
                else:
                    continue
                if deltas is not None:
                    deltas(getattr(coord, 'DeviceTable', None), p.squash)
    if deltas is not None:
        deltas.finish()


def line_metrics(font, p):
    k = p.line_metrics
    if k == 1.0:
        return
    os2, hhea, post = font['OS/2'], font['hhea'], font['post']
    sc = lambda v: int(round(v * k))
    for a in ('sTypoAscender', 'sTypoDescender', 'sTypoLineGap', 'usWinAscent', 'usWinDescent',
              'sxHeight', 'sCapHeight', 'ySubscriptYSize', 'ySubscriptYOffset',
              'ySuperscriptYSize', 'ySuperscriptYOffset', 'yStrikeoutPosition'):
        setattr(os2, a, sc(getattr(os2, a)))
    for a in ('ascent', 'descent', 'lineGap'):
        setattr(hhea, a, sc(getattr(hhea, a)))
    post.underlinePosition = sc(post.underlinePosition)
    if 'CFF ' in font:
        # the CFF's own copy: the line's centre (post has its top), as the source keeps them
        td = font['CFF '].cff.topDictIndex[0]
        td.UnderlinePosition = post.underlinePosition - int(round(post.underlineThickness / 2))


def cap_x_heights(font, glyphset):
    """OS/2 sCapHeight and sxHeight from this font's own H and x (Source Han Serif
    keeps one value for every weight: 729 / 514, where Heavy's H and x are 747 /
    546 high); the variable font takes its default master's."""
    cm = font.getBestCmap()
    for attr, ch in (('sCapHeight', 'H'), ('sxHeight', 'x')):
        g = cm.get(ord(ch))
        if g is None:
            continue
        b = BoundsPen(glyphset); glyphset[g].draw(b)
        if b.bounds:
            setattr(font['OS/2'], attr, int(round(b.bounds[3])))


RIBBI = ('Regular', 'Bold')


def names(font, p, style=None, variable=False, region='SC'):
    """Rename (SIL OFL: the Reserved Font Name 'Source' may not be kept) to
    "<family> <region>", plus the localised family in the region's language.
    Copyright (0) and licence (13, 14) records are kept as they are."""
    nm = font['name']
    keep_ids = {0, 13, 14}
    if variable:
        keep_ids |= {i for i in range(256, 32768)}          # fvar / STAT names
    # 保留设计师（9、12）作为署名；去掉厂商（8、11）和 Adobe 的厂商代码，
    # 修改版不应看起来像 Adobe 出品
    nm.names = [r for r in nm.names if r.nameID in keep_ids or r.nameID in (9, 12)]
    font['OS/2'].achVendID = 'NONE'
    vf = ' VF' if variable else ''
    family = f'{p.family} {region}{vf}'
    ps_family = p.ps_name + region + ('VF' if variable else '')
    style = style or ('ExtraLight' if variable else 'Regular')
    # nameID 2 may only be Regular / Italic / Bold / Bold Italic; other styles,
    # including the variable font's default (ExtraLight), go into nameID 1
    if style in RIBBI:
        legacy_family, legacy_style = family, style
    else:
        legacy_family, legacy_style = f'{family} {style}', 'Regular'
    full = f'{family} {style}' if style != 'Regular' or variable else family
    rec = {1: legacy_family, 2: legacy_style, 3: f'{p.version};{ps_family}-{style}',
           4: full, 5: f'Version {p.version}; flattened ({p.squash:.0%}) from Source Han Serif',
           6: f'{ps_family}-{style}', 16: family, 17: style}
    if variable:
        rec[25] = ps_family
    for nid, s in rec.items():
        nm.setName(s, nid, 3, 1, 0x409)
    if variable and 'fvar' in font:
        # 命名实例的 PostScript 名也要换掉，否则会留着源字体或旧版本的名字
        for inst in font['fvar'].instances:
            if inst.postscriptNameID not in (None, 0xFFFF):
                sub = nm.getDebugName(inst.subfamilyNameID) or ''
                nm.removeNames(nameID=inst.postscriptNameID)
                nm.setName(f'{ps_family}-{sub.replace(" ", "")}', inst.postscriptNameID, 3, 1, 0x409)
    local = p.local_names.get(region)
    if local:
        loc_family = f'{local} {region}{vf}'
        # all five family/style records in the local language too, so menus that
        # read the localised names group the weights under one family
        for nid, s in ((1, legacy_family.replace(family, loc_family)), (2, legacy_style),
                       (4, full.replace(family, loc_family)), (16, loc_family), (17, style)):
            nm.setName(s, nid, 3, 1, regions.LANGUAGE[region])
    if 'CFF ' in font:
        cff = font['CFF '].cff
        cff.fontNames = [f'{ps_family}-{style}']
        td = cff.topDictIndex[0]
        if hasattr(td, 'FullName'):
            td.FullName = full
        if hasattr(td, 'FamilyName'):
            td.FamilyName = family
        if hasattr(td, 'CIDFontName'):
            td.CIDFontName = f'{ps_family}-{style}'
        if hasattr(td, 'CIDFontVersion'):
            td.CIDFontVersion = float(p.version)
    # the CID font's sub-fonts (FDArray) are named after the source too, e.g.
    # SourceHanSerif-Regular-Ideographs: same treatment as the font name
    cff_tag = 'CFF ' if 'CFF ' in font else 'CFF2' if 'CFF2' in font else None
    if cff_tag:
        td = font[cff_tag].cff.topDictIndex[0]
        for fd in getattr(td, 'FDArray', None) or []:
            name = getattr(fd, 'FontName', None)
            if name:
                fd.FontName = f'{ps_family}-{style}-{name.rsplit("-", 1)[-1]}'
    font['head'].fontRevision = float(p.version)


def apply_bboxes(font, bboxes):
    """Populate CFF.FontBBox, head, hhea, and vhea from precomputed per-glyph
    BoundsPen rects ({glyphName: (xMin, yMin, xMax, yMax) or None}) so
    font.save() can run with recalcBBoxes=False instead of decompiling and
    solving Bezier bounds for all 65,535 glyphs three times single-threaded."""
    is_cff2 = 'CFF2' in font
    td = font['CFF2' if is_cff2 else 'CFF '].cff.topDictIndex[0]
    css = td.CharStrings
    order = font.getGlyphOrder()

    font_bbox = None
    bounds_w = {}
    bounds_h = {}
    for g in order:
        if g in bboxes:
            b = bboxes[g]
        else:
            b = css[g].calcBounds(css)
        if b is None:
            continue
        font_bbox = b if font_bbox is None else unionRect(font_bbox, b)
        bounds_w[g] = int(math.ceil(b[2]) - math.floor(b[0]))
        bounds_h[g] = int(math.ceil(b[3]) - math.floor(b[1]))

    if not is_cff2:
        td.FontBBox = list(intRect(font_bbox)) if font_bbox is not None else td.defaults['FontBBox'][:]
    if font_bbox is not None:
        head = font['head']
        head.xMin, head.yMin, head.xMax, head.yMax = intRect(font_bbox)

    if 'hhea' in font and 'hmtx' in font:
        hhea, hm = font['hhea'], font['hmtx']
        hhea.advanceWidthMax = max(adv for adv, _ in hm.metrics.values())
        if bounds_w:
            min_lsb = float('inf')
            min_rsb = float('inf')
            max_ext = -float('inf')
            for g, bw in bounds_w.items():
                adv, lsb = hm[g]
                rsb = adv - lsb - bw
                ext = lsb + bw
                if lsb < min_lsb: min_lsb = lsb
                if rsb < min_rsb: min_rsb = rsb
                if ext > max_ext: max_ext = ext
            hhea.minLeftSideBearing = min_lsb
            hhea.minRightSideBearing = min_rsb
            hhea.xMaxExtent = max_ext
        else:
            hhea.minLeftSideBearing = 0
            hhea.minRightSideBearing = 0
            hhea.xMaxExtent = 0

    if 'vhea' in font and 'vmtx' in font:
        vhea, vm = font['vhea'], font['vmtx']
        vhea.advanceHeightMax = max(adv for adv, _ in vm.metrics.values())
        if bounds_h:
            min_tsb = float('inf')
            min_bsb = float('inf')
            max_ext = -float('inf')
            for g, bh in bounds_h.items():
                adv, tsb = vm[g]
                bsb = adv - tsb - bh
                ext = tsb + bh
                if tsb < min_tsb: min_tsb = tsb
                if bsb < min_bsb: min_bsb = bsb
                if ext > max_ext: max_ext = ext
            vhea.minTopSideBearing = min_tsb
            vhea.minBottomSideBearing = min_bsb
            vhea.yMaxExtent = max_ext
        else:
            vhea.minTopSideBearing = 0
            vhea.minBottomSideBearing = 0
            vhea.yMaxExtent = 0

    font.recalcBBoxes = False


def apply_all(font, glyphset, p, style=None, variable=False, region='SC', max_ys=None, bboxes=None,
              anchor_maps=None, prop_src=None):
    vertical_metrics(font, glyphset, p, max_ys=max_ys, bboxes=bboxes)
    if variable:
        vvar(font, p)
    gpos(font, p, anchor_maps)
    palt(font, (prop_src or {}).get('palt'), variable)
    vpal(font, (prop_src or {}).get('vpal'), p, variable)
    if getattr(p, 'chws', True):
        chws.apply(font)
    base(font, p)
    line_metrics(font, p)
    cap_x_heights(font, glyphset)
    names(font, p, style, variable, region)
    font['OS/2'].recalcAvgCharWidth(font)       # the Latin advances changed
    if bboxes is not None:
        fix_lsb(font, bboxes)
        apply_bboxes(font, bboxes)
