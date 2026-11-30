"""Small free-standing rings (the handakuten of ぱ パ ゜ ﾟ, the ring of ℃ …).

Like dot punctuation they are moved with the squash but keep their own round
shape, so they do not turn into ellipses with uneven sides."""


def _bezier_area(c, P, a):
    """signed area of one contour (flat point index range starting at a)."""
    pts, i = [], a
    for t, seg in c:
        n = len(seg)
        q = P[i:i + n]; i += n
        if t == 'curve' and pts:
            p0 = pts[-1]
            for k in range(1, 9):
                u = k / 8.0
                v = 1 - u
                pts.append((v * v * v * p0[0] + 3 * v * v * u * q[0][0] + 3 * v * u * u * q[1][0] + u * u * u * q[2][0],
                            v * v * v * p0[1] + 3 * v * v * u * q[0][1] + 3 * v * u * u * q[1][1] + u * u * u * q[2][1]))
        else:
            pts.append(q[-1])
    s = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        s += x0 * y1 - x1 * y0
    return s / 2.0


def find(cs, P, size=(140.0, 330.0), aspect=(0.8, 1.25)):   # ℃ Heavy: 302 x 306
    """-> list of (outer, inner) contour indices forming small round rings that no
    other contour touches."""
    ranges, base = [], 0
    for c in cs:
        n = sum(len(pts) for _, pts in c)
        ranges.append((base, base + n)); base += n
    boxes, round_ = [], []
    for k, (a, b) in enumerate(ranges):
        xs = [x for x, _ in P[a:b]]; ys = [y for _, y in P[a:b]]
        bb = (min(xs), min(ys), max(xs), max(ys))
        boxes.append(bb)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        ok = w > 0 and h > 0 and aspect[0] <= w / h <= aspect[1]
        if ok:
            fill = abs(_bezier_area(cs[k], P, a)) / (w * h)
            ok = 0.72 <= fill <= 0.84            # pi/4 = 0.785 for an ellipse
        round_.append(ok)

    def inside(i, j):   # box i strictly inside box j
        bi, bj = boxes[i], boxes[j]
        return bi[0] > bj[0] and bi[1] > bj[1] and bi[2] < bj[2] and bi[3] < bj[3]

    def samples(k):
        a = ranges[k][0]
        out, i, prev = [], a, None
        for t, seg in cs[k]:
            q = P[i:i + len(seg)]; i += len(seg)
            if prev is not None:
                if t == 'curve':
                    for s_ in range(1, 17):
                        u = s_ / 16.0; v = 1 - u
                        out.append((v * v * v * prev[0] + 3 * v * v * u * q[0][0] + 3 * v * u * u * q[1][0] + u * u * u * q[2][0],
                                    v * v * v * prev[1] + 3 * v * v * u * q[0][1] + 3 * v * u * u * q[1][1] + u * u * u * q[2][1]))
                else:
                    n = max(1, int(max(abs(q[-1][0] - prev[0]), abs(q[-1][1] - prev[1])) / 8))
                    out += [(prev[0] + (q[-1][0] - prev[0]) * s_ / n, prev[1] + (q[-1][1] - prev[1]) * s_ / n)
                            for s_ in range(1, n + 1)]
            else:
                out.append(q[-1])
            prev = q[-1]
        first = P[a]
        n = max(1, int(max(abs(first[0] - prev[0]), abs(first[1] - prev[1])) / 8))
        out += [(prev[0] + (first[0] - prev[0]) * s_ / n, prev[1] + (first[1] - prev[1]) * s_ / n) for s_ in range(1, n + 1)]
        return out

    def touch(i, j, m=3.0):
        """does contour j come within the (slightly grown) ring i?"""
        bi, bj = boxes[i], boxes[j]
        if bi[2] + m < bj[0] or bj[2] + m < bi[0] or bi[3] + m < bj[1] or bj[3] + m < bi[1]:
            return False
        cx, cy = (bi[0] + bi[2]) / 2, (bi[1] + bi[3]) / 2
        rx, ry = (bi[2] - bi[0]) / 2 + m, (bi[3] - bi[1]) / 2 + m
        return any(((x - cx) / rx) * ((x - cx) / rx) + ((y - cy) / ry) * ((y - cy) / ry) <= 1
                   for x, y in samples(j))

    out = []
    for o in range(len(cs)):
        w, h = boxes[o][2] - boxes[o][0], boxes[o][3] - boxes[o][1]
        if not round_[o] or not (size[0] <= w <= size[1] and size[0] <= h <= size[1]):
            continue
        inner = [i for i in range(len(cs)) if i != o and round_[i] and inside(i, o)]
        if len(inner) != 1:
            continue
        i = inner[0]
        if any(touch(o, k) for k in range(len(cs)) if k not in (o, i)):
            continue
        out.append((o, i))
    return out
