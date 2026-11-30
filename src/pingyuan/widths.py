"""Partial width compensation for strokes that are not straight stems.

The squash keeps the thickness of detected horizontal/vertical stems, but a
diagonal or curved stroke (撇, 捺, 点, kana curves …) is squashed with everything
else: at 45° its width drops to ~0.88, a flat curve to ~0.8. Restoring the full
width would eat the counters, so the edges are only pushed out a little:

    extra width = k(t) · |n_y| · current width,  k = `curve_compensation`
                  (15% at ExtraLight, 0 at Heavy; `latin_`, `kana_`, `hangul_`
                  variants for those glyphs), n_y = how horizontal the
                  stroke is (1 for a flat stroke, 0 for a vertical one),
    and never wider than the original width times the stem thickening.

Width is measured by casting a ray from an edge point along the inward normal
(ink is on the left in CFF) to the first edge running the opposite way, the other
side of the stroke. A pair is kept only if it is mutual: the ray cast back from
the other side lands next to the starting point. That rejects junctions, where a
ray crosses into another stroke. Samples are taken at u = 0, 1/3, 2/3, 1 of every
segment; at a corner each side gets its own sample and the corner moves to where
the two pushed-out edges meet (a miter), so corners stay sharp and do not notch.
Control points take the displacement of the nearest sample (bounded, smooth),
then smooth joints are made smooth again.
"""
import math
from itertools import chain
import numpy as np
from .outline import lsum

SAMPLES = 16
US = (0.0, 1 / 3, 2 / 3, 1.0)

# Precomputed Bernstein basis matrix for SAMPLES+1 uniform samples along a cubic
_U_GRID = np.linspace(0.0, 1.0, SAMPLES + 1)
_V_GRID = 1.0 - _U_GRID
_BERN = np.column_stack((
    _V_GRID * _V_GRID * _V_GRID,
    3.0 * _V_GRID * _V_GRID * _U_GRID,
    3.0 * _V_GRID * _U_GRID * _U_GRID,
    _U_GRID * _U_GRID * _U_GRID,
))  # shape (17, 4)
_U0_CUBIC = np.arange(SAMPLES, dtype=np.float64) / SAMPLES


def segments(cs):
    segs, prv, nxt, base = [], [], [], 0
    for c in cs:
        first = base
        idx = base + 1
        prev = base
        own = []
        for _, pts in c[1:]:
            ids = list(range(idx, idx + len(pts)))
            own.append((prev, ids))
            idx += len(pts)
            prev = ids[-1]
        if prev != first:
            own.append((prev, [first]))
        n0 = len(segs)
        for j, s in enumerate(own):
            segs.append(s)
            prv.append(n0 + (j - 1) % len(own))
            nxt.append(n0 + (j + 1) % len(own))
        base = idx
    return segs, prv, nxt


def _eval(P, seg, u):
    start, ids = seg
    p0 = P[start]
    if len(ids) == 1:
        p1 = P[ids[0]]
        return (p0[0] + (p1[0] - p0[0]) * u, p0[1] + (p1[1] - p0[1]) * u)
    a, b, c = P[ids[0]], P[ids[1]], P[ids[2]]
    v = 1 - u
    v3 = v * v * v
    u3 = u * u * u
    c1, c2 = 3 * v * v * u, 3 * v * u * u
    return (v3 * p0[0] + c1 * a[0] + c2 * b[0] + u3 * c[0],
            v3 * p0[1] + c1 * a[1] + c2 * b[1] + u3 * c[1])


def _unit(dx, dy):
    L = math.hypot(dx, dy)
    return (dx / L, dy / L) if L > 1e-9 else None


def _tangent(P, seg, u):
    start, ids = seg
    p0 = P[start]
    if len(ids) == 1:
        d0, d1 = P[ids[0]][0] - p0[0], P[ids[0]][1] - p0[1]
    else:
        a, b, c = P[ids[0]], P[ids[1]], P[ids[2]]
        v = 1.0 - u
        c0, c1, c2 = 3.0 * v * v, 6.0 * v * u, 3.0 * u * u
        d0 = c0 * (a[0] - p0[0]) + c1 * (b[0] - a[0]) + c2 * (c[0] - b[0])
        d1 = c0 * (a[1] - p0[1]) + c1 * (b[1] - a[1]) + c2 * (c[1] - b[1])
        if math.hypot(d0, d1) < 1e-6:
            d0, d1 = c[0] - p0[0], c[1] - p0[1]
    L = math.hypot(d0, d1)
    return (d0 / L, d1 / L) if L > 1e-9 else None


def _eval_tangent(P, seg, u):
    """(_eval(P, seg, u), _tangent(P, seg, u)) in one call, with the same
    floating-point operations as the two functions."""
    start, ids = seg
    p0 = P[start]
    if len(ids) == 1:
        p1 = P[ids[0]]
        d0, d1 = p1[0] - p0[0], p1[1] - p0[1]
        X = (p0[0] + d0 * u, p0[1] + d1 * u)
    else:
        a, b, c = P[ids[0]], P[ids[1]], P[ids[2]]
        v = 1 - u
        v3 = v * v * v
        u3 = u * u * u
        c1, c2 = 3 * v * v * u, 3 * v * u * u
        X = (v3 * p0[0] + c1 * a[0] + c2 * b[0] + u3 * c[0],
             v3 * p0[1] + c1 * a[1] + c2 * b[1] + u3 * c[1])
        v = 1.0 - u
        c0, c1, c2 = 3.0 * v * v, 6.0 * v * u, 3.0 * u * u
        d0 = c0 * (a[0] - p0[0]) + c1 * (b[0] - a[0]) + c2 * (c[0] - b[0])
        d1 = c0 * (a[1] - p0[1]) + c1 * (b[1] - a[1]) + c2 * (c[1] - b[1])
        if math.hypot(d0, d1) < 1e-6:
            d0, d1 = c[0] - p0[0], c[1] - p0[1]
    L = math.hypot(d0, d1)
    return X, ((d0 / L, d1 / L) if L > 1e-9 else None)


# edges of a cubic's polyline grouped into boxes of _UNIT consecutive edges for the
# ray prefilter (SAMPLES must be a multiple of _UNIT)
_UNIT = 4
_UNIT_IDX = np.arange(SAMPLES // _UNIT)[:, None] * _UNIT + np.arange(_UNIT + 1)   # (4, 5)
_EDGE_IDX = np.arange(SAMPLES)
_UNIT_STEP = np.arange(SAMPLES // _UNIT)
# prefilter slack (font units): the exact tests decide, the prefilter only has to
# keep every edge the ray can cross
_MARGIN = 1e-3
_NA = object()      # not computed yet


class _Caster:
    """Batched ray casting against the polyline of all segments (numpy)."""

    def __init__(self, P, segs):
        n = len(P)
        PA_ = np.fromiter(chain.from_iterable(P), np.float64, 2 * n).reshape(n, 2)
        ci, cpts, li, lpts = [], [], [], []
        for si, (start, ids) in enumerate(segs):
            if len(ids) == 3:
                ci.append(si); cpts.append((start, ids[0], ids[1], ids[2]))
            else:
                li.append(si); lpts.append((start, ids[0]))
        is_c = np.zeros(len(segs), dtype=np.bool_)
        is_c[ci] = True
        n_edges = np.where(is_c, SAMPLES, 1)
        first = np.cumsum(n_edges) - n_edges            # first edge of every segment
        n_units = np.where(is_c, SAMPLES // _UNIT, 1)
        ufirst = np.cumsum(n_units) - n_units           # first box of every segment
        total = int(first[-1] + n_edges[-1])
        n_u = int(ufirst[-1] + n_units[-1])
        A = np.empty((total, 2), dtype=np.float64)
        B = np.empty((total, 2), dtype=np.float64)
        owner = np.repeat(np.arange(len(segs), dtype=np.int32), n_edges)
        u0 = np.zeros(total, dtype=np.float64)
        du = np.ones(total, dtype=np.float64)
        ue0 = np.empty(n_u, dtype=np.intp)              # boxes, in edge order
        ucnt = np.empty(n_u, dtype=np.intp)
        lo = np.empty((n_u, 2), dtype=np.float64)
        hi = np.empty((n_u, 2), dtype=np.float64)
        if ci:
            cp = PA_[np.array(cpts)]                     # (Nc, 4, 2)
            # Bernstein sum written out: fixed order of IEEE operations on every CPU
            # (einsum's accumulation order depends on the SIMD code numpy picks)
            poly = (_BERN[None, :, 0, None] * cp[:, None, 0] + _BERN[None, :, 1, None] * cp[:, None, 1]
                    + _BERN[None, :, 2, None] * cp[:, None, 2] + _BERN[None, :, 3, None] * cp[:, None, 3])
            f = first[ci]
            pos = (f[:, None] + _EDGE_IDX).ravel()
            A[pos] = poly[:, :-1].reshape(-1, 2)
            B[pos] = poly[:, 1:].reshape(-1, 2)
            u0[pos] = np.tile(_U0_CUBIC, len(ci))
            du[pos] = 1.0 / SAMPLES
            sub = poly[:, _UNIT_IDX]                     # (Nc, 4, 5, 2)
            upos = (ufirst[ci][:, None] + _UNIT_STEP).ravel()
            ue0[upos] = (f[:, None] + _UNIT_STEP * _UNIT).ravel()
            ucnt[upos] = _UNIT
            lo[upos] = sub.min(axis=2).reshape(-1, 2)
            hi[upos] = sub.max(axis=2).reshape(-1, 2)
        if li:
            lp = np.array(lpts)
            pos = first[li]
            a_, b_ = PA_[lp[:, 0]], PA_[lp[:, 1]]
            A[pos] = a_
            B[pos] = b_
            upos = ufirst[li]
            ue0[upos] = pos
            ucnt[upos] = 1
            lo[upos] = np.minimum(a_, b_)
            hi[upos] = np.maximum(a_, b_)
        E = B - A
        L = np.sqrt(E[:, 0] * E[:, 0] + E[:, 1] * E[:, 1])   # not np.hypot: libm differs by platform
        L[L == 0.0] = 1e-9
        self.Ax = A[:, 0]
        self.Ay = A[:, 1]
        self.Ex = E[:, 0]
        self.Ey = E[:, 1]
        self.Eu = E / L[:, None]
        self.owner = owner
        self.u0 = u0
        self.du = du
        self.ue0 = ue0
        self.ucnt = ucnt
        self.UC = np.ascontiguousarray(((lo + hi) * 0.5).T)    # (2, U) box centres
        self.UH = np.ascontiguousarray(((hi - lo) * 0.5).T)    # (2, U) half extents

    def cast_batch(self, Xs, Ts, chunk=1024):
        """Cast M rays at once. For each ray (X, t), returns
        (distance, segment, u, hit point) or None: the nearest crossing of the ray
        from X + n/2 along the inward normal n = (-t_y, t_x) with an edge running
        against t (cos <= -0.7)."""
        m = len(Xs)
        if m == 0:
            return []
        X_arr = np.fromiter(chain.from_iterable(Xs), np.float64, 2 * m).reshape(m, 2)
        T_arr = np.fromiter(chain.from_iterable(Ts), np.float64, 2 * m).reshape(m, 2)
        results = [None] * m
        Ax, Ay, Ex, Ey = self.Ax, self.Ay, self.Ex, self.Ey
        Eu, owner, u0, du = self.Eu, self.owner, self.u0, self.du
        UC, UH, ue0, ucnt = self.UC, self.UH, self.ue0, self.ucnt
        U = UC.shape[1]

        for start in range(0, m, chunk):
            end = min(start + chunk, m)
            Xc = X_arr[start:end]
            Tc = T_arr[start:end]
            Nx = -Tc[:, 1]
            Ny = Tc[:, 0]
            Ox = Xc[:, 0] + Nx * 0.5
            Oy = Xc[:, 1] + Ny * 0.5
            # Prefilter on boxes of a few edges: keep a box if the ray's line passes
            # through it (|t . (c - o)| <= |t| . h), then filter surviving (~5%) pairs
            # to the forward half-ray (n . (c - o) + |n| . h >= 0) in 1D instead of
            # two more full (M, 2) @ (2, U) matrix multiplications.
            aT = np.abs(Tc)
            d = Tc @ UC
            d -= (Ox * Tc[:, 0] + Oy * Tc[:, 1])[:, None]
            np.abs(d, out=d)
            d -= aT @ UH
            flat = np.flatnonzero(d <= _MARGIN)
            if flat.size == 0:
                continue
            ri, ui = np.divmod(flat, U)
            uc_x, uc_y = UC[0, ui], UC[1, ui]
            uh_x, uh_y = UH[0, ui], UH[1, ui]
            fwd_ok = ((Nx[ri] * (uc_x - Ox[ri]) + Ny[ri] * (uc_y - Oy[ri])
                       + aT[ri, 1] * uh_x + aT[ri, 0] * uh_y) >= -_MARGIN)
            ri, ui = ri[fwd_ok], ui[fwd_ok]
            if ri.size == 0:
                continue
            # expand the boxes into their edges, in (ray, edge) order
            cnt = ucnt[ui]
            csum = np.cumsum(cnt)
            ri = np.repeat(ri, cnt)
            ej = np.arange(csum[-1]) + np.repeat(ue0[ui] - (csum - cnt), cnt)
            # Exact intersection formulas on the surviving pairs
            nxi, nyi = Nx[ri], Ny[ri]
            exj, eyj = Ex[ej], Ey[ej]
            den_h = nxi * eyj - nyi * exj
            ok = np.abs(den_h) > 1e-9
            if not ok.all():
                ri, ej = ri[ok], ej[ok]
                if ri.size == 0:
                    continue
                nxi, nyi = nxi[ok], nyi[ok]
                exj, eyj = exj[ok], eyj[ok]
                den_h = den_h[ok]
            dAx = Ax[ej] - Ox[ri]
            dAy = Ay[ej] - Oy[ri]
            s_h = (dAx * eyj - dAy * exj) / den_h
            r_h = (dAx * nyi - dAy * nxi) / den_h
            valid = (s_h > 0.0) & (r_h >= 0.0) & (r_h <= 1.0)
            if not valid.any():
                continue
            ri = ri[valid]
            ej = ej[valid]
            s_h = s_h[valid]
            r_h = r_h[valid]

            # Vectorized grouped argmin per ray (ri is already non-decreasing)
            if ri.size == 1:
                best_k = np.array([0], dtype=np.intp)
            else:
                change = np.empty(ri.size, dtype=np.bool_)
                change[0] = True
                change[1:] = ri[1:] != ri[:-1]
                starts = np.flatnonzero(change)
                min_s = np.minimum.reduceat(s_h, starts)
                group_ids = np.cumsum(change) - 1
                best_k = np.flatnonzero(s_h == min_s[group_ids])
                if best_k.size != starts.size:
                    # Exact float tie within a ray: keep first occurrence (matching np.argmin)
                    bri = ri[best_k]
                    first = np.empty(bri.size, dtype=np.bool_)
                    first[0] = True
                    first[1:] = bri[1:] != bri[:-1]
                    best_k = best_k[first]

            win_ri = ri[best_k]
            win_ej = ej[best_k]
            win_s = s_h[best_k]
            win_r = r_h[best_k]
            dot = Eu[win_ej, 0] * Tc[win_ri, 0] + Eu[win_ej, 1] * Tc[win_ri, 1]
            keep = dot <= -0.7
            if not keep.any():
                continue
            win_ri = win_ri[keep]
            win_ej = win_ej[keep]
            win_s = win_s[keep]
            win_r = win_r[keep]
            hx = (Ox[win_ri] + Nx[win_ri] * win_s).tolist()
            hy = (Oy[win_ri] + Ny[win_ri] * win_s).tolist()
            dists = (win_s + 0.5).tolist()
            owners = owner[win_ej].tolist()
            us = (u0[win_ej] + win_r * du[win_ej]).tolist()
            for idx_r, dist, ow, uv, px, py in zip(win_ri.tolist(), dists, owners, us, hx, hy):
                results[start + idx_r] = (dist, ow, uv, (px, py))
        return results


def plan(cs, P, skip, max_d, min_d=4.0, smooth_deg=25.0, mutual_tol=0.25):
    """-> (segs, samples); sample = (seg, ki, side, opposite seg, opposite u).
    side: None for a smooth point, 'in'/'out' for the two sides of a corner."""
    segs, prv, nxt = segments(cs)
    if not segs:
        return segs, []
    cos_smooth = math.cos(math.radians(smooth_deg))

    # 1. Collect all forward ray candidates for the glyph
    cands = []   # (si, ki, side)
    fwd_X = []
    fwd_T = []
    # end tangents and "longer than 0.5" of each segment, computed once on demand
    # (each is needed from both sides of a joint)
    nseg = len(segs)
    tan_end = ([_NA] * nseg, None, None, [_NA] * nseg)    # by ki: u = 0 / u = 1
    longer = [None] * nseg
    for si, seg in enumerate(segs):
        start, ids = seg
        end_idx = ids[-1]
        is_line = len(ids) == 1
        for ki, u in enumerate(US):
            if ki == 0 or ki == 3:
                k = start if ki == 0 else end_idx
                if k in skip:
                    continue
                memo = tan_end[ki]
                ta = memo[si]
                if ta is _NA:
                    ta = memo[si] = _tangent(P, seg, u)
                memo = tan_end[3 - ki]
                step = prv if ki == 0 else nxt
                tb, j = None, si
                for _ in range(3):                       # skip zero-length segments
                    j = step[j]
                    tb = memo[j]
                    if tb is _NA:
                        tb = memo[j] = _tangent(P, segs[j], 1.0 if ki == 0 else 0.0)
                    if tb is not None:
                        lg = longer[j]
                        if lg is None:
                            sj = segs[j]
                            lg = longer[j] = math.dist(P[sj[0]], P[sj[1][-1]]) > 0.5
                        if lg:
                            break
                if ta is None or tb is None:
                    continue
                if ta[0] * tb[0] + ta[1] * tb[1] >= cos_smooth:
                    if ki == 3:
                        continue                     # smooth point: sampled once, as ki 0 of the next
                    t = _unit(ta[0] + tb[0], ta[1] + tb[1]) or ta
                    side = None
                else:
                    t = ta
                    side = 'out' if ki == 0 else 'in'
                cands.append((si, ki, side))
                fwd_X.append(P[k])
                fwd_T.append(t)
            else:
                if is_line and start in skip and end_idx in skip:
                    continue
                X, t = _eval_tangent(P, seg, u)
                if t is not None:
                    cands.append((si, ki, None))
                    fwd_X.append(X)
                    fwd_T.append(t)

    if not cands:
        return segs, []

    caster = _Caster(P, segs)

    # 2. Batch-cast all forward rays
    fwd_hits = caster.cast_batch(fwd_X, fwd_T)

    # 3. Collect reverse rays for hits within [min_d, max_d]
    back_meta = []   # (si, ki, side, oj, ou, d, X)
    back_X = []
    back_T = []
    for idx, h in enumerate(fwd_hits):
        if h is None:
            continue
        d, oj, ou, _ = h
        if not min_d <= d <= max_d:
            continue
        X2, t2 = _eval_tangent(P, segs[oj], ou)
        if t2 is None:
            continue
        si, ki, side = cands[idx]
        back_meta.append((si, ki, side, oj, ou, d, fwd_X[idx]))
        back_X.append(X2)
        back_T.append(t2)

    if not back_meta:
        return segs, []

    # 4. Batch-cast all reverse rays for mutual verification
    back_hits = caster.cast_batch(back_X, back_T)
    out = []
    for (si, ki, side, oj, ou, d, X), back in zip(back_meta, back_hits):
        if back is None or math.dist(back[3], X) > mutual_tol * d + 2.0:
            continue                                 # not mutual: a junction
        if d > _ASPECT * _extent(P, segs, si, ki, side, prv, nxt):
            continue                                 # across a short edge: not a stroke's width
        out.append((si, ki, side, oj, ou))
    return segs, out


# A stroke runs along the edge a width is measured from, so that edge (with its
# smooth neighbours) is longer than the stroke is wide. Where the "width" is many
# times the edge, the ray went lengthwise through something short: the 207-unit
# height of the 56-unit-wide vertical serif under E's arm in Heavy, a stroke end.
_ASPECT = 2.0


def _chord(P, seg):
    return math.dist(P[seg[0]], P[seg[1][-1]])


def _extent(P, segs, si, ki, side, prv, nxt):
    n = _chord(P, segs[si])
    if side is None and ki in (0, 3):                # a smooth joint: both segments count
        n += _chord(P, segs[prv[si] if ki == 0 else nxt[si]])
    return n


def apply(P, Q, segs, samples, info, p, t, k, ranges=None):
    """Corrected copy of Q (the mapped P) at weight position t; k: compensation
    (`curve_compensation` or its variant for the glyph, at t). ranges: the contours' flat-index ranges;
    no contour then grows past its own top or bottom (r's ear, the top of o:
    the overshoot on the x height / baseline stays where the mapping put it, the
    stroke thickens inwards only).

    In stages, each with its own inputs and outputs:
      _sample_offsets  each sample's outward offset (and what a smooth joint takes
                       over from a side that cannot move out)
      _joint_offsets   on-curve points: their own sample, a miter of two, a slide
                       along an unmeasured edge, or the nearest samples'
      _coincident, _slide_tips   points that must move together
      _hold_axis_lines, _limit_turn   straight edges keep their direction
      _handle_offsets  control points
      _move            apply, restore smoothness, keep the contours' extremes"""
    if not samples or (k <= 0 and info.get('sx', 1.0) >= 1.0):
        return Q
    disp, extra = _sample_offsets(P, Q, segs, samples, info, p, t, k, ranges)
    by_end = {ids[-1]: si for si, (_, ids) in enumerate(segs)}
    by_start = {start: si for si, (start, _) in enumerate(segs)}
    moved, ends = _joint_offsets(P, Q, segs, disp, by_start, by_end)
    _coincident(P, segs, moved, ends)
    _slide_tips(P, Q, segs, disp, moved, by_start, by_end, p.at('max_stem', t))
    _hold_axis_lines(P, segs, moved)
    _limit_turn(P, segs, moved)
    _handle_offsets(segs, disp, moved, ends, extra)
    return _move(P, Q, segs, moved, ranges)


def _sample_offsets(P, Q, segs, samples, info, p, t, k, ranges):
    """{(segment, sample index, side): outward offset}, and {smooth joint: the part
    of its offset it takes over from the other side of the stroke}"""
    wy, wx, th = info['wy'], info['wx'], info['th']
    # narrowed Latin: the horizontal scale thins upright curves (the bowls of O, D,
    # B) as the squash thins flat ones; vertical stems keep their width in the
    # mapping, so their curved neighbours get the same width back here
    kx = 1.0 / info['sx'] - 1.0 if info.get('sx', 1.0) < 1.0 else 0.0
    max_stem_t = p.at('max_stem', t)
    # each contour's top and bottom (ranges): no point ends up past them, so the
    # side of a stroke on a contour's extreme cannot move out; the other side then
    # moves by what that one loses (the top of O thickens inwards by the whole amount)
    ext = {}
    for ra, rb in ranges or ():
        if rb > ra:
            ys = [Q[i][1] for i in range(ra, rb)]
            e = (min(ys), max(ys))
            for i in range(ra, rb):
                ext[i] = e
    disp = {}
    extra = {}      # smooth joint -> what it takes over from the other side: its handles too
    for si, ki, side, oj, ou in samples:
        seg = segs[si]
        u = US[ki]
        X, tp = _eval_tangent(P, seg, u)
        X2, tq = _eval_tangent(Q, seg, u)
        O, O2 = _eval(P, segs[oj], ou), _eval(Q, segs[oj], ou)
        w0, w2 = math.dist(X, O), math.dist(X2, O2)
        if tq is None or tp is None or w2 < 1e-6:
            continue
        ny = abs(tp[0])                              # 1 for a flat stroke, 0 for a vertical one
        # bulbous places (hook ends, dots) measure wide: count at most a stem's width
        grow = k * ny * min(w2, max_stem_t)
        if kx:
            grow += kx * abs(tp[1]) * min(w2, max_stem_t)
        a = 0.5 * min(grow, max(0.0, w0 * th - w2))
        e, eo = ext.get(segs[oj][0]), ext.get(seg[0])
        a0 = a
        if e is not None and eo is not None and a > 0.0 and side is None and ki in (0, 3):
            # room before the contour's extreme of the opposite side and of this
            # one, each moving away from the other (vertically, fv of the move)
            up = O2[1] > X2[1]
            room = e[1] - O2[1] if up else O2[1] - e[0]
            own = X2[1] - eo[0] if up else eo[1] - X2[1]
            fv = abs(O2[1] - X2[1]) / w2
            lost = fv * a - max(0.0, room)
            if lost > 0.0 and fv > 1e-6:
                # this side takes it over as far as it can move itself (not on a
                # dot, both sides of which are extremes); only at a smooth joint,
                # which carries its handles along (no dent between it and them)
                a += max(0.0, min(lost / fv, a, own / fv - a))
        start, ids = seg
        if len(ids) == 3:
            v = 1 - u
            b0, b1, b2, b3 = v * v * v, 3 * v * v * u, 3 * v * u * u, u * u * u
            i0, i1, i2, i3 = start, ids[0], ids[1], ids[2]
            sy = b0 * wy[i0] + b1 * wy[i1] + b2 * wy[i2] + b3 * wy[i3]
            sx = b0 * wx[i0] + b1 * wx[i1] + b2 * wx[i2] + b3 * wx[i3]
        else:
            b0, b1 = 1 - u, u
            i0, i1 = start, ids[0]
            sy = b0 * wy[i0] + b1 * wy[i1]
            sx = b0 * wx[i0] + b1 * wx[i1]
        fade = 1.0 - (sy if sy > sx else sx)
        a *= fade
        a0 *= fade
        if a <= 0.0:
            continue
        disp[(si, ki, side)] = (tq[1] * a, -tq[0] * a)    # outward = right of travel
        if a > a0:
            extra[seg[0] if ki == 0 else seg[1][-1]] = (tq[1] * (a - a0), -tq[0] * (a - a0))

    return disp, extra


def _joint_offsets(P, Q, segs, disp, by_start, by_end):
    """{on-curve point: offset} and {point: {side: its own samples' offsets}}"""
    moved = {}
    ends = {}
    # a smooth joint is sampled once, as the end of one of its two segments; when
    # that segment is a curve measured nowhere inside but the other one is (る's
    # lower loop: the joint where the loop's top runs into the tail), the joint's
    # own sample is not continued by anything on its side: it would bulge the joint
    # off the measured neighbour and the handle on the unmeasured side would turn
    # to follow it (a dent). The joint then follows the neighbour's nearest sample
    inner = {si for si, ki, _ in disp if ki in (1, 2)}
    for (si, ki, side), d in disp.items():
        if ki == 0 or ki == 3:
            start, ids = segs[si]
            kpt = start if ki == 0 else ids[-1]
            if side is None and len(ids) == 3 and si not in inner:
                other = (by_end if ki == 0 else by_start).get(kpt)
                if other is not None and other in inner:
                    continue
            ends.setdefault(kpt, {})[side] = d
    for kpt, sides in ends.items():
        if None in sides:
            moved[kpt] = sides[None]
        elif 'in' in sides and 'out' in sides:
            moved[kpt] = _miter(sides['in'], sides['out'])
        else:
            # a corner with a sample on one side only (the other edge belongs to a
            # stem or was too short to measure): slide the corner along that other
            # edge, which keeps its direction, instead of moving it off the edge
            # (a stem's edge would get a notch, a short flat edge a slant)
            side, d = next(iter(sides.items()))
            if side == 'in':
                u = _end_dir(Q, segs[by_start[kpt]], out=True) if kpt in by_start else None
            else:
                u = _end_dir(Q, segs[by_end[kpt]], out=False) if kpt in by_end else None
            moved[kpt] = _slide(d, u)
    # on-curve points with no sample of their own (degenerate joints, unpaired stroke
    # ends): follow the nearest samples of the adjacent segments, so the correction
    # tapers off over the next segment instead of stopping dead at this point
    near = {}
    for si, (start, ids) in enumerate(segs):
        d2 = disp.get((si, 2, None))
        if d2 is not None:
            near.setdefault(ids[-1], []).append((d2, 'in'))
        d1 = disp.get((si, 1, None))
        if d1 is not None:
            near.setdefault(start, []).append((d1, 'out'))
    for kpt, lst in near.items():
        if kpt in moved:
            continue
        inv_l = 1.0 / len(lst)
        d = (lsum(d[0] for d, _ in lst) * inv_l, lsum(d[1] for d, _ in lst) * inv_l)
        sides = {sd for _, sd in lst}
        if len(sides) == 1 and _is_corner(P, segs, by_start, by_end, kpt):
            # a corner where only one side is measured (r: the arm's underside
            # meets a short edge down from the stem): slide along the other edge
            if 'out' in sides:
                u = _end_dir(Q, segs[by_end[kpt]], out=False) if kpt in by_end else None
            else:
                u = _end_dir(Q, segs[by_start[kpt]], out=True) if kpt in by_start else None
            d = _slide(d, u)
        moved[kpt] = d
    return moved, ends


def _coincident(P, segs, moved, ends):
    """coincident on-curve points (zero-length closing lines) move together"""
    for start, ids in segs:
        if len(ids) == 1 and math.dist(P[start], P[ids[0]]) < 0.5:
            a, b = start, ids[0]
            sa, sb = ends.get(a), ends.get(b)
            if sa and sb and 'in' in sa and 'out' not in sa and 'out' in sb and 'in' not in sb:
                m = _miter(sa['in'], sb['out'])
                moved[a] = m
                moved[b] = m
            elif sb and sa and 'in' in sb and 'out' not in sb and 'out' in sa and 'in' not in sa:
                m = _miter(sb['in'], sa['out'])
                moved[a] = m
                moved[b] = m
            elif a in moved and b not in moved:
                moved[b] = moved[a]
            elif b in moved and a not in moved:
                moved[a] = moved[b]
            elif a in moved and moved[a] != moved[b]:
                # both moved, differently (the joint's own sample on one, the next
                # segment's on the other): a step in the outline. The joint's
                # own sample wins; else they meet halfway
                if (a in ends) != (b in ends):
                    moved[a] = moved[b] = moved[a] if a in ends else moved[b]
                else:
                    m = ((moved[a][0] + moved[b][0]) * 0.5, (moved[a][1] + moved[b][1]) * 0.5)
                    moved[a] = moved[b] = m


def _slide_tips(P, Q, segs, disp, moved, by_start, by_end, max_stem_t):
    """a short curve measured nowhere, from a moved joint into a pointed tip (る's
    lower counter: the stretch of its bottom edge into the tip): the joint's
    offset would end dead at the tip, an S in the edge. The tip slides along its
    other edge instead, so the whole edge moves by the offset"""
    measured = {si for si, _, _ in disp}

    def across(kpt, fwd):
        # the segment leaving (fwd) / arriving at kpt, past zero-length closing lines
        for _ in range(2):
            si = (by_start if fwd else by_end).get(kpt)
            if si is None:
                return None, kpt
            a, ids = segs[si]
            if len(ids) == 1 and math.dist(P[a], P[ids[0]]) < 0.5:
                kpt = ids[0] if fwd else a
                continue
            return si, kpt
        return None, kpt

    slid = {}
    for si, (start, ids) in enumerate(segs):
        if len(ids) != 3 or si in measured or math.dist(P[start], P[ids[2]]) > max_stem_t:
            continue
        end = ids[2]
        if (start in moved) == (end in moved):
            continue
        fwd = start in moved                       # the tip is this curve's end
        kpt, d = (end, moved[start]) if fwd else (start, moved[end])
        oj, k2 = across(kpt, fwd)
        if oj is None or oj not in measured or k2 in moved:
            continue
        a = _end_dir(P, segs[si], out=False) if fwd else _end_dir(P, segs[si], out=True)
        b = _end_dir(P, segs[oj], out=True) if fwd else _end_dir(P, segs[oj], out=False)
        if a is None or b is None or a[0] * b[0] + a[1] * b[1] > -0.05:
            continue                               # not a tip (turn under ~93 deg)
        u = _end_dir(Q, segs[oj], out=fwd)
        m = _slide(d, u)
        slid[kpt] = slid[k2] = m
    moved.update(slid)


def _handle_offsets(segs, disp, moved, ends, extra):
    """control points: the samples next to them, else their joints'; a smooth
    joint's extra (_sample_offsets) reaches them once"""
    share = {}      # handle -> how much of its joint's displacement it already has
    for si, (start, ids) in enumerate(segs):
        if len(ids) != 3:
            continue
        d0 = moved.get(start, (0.0, 0.0))
        d3 = moved.get(ids[2], (0.0, 0.0))
        d1 = disp.get((si, 1, None)); d2 = disp.get((si, 2, None))
        if d1 is None and d2 is None:
            if start in moved or ids[2] in moved:
                moved[ids[0]] = d0; moved[ids[1]] = d3
                share[ids[0]] = share[ids[1]] = 1.0
            continue
        share[ids[0]] = 0.0 if d1 is not None else 2.0 / 3.0
        share[ids[1]] = 0.0 if d2 is not None else 2.0 / 3.0
        d1 = d1 or ((2 * d0[0] + d3[0]) / 3, (2 * d0[1] + d3[1]) / 3)
        d2 = d2 or ((d0[0] + 2 * d3[0]) / 3, (d0[1] + 2 * d3[1]) / 3)
        # control points take the displacement of the sample next to them: the curve
        # then moves by a weighted mean of the samples (never more than the largest),
        # where exact interpolation can amplify uneven samples several times
        moved[ids[0]] = d1
        moved[ids[1]] = d2
    for kpt, (ex, ey) in extra.items():
        if None not in ends.get(kpt, ()):
            continue                                # the joint does not follow its own sample
        for start, ids in segs:
            if len(ids) == 3 and (start == kpt or ids[2] == kpt):
                h = ids[0] if start == kpt else ids[1]
                f = 1.0 - share.get(h, 0.0)          # the part of the joint's extra it lacks
                if f > 0.0:
                    d = moved.get(h, (0.0, 0.0))
                    moved[h] = (d[0] + f * ex, d[1] + f * ey)


def _move(P, Q, segs, moved, ranges):
    """Q with the offsets applied, smoothness restored, and no contour past the top
    or bottom it had"""
    Q = list(Q)
    lim = [(min(Q[i][1] for i in range(a, b)), max(Q[i][1] for i in range(a, b)), a, b)
           for a, b in ranges or () if b > a]
    for kpt, (dx, dy) in moved.items():
        Q[kpt] = (Q[kpt][0] + dx, Q[kpt][1] + dy)
    _smooth(P, Q, segs)
    for lo, hi, a, b in lim:
        for i in range(a, b):
            y = Q[i][1]
            if y > hi or y < lo:
                Q[i] = (Q[i][0], hi if y > hi else lo)
    return Q


def _hold_axis_lines(P, segs, moved):
    """Horizontal and vertical straight edges are not part of a curved or
    diagonal stroke: they are stems (not sampled at all) or flat serifs and
    stroke ends. Their ends keep only the movement along the edge, so a serif's
    flat bottom stays on the baseline and its top on the cap height."""
    for start, ids in segs:
        if len(ids) != 1:
            continue
        a, b = start, ids[0]
        h = abs(P[b][1] - P[a][1]) <= 1 and abs(P[b][0] - P[a][0]) > 1
        v = abs(P[b][0] - P[a][0]) <= 1 and abs(P[b][1] - P[a][1]) > 1
        if not (h or v):
            continue
        for k in (a, b):
            d = moved.get(k)
            if d is not None:
                moved[k] = (d[0], 0.0) if h else (0.0, d[1])


_MAX_TURN = math.tan(math.radians(10.0))


def _limit_turn(P, segs, moved):
    """The correction offsets edges; it must not turn a straight segment. Where
    the two ends of a line move differently (one end is measured, the other not:
    the short cut at the end of r's ear, a serif's flat top), the end that moves
    more keeps only as much across the line as turns it by at most 10 degrees;
    a horizontal or vertical line (in the source) is not turned at all."""
    for start, ids in segs:
        if len(ids) != 1:
            continue
        a, b = start, ids[0]
        L = math.dist(P[a], P[b])
        if L < 1.0:
            continue
        da, db = moved.get(a, (0.0, 0.0)), moved.get(b, (0.0, 0.0))
        ux, uy = (P[b][0] - P[a][0]) / L, (P[b][1] - P[a][1]) / L
        rel = (db[0] - da[0], db[1] - da[1])
        across = -rel[0] * uy + rel[1] * ux             # rel . normal
        axis = abs(P[b][0] - P[a][0]) <= 1 or abs(P[b][1] - P[a][1]) <= 1
        cap = 0.0 if axis else L * _MAX_TURN
        if abs(across) <= cap + 1e-9:
            continue
        cut = across - math.copysign(cap, across)
        nx, ny = -uy, ux
        # take it off the end that moves more
        if math.hypot(*db) >= math.hypot(*da):
            moved[b] = (db[0] - cut * nx, db[1] - cut * ny)
        else:
            moved[a] = (da[0] + cut * nx, da[1] + cut * ny)


def _is_corner(P, segs, by_start, by_end, kpt, deg=25.0):
    if kpt not in by_start or kpt not in by_end:
        return False
    a = _end_dir(P, segs[by_end[kpt]], out=False)
    b = _end_dir(P, segs[by_start[kpt]], out=True)
    return a is not None and b is not None and a[0] * b[0] + a[1] * b[1] < math.cos(math.radians(deg))


def _end_dir(Q, seg, out):
    """unit direction of a segment at its start (pointing away from it along the
    segment) if out, else arriving at its end"""
    start, ids = seg
    pts = [Q[start]] + [Q[i] for i in ids]
    if not out:
        pts = pts[::-1]
    a = pts[0]
    for b in pts[1:]:
        u = _unit(b[0] - a[0], b[1] - a[1]) if math.dist(a, b) > 0.5 else None
        if u is not None:
            return u if out else (-u[0], -u[1])
    return None


def _slide(d, u):
    """move along u (a line through the point) so that the edge offset by d moves
    by |d|: the displacement s u with s u . d = |d|^2"""
    ld = math.hypot(*d)
    if u is None or ld < 1e-9:
        return d
    c = (u[0] * d[0] + u[1] * d[1]) / ld
    if abs(c) < 1e-6:
        return (0.0, 0.0)
    # nearly collinear edges would need a long slide: capped, the offset then
    # tapers off at the joint instead
    s = max(-2.0 * ld, min(2.0 * ld, ld / c))
    return (u[0] * s, u[1] * s)


def _miter(a, b):
    """corner displacement that moves both adjacent edges by their own offsets."""
    la, lb = math.hypot(*a), math.hypot(*b)
    if la < 1e-9 or lb < 1e-9:
        return a if la > lb else b
    na, nb = (a[0] / la, a[1] / la), (b[0] / lb, b[1] / lb)
    det = na[0] * nb[1] - na[1] * nb[0]
    if abs(det) < 0.2:
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    x = (la * nb[1] - lb * na[1]) / det
    y = (na[0] * lb - nb[0] * la) / det
    m = math.hypot(x, y); cap = 2.0 * max(la, lb)
    if m > cap:
        x, y = x * cap / m, y * cap / m
    return (x, y)


def _smooth(P, Q, segs, deg=10.0):
    """Where the source joint was smooth (or nearly), put the joint's kink back to
    what it was in the source: the two handles are rotated by half the change
    each, in opposite directions, keeping their lengths. Never forces a joint that
    was slightly kinked in the source to be exactly straight (with long handles
    that rotation would swing the curve far away)."""
    cos_t = math.cos(math.radians(deg))
    max_drift = math.radians(15.0)
    two_pi = 2.0 * math.pi
    pi = math.pi
    handles = {i for _, ids in segs if len(ids) == 3 for i in ids[:2]}
    before, after = {}, {}
    for start, ids in segs:
        before[ids[-1]] = ids[-2] if len(ids) == 3 else start
        after[start] = ids[0]
    for k in before:
        if k not in after:
            continue
        a, b = before[k], after[k]
        pk = P[k]
        pa, pb = P[a], P[b]
        ua = _unit(pk[0] - pa[0], pk[1] - pa[1])
        ub = _unit(pb[0] - pk[0], pb[1] - pk[1])
        if ua is None or ub is None or ua[0] * ub[0] + ua[1] * ub[1] < cos_t:
            continue
        qk, qa, qb = Q[k], Q[a], Q[b]
        vax, vay = qk[0] - qa[0], qk[1] - qa[1]
        vbx, vby = qb[0] - qk[0], qb[1] - qk[1]
        la, lb = math.hypot(vax, vay), math.hypot(vbx, vby)
        if min(la, lb, math.dist(pk, pa), math.dist(pk, pb)) < 3.0:
            continue                              # a degenerate handle has no reliable direction
        src = (math.atan2(ub[1], ub[0]) - math.atan2(ua[1], ua[0]) + pi) % two_pi - pi
        ang_va = math.atan2(vay, vax)
        ang_vb = math.atan2(vby, vbx)
        new = (ang_vb - ang_va + pi) % two_pi - pi
        delta = (new - src + pi) % two_pi - pi    # kink added by the correction
        if abs(delta) < 1e-4 or abs(delta) > max_drift:
            continue                              # nothing to do, or not a small drift: leave it
        ha, hb = a in handles, b in handles
        if ha and hb:
            ra, rb = delta * 0.5, -delta * 0.5
        elif ha:
            ra, rb = delta, 0.0                   # the line after cannot turn
        elif hb:
            ra, rb = 0.0, -delta
        else:
            continue
        if ha:
            th = ang_va + ra
            Q[a] = (qk[0] - math.cos(th) * la, qk[1] - math.sin(th) * la)
        if hb:
            th = ang_vb + rb
            Q[b] = (qk[0] + math.cos(th) * lb, qk[1] + math.sin(th) * lb)
