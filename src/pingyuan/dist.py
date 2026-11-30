"""The whole release in one command, from the Source Han Serif super OTCs to a
folder ready to publish:

    python -m pingyuan release SourceHanSerif.ttc SourceHanSerif-VF.otf.ttc OUT

    OUT/OTF/      static weights (hinted, subroutinized) and variable fonts
                  (subroutinized unless --no-compress-vf; not hinted)
    OUT/WOFF2/    the same for the web
    OUT/OTC/      one collection per region, and PingyuanSerif.ttc /
                  PingyuanSerif-VF.ttc with every region (the regions of a weight
                  share their outlines, as in Source Han Serif's super OTC)
    OUT/QA/<R>/   the release checks (report.md / report.json); with --fontbakery
                  also Font Bakery's; QA/packages.md checks the WOFF2 and collections
    OUT/OFL.txt, FONTLOG.txt, SHA256SUMS

Steps: build (statics of every region in one worker pool) -> vf -> hint ->
compress -> woff2 -> pack -> qa -> files. Each finished step is recorded in
OUT/.steps; --resume carries on after the last one (after a crash, or to rerun
the checks), only with the same parameters, sources, regions and weights.
Without --resume a folder that already holds a release is refused; --clean
empties it first (OTF, WOFF2, OTC, QA, SHA256SUMS). Every step logs its time and the peak memory of the program and of
its largest worker, which is what to size --workers by on the next run.
"""
import hashlib
import os
import shutil
import time
from pathlib import Path

from . import Error
from . import build, regions

STEPS = ('build', 'vf', 'hint', 'compress', 'woff2', 'pack', 'qa', 'files')
# memory one glyph worker needs where workers start empty (spawn: Windows, macOS), GB;
# forked workers (Linux) share the parent's memory and are not limited
_MEM_BUILD, _MEM_VF = 0.8, 1.6


def _root():
    """the folder with OFL.txt and FONTLOG.txt: the checkout this package runs from,
    else the current folder (an installed package: run release in the checkout)"""
    for d in (Path(__file__).resolve().parents[2], Path.cwd()):
        if all((d / n).exists() for n in ('OFL.txt', 'FONTLOG.txt')):
            return d
    return Path.cwd()


def _fit(workers, per):
    """workers, no more than the free memory takes at `per` GB each (spawn only)"""
    from . import compress, procs
    if procs.start_method() == 'fork':
        return workers
    ram = compress._ram_gb()
    return workers if ram is None else max(1, min(workers, int(ram / per + 1e-6)))


def _peak():
    """peak memory so far (GB) of this process and of its largest worker; None where
    the platform does not tell (Windows)"""
    try:
        import resource
    except ImportError:
        return None
    k = 1 / 2**30 if os.uname().sysname == 'Darwin' else 1 / 2**20     # bytes on macOS, KiB elsewhere
    return (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * k,
            resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * k)


def _log(msg):
    print(f'{time.strftime("%H:%M:%S")} {msg}', flush=True)


def run(src, src_vf, out, p, region='all', weights=None, workers=None, hint=True, compress_vf=True,
        woff2=True, fontbakery=False, prev=None, resume=False, qa_workers=4, clean=False):
    """-> the number of failed checks (0: ready to publish)"""
    out = Path(out)
    rs = regions.parse_list(region)
    workers = workers or os.cpu_count() or 1
    bad = [w for w in weights or () if w not in build.WEIGHT_NAMES]
    if bad:
        raise Error(f"unknown weight {', '.join(bad)}; weights: {', '.join(build.STYLE_FOR_WEIGHT.values())}")
    # Normal / Black are built as Regular / Heavy: the checks look for those names
    weights = list(dict.fromkeys(build.STYLE_FOR_WEIGHT[build.WEIGHT_NAMES[w]] for w in weights)) if weights \
        else list(build.STYLE_FOR_WEIGHT.values())
    otf, steps = out / 'OTF', out / '.steps'
    # what the run is made of: --resume must not mix fonts of other parameters
    from dataclasses import asdict
    import json
    absp = lambda x: str(Path(x).resolve()) if x else None
    from .release import _sha
    if resume and clean:
        raise Error('--resume carries on, --clean starts over: give one of them')
    if prev is not None and not ((Path(prev) / 'OTF').is_dir() or any(Path(prev).glob('*.otf'))):
        raise Error(f'--prev {prev}: no fonts there (give the previous release or its OTF folder)')
    root = _root()
    missing = [n for n in ('OFL.txt', 'FONTLOG.txt') if not (root / n).exists()]
    if missing:      # checked before hours of work: the fonts may not go out without the licence
        raise Error(f'no {", ".join(missing)} in {root}: run release from the repository checkout')
    what = json.dumps({'params': asdict(p), 'src': absp(src), 'src_vf': absp(src_vf), 'regions': rs,
                       'weights': weights, 'hint': hint, 'compress_vf': compress_vf, 'woff2': woff2,
                       'sources': [_sha(x) for x in (src, src_vf) if x]},
                      sort_keys=True, default=str)
    stamp = steps / 'run.json'
    ours = [out / d for d in ('OTF', 'WOFF2', 'OTC', 'QA')] + [out / 'SHA256SUMS']
    if resume:
        if stamp.exists() and stamp.read_text(encoding='utf-8') != what:
            raise Error(f'{out} was made with other parameters, sources, regions or weights: '
                             'rerun without --resume (and with --clean) to start over')
    else:
        old = [d for d in ours if d.exists()]
        if old and not clean:
            raise Error(f'{out} already holds a release ({", ".join(d.name for d in old)}): '
                             '--resume to carry on, --clean to start over, or another folder')
        for d in old:
            shutil.rmtree(d) if d.is_dir() else d.unlink()
        if steps.exists():
            shutil.rmtree(steps)
    steps.mkdir(parents=True, exist_ok=True)
    stamp.write_text(what, encoding='utf-8')
    # what only the checks depend on: a change reruns them (and not the fonts)
    qa_what = json.dumps({'prev': absp(prev), 'fontbakery': fontbakery}, sort_keys=True)
    qa_stamp = steps / 'qa.json'
    if not qa_stamp.exists() or qa_stamp.read_text(encoding='utf-8') != qa_what:
        (steps / 'qa').unlink(missing_ok=True)
        qa_stamp.write_text(qa_what, encoding='utf-8')
    ps = p.ps_name
    failed = 0

    def step(name, fn):
        nonlocal failed
        if (steps / name).exists():
            _log(f'--- {name}: done before, skipped')
            return
        _log(f'--- {name}')
        t0 = time.time()
        n = fn()
        failed += n or 0
        (steps / name).write_text(time.strftime('%Y-%m-%d %H:%M:%S'), encoding='utf-8')
        pk = _peak()
        _log(f'--- {name}: {time.time() - t0:.0f}s' +
             (f', peak memory {pk[0]:.1f} GB (largest worker {pk[1]:.1f} GB)' if pk else ''))

    def do_build():
        n = _fit(workers, _MEM_BUILD)
        if n < workers:
            _log(f'{n} workers (memory)')
        build.build_static_batch(src, otf, p, region=','.join(rs), weights=weights, workers=n)

    def do_vf():
        if not src_vf:
            _log('no variable source: skipped')
            return
        # the regions share one CFF2 and are processed the same glyph for glyph:
        # the glyphs of the first are reused by those with the same outline table
        done = {}                                    # outline table offset -> record
        n = _fit(workers, _MEM_VF)
        if n < workers:
            _log(f'{n} workers (memory)')
        for r in rs:
            f = build.open_font(src_vf, face=r)
            try:
                off = build._outline_offset(f)
                rec = done.get(off)
                if rec is None:
                    done[off] = rec = {}
                    build.build_variable(f, otf / f'{ps}{r}VF.otf', p, workers=n, region=r, record=rec)
                else:
                    _log(f'{r}: the glyphs of a region with the same outlines, reused')
                    build.build_variable(f, otf / f'{ps}{r}VF.otf', p, workers=n, region=r, reuse=rec)
            finally:
                f.close()

    def staged(name, fn):
        """fn(dst) rewrites fonts of OTF into dst; they replace those of OTF only
        when it has finished, so an interrupted step leaves OTF as it was (a
        half-hinted folder would split the regions of a weight on --resume: their
        outlines would no longer match). An interruption while they are moved is
        finished on --resume."""
        stage = steps / f'stage-{name}'
        mark = stage / '.complete'
        if not mark.exists():
            if stage.exists():
                shutil.rmtree(stage)
            stage.mkdir(parents=True)
            fn(stage)
            mark.write_text('', encoding='utf-8')
        for f in sorted(stage.glob('*.otf')):
            os.replace(f, otf / f.name)
        shutil.rmtree(stage)

    def do_hint():
        if not hint:
            _log('--no-hint: skipped')
            return
        from . import hint as hint_
        staged('hint', lambda dst: hint_.run(otf, src, p, region=','.join(rs), out=dst,
                                             processes=min(workers, 8)))

    def do_compress():
        from . import compress
        try:
            import cffsubr  # noqa: F401
        except ImportError:
            raise Error('compress needs cffsubr: pip install cffsubr, then --resume') from None
        staged('compress', lambda dst: compress.run(otf, out=dst, include_vf=compress_vf and bool(src_vf),
                                                    workers=workers, p=p))    # memory-capped there

    def do_woff2():
        if not woff2:
            _log('--no-woff2: skipped')
            return
        from . import compress
        compress.to_woff2(otf, out / 'WOFF2', workers=max(1, min(workers, 8)))

    def do_pack():
        from . import compress
        for r in rs:
            compress.pack_otc(otf, out / 'OTC' / f'{ps}{r}.ttc', region=r, ps_name=ps)
        if len(rs) > 1:
            compress.pack_super_otc(otf, p, out / 'OTC' / f'{ps}.ttc')
            if src_vf:
                compress.pack_super_otc(otf, p, out / 'OTC' / f'{ps}-VF.ttc', variable=True)

    def do_qa():
        from . import release
        n = 0
        for r in rs:
            R = release.run(otf, src, src_vf, p, region=r, prev=prev,
                            out=out / 'QA' / r, workers=qa_workers, weights=weights, variable=bool(src_vf))
            n += len(R.failed)
            _log(f'{r}: {len(R.rows)} checks, {len(R.failed)} failed -> QA/{r}/report.md')
            if fontbakery:
                from . import bakery
                for kind, files in (('static', [otf / f'{ps}{r}-{w}.otf' for w in weights]),
                                    ('vf', [otf / f'{ps}{r}VF.otf'] if src_vf else [])):
                    files = [f for f in files if f.exists()]
                    if not files:
                        continue
                    bad = bakery.run(files, out / 'QA' / r / f'fontbakery-{kind}.json')
                    (out / 'QA' / r / f'fontbakery-{kind}.txt').write_text('\n'.join(bad) + '\n', encoding='utf-8')
                    n += len(bad)
                    _log(f'{r}: Font Bakery ({kind}): {len(bad)} FAIL / ERROR')
        R = release.check_packages(out, p, woff2=woff2)
        (out / 'QA').mkdir(parents=True, exist_ok=True)
        (out / 'QA' / 'packages.md').write_text(R.markdown([]).replace('# Release QA', '# WOFF2 and collections'),
                                                encoding='utf-8')
        n += len(R.failed)
        _log(f'WOFF2 / OTC: {len(R.rows)} checks, {len(R.failed)} failed -> QA/packages.md')
        return n

    def do_files():
        from .files import _TMP_SUFFIXES
        for name in ('OFL.txt', 'FONTLOG.txt'):
            shutil.copyfile(root / name, out / name)
        lines = []
        for sub in ('OTF', 'WOFF2', 'OTC'):
            for f in sorted((out / sub).glob('*')) if (out / sub).exists() else ():
                if f.is_file() and not f.name.startswith('.') and not f.name.endswith(_TMP_SUFFIXES + ('.part',)):
                    h = hashlib.sha256()
                    with open(f, 'rb') as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b''):
                            h.update(chunk)
                    lines.append(f'{h.hexdigest()}  {sub}/{f.name}')
        (out / 'SHA256SUMS').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        _log(f'SHA256SUMS: {len(lines)} files')

    _log(f'release {p.version}: regions {", ".join(rs)}, weights {", ".join(weights)}, '
         f'{workers} workers -> {out}')
    for name, fn in zip(STEPS, (do_build, do_vf, do_hint, do_compress, do_woff2, do_pack, do_qa, do_files)):
        step(name, fn)
    if failed:
        _log(f'{failed} checks failed: see QA/<region>/')
        (steps / 'qa').unlink(missing_ok=True)     # --resume reruns the checks
    else:
        _log('all checks passed')
    return failed
