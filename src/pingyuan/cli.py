"""Command line:  python -m pingyuan <command> ...

  build-vf      SRC OUT          flattened variable font (from the Source Han Serif VF)
  build-static  SRC OUT          flattened static font (from a static SHS / Noto CJK weight)
  release       SRC SRC_VF OUT   the whole release: every region and weight, hinted, compressed,
                                 WOFF2, collections (one per region and one with all), checks
  build-batch   SRC OUT_DIR      static weights of one or more regions (--region SC,TC / all),
                                 one worker pool, glyphs shared by the regions processed once
  pack-otc      DIR              pack static weights in DIR into an OpenType Collection (.ttc);
                                 --super: every region in one, sharing the outlines of a weight
  reference     SRC OUT          plain 80% squash, as the reference for `qa-counters`
  qa-outline    SRC              outline-quality check of the transform (on the SOURCE font)
  qa-counters   REFERENCE NEW    counter check of a built font against the reference
  sheet         JSON REF NEW OUT contact sheet of flagged glyphs
  rename        FONT OUT         re-apply the family names from the config
  qa-release    DIR              all release checks on a finished set (see release.py)
  compress      DIR              subroutinize the static fonts in DIR (much smaller files)
  hint          DIR              PostScript-hint the static fonts in DIR (psautohint, else otfautohint)
  woff2         DIR              WOFF2 copies of the fonts in DIR, for the web (after compress)
  grid / stack / crop / specimen comparison images and the A4 specimen

Common options: --config FILE (TOML, default config/default.toml), --set KEY=VALUE
(override one parameter, repeatable, e.g. --set curve_compensation=[0.15,0.05]), --face SC
(which face of a .ttc/.otc), --sample TEXT (only these characters, for quick tests).
"""
import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from . import Error
from . import config as cfg
from . import build


# config/default.toml of the source tree, else of the current folder (an installed,
# non-editable package run in the checkout); neither: the built-in defaults
# (config.Params, identical to that file)
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / 'config' / 'default.toml'


def _default_config():
    for path in (DEFAULT_CONFIG, Path.cwd() / 'config' / 'default.toml'):
        if path.exists():
            return path
    return None


def _params(a):
    path = a.config or _default_config()
    try:
        return cfg.override(cfg.load(path), getattr(a, 'set', None))
    except (ValueError, KeyError) as e:
        raise SystemExit(f'bad parameter: {e.args[0] if e.args else e}') from None


def _prepare(path, face, sample, index=None):
    """open one face; for --sample subset to the sample text and drop subroutines.
    For full builds, skip the expensive full-font subset + desubroutinize pass
    because every non-empty charstring is rebuilt from scratch in build.py (where
    subroutines and hints are cleared directly in milliseconds)."""
    font = build.open_font(path, index, face)
    if not sample:
        return font
    from fontTools import subset
    o = subset.Options()
    o.layout_features = ['*']; o.layout_scripts = ['*']
    o.name_IDs = ['*']; o.name_languages = ['*']; o.name_legacy = True
    o.notdef_outline = True; o.glyph_names = True; o.hinting = False
    o.desubroutinize = True; o.drop_tables = []; o.legacy_kern = True
    s = subset.Subsetter(o)
    # variation selectors (U+FE00…, U+E0100…) are not in the best cmap but must be
    # requested too, or the subsetter drops the format-14 cmap (UVS) subtable
    selectors = [v for t in font['cmap'].tables if t.format == 14 for v in t.uvsDict]
    s.populate(text=sample, unicodes=selectors)
    s.subset(font)
    font._pingyuan_subsetted = True
    return font


def plain_params(p):
    return replace(p, max_stem=(-1.0, -1.0), round_corners=False, hstem_thickness=(1.0, 1.0),
                   zhonggong_x=(0.0, 0.0), zhonggong_y=(0.0, 0.0), face_width=1.0)


def main(argv=None):
    try:
        _main(argv)
    except Error as e:
        raise SystemExit(str(e)) from None
    except FileNotFoundError as e:          # a source, --config or folder that is not there
        raise SystemExit(f'not found: {e.filename or e}') from None
    except KeyboardInterrupt:
        # the workers ignore Ctrl+C (procs.py); the pools are stopped on the way out
        print('\ninterrupted (release: --resume carries on)', file=sys.stderr, flush=True)
        sys.exit(130)


def _main(argv=None):
    ap = argparse.ArgumentParser(prog='pingyuan', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    def _conf(s):
        s.add_argument('--config')
        s.add_argument('--set', action='append', metavar='KEY=VALUE',
                       help='override a parameter of the config (TOML value), e.g. --set zhonggong_kana=0.5')

    def common(s):
        _conf(s)
        s.add_argument('--face',
                       help='face of a .ttc/.otc (default SC): region (SC TC HK JP KR, or CN TW ...) and optional '
                            'style, e.g. "KR Bold"; a single .otf is what it is')
        s.add_argument('--region', help='region of the output names; default: read from the source')
        s.add_argument('--index', type=int, help='face index instead of --face')
        s.add_argument('--sample', help='only these characters (quick test build)')
        s.add_argument('--workers', type=int, default=2)

    s = sub.add_parser('build-vf'); s.add_argument('src'); s.add_argument('out'); common(s)
    s = sub.add_parser('build-static'); s.add_argument('src'); s.add_argument('out'); common(s)
    s.add_argument('--weight', type=int, help='weight of the source (250..900); default from its style name')
    s = sub.add_parser('build-batch', help='build static weights of one or more regions with one worker pool')
    s.add_argument('src'); s.add_argument('out_dir'); _conf(s)
    s.add_argument('--region', default='SC', help='SC, a list (SC,TC,JP) or all: regions sharing glyphs are processed once')
    s.add_argument('--weights', default='ExtraLight,Light,Regular,Medium,SemiBold,Bold,Heavy')
    s.add_argument('--workers', type=int, default=2)
    s = sub.add_parser('release', help='the whole release: build, hint, compress, WOFF2, collections, checks')
    s.add_argument('src', help="Source Han Serif's static super OTC (SourceHanSerif.ttc)")
    s.add_argument('src_vf', help='its variable super OTC (SourceHanSerif-VF.otf.ttc)')
    s.add_argument('out'); _conf(s)
    s.add_argument('--region', default='all', help='all (default), or a list: SC,TC')
    s.add_argument('--weights', help='static weights (default: all seven)')
    s.add_argument('--workers', type=int, help='worker processes (default: every CPU)')
    s.add_argument('--qa-workers', type=int, default=4, help='fonts checked at once (each holds a font and its source)')
    s.add_argument('--no-hint', action='store_true'); s.add_argument('--no-woff2', action='store_true')
    s.add_argument('--no-compress-vf', action='store_true', help='leave the variable fonts unsubroutinized '
                   '(subroutinizing CFF2 needs about 6 GB of memory)')
    s.add_argument('--fontbakery', action='store_true', help="also run Font Bakery's universal profile (slow)")
    s.add_argument('--prev', help='the previous release folder: every glyph compared with it')
    s.add_argument('--resume', action='store_true', help='carry on after the last finished step')
    s.add_argument('--clean', action='store_true', help='empty OUT first (an earlier release in it)')
    s = sub.add_parser('pack-otc', help='pack static weights in DIR into a .ttc collection')
    s.add_argument('dir'); s.add_argument('--out')
    s.add_argument('--region', default='SC', help='SC, a list (SC,TC) or all'); _conf(s)
    s.add_argument('--super', action='store_true',
                   help='one collection of every region and weight in DIR, the regions of a weight sharing '
                        'their outlines: PingyuanSerif.ttc, and PingyuanSerif-VF.ttc of the variable fonts '
                        '(--out: the folder for them)')
    s = sub.add_parser('reference'); s.add_argument('src'); s.add_argument('out'); common(s)
    s.add_argument('--weight', type=int)
    s = sub.add_parser('qa-outline'); s.add_argument('src'); common(s)
    s.add_argument('--weight', type=int, help='static source: its weight')
    s.add_argument('--out', required=True); s.add_argument('--shard', default='0/1')
    s = sub.add_parser('qa-counters'); s.add_argument('reference'); s.add_argument('new')
    s.add_argument('--weights', default='300,400,900'); s.add_argument('--out', required=True)
    s.add_argument('--shard', default='0/1'); s.add_argument('--workers', type=int, default=2)
    s = sub.add_parser('sheet'); s.add_argument('json'); s.add_argument('reference'); s.add_argument('new'); s.add_argument('out')
    s.add_argument('--select', default='common', help="top | common | type:<kind>")
    s.add_argument('--limit', type=int, default=48)
    s = sub.add_parser('grid'); s.add_argument('out'); s.add_argument('text'); s.add_argument('fonts', nargs='+', help='label=path')
    s.add_argument('--wght', type=int, default=400); s.add_argument('--size', type=int, default=190)
    s = sub.add_parser('stack'); s.add_argument('out'); s.add_argument('text'); s.add_argument('fonts', nargs='+', help='label=path')
    s.add_argument('--wght', type=int, default=400); s.add_argument('--mode', default='line', choices=['line', 'fill'])
    s = sub.add_parser('crop'); s.add_argument('out'); s.add_argument('char'); s.add_argument('box', help='x0,y0,x1,y1 in font units')
    s.add_argument('fonts', nargs='+', help='label=path'); s.add_argument('--wght', type=int, default=400)
    s = sub.add_parser('rename', help='apply the names from the config to an already built font')
    s.add_argument('font'); s.add_argument('out'); _conf(s)
    s.add_argument('--region', help='SC TC HK JP KR; default: read from the font name')
    s = sub.add_parser('qa-release', help='release checks of a finished set of fonts; exit 1 on failure')
    s.add_argument('dir', help='folder with PingyuanSerif<R>-<Weight>.otf and PingyuanSerif<R>VF.otf')
    s.add_argument('--src', required=True, help='Source Han Serif static super OTC (or the region\'s .otc)')
    s.add_argument('--src-vf', required=True, help='Source Han Serif variable .ttc/.otf')
    s.add_argument('--prev', help='folder with the previous release, to compare every glyph')
    s.add_argument('--out', help='where report.md / report.json / changes.png go (default: DIR)')
    s.add_argument('--region', default='SC', help='SC, a list (SC,TC) or all (a report folder qa-<R> each)'); _conf(s)
    s.add_argument('--no-ots', action='store_true', help='skip the OpenType Sanitizer')
    s.add_argument('--workers', type=int, help='parallel font workers (default: CPU count)')
    s = sub.add_parser('compress', help='subroutinize built fonts (cffsubr); the variable font only with --include-vf')
    s.add_argument('dir'); s.add_argument('--out', help='write here instead of replacing the files in DIR')
    s.add_argument('--include-vf', action='store_true', help='also the variable font (needs ~6 GB of memory)')
    s.add_argument('--workers', type=int, default=1, help='parallel font processes (~3-4 GB RAM per static weight)')
    _conf(s)
    s = sub.add_parser('woff2', help='WOFF2 copies of every .otf in DIR (needs brotli)')
    s.add_argument('dir'); s.add_argument('--out', help='write here instead of next to the .otf files')
    s.add_argument('--workers', type=int, default=1)
    s = sub.add_parser('hint', help='autohint the static fonts in DIR with psautohint, else otfautohint (pip install psautohint / afdko)')
    s.add_argument('dir'); s.add_argument('--src', required=True, help='Source Han Serif static super OTC (zones and stems are taken from it)')
    s.add_argument('--region', default='SC', help='SC, a list (SC,TC) or all'); s.add_argument('--out'); _conf(s)
    s.add_argument('--processes', type=int, help='hinting processes (default: CPU count, at most 8)')
    s = sub.add_parser('specimen'); s.add_argument('font'); s.add_argument('reference'); s.add_argument('out_html')
    s.add_argument('--wght', type=int, default=400); s.add_argument('--png'); s.add_argument('--pdf')

    a = ap.parse_args(argv)
    for k in ('out', 'out_html', 'png', 'pdf'):      # output files: their folders may not exist yet
        out = getattr(a, k, None)
        if out and Path(out).suffix:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
    if a.cmd in ('qa-outline', 'qa-counters', 'sheet'):
        from . import qa                  # imported on demand: PIL/scipy/freetype stay out of build workers
    if a.cmd in ('grid', 'stack', 'crop', 'specimen'):
        from . import render
    pairs = lambda xs: [tuple(x.split('=', 1)) for x in xs]

    if a.cmd == 'build-vf':
        p = _params(a)
        build.build_variable(_prepare(a.src, a.face, a.sample, a.index), a.out, p, a.workers, region=a.region)
    elif a.cmd == 'build-static':
        p = _params(a)
        build.build_static(_prepare(a.src, a.face, a.sample, a.index), a.out, p, a.weight, a.workers,
                           region=a.region)
    elif a.cmd == 'build-batch':
        p = _params(a)
        ws = [w.strip() for w in a.weights.split(',') if w.strip()]
        build.build_static_batch(a.src, a.out_dir, p, region=a.region, weights=ws, workers=a.workers)
    elif a.cmd == 'release':
        from . import dist
        ws = [w.strip() for w in a.weights.split(',') if w.strip()] if a.weights else None
        n = dist.run(a.src, a.src_vf, a.out, _params(a), region=a.region, weights=ws, workers=a.workers,
                     hint=not a.no_hint, compress_vf=not a.no_compress_vf, woff2=not a.no_woff2,
                     fontbakery=a.fontbakery, prev=a.prev, resume=a.resume, qa_workers=a.qa_workers,
                     clean=a.clean)
        if n:
            sys.exit(1)
    elif a.cmd == 'pack-otc':
        from . import compress, regions
        p = _params(a)
        if a.super:                                  # --out: the folder for both collections
            d = Path(a.out) if a.out else Path(a.dir)
            kinds = [v for v in (False, True)
                     if any(Path(a.dir).glob(f'{p.ps_name}*VF.otf' if v else f'{p.ps_name}*-*.otf'))]
            if not kinds:
                raise SystemExit(f'no {p.ps_name}<Region>-<Weight>.otf or <Region>VF.otf in {a.dir}')
            for v in kinds:
                compress.pack_super_otc(a.dir, p, d / f'{p.ps_name}{"-VF" if v else ""}.ttc', variable=v)
        else:
            rs = regions.parse_list(a.region)
            for r in rs:                             # several regions: default names in DIR
                compress.pack_otc(a.dir, a.out if len(rs) == 1 else None, region=r, ps_name=p.ps_name)
    elif a.cmd == 'reference':
        p = plain_params(_params(a))
        font = _prepare(a.src, a.face, a.sample, a.index)
        if 'CFF2' in font:
            build.build_variable(font, a.out, p, a.workers, region=a.region)
        else:
            build.build_static(font, a.out, p, a.weight, a.workers, region=a.region)
    elif a.cmd == 'qa-outline':
        p = _params(a)
        font = _prepare(a.src, a.face, a.sample, a.index)
        ts = (0.0, 1.0) if 'CFF2' in font else (p.t_for_weight(a.weight or build.WEIGHT_NAMES.get(build.style_of(font), 400)),)
        k, n = map(int, a.shard.split('/'))
        res = qa.outline(font, p, ts, (k, n), workers=a.workers)
        Path(a.out).write_text(json.dumps(res), encoding='utf-8')
        print(json.dumps(qa.summary(res), ensure_ascii=False))
    elif a.cmd == 'qa-counters':
        k, n = map(int, a.shard.split('/'))
        res = qa.counters(a.reference, a.new, [int(w) for w in a.weights.split(',')],
                          shard=(k, n), workers=a.workers)
        Path(a.out).write_text(json.dumps(res), encoding='utf-8')
        print(json.dumps(qa.counter_summary(res)))
    elif a.cmd == 'sheet':
        res = json.loads(Path(a.json).read_text(encoding='utf-8'))
        print(qa.sheet(res, a.reference, a.new, a.out, a.select, a.limit), 'glyphs')
    elif a.cmd == 'grid':
        render.grid(a.out, a.text, a.wght, pairs(a.fonts), a.size)
    elif a.cmd == 'stack':
        render.stack(a.out, a.text, a.wght, pairs(a.fonts), a.mode)
    elif a.cmd == 'crop':
        render.crop(a.out, a.char, a.wght, tuple(float(v) for v in a.box.split(',')), pairs(a.fonts))
    elif a.cmd == 'rename':
        from fontTools.ttLib import TTFont
        from . import fontmeta
        p = _params(a)
        f = TTFont(a.font)
        variable = 'fvar' in f
        style = None if variable else build.STYLE_FOR_WEIGHT.get(f['OS/2'].usWeightClass, 'Regular')
        from . import regions
        region = regions.normalize(a.region) if a.region else \
            regions.of_font(f, extra_prefixes=(p.family,))
        if region is None:
            raise SystemExit('cannot tell the region from the font name: pass --region')
        fontmeta.names(f, p, style, variable, region)
        from . import files
        files.save(f, a.out, close=(f,))
    elif a.cmd == 'qa-release':
        from . import release, regions
        rs = regions.parse_list(a.region)
        failed = 0
        for r in rs:
            # several regions: one report folder each (qa-SC, qa-TC ...) under --out / DIR
            out = a.out if len(rs) == 1 else str(Path(a.out or a.dir) / f'qa-{r}')
            R = release.run(a.dir, a.src, a.src_vf, _params(a), r, a.prev, out, not a.no_ots, workers=a.workers)
            for f, c, st_, d in R.rows:
                if st_ != 'pass':
                    print(f'{r} {st_:4s} {f:10s} {c}: {d}')
            print(f"{r}: {len(R.rows)} checks, {len(R.failed)} failed -> {out or a.dir}/report.md")
            failed += len(R.failed)
        sys.exit(1 if failed else 0)
    elif a.cmd == 'compress':
        from . import compress
        compress.run(a.dir, a.out, a.include_vf, workers=a.workers, p=_params(a))
    elif a.cmd == 'woff2':
        from . import compress
        compress.to_woff2(a.dir, a.out, workers=a.workers)
    elif a.cmd == 'hint':
        from . import hint
        hint.run(a.dir, a.src, _params(a), a.region, a.out, a.processes)
    elif a.cmd == 'specimen':
        render.specimen(a.out_html, a.font, a.reference, a.wght, a.png, a.pdf)


if __name__ == '__main__':
    main()
