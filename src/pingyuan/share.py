"""Work the five regions share: the regions of a weight have the same outline
table apart from its names (see build.face_flags), so hinting and subroutinizing
it once is enough; the result goes into the other regions' fonts with their own
names. -> a release hints 7 fonts instead of 35 and subroutinizes 8 instead of 40.
"""
import hashlib

from pathlib import Path

from fontTools.ttLib import TTFont

from . import Error
from . import procs, regions
from .files import save as _save

_NAME_KEYS = ('FullName', 'FamilyName', 'CIDFontName')


def region_of(path, ps):
    """PingyuanSerifTC-Bold.otf / PingyuanSerifTCVF.otf -> 'TC' (None: not ours)"""
    stem = Path(path).stem
    if not stem.startswith(ps):
        return None
    rest = stem[len(ps):]
    return next((r for r in regions.LANGUAGE if rest.startswith(r + '-') or rest == r + 'VF'), None)


def _tag(font):
    return 'CFF2' if 'CFF2' in font else 'CFF '


def _names(font):
    """the names inside the outline table"""
    cff = font[_tag(font)].cff
    td = cff.topDictIndex[0]
    return (list(cff.fontNames), {k: getattr(td, k) for k in _NAME_KEYS if hasattr(td, k)},
            [getattr(fd, 'FontName', None) for fd in getattr(td, 'FDArray', None) or []])


def _set_names(font, names):
    fn, top, fds = names
    cff = font[_tag(font)].cff
    if _tag(font) == 'CFF ':
        cff.fontNames = list(fn)
    td = cff.topDictIndex[0]
    for k, v in top.items():
        setattr(td, k, v)
    for fd, n in zip(getattr(td, 'FDArray', None) or [], fds):
        if n is not None:
            fd.FontName = n


def _key(args):
    path, ps, family = args
    from .compress import _outline_data
    f = TTFont(path, lazy=True)
    try:
        tag = _tag(f)
        return hashlib.sha256(tag.encode() + _outline_data(f, tag, ps, family, region_of(path, ps))).hexdigest()
    finally:
        f.close()


def groups(paths, p, workers=1):
    """paths -> [[leader, others...]]: fonts of different regions whose outline
    tables are the same apart from their names (one group per weight when all
    went well; a font of no known region stays on its own)"""
    paths = [Path(x) for x in paths]
    ours = [x for x in paths if region_of(x, p.ps_name)]
    args = [(str(x), p.ps_name, p.family) for x in ours]
    if workers > 1 and len(args) > 1:
        with procs.executor(min(workers, len(args))) as ex:
            keys = list(ex.map(_key, args))
    else:
        keys = [_key(a) for a in args]
    by = {}
    for x, k in zip(ours, keys):
        by.setdefault(k, []).append(x)
    return list(by.values()) + [[x] for x in paths if x not in ours]


def transplant(args):
    """(src, base, out[, check]): base's font with src's outline table (hinted
    and/or subroutinized), under base's own names, written to out (which may be
    base itself). check: every 97th glyph of the new file must draw as in base,
    compared before base is replaced."""
    src, base, out = (Path(x) for x in args[:3])
    check = args[3] if len(args) > 3 else False
    donor = TTFont(src, lazy=True)
    font = TTFont(base, lazy=True, recalcBBoxes=False, recalcTimestamp=False)
    tag = _tag(font)
    if tag == 'CFF2':
        # no names inside, and the regions name the glyphs differently: the bytes
        # (decompiled under the donor's glyph names it would not fit this font)
        from fontTools.ttLib.tables.DefaultTable import DefaultTable
        t = DefaultTable(tag); t.data = donor.reader[tag]
        font[tag] = t
    else:
        names = _names(font)
        font[tag] = donor[tag]
        _set_names(font, names)

    def same(part):
        from .compress import _same_outlines
        bad = _same_outlines(base, part)
        if bad:
            raise Error(f'{out.name}: outline of {bad} differs from its build')
    _save(font, out, close=(font, donor), check=same if check else None)
    return out.name


def transplant_all(pairs, workers=1):
    """[(src, base, out[, check])] in `workers` processes"""
    if not pairs:
        return []
    if workers > 1 and len(pairs) > 1:
        with procs.executor(min(workers, len(pairs))) as ex:
            return list(ex.map(transplant, pairs))
    return [transplant(x) for x in pairs]
