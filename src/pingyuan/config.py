"""Parameters of the flattening, loaded from a TOML file.

Every weight-dependent value is given at the light end (ExtraLight, t = 0) and the
heavy end (Heavy, t = 1) and interpolated linearly in between. `t` is the
normalised weight position after Source Han Serif's own avar mapping, so a static
Regular font and the variable font's Regular instance get the same parameters.
"""
from dataclasses import dataclass, field, fields
from pathlib import Path
from . import Error

try:
    import tomllib
except ModuleNotFoundError:          # Python < 3.11
    import tomli as tomllib          # pip install tomli


@dataclass
class Params:
    # --- overall shape ---------------------------------------------------------
    squash: float = 0.80              # vertical scale of every glyph
    squash_center: float = 0.0        # y the squash is centred on (0 = baseline)
    cjk_widths: tuple = (1000, 966)   # advances treated as CJK (ideographs, kana, hangul)
    em_box: tuple = (-120.0, 880.0)   # ideographic em box (bottom, top) of the source; corners
                                      # on its edges or on x = 0 / advance are left sharp so
                                      # box-drawing and block glyphs still tile seamlessly
    curve_compensation: tuple = (0.15, 0.0)  # extra width for flat curves/diagonals (light, heavy); 0 = off
    latin_curve_compensation: tuple = (0.25, 0.25)  # the same for Latin / Greek / Cyrillic (half- and full-width)
    kana_curve_compensation: tuple = (0.15, 0.0)     # the same for kana (default: as the ideographs)
    hangul_curve_compensation: tuple = (0.15, 0.0)   # the same for hangul
    width_max: float = 1.5            # ... up to this many times max_stem wide
    zhonggong_kana: float = 0.75      # inner-space expansion of kana, relative to the ideographs
    zhonggong_hangul: float = 0.25    # same for Hangul (an off-centre ㅇ gets lopsided)
    symbol_scale: float = 0.85         # uniform scale of symbols (○ ■ ① ㊀ arrows …)
    rigid_rings: bool = True          # handakuten etc. keep their round shape too
    rigid_scale: float = 0.9          # uniform scale of dot punctuation (。、・ …), kept undistorted
    latin_ring_scale: tuple = (1.0, 0.9)  # (x, y) scale of Latin ring accents (Å å Ů ů ˚)
    rigid_anchor: str = 'edge'      # 'edge': low/high punctuation keeps its outer edge (not its centre) in place
    ring_anchor: str = 'inner'        # handakuten (ぱ パ ゜): the edge placed by the squash ('inner': towards the middle)
    ring_scale: float = 0.8           # uniform scale of the handakuten
    split_extrema: float = 0.0        # split a curve at an inner extreme beyond its ends by more than this (0: never)
    latin_spacing: float = 0.9        # sidebearings + kerning of proportional Latin, and the word space
    latin_width: float = 0.95         # horizontal scale of proportional Latin (vertical stems keep their width)
    # --- weight-dependent strokes (light end, heavy end) -----------------------
    hstem_thickness: tuple = (1.05, 0.95)   # horizontal-stroke thickness factor (CJK and full-width punctuation)
    face_width: float = 1.00                # linear horizontal face scale (CJK only)
    zhonggong_x: tuple = (0.15, 0.045)      # inner-space expansion, horizontal
    zhonggong_y: tuple = (0.09, 0.027)      # inner-space expansion, vertical
    zhonggong_radius: float = 470.0
    # --- serif rounding ----------------------------------------------------------
    round_corners: bool = True
    round_scope: str = 'all'                # 'cjk' = CJK-width glyphs only, 'all' = every glyph
    round_scale_other: float = 0.7          # radius factor for non-CJK glyphs (Latin, digits, ...)
    round_tip: tuple = (14.0, 24.0)         # radius for sharp tips (serif triangles, stroke heads)
    round_corner: tuple = (4.0, 7.0)        # radius for ordinary convex corners
    tip_turn: float = 100.0
    corner_turn: float = 70.0
    # --- stem detection / mapping internals -----------------------------------
    max_stem: tuple = (90.0, 180.0)         # thickest horizontal stroke still detected
    min_gap_ratio: float = 0.6              # a gap may shrink to this fraction of itself
    stem_margin: float = 24.0
    stem_falloff: float = 60.0
    attached_rigid: float = 40.0
    flat_continuation: float = 3.0
    handle_short: float = 12.0
    handle_blend: float = 36.0
    # --- font-level --------------------------------------------------------------
    vertical_advance: float = 0.85          # vertical advance scale (1000 -> 850)
    line_metrics: float = 0.80              # ascender/descender/... scale
    chws: bool = True                       # generate chws / vchw contextual spacing from halt / vhal
    family: str = 'Pingyuan Serif'          # + ' SC' / ' TC' / ' HK' / ' JP' / ' KR'
    local_names: dict = field(default_factory=lambda: {   # localised family, per region
        'SC': '平远宋', 'TC': '平遠宋', 'HK': '平遠宋', 'JP': '平遠明朝', 'KR': '평원명조'})
    version: str = '1.000'
    # Source Han Serif's avar (user weight -> normalised), used for static fonts
    weight_axis: tuple = (250.0, 900.0)
    avar: dict = field(default_factory=lambda: {
        0.0: 0.0, 0.076904296875: 0.094970703125, 0.23077392578125: 0.21002197265625,
        0.3846435546875: 0.3599853515625, 0.5384521484375: 0.510009765625,
        0.69232177734375: 0.72998046875, 1.0: 1.0})

    # ---------------------------------------------------------------------------
    @property
    def cjk_center_y(self):
        """centre of the em box; the inner-space expansion is centred here"""
        return (self.em_box[0] + self.em_box[1]) / 2.0

    @property
    def ps_name(self):
        """PostScript name prefix: the family without spaces (+ 'SC' ...)"""
        return self.family.replace(' ', '')

    def at(self, name, t):
        v = getattr(self, name)
        if not isinstance(v, (tuple, list)):
            return v                      # a single value: the same at every weight
        lo, hi = v
        return lo + (hi - lo) * t

    def t_for_weight(self, wght):
        """user weight (250..900) -> interpolation position t (0..1) via avar."""
        lo, hi = self.weight_axis
        n = min(1.0, max(0.0, (wght - lo) / (hi - lo)))
        pts = sorted(self.avar.items())
        for (a, fa), (b, fb) in zip(pts, pts[1:]):
            if a <= n <= b:
                return fa + (fb - fa) * (n - a) / (b - a)
        return n


_NAMES = {f.name for f in fields(Params)}
_DICT_FIELDS = {'local_names', 'avar'}          # TOML tables that are values, not sections


def load(path=None):
    """Params from a TOML file. Sections are only for readability: every key is a
    Params field, and may appear once."""
    p = Params()
    if path is None:
        return p
    data = tomllib.loads(Path(path).read_text(encoding='utf-8'))
    flat = {}
    for k, v in data.items():
        sect = isinstance(v, dict) and k not in _DICT_FIELDS
        for kk, vv in (v.items() if sect else [(k, v)]):
            kk = _key(k if sect else None, kk)
            if kk in flat:
                raise KeyError(f'parameter given twice in {path}: {kk}')
            flat[kk] = vv
    _assign(p, flat, path)
    return p


def _key(section, k):
    """a key inside [section] may leave out the section prefix: [round] tip = round_tip"""
    if section and k not in _NAMES and f'{section}_{k}' in _NAMES:
        return f'{section}_{k}'
    return k


_DEFAULTS = Params()
_PAIRS = {f.name for f in fields(Params)
          if isinstance(getattr(_DEFAULTS, f.name), tuple) and f.name not in ('cjk_widths',)}
_CHOICES = {'round_scope': ('cjk', 'all'), 'rigid_anchor': ('center', 'edge'),
            'ring_anchor': ('inner', 'center', 'outer')}
# (lowest, highest) allowed; None = open; '>' before a bound excludes it
_RANGES = {
    'squash': ('>', 0, 2), 'vertical_advance': ('>', 0, 2), 'line_metrics': ('>', 0, 2),
    'latin_spacing': ('>', 0, 2), 'latin_width': ('>', 0, 2), 'face_width': ('>', 0, 2),
    'symbol_scale': ('>', 0, 2), 'rigid_scale': ('>', 0, 2), 'ring_scale': ('>', 0, 2), 'split_extrema': ('', 0, None), 'latin_ring_scale': ('>', 0, 2),
    'hstem_thickness': ('>', 0, 3), 'zhonggong_x': ('', -0.5, 1), 'zhonggong_y': ('', -0.5, 1),
    'zhonggong_radius': ('>', 0, None), 'zhonggong_kana': ('', 0, 3), 'zhonggong_hangul': ('', 0, 3),
    'curve_compensation': ('', 0, 1), 'latin_curve_compensation': ('', 0, 1), 'width_max': ('>', 0, None),
    'kana_curve_compensation': ('', 0, 1), 'hangul_curve_compensation': ('', 0, 1),
    'round_scale_other': ('', 0, 2), 'round_tip': ('', 0, 200), 'round_corner': ('', 0, 200),
    'tip_turn': ('>', 0, 180), 'corner_turn': ('>', 0, 180), 'max_stem': ('>', 0, 1000),
    'min_gap_ratio': ('', 0, 1), 'stem_margin': ('', 0, None), 'stem_falloff': ('>', 0, None),
    'attached_rigid': ('', 0, None), 'flat_continuation': ('', 0, None), 'handle_short': ('', 0, None),
    'handle_blend': ('>', 0, None),
}


def _check_type(k, v, where):
    """the value in the type of the default (an int for a float is fine; a pair may
    be one number, the same at both ends)"""
    d = getattr(_DEFAULTS, k)
    bad = lambda what: ValueError(f'{where}: {k} = {v!r}: expected {what}')
    import math
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    if isinstance(d, bool):
        if not isinstance(v, bool):
            raise bad('true or false')
    elif isinstance(d, float):
        if not num(v):
            raise bad('a number')
        v = float(v)
    elif isinstance(d, str):
        if not isinstance(v, str) or not v.strip():
            raise bad('a string (in quotes), not empty')
    elif k in _PAIRS:
        if num(v):
            v = (float(v), float(v))
        elif not (isinstance(v, tuple) and len(v) == 2 and all(num(x) for x in v)):
            raise bad('two numbers, [light end, heavy end]')
        else:
            v = tuple(float(x) for x in v)
    elif k == 'cjk_widths':
        if not (isinstance(v, tuple) and v and all(isinstance(x, int) and x > 0 for x in v)):
            raise bad('a list of advances, e.g. [1000, 966]')
    elif isinstance(d, dict):
        if not isinstance(v, dict) or not v:
            raise bad('a table, not empty')
        if k == 'avar' and not all(num(a) and num(b) for a, b in v.items()):
            raise bad('a table of finite numbers')
    return v


def validate(p, where='parameters'):
    """ranges and choices, so a bad value stops the run at once instead of
    deep inside a build"""
    for k, (excl, lo, hi) in _RANGES.items():
        v = getattr(p, k)
        for x in (v if isinstance(v, tuple) else (v,)):
            if lo is not None and (x <= lo if excl == '>' else x < lo) or hi is not None and x > hi:
                rng = f"{'(' if excl == '>' else '['}{lo}, {'...' if hi is None else hi}]"
                raise ValueError(f'{where}: {k} = {v!r} is out of range {rng}')
    for k, ok in _CHOICES.items():
        if getattr(p, k) not in ok:
            raise ValueError(f'{where}: {k} = {getattr(p, k)!r}: expected one of {", ".join(ok)}')
    # the expansion d (1 + a (1 - (d/R)^2)^2) folds back where its slope 1 - 0.8 a
    # (at d = sqrt(3/5) R) is not positive: the strongest a must stay below 1.25
    a = max(max(p.zhonggong_x), max(p.zhonggong_y)) * max(1.0, p.zhonggong_kana, p.zhonggong_hangul)
    if a >= 1.25:
        raise ValueError(f'{where}: zhonggong x / y times the kana / hangul strength reaches {a:g}: '
                         'outlines would fold over (must stay below 1.25)')
    if not p.em_box[0] < p.em_box[1]:
        raise ValueError(f'{where}: em_box {p.em_box}: bottom must be below top')
    if not p.weight_axis[0] < p.weight_axis[1]:
        raise ValueError(f'{where}: weight_axis {p.weight_axis}: lightest first')
    pts = sorted(p.avar.items())
    if not pts or pts[0] != (0.0, 0.0) or pts[-1] != (1.0, 1.0) or any(b[1] < a[1] for a, b in zip(pts, pts[1:])):
        raise ValueError(f'{where}: avar must run from 0 -> 0 to 1 -> 1 without going back')
    import re
    if not re.fullmatch(r'\d+\.\d{3}', p.version):
        raise ValueError(f'{where}: version {p.version!r}: expected like "1.000"')
    from . import regions
    bad = set(p.local_names) - set(regions.LANGUAGE)
    if bad or not all(isinstance(v, str) for v in p.local_names.values()):
        raise ValueError(f'{where}: local_names: regions {", ".join(regions.LANGUAGE)} with names as strings')
    return p


def _assign(p, flat, where):
    for k, v in flat.items():
        if k not in _NAMES:
            raise KeyError(f'unknown parameter in {where}: {k}')
        if isinstance(v, list):
            v = tuple(v)
        if k == 'avar':                   # TOML keys are strings
            try:
                v = {float(a): float(b) for a, b in v.items()}
            except (AttributeError, ValueError, TypeError):
                raise ValueError(f'{where}: avar: expected a table of numbers') from None
        setattr(p, k, _check_type(k, v, where))
    validate(p, where)


def override(p, items):
    """Apply command-line overrides, each 'key=value' with a TOML value, e.g.
    'curve_compensation=[0.15, 0.05]' or 'round_scope="cjk"'. The key may carry its
    section ('strokes.curve_compensation'); a bare word that is not valid TOML is
    taken as a string (round_scope=cjk)."""
    flat = {}
    for it in items or ():
        if '=' not in it:
            raise Error(f'--set needs key=value: {it}')
        k, v = (x.strip() for x in it.split('=', 1))
        sect, _, k = k.rpartition('.')
        k = _key(sect, k)
        try:
            val = tomllib.loads(f'v = {v}')['v']
        except tomllib.TOMLDecodeError:
            val = v
        flat[k] = val
    _assign(p, flat, '--set')
    return p

