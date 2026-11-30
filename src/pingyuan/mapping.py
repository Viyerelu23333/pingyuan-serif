"""The point mapping: squash + zhonggong expansion, stem-aware.

Each axis is mapped independently with a 1-D 'base map' g (plain squash plus the
inner-space expansion). Points on a stem keep the stem's thickness (times the
thickening factor); the stem itself is placed by g at its centre line. Points near
a stem follow its edge and fade back to g with distance. Gaps between stacked
stems are interpolated linearly, never shrinking below `min_gap_ratio`.
"""
import math
from itertools import chain
import numpy as np
from .outline import lsum


def fish(d, a, R):
    """Inner-space expansion: d (1 + a (1 - (d/R)^2)^2) pushes points away from
    the centre; fixed at +-R, where the slope is back to 1 (no kink)."""
    if a == 0 or abs(d) >= R:
        return d
    u = d / R
    e = 1 - u * u                      # squares as products, not **: no libm pow (same result on every platform)
    return d * (1 + a * e * e)


def axis_map(Q, stems, g, th, p, nbr=None, weights=None, anchor=None):
    """Map the v coordinate of every (u, v) point in Q; returns the list of v'.
    anchor (Latin): the flat-index ranges of the contours. A stem with nothing of
    its own contour below it within its span (E's bottom arm, a flat serif; R's
    left foot even though its leg dips lower further right), or one on the
    baseline, is placed by its bottom edge; one with nothing above (E's top arm,
    T's bar; also under an accent, which is another contour) by its top edge;
    otherwise (E's middle arm, a lone bar such as the hyphen) by its centre line,
    which would leave an outer edge sticking out by (1 - squash) / 2 of the
    stem's thickness."""
    margin, falloff, rigid = p.stem_margin, p.stem_falloff, p.attached_rigid
    flat_cont = p.flat_continuation
    st = []
    for (ba, bb), (ta, tb) in stems:
        qba, qbb, qta, qtb = Q[ba], Q[bb], Q[ta], Q[tb]
        vb = (qba[1] + qbb[1]) * 0.5
        vt = (qta[1] + qtb[1]) * 0.5
        if vt <= vb:
            continue
        ua = min(qba[0], qbb[0], qta[0], qtb[0])
        ub = max(qba[0], qbb[0], qta[0], qtb[0])
        if nbr is not None:
            # a stroke often continues past its straight edge as a nearly flat curve
            prv, nxt = nbr
            for a0, b0, vline in ((ba, bb, vb), (ta, tb, vt)):
                for start, step in ((b0, nxt), (a0, prv)):
                    i = start
                    for _ in range(12):
                        i = step[i]
                        qi = Q[i]
                        if abs(qi[1] - vline) > flat_cont:
                            break
                        if qi[0] < ua: ua = qi[0]
                        if qi[0] > ub: ub = qi[0]
        bkey = (ba, bb) if ba < bb else (bb, ba)
        tkey = (ta, tb) if ta < tb else (tb, ta)
        st.append([ua, ub, vb, vt, th, bkey, tkey, None, None])

    if not st:
        out = [g(v) for _, v in Q]
        if weights is not None:
            weights.extend([0.0] * len(Q))
        return out

    # Precompute stem centres & base-map values once for gap checks
    centers = [(s_[2] + s_[3]) * 0.5 for s_ in st]
    g_centers = [g(c) for c in centers]
    min_gap_ratio = p.min_gap_ratio

    # thickness factor per stem: aim for th, keep neighbouring gaps open
    for idx_s, s_ in enumerate(st):
        ua, ub, vb, vt = s_[0], s_[1], s_[2], s_[3]
        t = vt - vb
        c = centers[idx_s]
        gc = g_centers[idx_s]
        slope = (g(c + 1) - g(c - 1)) * 0.5
        k = th
        for idx_o, o in enumerate(st):
            if idx_o == idx_s:
                continue
            if (ub if ub < o[1] else o[1]) - (ua if ua > o[0] else o[0]) < 4:
                continue
            to = o[3] - o[2]
            if o[2] >= vt:
                gap, dc = o[2] - vt, g_centers[idx_o] - gc
            elif o[3] <= vb:
                gap, dc = vb - o[3], gc - g_centers[idx_o]
            else:
                continue
            cand_k = (dc - min_gap_ratio * gap) / ((t + to) * 0.5)
            if cand_k < k:
                k = cand_k
        lo_k = slope if slope < th else th
        s_[4] = lo_k if lo_k > k else k

    # an edge shared by several stems lands in one place
    want = {}
    for idx_s, s_ in enumerate(st):
        vb, vt, k = s_[2], s_[3], s_[4]
        gc = g_centers[idx_s]
        h = k * (vt - vb) * 0.5
        if anchor is not None:
            side = _outer_side(Q, anchor, s_)
            if side == 'bottom':
                gc = g(vb) + h
            elif side == 'top':
                gc = g(vt) - h
        want.setdefault(s_[5], []).append(gc - h)
        want.setdefault(s_[6], []).append(gc + h)

    # Precompute all per-stem geometry constants so the O(N*S) point loop never
    # recomputes g(vt+-1), g(vb+-1), (t2-b2)/(vt-vb), or u-bounds.
    mf = margin + falloff
    inv_falloff = 1.0 / falloff
    pre = []
    for s_ in st:
        ua, ub, vb, vt = s_[0], s_[1], s_[2], s_[3]
        wb = want[s_[5]]
        wt = want[s_[6]]
        b2 = lsum(wb) / len(wb)
        t2 = lsum(wt) / len(wt)
        slope_top = (g(vt + 1) - g(vt - 1)) * 0.5
        slope_bot = (g(vb + 1) - g(vb - 1)) * 0.5
        inv_h = (t2 - b2) / (vt - vb)
        r2 = rigid + (vt - vb if (vt - vb) > 80.0 else 80.0)
        pre.append((ua, ub, ua - mf, ub + mf, vb, vt, b2, t2, slope_bot, slope_top, inv_h, r2, 1.0 / (r2 - rigid)))

    return _map_points(Q, pre, g, margin, inv_falloff, rigid, weights)


def _outer_side(Q, ranges, s_):
    """'bottom' / 'top' / None: which edge of a stem is an outer edge of its contour
    within the stem's span (see axis_map)"""
    ua, ub, vb, vt = s_[0], s_[1], s_[2], s_[3]
    i0 = s_[5][0]
    for a, b in ranges:
        if a <= i0 < b:
            break
    else:
        return None
    below = above = False
    for i in range(a, b):
        u, v = Q[i]
        if ua <= u <= ub:
            if v < vb - 1:
                below = True
            elif v > vt + 1:
                above = True
    if below == above:
        return 'bottom' if (above and abs(vb) <= 2) else None
    return 'bottom' if not below else 'top'


def _map_points(Q, pre, g, margin, inv_falloff, rigid, weights):
    """The per-point part of axis_map, vectorized over points x stems. Every value
    is computed with the same floating-point operations, in the same order, as the
    scalar formulation (kept in the comments), so the results are bit-identical."""
    n = len(Q)
    UV = np.fromiter(chain.from_iterable(Q), np.float64, 2 * n).reshape(n, 2)
    U = UV[:, 0:1]
    V = UV[:, 1]
    Vc = UV[:, 1:2]
    st = np.array(pre, dtype=np.float64)          # (S, 13)
    ua, ub, lo, hi = st[:, 0], st[:, 1], st[:, 2], st[:, 3]
    vb, vt, b2, t2 = st[:, 4], st[:, 5], st[:, 6], st[:, 7]
    sbot, stop, inv_h, r2, inv_r = st[:, 8], st[:, 9], st[:, 10], st[:, 11], st[:, 12]
    gv = g.vec(V) if hasattr(g, 'vec') else np.array([g(v) for v in V.tolist()], dtype=np.float64)
    rows = np.arange(n)
    with np.errstate(all='ignore'):
        # stems whose (widened) u-range holds the point
        near = (U >= lo) & (U <= hi)                               # (n, S)
        # d_u = ua - u if u < ua else (u - ub if u > ub else 0.0)   (ua <= ub)
        dU = np.maximum(ua - U, U - ub)
        np.maximum(dU, 0.0, out=dU)
        # wu = 1.0 if d_u <= margin else max(0.0, 1.0 - (d_u - margin) * inv_falloff)
        # (for d_u <= margin the expression is >= 1 and is clipped to exactly 1.0)
        WU = dU - margin
        WU *= inv_falloff
        np.subtract(1.0, WU, out=WU)
        np.clip(WU, 0.0, 1.0, out=WU)
        ins = near & (vb - 0.5 <= Vc) & (Vc <= vt + 0.5)
        # inside: the first stem with the largest wu (wu >= 0 > the initial -1)
        has_in = ins.any(axis=1)
        k_in = np.argmax(np.where(ins, WU, -1.0), axis=1)
        rest = near & ~ins
        # below: the first stem with the largest vt < v; above: the first with the smallest vb > v
        cb = rest & (vt < Vc)
        ca = rest & (vb > Vc)
        has_b = cb.any(axis=1)
        has_a = ca.any(axis=1)
        k_b = np.argmax(np.where(cb, vt, -np.inf), axis=1)
        k_a = np.argmin(np.where(ca, vb, np.inf), axis=1)
        vt_b, vb_a = vt[k_b], vb[k_a]
        # between two stems: interpolate the gap
        pair = ~has_in & has_b & has_a & (vb_a - vt_b <= 400.0)
        wb = WU[rows, k_b]
        wa = WU[rows, k_a]
        w_pair = np.where(wb < wa, wb, wa)
        a2, bb2 = t2[k_b], b2[k_a]
        o_pair = w_pair * (a2 + (V - vt_b) * (bb2 - a2) / (vb_a - vt_b)) + (1.0 - w_pair) * gv
        # one stem: the inside one, else the nearer of below / above (below on a tie)
        db = V - vt_b
        da = vb_a - V
        use_b = has_b & (~has_a | (db <= da))
        k_one = np.where(has_in, k_in, np.where(use_b, k_b, k_a))
        d = np.where(use_b, db, da)
        # w = 1.0 if d <= rigid else max(0.0, (r2 - d) * inv_r); w *= wu
        w_one = np.where(d <= rigid, 1.0, np.maximum(0.0, (r2[k_one] - d) * inv_r[k_one]))
        wu_one = WU[rows, k_one]
        w_one = np.where(has_in, wu_one, w_one * wu_one)
        vb1, vt1, b21, t21 = vb[k_one], vt[k_one], b2[k_one], t2[k_one]
        sv = np.where(V > vt1, t21 + stop[k_one] * (V - vt1),
                      np.where(V < vb1, b21 - sbot[k_one] * (vb1 - V), b21 + (V - vb1) * inv_h[k_one]))
        o_one = w_one * sv + (1.0 - w_one) * gv
        any_ = has_in | has_b | has_a
        out = np.where(pair, o_pair, np.where(any_, o_one, gv))
    if weights is not None:
        weights.extend(np.where(pair, w_pair, np.where(any_, w_one, 0.0)).tolist())
    return out.tolist()


def snap_lines(P, vals, wts, axis, line_segs):
    """Keep straight source edges straight: points joined by a horizontal (axis 0)
    or vertical (axis 1) source edge, or lying on touching collinear edges of
    overlapping contours, get one common value (weighted by stem attachment).
    line_segs: the straight source edges (outline.line_segments)."""
    n = len(P)
    par = list(range(n))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i

    lines = []
    other = 1 - axis
    for a, b in line_segs:
        pa, pb = P[a], P[b]
        if abs(pa[other] - pb[other]) <= 1 and abs(pa[axis] - pb[axis]) >= 6:
            par[find(a)] = find(b)
            a0, a1 = (pa[axis], pb[axis]) if pa[axis] < pb[axis] else (pb[axis], pa[axis])
            lines.append((pa[other], a0, a1, a))
    if not lines:
        return
    lines.sort()
    n_lines = len(lines)
    for i in range(n_lines):
        li = lines[i]
        li0, li1, li2, li3 = li
        for j in range(i + 1, n_lines):
            lj = lines[j]
            if lj[0] - li0 > 1:
                break
            lo = li1 if li1 > lj[1] else lj[1]
            hi = li2 if li2 < lj[2] else lj[2]
            if lo - hi <= 4:
                par[find(li3)] = find(lj[3])
    groups = {}
    for i in range(n):
        r = find(i)
        if r != i or r in groups:
            groups.setdefault(r, []).append(i)
    # Include root if it wasn't added yet
    for r, mem in groups.items():
        if r not in mem:
            mem.append(r)
        if len(mem) < 2:
            continue
        sw = lsum(wts[i] for i in mem)
        v = (lsum(vals[i] * wts[i] for i in mem) / sw) if sw > 1e-6 else lsum(vals[i] for i in mem) / len(mem)
        for i in mem:
            vals[i] = v


def _fish_vec(c, a, R, inv_R2, c0, S):
    """numpy twin of the base maps in transform (same operations, same order):
    c0 None: c + S * d, else c0 + S * (c + d - c0), with d = v - c expanded
    inside +-R."""
    def f(v):
        d = v - c
        e = 1.0 - d * d * inv_R2
        d = np.where((-R < d) & (d < R), d * (1.0 + a * e * e), d)
        return c + S * d if c0 is None else c0 + S * (c + d - c0)
    return f


def transform(P, hstems, vstems, adv, t, p, thicken, zg, info, hs, nbr, line_segs,
              narrow=None, anchor=None, face=False):
    """New positions for the points P of one glyph at weight position t.
    zg: strength of the inner-space expansion (1 = as configured, 0 = none);
    thicken: apply `hstem_thickness`; hs, nbr: handles() and neighbours() of the contours;
    line_segs: the straight source edges (snap_lines).
    narrow: (w, x0) for Latin: x scaled by w about x0, vertical stems (vstems)
    keeping their thickness. anchor: contour ranges, for Latin (see axis_map).
    face: the glyph takes `face_width` (full-width ideographs, kana, hangul). It
    does not depend on zg: kana with `zhonggong.kana = 0` are still as wide as
    the ideographs."""
    S = p.squash
    cjk = zg > 0 and adv in p.cjk_widths
    cy0 = p.squash_center
    R = p.zhonggong_radius
    inv_R2 = 1.0 / (R * R)
    if cjk:
        ay = zg * p.at('zhonggong_y', t)
        ccy = p.cjk_center_y
        if ay == 0.0:
            gy = lambda v: cy0 + S * (v - cy0)
        else:
            def gy(v):
                d = v - ccy
                if -R < d < R:
                    e = 1.0 - d * d * inv_R2
                    d = d * (1.0 + ay * e * e)
                return cy0 + S * (ccy + d - cy0)
            gy.vec = _fish_vec(ccy, ay, R, inv_R2, cy0, S)
    else:
        gy = lambda v: cy0 + S * (v - cy0)
    if not hasattr(gy, 'vec'):
        gy.vec = lambda v: cy0 + S * (v - cy0)
    probes_y, probes_x = [], []
    probes_hy, probes_hx = [], []
    for ci, ai in hs:
        (cx_, cy_), (ax, ay_) = P[ci], P[ai]
        dy, dx = cy_ - ay_, cx_ - ax
        hy = math.copysign(min(8.0, abs(dy)), dy) if abs(dy) > 0.01 else 0.0
        hx = math.copysign(min(8.0, abs(dx)), dx) if abs(dx) > 0.01 else 0.0
        probes_y.append((ax, ay_ + hy))
        probes_x.append((ay_, ax + hx))
        probes_hy.append(hy)
        probes_hx.append(hx)
    n = len(P)
    wy = []
    th = p.at('hstem_thickness', t) if thicken else 1.0
    ys_all = axis_map(list(P) + probes_y, hstems, gy, th, p, nbr, wy, anchor=anchor)
    ys = ys_all[:n]
    snap_lines(P, ys, wy, 0, line_segs)
    ax_ = zg * p.at('zhonggong_x', t)
    do_x = face and (p.face_width != 1.0 or ax_ != 0.0) or (narrow is not None and not face)
    if do_x:
        if not face:                                 # narrowed Latin
            fw, cxm = narrow
            ax_ = 0.0
        else:
            cxm = adv * 0.5
            fw = p.face_width
        if ax_ == 0.0:
            gx = lambda u: cxm + fw * (u - cxm)
            gx.vec = gx
        else:
            def gx(u):
                d = u - cxm
                if -R < d < R:
                    e = 1.0 - d * d * inv_R2
                    d = d * (1.0 + ax_ * e * e)
                return cxm + fw * d
            gx.vec = _fish_vec(cxm, ax_, R, inv_R2, None, fw)
        wx_ = []
        xs_all = axis_map([(y, x) for x, y in P] + probes_x, vstems, gx, 1.0, p, nbr, wx_)
        xs = xs_all[:n]
        snap_lines(P, xs, wx_, 1, line_segs)
    else:
        xs = [x for x, _ in P]
        wx_ = [0.0] * n
    if info is not None:
        # sx: the horizontal scale of narrowed Latin (its curves get it back in widths.apply)
        info.update(wy=wy[:n], wx=wx_[:n], th=th, sx=narrow[0] if narrow is not None and not face else 1.0)

    # curve handles: short ones follow their anchor's local slope (smooth joints);
    # long ones blend to the point-wise mapping of the control point itself
    h_short = p.handle_short
    inv_h_blend = 1.0 / p.handle_blend
    ys_pt, xs_pt = list(ys), list(xs)
    for k, (ci, ai) in enumerate(hs):
        (cx_, cy_), (ax, ay_) = P[ci], P[ai]
        dy, dx = cy_ - ay_, cx_ - ax
        hy = probes_hy[k]
        local = (ys_all[n + k] - ys_all[ai]) / hy if hy else S
        b = (abs(dy) - h_short) * inv_h_blend
        b = 0.0 if b < 0.0 else (1.0 if b > 1.0 else b)
        ys[ci] = (1.0 - b) * (ys[ai] + local * dy) + b * ys_pt[ci]
        if do_x:
            hx = probes_hx[k]
            local = (xs_all[n + k] - xs_all[ai]) / hx if hx else 1.0
            b = (abs(dx) - h_short) * inv_h_blend
            b = 0.0 if b < 0.0 else (1.0 if b > 1.0 else b)
            xs[ci] = (1.0 - b) * (xs[ai] + local * dx) + b * xs_pt[ci]
    return list(zip(xs, ys))


def base_maps(adv, t, p, zg=None, narrow=None, face=None):
    """The plain per-axis maps (squash + inner-space expansion), without stems."""
    S, cy0 = p.squash, p.squash_center
    full = adv in p.cjk_widths
    if zg is None:
        zg = 1.0 if full else 0.0
    cjk = zg > 0 and full
    if face is None:
        face = cjk
    if cjk:
        ay = zg * p.at('zhonggong_y', t)
        gy = lambda v: cy0 + S * (p.cjk_center_y + fish(v - p.cjk_center_y, ay, p.zhonggong_radius) - cy0)
    else:
        gy = lambda v: cy0 + S * (v - cy0)
    if face:
        ax_ = zg * p.at('zhonggong_x', t) if cjk else 0.0
        cxm = adv / 2.0
        gx = lambda u: cxm + p.face_width * fish(u - cxm, ax_, p.zhonggong_radius)
    else:
        gx = (lambda u: narrow[1] + narrow[0] * (u - narrow[1])) if narrow else (lambda u: u)
    return gx, gy


def rigid(P, adv, t, p, inner_edge=False, zg=None, scale=None, narrow=None, face=None, anchor=None):
    """Dot punctuation (。、・ …): the glyph is moved to where the squash puts its
    centre, but keeps its own shape, scaled uniformly by `rigid_scale`, so a
    round period stays round and both sides of the ring keep the same weight.
    inner_edge=True (a ring inside a glyph, e.g. a handakuten): the edge facing
    the middle of the em box goes where the squash puts it instead of the centre,
    so the gap to the rest of the glyph does not shrink. anchor (a ring, instead of
    inner_edge): 'inner' as inner_edge, 'outer' the edge away from the middle (its
    top for a ring above: no higher than the squash puts it), 'center' its centre."""
    xs = [x for x, _ in P]; ys = [y for _, y in P]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    gx, gy = base_maps(adv, t, p, zg, narrow, face)
    sx, s = scale if scale else (p.rigid_scale, p.rigid_scale)   # s: the vertical scale
    nx, ny = gx(cx), gy(cy)
    h = (max(ys) - min(ys)) / 2.0
    if anchor == 'outer':
        if cy > p.cjk_center_y:                      # ring above the middle: keep its top
            ny = gy(cy + h) - s * h
        else:
            ny = gy(cy - h) + s * h
    elif anchor == 'center':
        pass
    elif inner_edge or anchor == 'inner':
        if cy > p.cjk_center_y:                      # ring above the middle: keep its bottom
            ny = gy(cy - h) + s * h
        else:                                         # below: keep its top
            ny = gy(cy + h) - s * h
    elif p.rigid_anchor == 'edge' and abs(cy - p.cjk_center_y) > 150:
        # punctuation sitting low (SC 。、，．) or high: its outer edge goes where the
        # squash puts it, so the smaller-than-squashed dot does not hang below the
        # bottom of the characters; centred forms (TC/HK) still follow their centre
        if cy < p.cjk_center_y:
            ny = gy(cy - h) + s * h
        else:
            ny = gy(cy + h) - s * h
    return [(nx + sx * (x - cx), ny + s * (y - cy)) for x, y in P]


def uniform(P, adv, p):
    """Symbols (○ ■ ① …): scaled uniformly by `symbol_scale` about the em-box
    centre, which moves to where the squash puts it, so circles stay circles."""
    cx, cy = adv / 2.0, p.cjk_center_y
    ny = p.squash_center + p.squash * (cy - p.squash_center)
    # never taller than the squashed em box (① ㊀ fill the whole box)
    bot, top = (p.squash_center + p.squash * (y - p.squash_center) for y in p.em_box)
    ys = [y for _, y in P]
    s = p.symbol_scale
    if max(ys) > cy:
        s = min(s, (top - ny) / (max(ys) - cy))
    if min(ys) < cy:
        s = min(s, (ny - bot) / (cy - min(ys)))
    return [(cx + s * (x - cx), ny + s * (y - cy)) for x, y in P]
