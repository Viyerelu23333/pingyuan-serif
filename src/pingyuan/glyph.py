"""Per-glyph processing, shared by the variable and the static builders.

`process(recs, ts, adv, p, rule)` takes the outline of one glyph at one or more weight
positions (RecordingPen values with identical point structure, e.g. the two
masters of a variable font, or a single static weight) and returns the new
outlines as lists of (op, args) with integer coordinates, again structurally
identical across the inputs.
"""
import math
from fontTools.pens.recordingPen import RecordingPen
from .outline import (
    contours_from_rec, flat_points, rebuild, draw,
    line_segments, edge_visibility, ink_fn, handles, neighbours,
)
from .stems import detect, near_vertical
from .mapping import transform, rigid as rigid_map, uniform as uniform_map
from . import categories as cat_
from . import widths
from .rings import find as ring_find
from . import corners as rc


def _rounded(rec):
    return [(op, tuple([(round(x), round(y)) for x, y in args])) for op, args in rec.value]


def _drop_degenerate(outs):
    """remove segments that end where they start in every master (after rounding a
    very short segment, or a tiny curve loop at most 2 units across): they draw
    nothing and only confuse autohinters. outs: [ops per master], same structure."""
    keep = []
    curs = [None] * len(outs)
    for i, ops in enumerate(zip(*outs)):
        op = ops[0][0]
        drop = op in ('lineTo', 'curveTo')
        for m, (_, args) in enumerate(ops):
            if op in ('lineTo', 'curveTo'):
                c = curs[m]
                if c is None or args[-1] != c or any(abs(x - c[0]) > 2 or abs(y - c[1]) > 2 for x, y in args):
                    drop = False
            if args:
                curs[m] = args[-1]
        if not drop:
            keep.append(i)
    if len(keep) != len(outs[0]):
        outs = [[ops[i] for i in keep] for ops in outs]
    return _drop_spikes(outs)


def _drop_spikes(outs):
    """remove out-and-back line pairs (A -> B -> A) found in every master: a small
    notch flattened by the squash; it has no area, and the CFF encoder would turn
    it into a zero-length segment."""
    while True:
        n = len(outs[0])
        hit = None
        for i in range(1, n - 1):
            ok = True
            for ops in outs:
                (_, a0), (o1, _), (o2, a2) = ops[i - 1], ops[i], ops[i + 1]
                if not (o1 == 'lineTo' and o2 == 'lineTo' and a0 and a2[0] == a0[-1]):
                    ok = False
                    break
            if ok:
                hit = i
                break
        if hit is None:
            return _drop_backtracks(outs)
        outs = [ops[:hit] + ops[hit + 2:] for ops in outs]


def _drop_backtracks(outs, short=2.5):
    """remove a line of a unit or two that runs back against both its neighbours
    (a zig the rounding made where two points nearly met: …curve to (425, 597),
    line to (423, 597), curve on to the right): a tiny self-intersection. Only
    where every master has it, and not where the next segment is a horizontal or
    vertical line that would then lean; the next segment starts where the line did."""
    def unit(dx, dy):
        n = math.hypot(dx, dy)
        return (dx / n, dy / n) if n > 1e-9 else None

    def zig(ops, i):
        (_, a0), (o1, a1), (o2, a2) = ops[i - 1], ops[i], ops[i + 1]
        if o1 != 'lineTo' or not a0 or o2 not in ('lineTo', 'curveTo') or not a2:
            return False
        p0, p1 = a0[-1], a1[0]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        if dx * dx + dy * dy > short * short:
            return False
        line = unit(dx, dy)
        # the direction the previous segment arrives in, the next one leaves in
        before = ops[i - 2][1][-1] if len(a0) == 1 and i >= 2 and ops[i - 2][1] else (a0[-2] if len(a0) > 1 else None)
        prev = unit(p0[0] - before[0], p0[1] - before[1]) if before is not None else None
        nxt = unit(a2[0][0] - p1[0], a2[0][1] - p1[1])
        if line is None or prev is None or nxt is None:
            return False
        if prev[0] * line[0] + prev[1] * line[1] > -0.7 or line[0] * nxt[0] + line[1] * nxt[1] > -0.7:
            return False                             # an ordinary corner, not a zig
        if o2 == 'lineTo':
            q = a2[0]
            if (abs(q[1] - p1[1]) < 0.5 and abs(q[1] - p0[1]) >= 0.5) or \
                    (abs(q[0] - p1[0]) < 0.5 and abs(q[0] - p0[0]) >= 0.5):
                return False                         # an axis line would lean
        return True
    i = 1
    while i < len(outs[0]) - 1:
        if all(zig(ops, i) for ops in outs):
            outs = [ops[:i] + ops[i + 1:] for ops in outs]
        else:
            i += 1
    # contours left without a segment: their moveTo and closePath go too
    keep = [j for j in range(len(outs[0]))
            if not (outs[0][j][0] == 'moveTo' and j + 1 < len(outs[0]) and outs[0][j + 1][0] in ('closePath', 'endPath'))
            and not (outs[0][j][0] in ('closePath', 'endPath') and j > 0 and outs[0][j - 1][0] == 'moveTo')]
    if len(keep) != len(outs[0]):
        outs = [[ops[j] for j in keep] for ops in outs]
    return outs


def _ranges(cs):
    """flat-index range of every contour"""
    out, base = [], 0
    for c in cs:
        n = sum(len(pts) for _, pts in c)
        out.append((base, base + n))
        base += n
    return out


def _dot_ranges(cs):
    """flat-index range of every contour, if all of them are small round dots."""
    out, base = [], 0
    for c in cs:
        pts = [q for _, ps in c for q in ps]
        xs = [x for x, _ in pts]; ys = [y for _, y in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if not (20 <= w <= 260 and 20 <= h <= 260 and 0.75 <= w / h <= 1.33):
            return None
        out.append((base, base + len(pts)))
        base += len(pts)
    return out


class IncompatibleMasters(ValueError):
    """the masters of a variable glyph do not have the same points."""


def map_points(recs, ts, adv, p, rule=False, rigid=False, rings=False, cat=None, dots=False,
               latin_rings=None, narrow=None):
    """The mapped points of every master, before the corners are rounded:
    (contours, source points, new points, number of horizontal stems), or None
    for an empty glyph. Flags as in process(); qa-outline checks these points."""
    css = [contours_from_rec(r) for r in recs]
    if not css[0]:
        return None
    Ps = [flat_points(c) for c in css]
    n0 = len(Ps[0])
    if any(len(P) != n0 for P in Ps):
        raise IncompatibleMasters('incompatible masters')
    cs0, P0 = css[0], Ps[0]
    if cat is None:
        cat = cat_.HAN if adv in p.cjk_widths else cat_.LATIN
    zg, thicken, uni = cat_.behaviour(cat, adv, p)
    if rule:
        zg = 0.0
    # face_width: full-width ideographs, kana and hangul, whatever their expansion
    face = cat_.face(cat, adv, p, rule)
    # stems are found in every master with its own max_stem, as a static font of
    # that weight would: a stroke too thick to count as a stem in ExtraLight may be
    # one in Heavy (and the reverse). The points stay the same, so the masters
    # still interpolate.
    # Box-drawing lines have the same thickness in every source weight (━ 120,
    # ─ 40): they use the heavy end's limit everywhere, so ━ is not flattened in
    # the light weights while ┃ keeps its width.
    edges = line_segments(cs0)                   # index pairs: the same in every master
    stems = []
    for cs, P, t in zip(css, Ps, ts):
        ink = ink_fn(cs)
        ms = p.at('max_stem', 1.0) if rule else p.at('max_stem', t)
        soft = near_vertical(cs, P) if cat in (cat_.LATIN, cat_.WIDE) and not rule else ()
        stems.append(detect(P, edges, face, ms, edge_visibility(cs, P, ink), ink,
                            vertical=narrow is not None, soft=soft))
    hst = stems[0][0]
    dot_ranges = _dot_ranges(cs0) if dots and not rigid else None
    if rigid:
        # a round mark as tall as the capitals (© ℗) scales with the squash, level with
        # the letters; the dots of punctuation by rigid_scale
        ys = [y for _, y in P0]
        sc = (p.squash, p.squash) if cat in (cat_.LATIN, cat_.WIDE) and ys and max(ys) - min(ys) > 400 else None
        Qs = [rigid_map(P, adv, t, p, zg=zg, narrow=narrow, face=face, scale=sc) for P, t in zip(Ps, ts)]
    elif dot_ranges:
        Qs = []
        for P, t in zip(Ps, ts):
            Q = list(P)
            for a, b in dot_ranges:
                Q[a:b] = rigid_map(P[a:b], adv, t, p, zg=zg, narrow=narrow, face=face)
            Qs.append(Q)
    elif uni and not rule:
        Qs = [uniform_map(P, adv, p) for P in Ps]
    else:
        Qs = []
        found = ring_find(cs0, P0) if (rings and p.rigid_rings) else []
        use_latin_ring = (cat == cat_.LATIN) if latin_rings is None else bool(latin_rings)
        prs = False
        plans = None
        ck_name = {cat_.LATIN: 'latin_curve_compensation', cat_.WIDE: 'latin_curve_compensation',
                   cat_.KANA: 'kana_curve_compensation', cat_.HANGUL: 'hangul_curve_compensation'}.get(
                       cat, 'curve_compensation')
        cks = [p.at(ck_name, t) for t in ts]
        narrowed = narrow is not None and narrow[0] < 1.0      # widths gives the bowls their width back
        if not rule and (narrowed or any(ck > 0 for ck in cks)):
            plans = [widths.plan(cs, P, {i for st in h + v for e in st for i in e},
                                 p.width_max * p.at('max_stem', t))
                     if ck > 0 or narrowed else ([], [])
                     for cs, P, t, ck, (h, v) in zip(css, Ps, ts, cks, stems)]
            prs = any(pl[1] for pl in plans)
        # Topology is identical across all masters: compute handles & neighbours once
        hs0 = handles(cs0)
        nbr0 = neighbours(cs0, n0)
        ranges = _ranges(cs0)
        anchor = ranges if cat in (cat_.LATIN, cat_.WIDE) and not rule else None
        for m, (P, t) in enumerate(zip(Ps, ts)):
            info = {}
            Q = transform(P, *stems[m], adv, t, p, thicken=thicken and not rule, zg=zg, info=info,
                          hs=hs0, nbr=nbr0, line_segs=edges, narrow=narrow, anchor=anchor, face=face)
            if prs:
                Q = widths.apply(P, Q, plans[m][0], plans[m][1], info, p, t, k=cks[m], ranges=ranges)
            for o, i in found:
                (a0, b0), (a1, b1) = ranges[o], ranges[i]
                idx = list(range(a0, b0)) + list(range(a1, b1))
                # Latin ring accents (Å å …) only lose height, to match the squashed
                # letters; kana handakuten, ° and ℃ stay round
                kana_ring = cat == cat_.KANA and not use_latin_ring
                sc = tuple(p.latin_ring_scale) if use_latin_ring else \
                    (p.ring_scale, p.ring_scale) if kana_ring else None
                R = rigid_map([P[k] for k in idx], adv, t, p, inner_edge=True, zg=zg, scale=sc, narrow=narrow, face=face,
                              anchor=p.ring_anchor if kana_ring else None)
                for k, q in zip(idx, R):
                    Q[k] = q
            Qs.append(Q)

    return css, Ps, Qs, len(hst)


def process(recs, ts, adv, p, rule=False, rigid=False, rings=False, cat=None, dots=False, latin_rings=None,
            narrow=None):
    """rule=True for box drawing, block elements and long dashes: no stroke
    thickening, no inner-space expansion, and corners on the em box stay square.
    rigid=True for dot punctuation: moved with the squash but not distorted.
    rings=True: small free-standing rings in the glyph (handakuten …) are treated
    like dot punctuation, the rest of the glyph as usual.
    latin_rings: True for Latin ring accents (Å å Ů ů ˚), False for circular rings (° ℃ ぱ).
    dots=True for ellipses and leaders: if every contour is a small round dot, each
    dot is treated like dot punctuation about its own centre.
    cat: the glyph's category (categories.py); None = guess from the advance.
    narrow: (w, x0) for proportional Latin when `latin_width` != 1: scaled by w
    about x0 horizontally, vertical stems keep their width."""
    mp_ = map_points(recs, ts, adv, p, rule, rigid, rings, cat, dots, latin_rings, narrow)
    if mp_ is None:
        return None
    css, _, Qs, n_hst = mp_
    news = [rebuild(cs, Q) for cs, Q in zip(css, Qs)]
    # a Latin letter that happens to be 1000 wide (@ in Heavy) is still Latin
    cjk = adv in p.cjk_widths and (cat or cat_.HAN) != cat_.LATIN
    pens = [RecordingPen() for _ in news]
    scale = 1.0 if cjk else p.round_scale_other
    if p.round_corners and (cjk or p.round_scope == 'all') and scale > 0:
        # Use summed-winding y-binned ink_fn so enclosed components (国/國/回) and
        # counter walls remain visible while overlapping contours stay suppressed.
        hidden = ink_fn(news[0]) if len(news[0]) > 1 else None
        # rule glyphs: edges running along the em box join the neighbouring
        # glyph and must stay square
        ys = [p.squash_center + (y - p.squash_center) * p.squash for y in p.em_box]

        def keep_sharp(a, q, b):
            # the corner and one of its neighbours lie on the same em-box line,
            # i.e. an edge of the glyph runs along the box (a stroke tip that
            # merely touches the box is still rounded)
            for k, vals in ((0, (0, adv)), (1, ys)):
                for v in vals:
                    if abs(q[k] - v) <= 1 and (abs(a[k] - v) <= 1 or abs(b[k] - v) <= 1):
                        return True
            return False
        for k in range(len(news[0])):
            s0, close = rc.to_cyclic(news[0][k])
            if s0 is None:
                continue
            chosen = rc.select_corners(s0, p, hidden, keep_sharp if rule else None)
            for m, (new, t) in enumerate(zip(news, ts)):
                segs = s0 if m == 0 else rc.to_cyclic(new[k], close)[0]
                st, out = rc.apply(segs, chosen, t, p, scale)
                rc.draw_cyclic(st, out, pens[m])
    else:
        for new, pen in zip(news, pens):
            draw(new, pen)
    if p.split_extrema > 0:
        for pen, val in zip(pens, _split_extrema([pen.value for pen in pens], p.split_extrema)):
            pen.value = val
    return _drop_degenerate([_rounded(pen) for pen in pens]), n_hst


def _split_extrema(values, min_over, min_len=3.0):
    """values: the recordings of the masters (same structure). A curve whose
    extreme (in x or y) lies inside it, beyond its ends by more than min_over
    units in the first master, is split there, in every master at the same t: an
    extreme on a point is what hinting aligns to (a rounded tip of a stroke has
    its top inside the arc). Pieces shorter than min_len are not made."""
    from fontTools.misc.bezierTools import solveQuadratic, splitCubicAtT
    outs = [[] for _ in values]
    cur = [None] * len(values)
    for i, rec0 in enumerate(values[0]):
        op, args = rec0
        if op == 'curveTo' and len(args) == 3 and cur[0] is not None:
            p0, p1, p2, p3 = cur[0], *args
            ts = []
            for k in (0, 1):
                a = 3 * (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k])
                b = 6 * (p0[k] - 2 * p1[k] + p2[k])
                c = 3 * (p1[k] - p0[k])
                for t in solveQuadratic(a, b, c):
                    if 0.0 < t < 1.0:
                        m = 1 - t
                        v = m * m * m * p0[k] + 3 * m * m * t * p1[k] + 3 * m * t * t * p2[k] + t * t * t * p3[k]
                        if max(v - max(p0[k], p3[k]), min(p0[k], p3[k]) - v) > min_over:
                            ts.append(t)
            ts = sorted(ts)
            ts = [t for j, t in enumerate(ts) if j == 0 or t - ts[j - 1] > 1e-3]   # x and y extremes at one t: one split
            if ts:
                pieces = splitCubicAtT(p0, p1, p2, p3, *ts)
                if all(math.dist(q[0], q[3]) >= min_len for q in pieces):
                    for m, val in enumerate(values):
                        _, am = val[i]
                        qs = splitCubicAtT(cur[m], *am, *ts) if m else pieces
                        for q in qs:
                            outs[m].append(('curveTo', tuple(q[1:])))
                        cur[m] = am[-1]
                    continue
        for m, val in enumerate(values):
            om, am = val[i]
            outs[m].append((om, am))
            if am:
                cur[m] = am[-1]
    return outs
