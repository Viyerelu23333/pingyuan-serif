"""Regions (SC / TC / HK / JP / KR) and how to find them in source font names.

Source Han Serif names its faces without a region for Japanese ("Source Han Serif
VF", "Source Han Serif Bold"), with "K" for Korean and "HC" for Hong Kong; Noto
Serif CJK uses JP / KR / SC / TC / HK. Both are mapped onto one set of codes,
which are also the suffixes of the output family (Pingyuan Serif SC, ... JP).
"""

from . import Error

# region code -> Windows language ID of the localised family name
LANGUAGE = {'SC': 0x0804, 'TC': 0x0404, 'HK': 0x0C04, 'JP': 0x0411, 'KR': 0x0412}

# region code -> BCP 47 tag for shaping: the language system picks the region's
# locl forms (a bare 'zh' is Simplified Chinese to HarfBuzz)
BCP47 = {'SC': 'zh-Hans', 'TC': 'zh-Hant', 'HK': 'zh-HK', 'JP': 'ja', 'KR': 'ko'}

ALIASES = {'SC': 'SC', 'CN': 'SC', 'TC': 'TC', 'TW': 'TC', 'HK': 'HK', 'HC': 'HK',
           'JP': 'JP', 'J': 'JP', 'JA': 'JP', 'KR': 'KR', 'K': 'KR', 'KO': 'KR'}

# prefixes of the source families; the first token after them is the region
# (none for Source Han Serif Japanese)
PREFIXES = {'Source Han Serif': 'JP', 'Noto Serif CJK': None}


def normalize(code):
    c = ALIASES.get(str(code).upper())
    if c is None:
        raise Error(f'unknown region {code!r}: use one of SC, TC, HK, JP, KR')
    return c


def parse_list(arg):
    """'SC' / 'SC,TC,JP' / 'all' -> list of region codes"""
    if str(arg).strip().lower() == 'all':
        return list(LANGUAGE)
    return [normalize(r.strip()) for r in str(arg).split(',') if r.strip()]


def parse(full_name, extra_prefixes=()):
    """'Source Han Serif K VF' -> ('KR', 'VF'); 'Noto Serif CJK SC Bold' -> ('SC', 'Bold');
    'Source Han Serif Bold' -> ('JP', 'Bold'). Returns (None, name) if unknown."""
    name = (full_name or '').strip()
    prefixes = dict(PREFIXES)
    prefixes.update({p: None for p in extra_prefixes})
    for prefix, default in sorted(prefixes.items(), key=lambda kv: -len(kv[0])):
        if name == prefix or name.startswith(prefix + ' '):
            tokens = name[len(prefix):].split()
            if tokens and tokens[0].upper() in ALIASES:
                return ALIASES[tokens[0].upper()], ' '.join(tokens[1:])
            return default, ' '.join(tokens)
    return None, name


def of_font(font, extra_prefixes=()):
    """Region of an opened font, from its full name (name ID 4)."""
    return parse(font['name'].getDebugName(4), extra_prefixes)[0]
