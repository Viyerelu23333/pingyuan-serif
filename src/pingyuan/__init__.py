"""pingyuan — 平远宋 (Pingyuan Serif): Source Han Serif squashed vertically into a wide, low Song/Mincho.

Modules
  config    parameters (TOML) and weight interpolation
  outline   contour plumbing, overlap tests
  categories  glyph classes (han / kana / hangul / punct / symbol / latin) by Unicode block
  stems     horizontal / vertical stem detection
  mapping   the stem-aware squash and inner-space (zhonggong) expansion
  widths    width compensation of curved / diagonal strokes (ray casting)
  rings     handakuten and other small rings kept round
  corners   serif rounding
  glyph     per-glyph pipeline shared by both builders
  build     variable (CFF2, two masters) and static (CFF) builders, worker pools
  chws      contextual half-width spacing (chws / vchw) from halt / vhal
  share     regions that share their outlines: grouping, table transplants
  spacing   Latin respacing and kerning
  fontmeta  vertical metrics, GPOS, BASE, line metrics, names
  regions   SC / TC / HK / JP / KR faces and names
  qa        automated checks (counters, outline quality) and contact sheets
  release   release checks on a finished set (qa-release)
  hint, compress  post-processing (psautohint / otfautohint, cffsubr), collections
  dist      the whole release (build -> vf -> hint -> compress -> woff2 -> pack -> qa)
  procs, files, bakery  worker pools, safe saving, Font Bakery
  render    comparison images and HTML specimens
"""
import os

# Prevent BLAS/OpenMP libraries (OpenBLAS/MKL) from spawning N threads per worker
# process (e.g. 20 workers x 20 threads = 400 threads fighting over 20 cores).
for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ.setdefault(_k, '1')



class Error(Exception):
    """a problem with the input or the run (a missing file, bad parameters, a
    step that failed): the command line prints it without a traceback"""


__version__ = '1.000'   # keep equal to `version` in config/default.toml
