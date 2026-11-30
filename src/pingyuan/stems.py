"""Stem detection.

A stem is a band of ink between a straight 'bottom' edge and the nearest straight
'top' edge above it. Detection works in a generic (u, v) space: v is the axis
being mapped, u the cross axis. For horizontal strokes (u, v) = (x, y); for
vertical strokes the glyph is transposed, (u, v) = (y, x).

PostScript/CFF outlines keep ink on the left of the direction of travel, so in
(x, y) a bottom edge runs +x; in the transposed space a 'bottom' (ink on +x) edge
runs -y, which is what `bottom_dir` encodes.
"""
from bisect import bisect_right

FLAT_D = 1.0       # max deviation for an edge to count as straight along u
MIN_EDGE = 6.0     # min edge length
SOFT = 0.012       # a curve this close to a straight vertical counts as an edge


def near_vertical(cs, P):
    """flat-index pairs (start, end) of the segments that run almost straight up or
    down without being exactly vertical lines: every point within SOFT of the
    length (at least FLAT_D) of one x. The stems of the Latin letters in Source
    Han Serif are drawn that way: H E B R ... as curves, 157 -> 156 over 300
    units; u (Heavy) as tapered lines, 95 -> 92 over 300."""
    out, base = [], 0
    for c in cs:
        ends, n = [], 0
        for _, pts in c:
            n += len(pts)
            ends.append(base + n - 1)
        segs = [(c[k][0], ends[k - 1], ends[k]) for k in range(1, len(c))] + [('line', ends[-1], ends[0])]
        for kind, a, b in segs:
            idx = (a, b - 2, b - 1, b) if kind == 'curve' else (a, b)
            xs = [P[i][0] for i in idx]
            dy = abs(P[b][1] - P[a][1])
            dev = max(xs) - min(xs)
            if dy >= MIN_EDGE and dev <= max(FLAT_D, SOFT * dy) and (kind == 'curve' or dev > FLAT_D):
                out.append((a, b))
        base += n
    return out


def find_stems(Q, edges, bottom_dir, max_stem, visible=None, solid=None, soft=()):
    hs = []
    for a, b, tol in [(a, b, None) for a, b in edges] + [(a, b, SOFT) for a, b in soft]:
        (u0, v0), (u1, v1) = Q[a], Q[b]
        flat = FLAT_D if tol is None else max(FLAT_D, tol * abs(u1 - u0))
        if abs(v1 - v0) <= flat and abs(u1 - u0) >= MIN_EDGE:
            if visible is not None and not visible(a, b):
                continue                    # edge hidden inside another contour
            ua, ub = (u0, u1) if u0 < u1 else (u1, u0)
            hs.append((a, b, 'B' if (u1 - u0) * bottom_dir > 0 else 'T',
                       ua, ub, (v0 + v1) * 0.5))
    if not hs:
        return []
    # Sort once by v for O(log N) range lookup while iterating bottom edges in
    # their original order (preserving exact stem ordering).
    hs_sorted = sorted(hs, key=lambda h: h[5])
    vs = [h[5] for h in hs_sorted]
    n_hs = len(hs_sorted)
    stems = []
    for a, b, kind, ua, ub, v in hs:
        if kind != 'B':
            continue
        L = ub - ua
        min_notch = 0.3 * L
        v_max = v + max_stem
        idx = bisect_right(vs, v + 0.5)
        while idx < n_hs:
            h = hs_sorted[idx]
            hv = h[5]
            if hv > v_max:
                break
            ov = (ub if ub < h[4] else h[4]) - (ua if ua > h[3] else h[3])
            if ov >= 4:
                if h[2] == 'T':
                    # every overlapping top edge on that same line (within FLAT_D)
                    matched = False
                    j = idx
                    hv_hi = hv + FLAT_D
                    while j < n_hs and hs_sorted[j][5] <= hv_hi:
                        h2 = hs_sorted[j]
                        if h2[2] == 'T':
                            ov2 = (ub if ub < h2[4] else h2[4]) - (ua if ua > h2[3] else h2[3])
                            if ov2 >= 4:
                                lo = ua if ua > h2[3] else h2[3]
                                if solid is None or solid(lo, lo + ov2, v, h2[5]):
                                    stems.append(((a, b), (h2[0], h2[1])))
                                    matched = True
                        j += 1
                    if matched:
                        break
                    idx = j
                    continue
                # a short opposite-facing notch where another stroke joins does not end
                # the stem; a substantial one does
                if ov >= min_notch:
                    break
            idx += 1
    return stems


OUTLIER = 1.8      # a band this many times the glyph's median stem is suspect ...


def _solid_fn(ink, transpose):
    """solid(u0, u1, v0, v1): the band between two paired edges is ink throughout.
    Rejects pairs that span a white gap: a bottom edge whose ray upward leaves the
    ink at some other (curved or slanted, hence not 'flat') boundary first.
    Probes the centre point first, then groups queries by y height so ink_fn reuses
    its scanline crossings."""
    if transpose:
        def solid(u0, u1, v0, v1):
            du = (u1 - u0) * 0.25
            dv = (v1 - v0) / 6.0
            if not ink((v0 + dv * 3, u0 + du * 2)):
                return False
            for i in (1, 2, 3):
                u = u0 + du * i
                for j in (1, 2, 3, 4, 5):
                    if i == 2 and j == 3:
                        continue
                    if not ink((v0 + dv * j, u)):
                        return False
            return True
    else:
        def solid(u0, u1, v0, v1):
            du = (u1 - u0) * 0.25
            dv = (v1 - v0) / 6.0
            if not ink((u0 + du * 2, v0 + dv * 3)):
                return False
            for j in (1, 2, 3, 4, 5):
                w = v0 + dv * j
                for i in (1, 2, 3):
                    if i == 2 and j == 3:
                        continue
                    if not ink((u0 + du * i, w)):
                        return False
            return True
    return solid


def _prune(Q, stems):
    """... and is dropped when it is also thicker than its overlap, i.e. the end of
    a stroke running the other way rather than a stroke along this axis."""
    if len(stems) < 3:
        return stems
    th = []
    for (ba, bb), (ta, tb) in stems:
        t = (Q[ta][1] + Q[tb][1] - Q[ba][1] - Q[bb][1]) * 0.5
        ov = (min(max(Q[ba][0], Q[bb][0]), max(Q[ta][0], Q[tb][0]))
              - max(min(Q[ba][0], Q[bb][0]), min(Q[ta][0], Q[tb][0])))
        th.append((t, ov))
    med = sorted(t for t, _ in th)[len(th) // 2]
    return [s for s, (t, ov) in zip(stems, th) if not (t > OUTLIER * med and t > ov)]


def detect(P, edges, cjk, max_stem, visible, ink=None, vertical=False, soft=()):
    """(horizontal stems, vertical stems) of a glyph; vertical only for CJK, or
    with vertical=True (narrowed Latin; its horizontal stems stay unpruned). `soft`:
    near-straight curves (near_vertical) that may also bound a vertical stem."""
    h = find_stems(P, edges, +1, max_stem, visible,
                   _solid_fn(ink, False) if ink else None)
    if not cjk and not vertical:
        return h, []
    Q = [(y, x) for x, y in P]
    v = find_stems(Q, edges, -1, max_stem, visible, _solid_fn(ink, True) if ink else None,
                   soft=soft)
    return (_prune(P, h) if cjk else h), _prune(Q, v)
