"""Automated checks.

counters  Render each CJK glyph of the new font and of a 'plain squash' reference
          at the given weights and count enclosed white regions; a glyph that has
          fewer counters than the reference has strokes touching / filled gaps.
outline   Map the source with the build's own glyph.map_points (stems per master,
          rings, dots, Latin narrowing; everything but the corner rounding) and
          compare with the source outline:
            tilt_h / tilt_v  a straight horizontal / vertical edge became slanted
            step             touching collinear edges ended at different heights
            kink             a smooth joint (< 8 deg) now turns > 20 deg
            flip             a straight segment reversed direction
            curve            a curve handle changed length by < 0.6x or > 1.7x
                             compared with the plain squash
sheet     Contact sheet of flagged glyphs (reference grey, new black, marks).
"""
import ctypes, math, os, tempfile
import multiprocessing as mp
import numpy as np
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import RecordingPen
from .mapping import base_maps
from . import categories as cat_
from . import build, glyph, procs


# ------------------------------------------------------------------ counters
def _ft_face(path, wght, px):
    import freetype
    f = freetype.Face(str(path))
    f.set_char_size(px * 64)
    try:
        f.set_var_design_coords((wght,))
    except Exception:
        pass                          # static font
    return f


def _render(face, cp, px):
    import freetype
    face.load_char(chr(cp), freetype.FT_LOAD_RENDER | freetype.FT_LOAD_NO_HINTING)
    bm = face.glyph.bitmap
    a = np.zeros((px * 2, px * 2), np.uint8)
    if bm.width and bm.rows:
        g = np.frombuffer(ctypes.string_at(bm._FT_Bitmap.buffer, bm.rows * bm.pitch),
                          np.uint8).reshape(bm.rows, bm.pitch)[:, :bm.width]
        top, left = int(px * 1.2) - face.glyph.bitmap_top, face.glyph.bitmap_left + px // 4
        _blit(a, g, top, left)
    return a > 110


def _blit(dst, src, top, left):
    """copy src into dst at (top, left), clipping on every side (also negative offsets)."""
    sy, sx = max(0, -top), max(0, -left)
    dy, dx = max(0, top), max(0, left)
    h = min(src.shape[0] - sy, dst.shape[0] - dy)
    w = min(src.shape[1] - sx, dst.shape[1] - dx)
    if h > 0 and w > 0:
        dst[dy:dy + h, dx:dx + w] = src[sy:sy + h, sx:sx + w]


def _holes(ink, minsize):
    from scipy import ndimage
    lab, n = ndimage.label(~ink)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])))
    sizes = ndimage.sum(np.ones_like(lab), lab, range(1, n + 1))
    return sum(1 for i in range(1, n + 1) if i not in border and sizes[i - 1] >= minsize)


_CW = {}


def _cnt_init(reference, new, weights, px):
    _CW['faces'] = {w: (_ft_face(reference, w, px), _ft_face(new, w, px)) for w in weights}
    _CW['px'] = px


def _cnt_work(cp):
    px = _CW['px']
    return [[cp, w, _holes(_render(fr, cp, px), 20), _holes(_render(fn, cp, px), 3)]
            for w, (fr, fn) in _CW['faces'].items()]


def counters(reference, new, weights, cjk_widths=(1000, 966), px=128, shard=(0, 1), workers=1):
    f = TTFont(new, lazy=True)
    cmap, hm = f.getBestCmap(), f['hmtx']
    chars = sorted(c for c, g in cmap.items() if hm[g][0] in cjk_widths)[shard[0]::shard[1]]
    f.close()
    if workers <= 1 or len(chars) <= 500:
        res = []
        for w in weights:
            fr, fn = _ft_face(reference, w, px), _ft_face(new, w, px)
            for cp in chars:
                a, b = _render(fr, cp, px), _render(fn, cp, px)
                res.append([cp, w, _holes(a, 20), _holes(b, 3)])
        return res
    method = procs.start_method()
    pool = mp.get_context(method).Pool(workers, initializer=procs.init,
                                       initargs=(_cnt_init, str(reference), str(new), list(weights), px))
    ok = False
    try:
        res = [row for rows in pool.imap(_cnt_work, chars, chunksize=64) for row in rows]
        ok = True
    finally:
        procs.close(pool, ok)
    return res


# ------------------------------------------------------------------ outline
def _structure(cs):
    res, base = [], 0
    for c in cs:
        segs, idx, start = [], base + 1, base
        prev = start
        for t, pts in c[1:]:
            ids = list(range(idx, idx + len(pts)))
            segs.append((t, prev, ids))
            prev = ids[-1]
            idx += len(pts)
        if prev != start:
            segs.append(('line', prev, [start]))
        res.append(segs)
        base = idx
    return res


def _turn(a, b):
    d = abs(math.atan2(a[1], a[0]) - math.atan2(b[1], b[0]))
    return math.degrees(min(d, 2 * math.pi - d))


def _tangents(P, seg):
    t, s, ids = seg
    pts = [P[s]] + [P[i] for i in ids]
    nz = lambda a, b: (b[0] - a[0], b[1] - a[1])
    out_t = next((nz(pts[0], q) for q in pts[1:] if q != pts[0]), None)
    in_t = next((nz(q, pts[-1]) for q in reversed(pts[:-1]) if q != pts[-1]), None)
    return out_t, in_t


def _plain(P, adv, t, p, zg=None, narrow=None, face=None):
    """P under the plain maps of the build (squash + inner-space expansion, Latin
    narrowing; no stems)."""
    gx, gy = base_maps(adv, t, p, zg, narrow, face)
    return [(gx(x), gy(y)) for x, y in P]


def _check(P, N, R, struct, m, squash=0.8):
    issues = []
    hedges = []
    for segs in struct:
        for t, s, ids in segs:
            if t == 'curve':
                for ci, ai in ((ids[0], s), (ids[1], ids[2])):
                    lr = math.hypot(R[ci][0] - R[ai][0], R[ci][1] - R[ai][1])
                    ln = math.hypot(N[ci][0] - N[ai][0], N[ci][1] - N[ai][1])
                    if lr >= 20 and not (0.6 <= ln / lr <= 1.7):
                        issues.append(['curve', m, N[ci][0], N[ci][1], round(ln / lr, 2)])
                continue
            e = ids[-1]
            (x0, y0), (x1, y1) = P[s], P[e]
            (u0, v0), (u1, v1) = N[s], N[e]
            if abs(y1 - y0) <= 1 and abs(x1 - x0) >= 15:
                tilt = abs(v1 - v0) - abs(y1 - y0) * squash
                if tilt > 2.5:
                    issues.append(['tilt_h', m, (u0 + u1) / 2, (v0 + v1) / 2, round(tilt, 1)])
                hedges.append((y0, min(x0, x1), max(x0, x1), (v0 + v1) / 2, (u0 + u1) / 2))
            if abs(x1 - x0) <= 1 and abs(y1 - y0) >= 15:
                tilt = abs(u1 - u0) - abs(x1 - x0)
                if tilt > 2.5:
                    issues.append(['tilt_v', m, (u0 + u1) / 2, (v0 + v1) / 2, round(tilt, 1)])
            if math.hypot(x1 - x0, y1 - y0) >= 6 and (x1 - x0) * (u1 - u0) + (y1 - y0) * (v1 - v0) < 0:
                issues.append(['flip', m, (u0 + u1) / 2, (v0 + v1) / 2, 99])
        n = len(segs)
        for i in range(n):
            a, b = segs[i], segs[(i + 1) % n]
            _, inP = _tangents(P, a); outP, _ = _tangents(P, b)
            _, inN = _tangents(N, a); outN, _ = _tangents(N, b)
            if None in (inP, outP, inN, outN):
                continue
            t0, t1 = _turn(inP, outP), _turn(inN, outN)
            # a turn on an edge of a few units is not visible (and its tangent is noise)
            if min(math.dist(N[a[1]], N[a[2][-1]]), math.dist(N[b[1]], N[b[2][-1]])) < 6:
                continue
            if t0 < 8 and t1 > 20:
                q = N[a[2][-1]]
                issues.append(['kink', m, q[0], q[1], round(t1 - t0, 1)])
    hedges.sort()
    for i in range(len(hedges)):
        for j in range(i + 1, len(hedges)):
            a, b = hedges[i], hedges[j]
            if b[0] - a[0] > 1:
                break
            if max(a[1], b[1]) - min(a[2], b[2]) <= 40 and abs(a[3] - b[3]) > 3:
                issues.append(['step', m, (a[4] + b[4]) / 2, (a[3] + b[3]) / 2, round(abs(a[3] - b[3]), 1)])
    return issues


WEIGHTS = {'tilt_h': 1.0, 'tilt_v': 1.0, 'step': 1.5, 'kink': 0.4, 'flip': 3.0, 'curve': 8.0}

_QW = {}


def _qa_spawn_init(path, font_number, state):
    font = TTFont(path, fontNumber=font_number, lazy=True)
    order = state.pop('order', None)
    if order is not None:
        font.setGlyphOrder(order)
    variable = 'CFF2' in font
    ts = state['ts']
    gss = ([font.getGlyphSet(location={'wght': t}, normalized=True) for t in ts]
           if variable else [font.getGlyphSet()])
    _QW.update(state, font=font, gss=gss, hm=font['hmtx'])


def _qa_work(g):
    p, ts, gss, hm, cats, rev = _QW['p'], _QW['ts'], _QW['gss'], _QW['hm'], _QW['cats'], _QW['rev']
    adv = hm[g][0]
    zg, _, uni = cat_.behaviour(cats[g], adv, p)
    rule = g in _QW['rule']
    if uni and not rule:
        return None
    recs = []
    for gs in gss:
        r = RecordingPen(); gs[g].draw(r); recs.append(r)
    c = _QW['narrow'].get(g)
    narrow = None if c is None else (p.latin_width, adv / 2.0 if c else 0.0)
    lr = _QW['latin_rings']
    try:
        # the same mapping as the build (glyph.process), before the corners
        res = glyph.map_points(recs, ts, adv, p, rule=rule, rigid=g in _QW['rigid'], rings=g in _QW['rings'],
                               cat=cats[g], dots=g in _QW['dots'], latin_rings=g in lr, narrow=narrow)
    except glyph.IncompatibleMasters:
        return None
    if res is None:
        return None
    css, Ps, Qs, _ = res
    st = _structure(css[0])
    iss = []
    for m, (P, N, t) in enumerate(zip(Ps, Qs, ts)):
        iss += _check(P, N, _plain(P, adv, t, p, 0.0 if rule else zg, narrow, cat_.face(cats[g], adv, p, rule)), st, m, p.squash)
    if not iss:
        return None
    score = sum(WEIGHTS[k] * min(mag, 20) for k, _, _, _, mag in iss)
    return {'g': g, 'uni': rev.get(g), 'adv': adv, 'score': round(score, 1),
            'issues': [[k, m, round(x), round(y), mag] for k, m, x, y, mag in iss]}


def outline(src_font, p, ts, shard=(0, 1), workers=1):
    """src_font: the SOURCE font (variable: ts=(0,1) masters; static: ts=(t,))."""
    font = src_font
    variable = 'CFF2' in font
    gss = ([font.getGlyphSet(location={'wght': t}, normalized=True) for t in ts]
           if variable else [font.getGlyphSet()])
    hm = font['hmtx']
    rev = {}
    for cp, g in font.getBestCmap().items():
        rev.setdefault(g, cp)
    flags = build._glyph_flags(font, p)
    cats = flags.pop('cats')
    order = [g for gi, g in enumerate(font.getGlyphOrder()) if gi % shard[1] == shard[0]]
    _QW.clear()
    _QW.update(p=p, ts=ts, gss=gss, hm=hm, cats=cats, rev=rev, **flags)
    try:
        return _outline_run(font, p, ts, order, workers, cats, rev, flags)
    finally:
        _QW.clear()                                  # do not keep the font alive


def _outline_run(font, p, ts, order, workers, cats, rev, flags):
    if workers <= 1 or len(order) <= int(os.environ.get('PINGYUAN_MIN_POOL', '2000')):
        return [r for r in map(_qa_work, order) if r is not None]
    method = procs.start_method()
    tmp = None
    if method == 'fork':
        pool = mp.get_context('fork').Pool(workers, initializer=procs.init)
    else:
        src = getattr(font, '_pingyuan_src', None)
        subsetted = getattr(font, '_pingyuan_subsetted', True)
        if not subsetted and src and os.path.exists(src[0]):
            path, font_number = src
        else:
            fd, path = tempfile.mkstemp(suffix='.otf'); os.close(fd)
            font.save(path)
            font_number = -1
            tmp = path
        state = {'p': p, 'ts': ts, 'cats': cats, 'rev': rev, 'order': font.getGlyphOrder(), **flags}
        pool = mp.get_context(method).Pool(workers, initializer=procs.init,
                                           initargs=(_qa_spawn_init, path, font_number, state))
    ok = False
    try:
        results = [r for r in pool.imap(_qa_work, order, chunksize=64) if r is not None]
        ok = True
    finally:
        procs.close(pool, ok)
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    return results


# ------------------------------------------------------------------ sheets
def _gb2312_level1(c):
    try:
        b = chr(c).encode('gb2312')
        return len(b) == 2 and 0xB0 <= b[0] <= 0xD7
    except Exception:
        return False


def sheet(results, reference, new, out, select='top', limit=48, weight_of_master=(250, 900)):
    """Contact sheet: reference (grey) | new (black) with coloured marks."""
    from PIL import Image, ImageDraw, ImageFont
    from .render import label_font
    r = [x for x in results if x.get('uni')]
    if select == 'common':
        r = [x for x in r if _gb2312_level1(x['uni'])]
    elif select.startswith('type:'):
        r = [x for x in r if any(i[0] == select[5:] for i in x['issues'])]
    r.sort(key=lambda x: -x['score'])
    r = r[:limit]
    E, cols = 150, 4
    cw, ch = 2 * E + 30, E + 52
    LAB = label_font(15)
    im = Image.new('RGB', (cols * cw + 10, max(1, (len(r) + cols - 1) // cols) * ch + 10), 'white')
    d = ImageDraw.Draw(im)
    cache = {}

    def font(path, w):
        if (path, w) not in cache:
            f = ImageFont.truetype(str(path), E)
            try:
                f.set_variation_by_axes([w])
            except Exception:
                pass
            cache[(path, w)] = f
        return cache[(path, w)]
    colours = {'tilt_h': (230, 0, 0), 'tilt_v': (230, 120, 0), 'step': (200, 0, 200),
               'kink': (0, 120, 230), 'flip': (0, 170, 0), 'curve': (0, 160, 160)}
    for i, x in enumerate(r):
        worst = max(x['issues'], key=lambda q: q[4])
        m = worst[1]
        w = weight_of_master[min(m, len(weight_of_master) - 1)]
        X, Y = 5 + (i % cols) * cw, 5 + (i // cols) * ch
        base = Y + 0.80 * E
        c = chr(x['uni'])
        d.text((X, base), c, font=font(reference, w), fill=(150, 150, 150), anchor='ls')
        d.text((X + E + 12, base), c, font=font(new, w), fill=(0, 0, 0), anchor='ls')
        for k, mm, px_, py_, _ in x['issues']:
            if mm != m:
                continue
            cx, cy = X + E + 12 + px_ * E / 1000, base - py_ * E / 1000
            d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=colours[k], width=2)
        kinds = sorted({q[0] for q in x['issues'] if q[1] == m})
        d.text((X, Y + E + 6), f"U+{x['uni']:04X} w{w} {x['score']} {','.join(kinds)}", font=LAB, fill=(90, 90, 90))
    im.save(out)
    return len(r)


def summary(results):
    from collections import Counter
    c = Counter(k for x in results for k, *_ in x['issues'])
    common = sum(1 for x in results if x.get('uni') and _gb2312_level1(x['uni']))
    return {'glyphs': len(results), 'common': common, 'by_type': dict(c)}


def counter_summary(res):
    out = {}
    for w in sorted({x[1] for x in res}):
        rw = [x for x in res if x[1] == w]
        bad = [x for x in rw if x[3] < x[2]]
        out[w] = {'checked': len(rw), 'lost': len(bad),
                  'lost_common': sum(1 for x in bad if _gb2312_level1(x[0]))}
    return out
