"""Shrink built fonts: put the shared pieces of the CFF charstrings back into
subroutines (cffsubr, i.e. the AFDKO `tx` subroutinizer).

    python -m pingyuan compress DIR [--out OUTDIR] [--include-vf]

The build writes every charstring in full (about 33 MB per static weight, against
24 MB for Source Han Serif); subroutinizing brings that back down. Outlines are
unchanged. The variable font is skipped unless asked for, because subroutinizing
its CFF2 table needs about 6 GB of memory.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

from fontTools.ttLib import TTFont, TTCollection
from fontTools.pens.recordingPen import RecordingPen
from . import Error
from . import procs
from .files import save as _save, write_with as _write_with, otf_files


def _same_outlines(a, b, step=97):
    """spot-check every `step`-th glyph: the outlines must be identical (a variable
    font at both masters)."""
    fa, fb = TTFont(a), TTFont(b)
    try:
        locs = [None, {'wght': 1.0}] if 'CFF2' in fa else [None]
        for loc in locs:
            ga = fa.getGlyphSet(location=loc, normalized=True) if loc else fa.getGlyphSet()
            gb = fb.getGlyphSet(location=loc, normalized=True) if loc else fb.getGlyphSet()
            for g in fa.getGlyphOrder()[::step]:
                ra, rb = RecordingPen(), RecordingPen()
                ga[g].draw(ra); gb[g].draw(rb)
                if ra.value != rb.value:
                    return g if loc is None else f'{g} (Heavy master)'
        return None
    finally:
        fa.close()
        fb.close()


def _compress_one(args):
    import cffsubr
    path_s, dst_s, check = args
    path, target = Path(path_s), Path(dst_s)
    t = time.time()
    before = path.stat().st_size
    font = TTFont(path)
    cffsubr.subroutinize(font)
    tmp = target.with_suffix('.tmp.otf')
    try:
        font.save(tmp)
        font.close()
        bad = _same_outlines(path, tmp) if check else None
        if bad:
            raise Error(f'{path.name}: outline of {bad} changed by subroutinizing, file left as it was')
        tmp.replace(target)
    finally:
        font.close()
        tmp.unlink(missing_ok=True)                 # failed or interrupted: no leftover
    after = target.stat().st_size
    print(f'{path.name}: {before / 2**20:.1f} MB -> {after / 2**20:.1f} MB ({time.time() - t:.0f}s)', flush=True)
    return (path.name, before, after)


# memory one subroutinizer process needs (tx on a full font), GB
_MEM_STATIC, _MEM_VF = 4, 6


def _ram_gb():
    """memory to plan with, GB (None: not known): the smaller of 80% of the
    physical memory and 90% of what is free now (a desktop keeps several GB)"""
    try:
        total = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2**30
        avail = None
        try:
            with open('/proc/meminfo') as fh:
                for line in fh:
                    if line.startswith('MemAvailable:'):
                        avail = int(line.split()[1]) / 2**20
        except OSError:
            pass
        return min(total * 0.8, avail * 0.9) if avail else total * 0.8
    except (AttributeError, ValueError, OSError):
        pass
    try:                                              # Windows
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                        ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                        ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                        ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                        ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX(); st.dwLength = ctypes.sizeof(st)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return min(st.ullTotalPhys * 0.8, st.ullAvailPhys * 0.9) / 2**30
    except (AttributeError, OSError):
        pass
    return None


def _pool_map(jobs, n):
    if not jobs:
        return []
    if n <= 1 or len(jobs) == 1:
        return [_compress_one(j) for j in jobs]
    with procs.executor(min(n, len(jobs))) as ex:
        return list(ex.map(_compress_one, jobs))


def run(dirpath, out=None, include_vf=False, check=True, workers=1, p=None):
    """Subroutinize the fonts in DIR, `workers` at a time, but no more than the
    memory takes (about 4 GB per static weight, 6 GB per variable font): the
    variable fonts run after the statics, fewer at once. With the parameters p,
    the regions of a weight that share their outlines are subroutinized once and
    the others take the result (see share.py)."""
    src = Path(dirpath)
    dst = Path(out) if out else src
    dst.mkdir(parents=True, exist_ok=True)
    statics, vfs = [], []
    for path in otf_files(src):
        f = TTFont(path, lazy=True)
        is_vf = 'CFF2' in f
        f.close()
        if is_vf and not include_vf:
            print(f'skip {path.name} (variable font; --include-vf to compress it)')
            continue
        (vfs if is_vf else statics).append(path)
    ram = _ram_gb()
    fit = lambda per: workers if ram is None else max(1, min(workers, int(ram // per)))
    done, pairs = [], []
    for paths, per in ((statics, _MEM_STATIC), (vfs, _MEM_VF)):
        if p is not None and len(paths) > 1:
            from . import share
            grp = share.groups(paths, p, workers=fit(2))
        else:
            grp = [[x] for x in paths]
        done += _pool_map([(str(g[0]), str(dst / g[0].name), check) for g in grp], fit(per))
        pairs += [(dst / g[0].name, x, dst / x.name) for g in grp for x in g[1:]]
    if pairs:
        from . import share
        print(f'{len(pairs)} more fonts take the subroutinized outlines of their weight', flush=True)
        # checked against each font's own build before it is replaced (in place too)
        share.transplant_all([pr + (check,) for pr in pairs], workers=fit(2))
    return done


WEIGHT_ORDER = ('ExtraLight', 'Light', 'Regular', 'Medium', 'SemiBold', 'Bold', 'Heavy')


def pack_otc(dirpath, out_path=None, region='SC', ps_name='PingyuanSerif'):
    """Pack static weights in `dirpath` into an OpenType Collection (.ttc/.otc) with
    shared tables (`cmap`, `GSUB`, `BASE`, etc.; uses AFDKO `otf2otc` if available to
    also share CFF charstrings, else fontTools TTCollection(shareTables=True))."""
    d = Path(dirpath)
    base = f'{ps_name}{region}'
    files = [d / f'{base}-{w}.otf' for w in WEIGHT_ORDER if (d / f'{base}-{w}.otf').exists()]
    if not files:
        raise Error(f'no {base}-<Weight>.otf files found in {dirpath}')
    dst = Path(out_path) if out_path else (d / f'{base}.ttc')
    dst.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    raw_bytes = sum(f.stat().st_size for f in files)
    exe = shutil.which('otf2otc')
    if exe:
        _write_with(lambda path: subprocess.run([exe, '-o', path] + [str(f) for f in files], check=True), dst)
    else:
        coll = TTCollection()
        coll.fonts = [TTFont(f) for f in files]
        _save(coll, dst, close=coll.fonts, shareTables=True)
    after = dst.stat().st_size
    print(f'{dst.name}: packed {len(files)} weights, {raw_bytes / 2**20:.1f} MB -> {after / 2**20:.1f} MB ({time.time() - t0:.1f}s)', flush=True)
    return dst


def _outline_data(font, tag, ps, family, region):
    """the outline table's bytes, region-neutral. A CFF2 has no names (its
    fontNames is a placeholder), and the regions' glyph names differ (post), so it
    is taken as it is, never decompiled under one region's names"""
    if tag == 'CFF2':
        return font.reader[tag]
    _neutral_outlines(font, tag, ps, family, region)
    return font.getTableData(tag)


def _neutral_outlines(font, tag, ps, family, region):
    """rename the outline table region-neutrally (PingyuanSerifSC-Regular ->
    PingyuanSerif-Regular): the five regions of a weight can then share it, as
    Source Han Serif's super OTC does"""
    cff = font[tag].cff
    rep = lambda v: v.replace(f'{ps}{region}', ps).replace(f'{family} {region}', family) \
        if isinstance(v, str) else v
    if tag == 'CFF ':
        cff.fontNames = [rep(n) for n in cff.fontNames]
    td = cff.topDictIndex[0]
    for k in ('FullName', 'FamilyName', 'CIDFontName'):
        if hasattr(td, k):
            setattr(td, k, rep(getattr(td, k)))
    for fd in getattr(td, 'FDArray', None) or []:
        if getattr(fd, 'FontName', None):
            fd.FontName = rep(fd.FontName)


def pack_super_otc(dirpath, p, out_path=None, variable=False):
    """All regions and weights in one collection whose regions share the outlines
    of a weight (one CFF per weight, like Source Han Serif's SourceHanSerif.ttc;
    variable=True: the five variable fonts, one CFF2). The outline table is renamed
    region-neutrally; a region whose outlines still differ is packed with its own
    copy, and named. -> (path, regions sharing per weight)"""
    import hashlib
    from fontTools.ttLib.tables.DefaultTable import DefaultTable
    from . import regions
    d = Path(dirpath)
    ps, family = p.ps_name, p.family
    tag = 'CFF2' if variable else 'CFF '
    groups = [[(r, d / f'{ps}{r}VF.otf') for r in regions.LANGUAGE]] if variable else \
        [[(r, d / f'{ps}{r}-{w}.otf') for r in regions.LANGUAGE] for w in WEIGHT_ORDER]
    groups = [[(r, f) for r, f in g if f.exists()] for g in groups]
    groups = [g for g in groups if g]
    if not groups:
        raise Error(f'no {ps}<Region>{"VF" if variable else "-<Weight>"}.otf in {dirpath}')
    dst = Path(out_path) if out_path else d / f'{ps}{"-VF" if variable else ""}.ttc'
    t0 = time.time()
    fonts, report, raw = [], [], 0
    try:
        for g in groups:
            first, odd = None, []
            for r, f in g:
                raw += f.stat().st_size
                font = TTFont(f, lazy=True, recalcBBoxes=False, recalcTimestamp=False)
                fonts.append(font)
                data = _outline_data(font, tag, ps, family, r)
                h = hashlib.sha256(data).digest()
                if first is None:
                    first = (h, data)
                elif h == first[0]:
                    data = first[1]                    # one bytes object for the shared table
                else:
                    odd.append(r)
                t = DefaultTable(tag); t.data = data
                font[tag] = t                          # written as it is, not compiled again
            name = g[0][1].stem.replace(f'{ps}{g[0][0]}', ps)
            report.append((name, [r for r, _ in g if r not in odd], odd))
            print(f'{name}: {len(g) - len(odd)} of {len(g)} regions share the outlines'
                  + (f'; own copy: {", ".join(odd)}' if odd else ''), flush=True)
    except BaseException:
        for x in fonts:
            x.close()
        raise
    coll = TTCollection()
    coll.fonts = fonts
    _save(coll, dst, close=fonts, shareTables=True)
    print(f'{dst.name}: {len(fonts)} fonts, {raw / 2**20:.1f} MB -> {dst.stat().st_size / 2**20:.1f} MB '
          f'({time.time() - t0:.0f}s)', flush=True)
    return dst, report


def _woff2_one(args):
    from fontTools.ttLib import woff2
    src, dst = args
    _write_with(lambda path: woff2.compress(src, path), dst)
    return dst


def to_woff2(dirpath, out=None, workers=1):
    """WOFF2 copies of every .otf in DIR (for the web); run after `compress`, the
    subroutinized fonts give much smaller files. Needs the brotli package."""
    try:
        import brotli  # noqa: F401
    except ImportError:
        raise Error('woff2 needs brotli: pip install brotli') from None
    d = Path(dirpath)
    o = Path(out) if out else d
    o.mkdir(parents=True, exist_ok=True)
    jobs = [(str(f), str(o / (f.stem + '.woff2'))) for f in otf_files(d)]
    if not jobs:
        raise Error(f'no .otf in {d}')
    with procs.executor(workers) as ex:
        for (src, _), dst in zip(jobs, ex.map(_woff2_one, jobs)):
            print(f'{time.strftime("%H:%M:%S")} {Path(src).name} {Path(src).stat().st_size / 2**20:.1f} MB '
                  f'-> {Path(dst).name} {Path(dst).stat().st_size / 2**20:.1f} MB', flush=True)
