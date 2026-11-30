"""Outline plumbing: contours as segment lists, flat point indexing, overlap tests."""
import math
from fontTools.misc.bezierTools import solveCubic

# A contour is [('move', [p0]), (segtype, [pts...]), ...]; segtype is 'line' or 'curve'.
# All points of a glyph are also addressed by one flat index, in drawing order.


def lsum(values):
    """plain left-to-right sum of floats. Python 3.12 changed the built-in sum() of
    floats to a compensated sum, so the same build gave slightly different
    outlines on Python <= 3.11 and >= 3.12; this gives the same bits everywhere."""
    s = 0
    for v in values:
        s = s + v
    return s


def contours_from_rec(rec):
    cs, cur = [], None
    for op, args in rec.value:
        if op == 'moveTo':
            cur = [('move', [args[0]])]
            cs.append(cur)
        elif op == 'lineTo':
            cur.append(('line', [args[0]]))
        elif op == 'curveTo':
            cur.append(('curve', list(args)))
        elif op in ('closePath', 'endPath'):
            cur = None
        else:
            raise ValueError(op)
    return cs


def flat_points(cs):
    return [p for c in cs for _, pts in c for p in pts]


def rebuild(cs, P):
    it = iter(P)
    return [[(t, [next(it) for _ in pts]) for t, pts in c] for c in cs]


def draw(cs, pen):
    for c in cs:
        for t, pts in c:
            if t == 'move':
                pen.moveTo(pts[0])
            elif t == 'line':
                pen.lineTo(pts[0])
            else:
                pen.curveTo(*pts)
        pen.closePath()


def line_segments(cs):
    """flat-index pairs (a, b) of every straight segment, closing segments included."""
    out, base = [], 0
    for c in cs:
        ends, n = [], 0
        for _, pts in c:
            n += len(pts)
            ends.append(base + n - 1)
        for k in range(1, len(c)):
            if c[k][0] == 'line':
                out.append((ends[k - 1], ends[k]))
        out.append((ends[-1], ends[0]))
        base += n
    return out


def neighbours(cs, n):
    """previous / next flat index along each closed contour."""
    prv, nxt = list(range(n)), list(range(n))
    base = 0
    for c in cs:
        m = sum(len(p) for _, p in c)
        for k in range(m):
            prv[base + k] = base + (k - 1) % m
            nxt[base + k] = base + (k + 1) % m
        base += m
    return prv, nxt


def handles(cs):
    """[(control_index, anchor_index)] for every off-curve point."""
    out, base = [], 0
    for c in cs:
        idx = base
        prev = idx
        idx += 1
        for t, pts in c[1:]:
            if t == 'curve':
                out.append((idx, prev))
                out.append((idx + 1, idx + 2))
            idx += len(pts)
            prev = idx - 1
        base = idx
    return out


def _compile_contour(c):
    """Precompile one closed contour for fast exact non-zero winding tests
    (mathematically identical to fontTools.pens.pointInsidePen.PointInsidePen)."""
    p0 = c[0][1][0]
    min_x = max_x = p0[0]
    min_y = max_y = p0[1]
    lines = []
    curves = []
    px, py = p0
    for t, pts in c[1:]:
        if t == 'line':
            x2, y2 = pts[0]
            if x2 < min_x: min_x = x2
            if x2 > max_x: max_x = x2
            if y2 < min_y: min_y = y2
            if y2 > max_y: max_y = y2
            if y2 != py:
                ymin, ymax = (py, y2) if py < y2 else (y2, py)
                xmax = px if px > x2 else x2
                lines.append((ymin, ymax, xmax, px, py, x2 - px, y2 - py, 1 if y2 > py else -1))
            px, py = x2, y2
        else:
            (x2, y2), (x3, y3), (x4, y4) = pts
            # update contour control bbox
            for qx, qy in pts:
                if qx < min_x: min_x = qx
                if qx > max_x: max_x = qx
                if qy < min_y: min_y = qy
                if qy > max_y: max_y = qy
            ymin = py
            if y2 < ymin: ymin = y2
            if y3 < ymin: ymin = y3
            if y4 < ymin: ymin = y4
            ymax = py
            if y2 > ymax: ymax = y2
            if y3 > ymax: ymax = y3
            if y4 > ymax: ymax = y4
            if ymax > ymin:
                xmax = px
                if x2 > xmax: xmax = x2
                if x3 > xmax: xmax = x3
                if x4 > xmax: xmax = x4
                dy = py
                cy = (y2 - dy) * 3.0
                by = (y3 - y2) * 3.0 - cy
                ay = y4 - dy - cy - by
                dx = px
                cx = (x2 - dx) * 3.0
                bx = (x3 - x2) * 3.0 - cx
                ax = x4 - dx - cx - bx
                curves.append((ymin, ymax, xmax, ay, by, cy, dy, ax, bx, cx, dx))
            px, py = x4, y4
    # implicit closing line
    x2, y2 = p0
    if (px != x2 or py != y2) and y2 != py:
        ymin, ymax = (py, y2) if py < y2 else (y2, py)
        xmax = px if px > x2 else x2
        lines.append((ymin, ymax, xmax, px, py, x2 - px, y2 - py, 1 if y2 > py else -1))
    return (min_x, min_y, max_x, max_y, lines, curves)


def _curve_root_crossings(ay, by, cy, dy, ax, bx, cx, dx, y):
    """[(xt, dw), ...] for all valid crossings of horizontal line y with one cubic."""
    out = []
    sols = sorted(solveCubic(ay, by, cy, dy - y))
    last_t = None
    for t in sols:
        if t < 0.0 or t > 1.0 or t == last_t:
            continue
        last_t = t
        t2 = t * t
        t3 = t2 * t
        xt = ax * t3 + bx * t2 + cx * t + dx
        direction = 3.0 * ay * t2 + 2.0 * by * t + cy
        inc_up = out_up = direction > 0.0
        if direction == 0.0:
            direction = 6.0 * ay * t + 2.0 * by
            out_up = direction > 0.0
            inc_up = not out_up
            if direction == 0.0:
                direction = ay
                inc_up = out_up = direction > 0.0
        if t == 0.0:
            if not out_up:
                out.append((xt, -1))
        elif t == 1.0:
            if inc_up:
                out.append((xt, 1))
        elif inc_up == out_up:
            out.append((xt, 1 if out_up else -1))
    return out


def _curve_crossings(ay, by, cy, dy, ax, bx, cx, dx, x, y):
    """signed crossings of the ray from (x, y) towards +x with one cubic."""
    winding = 0
    for xt, dw in _curve_root_crossings(ay, by, cy, dy, ax, bx, cx, dx, y):
        if xt >= x:
            winding += dw
    return winding


# Rays are cast at y + RAY_DY. Query points often lie at exactly the height of a
# segment end (integer coordinates), and whether such a ray counts a crossing then
# hinges on the cubic solver returning exactly t = 0 or 1 (fontTools rounds roots
# to 6 decimals), which can flip with a one-ulp difference between math libraries.
# 1/64 unit keeps the roots well clear of the ends (also for steep curve ends) and
# is far below anything the queries resolve (probes sit 2 units off the edges).
RAY_DY = 1.0 / 64


def _winding(cc, x, y):
    """non-zero winding number of one compiled contour around (x, y)."""
    y = y + RAY_DY
    bx0, by0, bx1, by1, lines, curves = cc
    if not (bx0 <= x <= bx1 and by0 <= y <= by1):
        return 0
    winding = 0
    for ymin, ymax, xmax, x1, y1, dx, dy, up in lines:
        if ymin < y <= ymax and xmax >= x:
            if dx * ((y - y1) / dy) + x1 >= x:
                winding += up
    for ymin, ymax, xmax, ay, by, cy, dy, ax, bx, cx, dx in curves:
        if ymin < y <= ymax and xmax >= x:
            winding += _curve_crossings(ay, by, cy, dy, ax, bx, cx, dx, x, y)
    return winding


_BIN = 16.0


def ink_fn(cs):
    """ink(pt) -> True if pt is inside the glyph's ink: non-zero winding summed over
    all contours, so the white inside a counter (a hole contour inside its outer
    contour) is not ink, while a stroke overlapping another stroke is.

    Same arithmetic as summing _winding over the contours, but segments are bucketed
    by y and scanline crossings are memoized per y height so repeated probes along
    the same scanline (e.g. stem solid checks) solve cubics only once."""
    lines, curves = [], []
    for c in cs:
        bx0, by0, bx1, by1, ls, cv = _compile_contour(c)
        box = (bx0, by0, bx1, by1)
        lines += [(box,) + l for l in ls]
        curves += [(box,) + q for q in cv]
    if not lines and not curves:
        return lambda pt: False
    lo = min([l[1] for l in lines] + [q[1] for q in curves])
    hi = max([l[2] for l in lines] + [q[2] for q in curves])
    nb = int((hi - lo) // _BIN) + 1
    lbins = [[] for _ in range(nb)]
    cbins = [[] for _ in range(nb)]
    for bins, segs in ((lbins, lines), (cbins, curves)):
        for seg in segs:
            for k in range(int((seg[1] - lo) // _BIN), int((seg[2] - lo) // _BIN) + 1):
                bins[k].append(seg)
    y_cache = {}

    def _scanline(y):
        hits = []
        k = int((y - lo) // _BIN)
        if k >= nb:
            k = nb - 1
        for (bx0, by0, bx1, by1), ymin, ymax, xmax, x1, y1, dx, dy, up in lbins[k]:
            if ymin < y <= ymax and by0 <= y <= by1:
                hits.append((bx0, bx1, xmax, dx * ((y - y1) / dy) + x1, up))
        for (bx0, by0, bx1, by1), ymin, ymax, xmax, ay, by, cy, dy, ax, bx, cx, dx in cbins[k]:
            if ymin < y <= ymax and by0 <= y <= by1:
                for xt, dw in _curve_root_crossings(ay, by, cy, dy, ax, bx, cx, dx, y):
                    hits.append((bx0, bx1, xmax, xt, dw))
        y_cache[y] = hits
        return hits

    def ink(pt):
        x, y = pt
        y = y + RAY_DY
        if y <= lo or y > hi:
            return False
        hits = y_cache.get(y)
        if hits is None:
            hits = _scanline(y)
        winding = 0
        for bx0, bx1, xmax, xc, dw in hits:
            if xmax >= x and bx0 <= x <= bx1 and xc >= x:
                winding += dw
        return winding != 0
    return ink


def edge_visibility(cs, P, ink=None):
    """visible(a, b) -> False if the straight edge a-b runs entirely inside another
    contour (overlapping contours of variable fonts)."""
    if len(cs) < 2:
        return None
    ink = ink or ink_fn(cs)

    def visible(a, b):
        # visible = there is white just outside the edge somewhere along it. Testing
        # against the summed winding of all contours (not "any other contour") keeps
        # the edges of counters visible: a point in a hole is inside the outer
        # contour but has winding 0 overall.
        (x0, y0), (x1, y1) = P[a], P[b]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy) or 1.0
        nx, ny = 2.0 * dy / L, -2.0 * dx / L       # outside = right of travel
        for t in (0.15, 0.5, 0.85):
            if not ink((x0 + dx * t + nx, y0 + dy * t + ny)):
                return True
        return False
    return visible
