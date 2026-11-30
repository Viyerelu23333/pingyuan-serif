"""Round sharp convex corners (serif tips, stroke heads).

For a variable font the corners are chosen once (on the light master) so that
every master gets the same point structure; the radius is computed per master
from its weight position t.
"""
import math
from fontTools.misc.bezierTools import splitCubicAtT

MAX_FRAC = 0.35       # never eat more than this fraction of an adjacent segment
MIN_SEG = 4.0         # skip corners whose neighbouring segments are shorter than this
K = 0.5523            # cubic circle-ish handle factor



TIP_RAMP = 10.0          # degrees over which a corner turns into a tip (radius)

def to_cyclic(contour, add_close=None):
    """contour: [('move',[p0]), (type, pts)...] -> (segments, add_close) where each
    seg is (type, pts) ending at pts[-1] and starting at the previous seg's end."""
    p0 = contour[0][1][0]
    segs = [(t, list(p)) for t, p in contour[1:]]
    if not segs:
        return None, False
    if add_close is None:
        add_close = segs[-1][1][-1] != p0
    if add_close:
        segs.append(('line', [p0]))
    return segs, add_close


def _dir_in(start, t, pts):
    end = pts[-1]
    ex, ey = end
    if t == 'curve':
        for cx, cy in (pts[1], pts[0], start):
            vx, vy = ex - cx, ey - cy
            if math.hypot(vx, vy) > 1e-6:
                return (vx, vy)
    else:
        vx, vy = ex - start[0], ey - start[1]
        if math.hypot(vx, vy) > 1e-6:
            return (vx, vy)
    return None


def _dir_out(start, pts):
    sx, sy = start
    for cx, cy in pts:
        vx, vy = cx - sx, cy - sy
        if math.hypot(vx, vy) > 1e-6:
            return (vx, vy)
    return None


def select_corners(segs, p, hidden=None, keep_sharp=None):
    """-> dict seg_index -> how much of a tip (0: a corner, 1: a tip, between: the
    radius in between); the corner sits at the END of seg i.
    hidden(pt) -> True if pt lies in ink of another contour (overlap): such corners
    are invisible in the original and rounding them would carve a notch.
    keep_sharp(prev, pt, next) -> True for corners that must stay square (an edge
    running along the em box, where the glyph joins its neighbour)."""
    n = len(segs)
    starts = [segs[i - 1][1][-1] for i in range(n)]
    chords = [math.hypot(segs[i][1][-1][0] - starts[i][0], segs[i][1][-1][1] - starts[i][1]) for i in range(n)]
    corner_turn = p.corner_turn
    tip_turn = p.tip_turn
    out = {}
    for i in range(n):
        j = (i + 1) % n
        ti, ptsi = segs[i]
        tj, ptsj = segs[j]
        a = _dir_in(starts[i], ti, ptsi)
        if a is None:
            continue
        b = _dir_out(starts[j], ptsj)
        if b is None:
            continue
        cross = a[0] * b[1] - a[1] * b[0]
        if cross <= 0.0:                            # concave or collinear
            continue
        dot = a[0] * b[0] + a[1] * b[1]
        turn = math.degrees(math.atan2(cross, dot))
        if turn < corner_turn:                      # smooth
            continue
        if chords[i] < MIN_SEG or chords[j] < MIN_SEG:
            continue
        q = ptsi[-1]
        if keep_sharp is not None and keep_sharp(starts[i], q, ptsj[-1]):
            continue
        if hidden is not None:
            la = math.hypot(a[0], a[1])
            lb = math.hypot(b[0], b[1])
            dx = a[0] / la - b[0] / lb
            dy = a[1] / la - b[1] / lb
            ld = math.hypot(dx, dy) or 1.0
            if hidden((q[0] + 4.0 * dx / ld, q[1] + 4.0 * dy / ld)):
                continue
            # both adjacent segments must be on the visible outline: probe just
            # outside each (right of travel = outside, ink is on the left)
            blocked = False
            for k in (i, j):
                st = starts[k]
                tk, ptsk = segs[k]
                ek = ptsk[-1]
                if tk == 'line':
                    mx = (st[0] + ek[0]) * 0.5
                    my = (st[1] + ek[1]) * 0.5
                else:
                    mx = 0.125 * (st[0] + ek[0]) + 0.375 * (ptsk[0][0] + ptsk[1][0])
                    my = 0.125 * (st[1] + ek[1]) + 0.375 * (ptsk[0][1] + ptsk[1][1])
                chx, chy = ek[0] - st[0], ek[1] - st[1]
                lc = chords[k] or 1.0
                if hidden((mx + 3.0 * chy / lc, my - 3.0 * chx / lc)):
                    blocked = True
                    break
            if blocked:
                continue
        # tip or corner by the turn, eased over TIP_RAMP degrees about tip_turn (a
        # step there gave two corners of 國, 99.7 and 100.3 degrees, radii 3.5x apart)
        out[i] = min(1.0, max(0.0, (turn - tip_turn) / TIP_RAMP + 0.5))
    return out


def _param_at_dist(start, t, pts, r, from_end, chord=None):
    """parameter u where the point is at distance r from the end (or start)."""
    if t == 'line':
        L = chord if chord is not None else math.hypot(pts[0][0] - start[0], pts[0][1] - start[1])
        if L == 0.0:
            return 0.0 if from_end else 1.0
        u = r / L
        if u > 1.0:
            u = 1.0
        elif u < 0.0:
            u = 0.0
        return 1.0 - u if from_end else u
    p0x, p0y = start
    (p1x, p1y), (p2x, p2y), (p3x, p3y) = pts[0], pts[1], pts[2]
    ax, ay = (p3x, p3y) if from_end else (p0x, p0y)
    r2 = r * r
    lo, hi = 0.0, 1.0
    for _ in range(22):
        u = (lo + hi) * 0.5
        mt = 1.0 - u
        mt2 = mt * mt
        u2 = u * u
        c0 = mt2 * mt
        c1 = 3.0 * mt2 * u
        c2 = 3.0 * mt * u2
        c3 = u2 * u
        dx = c0 * p0x + c1 * p1x + c2 * p2x + c3 * p3x - ax
        dy = c0 * p0y + c1 * p1y + c2 * p2y + c3 * p3y - ay
        d2 = dx * dx + dy * dy
        if (d2 > r2) if from_end else (d2 < r2):
            lo = u
        else:
            hi = u
    return (lo + hi) * 0.5


def _trim(start, t, pts, u0, u1):
    """return (new_start, (t, new_pts)) for parameter range [u0, u1]."""
    if t == 'line':
        e = pts[0]
        dx, dy = e[0] - start[0], e[1] - start[1]
        a = (start[0] + dx * u0, start[1] + dy * u0)
        b = (start[0] + dx * u1, start[1] + dy * u1)
        return a, ('line', [b])
    if u0 == 0.0 and u1 == 1.0:
        return start, ('curve', [pts[0], pts[1], pts[2]])
    p = (start, pts[0], pts[1], pts[2])
    if u0 > 0.0 and u1 < 1.0:
        seg = splitCubicAtT(*p, u0, u1)[1]
    elif u0 > 0.0:
        seg = splitCubicAtT(*p, u0)[1]
    else:
        seg = splitCubicAtT(*p, u1)[0]
    return seg[0], ('curve', [seg[1], seg[2], seg[3]])


def _unit(dx, dy):
    d = math.hypot(dx, dy)
    return (dx / d, dy / d) if d > 1e-9 else None


def _tangent_end(start, seg):
    """direction of travel at the end of a segment"""
    pts = [start] + list(seg[1])
    e = pts[-1]
    return next((u for q in reversed(pts[:-1]) if (u := _unit(e[0] - q[0], e[1] - q[1]))), None)


def _tangent_start(start, seg):
    """direction of travel at the start of a segment"""
    return next((u for q in seg[1] if (u := _unit(q[0] - start[0], q[1] - start[1]))), None)


def _handle(a, corner, tan, back=False):
    """the rounding curve's handle at a (the end of the trimmed neighbour): K of
    the way to the corner, along the neighbour's tangent at a; along the chord
    to the corner if the tangent turns away from it"""
    dx, dy = corner[0] - a[0], corner[1] - a[1]
    d = math.hypot(dx, dy)
    if tan is not None and back:
        tan = (-tan[0], -tan[1])
    if tan is None or tan[0] * dx + tan[1] * dy <= 0.5 * d:      # > 60 degrees off
        return (a[0] + dx * K, a[1] + dy * K)
    return (a[0] + tan[0] * d * K, a[1] + tan[1] * d * K)


def apply(segs, corners, t, p, scale=1.0):
    """Return (start, segments) with the chosen corners rounded, radius at weight t
    (times `scale`). corners: {segment index: 0 (square corner) .. 1 (tip)}, as
    select_corners gives them."""
    n = len(segs)
    if not corners:
        return segs[-1][1][-1], list(segs)
    starts = [segs[i - 1][1][-1] for i in range(n)]
    chords = [math.hypot(segs[i][1][-1][0] - starts[i][0], segs[i][1][-1][1] - starts[i][1]) for i in range(n)]
    r_tip = scale * p.at('round_tip', t)
    r_cor = scale * p.at('round_corner', t)
    radius = {}
    u_start = [0.0] * n
    u_end = [1.0] * n
    for i, kind in corners.items():
        j = (i + 1) % n
        R = r_cor + (r_tip - r_cor) * kind           # kind: 1 = tip, 0 = square corner
        r = min(R, MAX_FRAC * chords[i], MAX_FRAC * chords[j])
        if r < 1e-3:
            r = 1e-3
        radius[i] = r
        u_end[i] = _param_at_dist(starts[i], segs[i][0], segs[i][1], r, True, chords[i])
        u_start[j] = _param_at_dist(starts[j], segs[j][0], segs[j][1], r, False, chords[j])
    trimmed = []
    for i in range(n):
        u0, u1 = u_start[i], u_end[i]
        if u1 <= u0:  # prevent reversal/bowtie on looping curves while keeping structure
            tot = u0 + (1.0 - u1)
            if tot > 1e-9:
                s = 0.9 / tot
                u0 *= s
                u1 = 1.0 - (1.0 - u1) * s
            else:
                u0, u1 = 0.45, 0.55
        trimmed.append(_trim(starts[i], segs[i][0], segs[i][1], u0, u1))
    out = []
    for i in range(n):
        st, seg = trimmed[i]
        out.append(seg)
        if i in radius:
            corner = segs[i][1][-1]
            p1 = seg[1][-1]
            st2, seg2 = trimmed[(i + 1) % n]
            p2 = st2
            # the handles run along the neighbours' own tangents, so the rounding
            # joins a curved neighbour smoothly too (along a line it is the line)
            c1 = _handle(p1, corner, _tangent_end(st, seg))
            c2 = _handle(p2, corner, _tangent_start(st2, seg2), back=True)
            out.append(('curve', [c1, c2, p2]))
    # the contour now starts where segment 0 starts after the trimming
    start = trimmed[0][0]
    # if corner at end of last seg was rounded, the rounding curve ends at `start`
    return start, out


def draw_cyclic(start, segs, pen):
    pen.moveTo(start)
    last_idx = len(segs) - 1
    for k, (t, pts) in enumerate(segs):
        if t == 'line':
            if k == last_idx:
                break  # closing line, implied by closePath
            pen.lineTo(pts[0])
        else:
            pen.curveTo(*pts)
    pen.closePath()
