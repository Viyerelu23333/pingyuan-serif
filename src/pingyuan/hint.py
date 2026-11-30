"""PostScript hinting for the static fonts: psautohint, else AFDKO's otfautohint.

    python -m pingyuan hint DIR --src SourceHanSerif.ttc [--region SC] [--out OUTDIR]

The build drops Source Han Serif's hints together with the old outlines. Before
autohinting, each FDArray Private dict gets back the source's alignment zones and
standard stems, with every height mapped through the same squash as the outlines
(stem widths are kept: verticals keep their width and horizontals are thickened
only a few percent). The autohinter then hints every glyph against those zones.
"""
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import as_completed
from pathlib import Path

from fontTools.ttLib import TTFont

from . import Error
from . import build, files, procs

ZONE_KEYS = ('BlueValues', 'OtherBlues', 'FamilyBlues', 'FamilyOtherBlues')
STEM_KEYS = ('StdHW', 'StdVW', 'StemSnapH', 'StemSnapV')
OTHER_KEYS = ('BlueScale', 'BlueShift', 'BlueFuzz', 'ForceBold', 'LanguageGroup', 'ExpansionFactor')


# FDs whose glyphs get their horizontal strokes thickened (hstem_thickness): ideographs,
# kana, hangul, bopomofo, and Dingbats (full-width punctuation and ideographic
# symbols). Not DingbatsDigits (Ⅰ–Ⅻ, full-width Latin) nor HDingbats (half-width).
CJK_FDS = ('Ideographs', 'Kana', 'HKana', 'VKana', 'Hangul', 'Bopomofo', 'Dingbats')


def _fix_zones(vals, blue_fuzz=1):
    """Zones must stay (bottom, top) pairs in ascending order, with adjacent pairs
    separated by at least 2 * BlueFuzz + 1 units (Adobe CFF spec requirement)."""
    pairs = []
    for a, b in zip(vals[0::2], vals[1::2]):
        lo, hi = min(a, b), max(a, b)
        if pairs and lo < pairs[-1][1] + 2 * blue_fuzz + 1:
            # Nudge or merge overlapping/crowded alignment zones after squashing
            mid = (pairs[-1][1] + lo) // 2
            half_gap = blue_fuzz + 1
            new_prev_hi = max(pairs[-1][0], mid - half_gap)
            new_lo = max(new_prev_hi + 2 * blue_fuzz + 1, mid + half_gap)
            if new_lo <= hi:
                pairs[-1] = (pairs[-1][0], new_prev_hi)
                pairs.append((new_lo, hi))
            else:
                pairs[-1] = (pairs[-1][0], max(pairs[-1][1], hi))
        else:
            pairs.append((lo, hi))
    out = []
    for lo, hi in pairs:
        out += [lo, hi]
    return out


def restore_private(font, src, p, t):
    """copy the hinting fields of the source's FDArray Private dicts, heights squashed
    and CJK horizontal stems scaled by hstem_thickness."""
    lin = lambda y: int(round(p.squash_center + p.squash * (y - p.squash_center)))
    hth = p.at('hstem_thickness', t)
    td, sd = font['CFF '].cff.topDictIndex[0], src['CFF '].cff.topDictIndex[0]
    # FDs are matched by the part of their FontName after the weight
    # (SourceHanSerif-Regular-Ideographs -> Ideographs); a subset font keeps fewer
    key = lambda fd: getattr(fd, 'FontName', '').rsplit('-', 1)[-1]
    by_name = {key(f): f for f in sd.FDArray}
    for fd in td.FDArray:
        suffix = key(fd)
        sfd = by_name.get(suffix)
        if sfd is None:
            raise Error(f'no FD {getattr(fd, "FontName", "?")} in the source')
        pr, sp = fd.Private, sfd.Private
        for k in OTHER_KEYS:
            v = getattr(sp, k, None)
            if v is not None:
                setattr(pr, k, v)
        bf = getattr(pr, 'BlueFuzz', None)
        bf = 1 if bf is None else int(bf)
        for k in ZONE_KEYS:
            v = getattr(sp, k, None)
            if v:
                setattr(pr, k, _fix_zones([lin(y) for y in v], bf))
        is_cjk = suffix in CJK_FDS
        for k in STEM_KEYS:
            v = getattr(sp, k, None)
            if v is None:
                continue
            if is_cjk and k in ('StdHW', 'StemSnapH') and hth != 1.0:
                if isinstance(v, (list, tuple)):
                    v = sorted({max(1, int(round(x * hth))) for x in v})
                else:
                    v = max(1, int(round(v * hth)))
            setattr(pr, k, v)


def _find_hinter():
    """Prefer C-based `psautohint` (~50x faster than Python `afdko.otfautohint` on
    65k-glyph CJK fonts), falling back to `otfautohint`."""
    exe = shutil.which('psautohint')
    if exe:
        return ('psautohint', [exe])
    exe = shutil.which('otfautohint')
    if exe:
        return ('otfautohint', [exe])
    raise Error('neither psautohint nor otfautohint found: pip install psautohint (or afdko)')


def _hint_one(kind_cmd, path, dst_path, src_path, region, p, sub_procs):
    kind, base_cmd = kind_cmd
    with tempfile.TemporaryDirectory() as tmp:
        pre = Path(tmp) / path.name
        font = TTFont(path)
        try:
            style = build.style_of(font)
            t = p.t_for_weight(build.WEIGHT_NAMES.get(style, 400))
            src = build.open_font(src_path, face=f'{region} {style}')
            try:
                restore_private(font, src, p, t=t)
            finally:
                src.close()
            for fd in font['CFF '].cff.topDictIndex[0].FDArray:
                if len(getattr(fd.Private, 'BlueValues', None) or ()) < 4:
                    raise Error(f'{path.name}: FD {getattr(fd, "FontName", "?")} has no alignment zones '
                                '(BlueValues): the source has no hinting data; hint from a hinted '
                                'Source Han Serif, or skip the hint step')
            font.save(pre)
        finally:
            font.close()
        out_tmp = dst_path.with_suffix('.hint_tmp.otf')
        try:
            # no flex hints with either hinter (the same output whichever is found)
            cmd = base_cmd + [str(pre), '--no-flex', '-o', str(out_tmp)]
            if kind == 'otfautohint':
                if sub_procs is not None:
                    cmd += ['-p', str(sub_procs)]
            print(' '.join(cmd), flush=True)
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.stdout:
                print(r.stdout, end='', flush=True)
            if r.returncode:
                tail = '\n'.join((r.stderr or r.stdout or '').strip().splitlines()[-15:])
                raise Error(f'{path.name}: {kind} failed (exit {r.returncode}):\n{tail}')
            out_tmp.replace(dst_path)
        finally:
            out_tmp.unlink(missing_ok=True)
    return path.name


def run(dirpath, src_path, p, region='SC', out=None, processes=None):
    """Hint the static fonts of one or more regions (region: 'SC', 'SC,TC' or
    'all') in DIR, several fonts at a time in separate processes (each reads its
    font and the source face: about 1 GB; at most 8 at once by default)."""
    from . import regions
    d = Path(dirpath); dst = Path(out) if out else d
    dst.mkdir(parents=True, exist_ok=True)
    kind_cmd = _find_hinter()
    rs = regions.parse_list(region)
    targets = []
    from .share import region_of
    for path in files.otf_files(d):
        r = region_of(path, p.ps_name)
        if r not in rs:                            # other regions in the same folder
            continue
        f = TTFont(path, lazy=True)
        is_cff = 'CFF ' in f
        f.close()
        if not is_cff:
            print(f'skip {path.name} (variable font: CFF2 hinting is not supported here)')
            continue
        targets.append((path, r))
    if not targets:
        raise Error(f'no static fonts of {", ".join(rs)} in {d} (named {p.ps_name}<Region>-<Weight>.otf)')
    # the regions of a weight share their outlines: hint one, give the others its table
    from . import share
    region = dict(targets)
    grp = share.groups([x for x, _ in targets], p, workers=min(len(targets), processes or 8))
    leaders = [(g[0], region[g[0]]) for g in grp]
    if len(leaders) < len(targets):
        print(f'{len(targets)} fonts, {len(leaders)} with their own outlines: the others take theirs', flush=True)
    kind = kind_cmd[0]
    if kind == 'psautohint' or os.name == 'nt':
        file_workers = min(len(leaders), max(1, processes or min(os.cpu_count() or 4, 8)))
        sub_procs = 1   # pass -p 1 explicitly if Windows otfautohint is used
    else:
        file_workers = 1
        sub_procs = processes
    if file_workers <= 1:
        for path, r in leaders:
            _hint_one(kind_cmd, path, dst / path.name, src_path, r, p, sub_procs)
    else:
        with procs.executor(file_workers) as ex:
            futs = {ex.submit(_hint_one, kind_cmd, path, dst / path.name, src_path, r, p, sub_procs): path
                    for path, r in leaders}
            for fut in as_completed(futs):
                print(f'hinted {fut.result()}', flush=True)
    pairs = [(dst / g[0].name, x, dst / x.name, True) for g in grp for x in g[1:]]
    for n in share.transplant_all(pairs, workers=min(len(pairs), processes or 8)):
        print(f'hinted {n} (outlines of its weight)', flush=True)
