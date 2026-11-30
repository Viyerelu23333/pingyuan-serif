"""Builders: variable (two-master CFF2) and static (CFF) fonts."""
import os
import tempfile
import time
import multiprocessing as mp
from fontTools.ttLib import TTFont, TTCollection
from fontTools.ttLib.tables.DefaultTable import DefaultTable
from fontTools.pens.recordingPen import RecordingPen
from fontTools.varLib.models import VariationModel
from fontTools.cffLib.transforms import desubroutinizeCharString
from . import Error
from . import glyph, fontmeta, regions, categories, spacing, charstrings, files, procs
from .categories import rule_glyphs, rigid_glyphs, ring_glyphs, latin_ring_glyphs, dot_glyphs

WEIGHT_NAMES = {'ExtraLight': 250, 'Light': 300, 'Regular': 400, 'Normal': 400, 'Medium': 500,
                'SemiBold': 600, 'Bold': 700, 'Heavy': 900, 'Black': 900}
STYLE_FOR_WEIGHT = {250: 'ExtraLight', 300: 'Light', 400: 'Regular', 500: 'Medium',
                    600: 'SemiBold', 700: 'Bold', 900: 'Heavy'}

_HINT_KEYS = (
    'BlueValues', 'OtherBlues', 'FamilyBlues', 'FamilyOtherBlues',
    'BlueScale', 'BlueShift', 'BlueFuzz',
    'StemSnapH', 'StemSnapV', 'StdHW', 'StdVW',
    'ForceBold', 'LanguageGroup', 'ExpansionFactor',
)

_W = {}   # worker state (inherited through fork or initialised on spawn)


def _log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def open_font(path, index=None, face=None):
    """Open an .otf, or one face of an .otc/.ttc chosen by index or by region and
    optional style: 'SC', 'TW', 'JP', 'KR Bold', 'HK Light' (see regions.py)."""
    pstr = str(path)
    if pstr.lower().endswith(('.ttc', '.otc')):
        if index is None:
            # Lazily inspect only the 'name' table of each face instead of eagerly loading all faces
            coll = TTCollection(path, lazy=True)
            try:
                want = (face or 'SC').split()
                region = regions.normalize(want[0])
                style = ' '.join(want[1:])
                if style.lower() == 'regular':      # the Regular faces carry no style in their name
                    style = ''
                parsed = [regions.parse(f['name'].getDebugName(4)) for f in coll.fonts]
                same = [i for i, (r, s) in enumerate(parsed) if r == region]
                # style given: exact match; otherwise Regular / VF (no style) first
                hits = [i for i in same if parsed[i][1].lower() == style.lower()] if style else \
                       ([i for i in same if parsed[i][1] in ('', 'Regular', 'VF')] or same)
                if not hits:
                    avail = ', '.join(f'{r} {s}'.strip() for r, s in parsed if r)
                    raise Error(f'no face {face!r} in {path}; available: {avail}')
                index = hits[0]
            finally:
                coll.close()
        font = TTFont(path, fontNumber=index, lazy=True)
        font._pingyuan_src = (pstr, index)
        font._pingyuan_subsetted = False
        return font
    font = TTFont(path, lazy=True)
    if face:
        # one face in the file: it has to be the one asked for (build-batch would
        # otherwise make seven "weights" out of one source)
        r, s = regions.parse(font['name'].getDebugName(4))
        want = face.split()
        wr = regions.ALIASES.get(want[0].upper()) if want else None
        ws = ' '.join(want[1:] if wr else want).lower() or 'regular'
        fs = (s or 'Regular').lower()
        if r is not None and ((wr is not None and wr != r) or fs not in (ws, 'vf')):
            font.close()
            raise Error(f'{path} holds {r} {s or "Regular"}, not {face!r}: '
                             'give a collection with that face, or that face\'s own file')
    font._pingyuan_src = (pstr, -1)
    font._pingyuan_subsetted = False
    return font



def _spawn_init(path, font_number, state):
    """worker start-up when processes are spawned (Windows, macOS): lazily reopen the
    source (or temporary) font from disk and rebuild only the glyph sets."""
    font = TTFont(path, fontNumber=font_number, lazy=True)
    # CFF2 fonts keep no glyph names (post format 3): reuse the parent's names
    # instead of letting fontTools invent different ones
    order = state.pop('order', None)
    if order is not None:
        font.setGlyphOrder(order)
    if 'CFF2' in font:
        gs = (font.getGlyphSet(location={'wght': 0.0}, normalized=True),
              font.getGlyphSet(location={'wght': 1.0}, normalized=True))
        css = font['CFF2'].cff.topDictIndex[0].CharStrings
        model = VariationModel([{}, {'wght': 1.0}], axisOrder=['wght'])
        _W.update(state, font=font, gs=gs, css=css, model=model, hm=font['hmtx'])
    else:
        gs = font.getGlyphSet()
        css = font['CFF '].cff.topDictIndex[0].CharStrings
        _W.update(state, font=font, gs=gs, css=css, hm=font['hmtx'])


def _pool(func, items, workers):
    """map func over the glyph names, in `workers` processes when worthwhile.
    Linux forks the current process (the font is shared copy-on-write);
    elsewhere workers lazily open the original source file directly (avoiding
    saving a temporary copy of the full font), falling back to a temp file only
    if the font was subsetted or created in memory."""
    if workers <= 1 or len(items) <= int(os.environ.get('PINGYUAN_MIN_POOL', '2000')):
        return None, map(func, items)
    method = procs.start_method()
    _log(f'{workers} worker processes ({method})')
    if method == 'fork':
        pool = mp.get_context('fork').Pool(workers, initializer=procs.init)
    else:
        font = _W['font']
        src = getattr(font, '_pingyuan_src', None)
        subsetted = getattr(font, '_pingyuan_subsetted', True)
        if not subsetted and src and os.path.exists(src[0]):
            path, font_number = src
        else:
            fd, path = tempfile.mkstemp(suffix='.otf'); os.close(fd)
            font.save(path)
            font_number = -1
            _W['tmp'] = path
        state = {k: v for k, v in _W.items() if k not in ('font', 'gs', 'css', 'model', 'hm', 'tmp')}
        state['order'] = font.getGlyphOrder()
        pool = mp.get_context(method).Pool(workers, initializer=procs.init,
                                           initargs=(_spawn_init, path, font_number, state))
    return pool, pool.imap_unordered(func, items, chunksize=64)


def _collect(func, order, workers, css, record=None, reuse=None, key=None):
    """run func over the glyphs and set the new charstrings: (number transformed,
    max ys, bboxes, glyphs left as they were). The pool is shut down (and the
    temporary font removed) also when a worker fails or the run is interrupted.
    record: {glyph index: (key, bytecode, max y, bbox)} filled in; reuse: such a
    record of a face sharing these outlines, used instead of running func for the
    glyphs whose key (key(glyph name): everything glyph.process is told about the
    glyph) is the same here; the others are run."""
    n, max_ys, bboxes, untouched = 0, {}, {}, []

    def put(g, bc, my, bbox):
        nonlocal n
        if bc is None:
            untouched.append(g)
            return
        css[g].setBytecode(bc)
        max_ys[g] = my
        bboxes[g] = bbox
        n += 1
    pos = {g: i for i, g in enumerate(order)}
    todo = order
    if reuse is not None:
        todo = []
        for i, g in enumerate(order):
            r = reuse.get(i)
            if r is None or key is None or r[0] != key(g):
                todo.append(g)
            else:
                put(g, *r[1:])
        if todo:
            _log(f'{len(order) - len(todo)} glyphs reused, {len(todo)} seen differently here: built')
        if not todo:
            return n, max_ys, bboxes, untouched
    pool, ok = None, False
    try:
        pool, it = _pool(func, todo, workers)
        for i, (g, bc, my, bbox) in enumerate(it):
            if i % 5000 == 0:
                _log(f'{i}/{len(todo)}')
            if record is not None:
                record[pos[g]] = (None if key is None else key(g), bc, my, bbox)
            put(g, bc, my, bbox)
        ok = True
    finally:
        _close(pool, ok)
    return n, max_ys, bboxes, untouched


def _close(pool, ok=True):
    procs.close(pool, ok)
    tmp = _W.pop('tmp', None)
    if tmp:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _region(font, region):
    r = regions.normalize(region) if region else regions.of_font(font)
    if r is None:
        raise Error('cannot tell the region (SC/TC/HK/JP/KR) from the font name: pass --region')
    _log(f'region {r}')
    return r


def _strip_subrs_and_hints(font, untouched):
    """Drop all subroutines and hinting from CFF/CFF2 after all transformed glyphs
    have been replaced with fresh un-subroutinized, un-hinted charstrings.
    Any remaining untouched glyphs are desubroutinized individually first."""
    is_cff2 = 'CFF2' in font
    cff = font['CFF2' if is_cff2 else 'CFF '].cff
    td = cff.topDictIndex[0]
    css = td.CharStrings
    hm = font['hmtx']
    for g in untouched:
        cs = css[g]
        if is_cff2:
            desubroutinizeCharString(cs)
            cs.bytecode = None
        else:
            # Check if truly empty (no outline) vs non-empty untouched
            r = RecordingPen()
            cs.draw(r)
            if not r.value:
                priv = cs.private
                adv = hm[g][0]
                width = None if adv == priv.defaultWidthX else adv - priv.nominalWidthX
                cs.setProgram([width, 'endchar'] if width is not None else ['endchar'])
            else:
                desubroutinizeCharString(cs)
                cs.bytecode = None
    # Delete local Subrs and clear hinting keys on all Private dicts
    privs = [fd.Private for fd in td.FDArray] if hasattr(td, 'FDArray') else [td.Private]
    for priv in privs:
        if hasattr(priv, 'Subrs'):
            del priv.Subrs
        if 'Subrs' in priv.rawDict:
            del priv.rawDict['Subrs']
        for k in _HINT_KEYS:
            if hasattr(priv, k):
                setattr(priv, k, None)
    # Clear global subroutines
    cff.GlobalSubrs.clear()
    if not is_cff2 and not hasattr(td, 'FDArray'):
        td.Encoding = 'StandardEncoding'


def _capture_raw_gsub(font):
    """Save raw GSUB bytes before decompiling GSUB for read-only classification,
    so font.save() does not waste time recompiling an unmodified CJK GSUB table."""
    if not getattr(font, '_pingyuan_subsetted', True) and 'GSUB' in font and not font.isLoaded('GSUB'):
        return font.getTableData('GSUB')
    return None


def _restore_raw_gsub(font, raw_gsub):
    if raw_gsub is not None:
        t = DefaultTable('GSUB')
        t.data = raw_gsub
        font['GSUB'] = t


def _process(g, recs, ts):
    """glyph.process with the glyph's flags from the worker state."""
    lr = _W.get('latin_rings')
    adv = _W['hm'][g][0]
    c = _W.get('narrow', {}).get(g)
    narrow = None if c is None else (_W['p'].latin_width, adv / 2.0 if c else 0.0)
    return glyph.process(recs, ts, adv, _W['p'], rule=g in _W['rule'], rigid=g in _W['rigid'],
                         rings=g in _W['rings'], dots=g in _W['dots'], cat=_W['cats'].get(g),
                         latin_rings=(g in lr) if lr is not None else None, narrow=narrow)


# ------------------------------------------------------------------ variable
def _vf_work(g):
    recs = []
    for gs in _W['gs']:
        r = RecordingPen(); gs[g].draw(r); recs.append(r)
    try:
        res = _process(g, recs, (0.0, 1.0))
    except glyph.IncompatibleMasters:
        _log(f'warning: {g}: masters not compatible, glyph left as in the source')
        return g, None, None, None
    if res is None:
        return g, None, None, None
    outs = res[0]
    my, bbox = charstrings.bounds(outs[0])
    bbox1 = charstrings.bounds(outs[1])[1]                  # the Heavy end: side-bearing variations
    bc = charstrings.variable(g, outs, _W['css'][g], _W['model'])
    return g, bc, my, (bbox, bbox1)


def build_variable(src, dst, p, workers=2, region=None, record=None, reuse=None):
    """src: a two-master Source Han Serif CFF2 variable font (TTFont).
    region: SC/TC/HK/JP/KR; by default read from the source's name.
    record / reuse (see _collect): the regions of Source Han Serif's variable OTC
    share one CFF2 and come out the same glyph for glyph (face_flags; their hmtx
    is the same glyph index for glyph index too, only the names differ), so the
    glyphs of one region can be built once and reused for the others; a glyph
    whose flags or advance differ is built again."""
    font = src
    region = _region(font, region)
    raw_gsub = _capture_raw_gsub(font)
    vs = font['CFF2'].cff.topDictIndex[0].VarStore.otVarStore
    if len(vs.VarRegionList.Region) != 1:
        raise Error('expected a variable font with exactly two masters')
    gs = (font.getGlyphSet(location={'wght': 0.0}, normalized=True),
          font.getGlyphSet(location={'wght': 1.0}, normalized=True))
    css = font['CFF2'].cff.topDictIndex[0].CharStrings
    model = VariationModel([{}, {'wght': 1.0}], axisOrder=['wght'])
    _W.clear()
    try:
        _W.update(font=font, p=p, gs=gs, css=css, model=model, hm=font['hmtx'], **face_flags(font, p))
        tight = [g for g, c in _W['narrow'].items() if not c]
        src_x = [spacing.source_x(m, tight) for m in gs]
        prop_src = fontmeta.proportional_source(font, gs, _W['cats'], p)
        order = font.getGlyphOrder()
        hm = font['hmtx']
        n, max_ys, both, untouched = _collect(_vf_work, order, workers, css, record=record, reuse=reuse,
                                              key=lambda g: _flag_key(_W, hm[g][0], g))
        bboxes = {g: b[0] for g, b in both.items()}
        bboxes1 = {g: b[1] for g, b in both.items()}
        if not getattr(font, '_pingyuan_subsetted', True):
            _strip_subrs_and_hints(font, untouched)
        _log(f'{n} glyphs transformed')
        shifts = {}
        adv0 = dict(font['hmtx'].metrics)            # the advances the outlines were mapped with (both masters)
        _log(f"{spacing.apply_variable(font, _W['cats'], p, bboxes=bboxes, src_x=src_x, shifts=shifts)} Latin glyphs respaced")
        amaps = [_anchor_map(p, float(m), _W['cats'], _W['narrow'], shifts, adv0, m)
                 for m in (0, 1)]
        fontmeta.apply_all(font, font.getGlyphSet(location={'wght': 0.0}, normalized=True), p,
                           variable=True, region=region, max_ys=max_ys, bboxes=bboxes, anchor_maps=amaps,
                           prop_src=prop_src)
        # the Heavy end's boxes, moved like the default master's by the respacing
        for g, rd in shifts.items():
            b = bboxes1.get(g)
            if b is not None and isinstance(rd, (list, tuple)):
                bboxes1[g] = (b[0] + rd[-1], b[1], b[2] + rd[-1], b[3])
        for g in bboxes:
            if bboxes[g] is None:
                bboxes1[g] = None                       # word spaces: no ink
        fontmeta.side_bearing_maps(font, bboxes, bboxes1)
        # nameID 2 is "Regular": set REGULAR like the static non-Bold weights (the
        # source leaves fsSelection 0)
        os2 = font['OS/2']
        os2.fsSelection = (os2.fsSelection & ~((1 << 0) | (1 << 5))) | (1 << 6)
        _restore_raw_gsub(font, raw_gsub)
        files.save(font, dst)
    finally:
        _W.clear()                                  # do not keep the font alive
    _log(f'saved {dst}')


# ------------------------------------------------------------------ static
def _st_work_bc(g):
    """Static worker building & compiling CFF CharString bytecode in parallel."""
    ops = _process_static(g)
    if ops is None:
        return g, None, None, None
    my, bbox = charstrings.bounds(ops)
    return g, charstrings.static(ops, _W['hm'][g][0], _W['css'][g]), my, bbox


def _process_static(g):
    r = RecordingPen(); _W['gs'][g].draw(r)
    res = _process(g, [r], (_W['t'],))
    return None if res is None else res[0][0]


def style_of(font):
    sub = font['name'].getDebugName(17) or font['name'].getDebugName(2) or 'Regular'
    return sub.replace(' ', '')


def build_static(src, dst, p, weight=None, workers=2, region=None):
    """src: a static (CFF) Source Han Serif / Noto Serif CJK face."""
    font = src
    region = _region(font, region)
    raw_gsub = _capture_raw_gsub(font)
    if 'CFF ' not in font:
        raise Error('expected a static CFF font (.otf/.otc)')
    style = style_of(font)
    own = WEIGHT_NAMES.get(style)
    if weight is None:
        weight = own
        if weight is None:
            raise Error(f'unknown weight {style!r}: pass --weight')
    elif own is not None and own != weight:
        raise Error(f'the source is {style} ({own}): --weight {weight} would make a {weight} '
                         'out of its outlines; --weight is for a source whose style name is not known')
    style = STYLE_FOR_WEIGHT.get(weight, style)
    t = p.t_for_weight(weight)
    _log(f'{style} (wght {weight}) -> t = {t:.3f}')
    cff = font['CFF '].cff
    css = cff.topDictIndex[0].CharStrings
    hm = font['hmtx']
    _W.clear()
    try:
        _W.update(font=font, p=p, t=t, gs=font.getGlyphSet(), css=css, hm=hm, **face_flags(font, p))
        src_x = spacing.source_x(_W['gs'], [g for g, c in _W['narrow'].items() if not c])
        prop_src = fontmeta.proportional_source(font, [_W['gs']], _W['cats'], p)
        n, max_ys, bboxes, untouched = _collect(_st_work_bc, font.getGlyphOrder(), workers, css)
        if not getattr(font, '_pingyuan_subsetted', True):
            _strip_subrs_and_hints(font, untouched)
        _log(f'{n} glyphs transformed')
        _finish_static(font, dst, p, weight, style, region, _W['cats'], raw_gsub, max_ys, bboxes, src_x, _W['narrow'],
                       prop_src)
    finally:
        _W.clear()                                  # do not keep the font alive


def _anchor_map(p, t, cats, narrow, shifts, hm, m=None):
    """GPOS anchor -> where the glyph's own mapping and respacing shift put it"""
    from .mapping import base_maps

    def f(g, x, y):
        adv = hm[g][0]
        cat = cats.get(g)
        zg = categories.behaviour(cat, adv, p)[0]
        c = narrow.get(g)
        gx, gy = base_maps(adv, t, p, zg, None if c is None else (p.latin_width, adv / 2.0 if c else 0.0),
                           categories.face(cat, adv, p))
        s = shifts.get(g)
        dx = 0 if s is None else (s[m] if m is not None else s)
        return gx(x) + dx, gy(y)
    return f


def _finish_static(font, dst, p, weight, style, region, cats, raw_gsub, max_ys, bboxes, src_x=None,
                   narrow=None, prop_src=None):
    """everything after the outlines (shared by build_static and build_static_batch):
    weight class / style bits, Latin spacing, font tables, save."""
    os2 = font['OS/2']
    os2.usWeightClass = weight
    sel = os2.fsSelection & ~((1 << 0) | (1 << 5) | (1 << 6))
    # REGULAR (bit 6) goes with nameID 2 = "Regular", which every non-Bold weight
    # has under the RIBBI naming (ExtraLight is "<family> ExtraLight" + "Regular")
    sel |= (1 << 5) if style == 'Bold' else (1 << 6)
    os2.fsSelection = sel
    font['head'].macStyle = 1 if style == 'Bold' else 0
    shifts = {}
    adv0 = dict(font['hmtx'].metrics)            # the advances the outlines were mapped with
    _log(f"{spacing.apply_static(font, cats, p, bboxes=bboxes, src_x=src_x, shifts=shifts)} Latin glyphs respaced")
    amap = _anchor_map(p, p.t_for_weight(weight), cats, narrow or {}, shifts, adv0)
    fontmeta.apply_all(font, font.getGlyphSet(), p, style=style, variable=False, region=region,
                       max_ys=max_ys, bboxes=bboxes, anchor_maps=[amap], prop_src=prop_src)
    _restore_raw_gsub(font, raw_gsub)
    files.save(font, dst)
    _log(f'saved {dst}')


def _batch_spawn_init(src_path, state):
    """Initialise a persistent multi-weight worker; faces are opened lazily on demand."""
    _W.clear()
    _W.update(state, src_path=src_path, cur_idx=None, font=None)


def _batch_st_work(item):
    face_idx, t, g, region, fid = item
    if _W.get('cur_idx') != face_idx:
        old = _W.get('font')
        if old is not None:
            old.close()
        f = TTFont(_W['src_path'], fontNumber=face_idx, lazy=True)
        f.setGlyphOrder(_W['order'])
        _W.update(cur_idx=face_idx, font=f, gs=f.getGlyphSet(),
                  css=f['CFF '].cff.topDictIndex[0].CharStrings, hm=f['hmtx'])
    if _W.get('cur_fid') != fid:
        _W.update(_W['flagsets'][fid], cur_fid=fid)
    _W['t'] = t
    return (region,) + _st_work_bc(g)


def _glyph_flags(f, p):
    """everything glyph.process is told about a glyph, for one face (region and
    weight: a category or the narrowing can depend on the advances)"""
    cats = categories.classify(f, p)
    return {'rule': rule_glyphs(f), 'rigid': rigid_glyphs(f), 'rings': ring_glyphs(f),
            'latin_rings': latin_ring_glyphs(f), 'dots': dot_glyphs(f), 'cats': cats,
            'narrow': spacing.narrowed(f, cats, p)}


def _unify_flags(Fs, order):
    """Fs: the flags of faces that share one outline table (the regions of one
    weight in Source Han Serif's super OTC). A glyph a region does not map
    itself gets its category through GSUB and can come out differently there
    (！ is punctuation where it is mapped, full-width Latin where it is reached
    through fwid); then every region takes the flags most regions give it, so
    the shared glyph is built once and the same everywhere (and a five-region
    collection can share its outlines). -> new flag dicts, in the same order."""
    from collections import Counter
    out = [{k: (set(v) if isinstance(v, set) else dict(v)) for k, v in F.items()} for F in Fs]
    sets = ('rule', 'rigid', 'rings', 'latin_rings', 'dots')
    for g in order:
        ks = [_flag_key(F, 0, g) for F in Fs]
        if len(set(ks)) == 1:
            continue
        src = Fs[ks.index(Counter(ks).most_common(1)[0][0])]
        for F in out:
            for k in sets:
                (F[k].add if g in src[k] else F[k].discard)(g)
            for k in ('cats', 'narrow'):
                if g in src[k]:
                    F[k][g] = src[k][g]
                else:
                    F[k].pop(g, None)
    return out


def _outline_offset(f):
    t = f.reader.tables
    return (t.get('CFF ') or t.get('CFF2')).offset


def face_flags(font, p):
    """the flags of a face (_glyph_flags), the same for every face of its
    collection that shares its outlines (see _unify_flags)"""
    src = getattr(font, '_pingyuan_src', None)
    if not src or src[1] < 0 or getattr(font, '_pingyuan_subsetted', True):
        return _glyph_flags(font, p)
    path, index = src
    coll = TTCollection(path, lazy=True)
    try:
        off = _outline_offset(coll.fonts[index])
        sib = [i for i, f in enumerate(coll.fonts) if _outline_offset(f) == off]
    finally:
        coll.close()
    if len(sib) < 2:
        return _glyph_flags(font, p)
    order = font.getGlyphOrder()
    F = _sibling_flags(path, sib, order, p, own={index: font})[index]
    lost = [g for g in order if F['cats'].get(g) is None]
    if lost:                                       # a glyph matched to nothing: refuse, do not guess
        raise Error(f'{len(lost)} glyphs lost their category when the regions were matched '
                         f'({", ".join(lost[:5])}); build from a single-region font instead')
    return F


def _sibling_flags(path, sib, order, p, own=None):
    """{face index: flags} of the faces `sib` of a collection that share one outline
    table, unified (_unify_flags) and named as in `order`: the faces of the variable
    OTC share one CFF2 but name the glyphs differently (post table), so they are
    matched by glyph index. own: {index: an open TTFont of that face} (kept open)"""
    own = own or {}
    Fs = []
    for i in sib:
        f = own.get(i) or TTFont(path, fontNumber=i, lazy=True)
        F = _glyph_flags(f, p)
        fo = f.getGlyphOrder()
        if fo != order:
            F = _rename_flags(F, dict(zip(fo, order))) if len(fo) == len(order) else None
        if F is not None:
            Fs.append((i, F))
        if i not in own:
            f.close()
    return dict(zip([i for i, _ in Fs], _unify_flags([F for _, F in Fs], order)))


def _rename_flags(F, m):
    return {k: ({m[g] for g in v if g in m} if isinstance(v, set) else {m[g]: x for g, x in v.items() if g in m})
            for k, v in F.items()}


def _flag_key(F, adv, g):
    return (g in F['rule'], g in F['rigid'], g in F['rings'], g in F['latin_rings'], g in F['dots'],
            F['cats'].get(g), F['narrow'].get(g), adv)


def build_static_batch(src_path, out_dir, p, region='SC', weights=None, workers=2):
    """Build static weights of one or more regions from a super OTC in one worker
    pool. region: 'SC', 'SC,TC' or 'all'. Source Han Serif's region faces of a
    weight share one CFF table, so a glyph is processed once per weight and set
    of flags (its category etc. in that region's cmap / GSUB) and the result is
    reused by every region that sees it the same way."""
    from pathlib import Path
    region_list = regions.parse_list(region)
    weights = list(weights or ('ExtraLight', 'Light', 'Regular', 'Medium', 'SemiBold', 'Bold', 'Heavy'))
    bad = [w for w in weights if w not in WEIGHT_NAMES]
    if bad:
        raise Error(f"unknown weight {', '.join(bad)}; weights: {', '.join(STYLE_FOR_WEIGHT.values())}")
    weights = list(dict.fromkeys(STYLE_FOR_WEIGHT[WEIGHT_NAMES[w]] for w in weights))     # Normal -> Regular ...
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)

    # flags per face, unified over the faces that share a weight's outlines (see
    # _unify_flags), the distinct sets kept once (they rarely differ between weights)
    faces, flagsets, fid, advs, order, cffs = {}, [], {}, {}, None, {}
    for w_name in weights:
        opened = {}
        for r in region_list:
            f = open_font(src_path, face=f'{r} {w_name}')
            if order is None:
                order = f.getGlyphOrder()
            elif f.getGlyphOrder() != order:
                raise Error(f'{r} {w_name}: glyph order differs from {region_list[0]} {weights[0]}; '
                                 'build-batch needs faces that share one glyph set (use build-static)')
            if 'CFF ' not in f:
                f.close()
                raise Error(f'{src_path} ({r} {w_name}) is a variable font: build-batch makes static fonts '
                            'from static sources (build-vf takes the variable one)')
            opened[r] = f
        idxs = {r: getattr(f, '_pingyuan_src', (str(src_path), -1))[1] for r, f in opened.items()}
        unified = {}
        if all(i >= 0 for i in idxs.values()):
            coll = TTCollection(src_path, lazy=True)
            try:
                offs = [_outline_offset(f) for f in coll.fonts]
            finally:
                coll.close()
            for off in {offs[i] for i in idxs.values()}:
                sib = [i for i, o in enumerate(offs) if o == off]
                if len(sib) < 2:
                    continue
                unified.update(_sibling_flags(src_path, sib, order, p,
                                              own={idxs[r]: f for r, f in opened.items()}))
        for r, f in opened.items():
            idx = idxs[r]
            F = unified.get(idx) or _glyph_flags(f, p)
            fid[r, w_name] = next((i for i, G in enumerate(flagsets) if G == F), len(flagsets))
            if fid[r, w_name] == len(flagsets):
                flagsets.append(F)
            hm = f['hmtx'].metrics
            advs[r, w_name] = [hm[g][0] for g in f.getGlyphOrder()]
            faces[r, w_name] = idx
            if idx >= 0:
                cffs[r, w_name] = f.reader.tables['CFF '].offset
            f.close()
    shared = {'p': p, 'order': order, 'flagsets': flagsets}

    method = procs.start_method()
    use_pool = workers > 1 and len(order) > int(os.environ.get('PINGYUAN_MIN_POOL', '2000'))
    pool, ok = None, False
    if use_pool:
        _log(f'batch pool: {workers} worker processes ({method}) for {len(region_list)} regions x {len(weights)} weights')
        pool = mp.get_context(method).Pool(workers, initializer=procs.init,
                                           initargs=(_batch_spawn_init, str(src_path), shared))
    else:
        _batch_spawn_init(str(src_path), shared)

    try:
        for w_name in weights:
            t0 = time.time()
            w_val = WEIGHT_NAMES[w_name]
            style = STYLE_FOR_WEIGHT.get(w_val, w_name)
            t = p.t_for_weight(w_val)
            # regions grouped by shared CFF; in a group each (glyph, flags) once
            groups = {}
            for r in region_list:
                groups.setdefault(cffs.get((r, w_name), ('own', r)), []).append(r)
            # which regions of a group can share a glyph's outline: those that see it
            # the same way
            keys = {r: [_flag_key(flagsets[fid[r, w_name]], a, g) for g, a in zip(order, advs[r, w_name])]
                    for r in region_list}
            results = {}                                 # (region, glyph index) -> result
            for members in groups.values():
                items, seen = [], {}
                for gi, g in enumerate(order):
                    for r in members:
                        key = keys[r][gi]
                        if key not in seen.setdefault(gi, {}):
                            seen[gi][key] = r
                            items.append((faces[r, w_name], t, g, r, fid[r, w_name]))
                _log(f'=== {style} (wght {w_val}, t={t:.3f}): {", ".join(members)}, '
                     f'{len(items)} glyph jobs for {len(order) * len(members)} glyphs ===')
                it = pool.imap_unordered(_batch_st_work, items, chunksize=128) if pool else map(_batch_st_work, items)
                done = {}
                for i, (r, g, bc, my, bbox) in enumerate(it):
                    if i % 10000 == 0:
                        _log(f'  {i}/{len(items)}')
                    done[g, r] = (bc, my, bbox)
                for r in members:
                    for gi, g in enumerate(order):
                        results[r, g] = done[g, seen[gi][keys[r][gi]]]
            for r in region_list:
                idx = faces[r, w_name]
                font = TTFont(src_path, fontNumber=idx, lazy=True)
                font._pingyuan_subsetted = False
                raw_gsub = _capture_raw_gsub(font)
                F = flagsets[fid[r, w_name]]
                src_x = spacing.source_x(font.getGlyphSet(), [g for g, c in F['narrow'].items() if not c])
                prop_src = fontmeta.proportional_source(font, [font.getGlyphSet()], F['cats'], p)
                css = font['CFF '].cff.topDictIndex[0].CharStrings
                max_ys, bboxes, untouched, n = {}, {}, [], 0
                for g in order:
                    bc, my, bbox = results[r, g]
                    if bc is None:
                        untouched.append(g)
                        continue
                    css[g].setBytecode(bc)
                    max_ys[g] = my
                    bboxes[g] = bbox
                    n += 1
                _strip_subrs_and_hints(font, untouched)
                _log(f'{r} {style}: {n} glyphs transformed')
                _finish_static(font, out_p / f'{p.ps_name}{r}-{style}.otf', p, w_val, style, r,
                               F['cats'], raw_gsub, max_ys, bboxes, src_x, F['narrow'], prop_src)
                font.close()
            _log(f'{style}: {time.time() - t0:.1f}s')
        ok = True
    finally:
        procs.close(pool, ok)
        old = _W.pop('font', None)
        if old is not None:
            old.close()
