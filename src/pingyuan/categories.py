"""Glyph categories by Unicode block, instead of guessing from the advance width.

    han     CJK ideographs, radicals, strokes, CJK compatibility squares: the full
            treatment (inner-space expansion, horizontal-stroke thickening).
    kana    hiragana, katakana (full and half width): as han, with its own
            expansion strength (`zhonggong_kana`).
    hangul  Hangul syllables and jamo: as han, with `zhonggong_hangul`.
    punct   full-width punctuation, brackets, quotes (。、 are handled as rigid
            dots elsewhere): squashed and thickened like the ideographs but not
            expanded, so they stay where the font's own spacing (palt/halt/vpal)
            expects them.
    symbol  geometric shapes, enclosed alphanumerics/ideographs, arrows, dingbats:
            scaled uniformly about the em-box centre by `symbol_scale`, so ○ stays
            a circle and ① a round badge.
    wide    full-width Latin letters and digits: squashed only, like Latin.
    latin   everything else (proportional Latin, Greek, Cyrillic, digits, marks):
            squashed only.

Full-width categories (punct, symbol, wide) apply to full-width glyphs only; a
proportional glyph in those blocks is treated as latin. Glyphs without a code point
(vertical, regional, ligature forms …) inherit the category of the glyph they are
substituted from; anything still unknown falls back to the advance width.
"""

from . import procs

HAN, KANA, HANGUL, PUNCT, SYMBOL, WIDE, LATIN = 'han', 'kana', 'hangul', 'punct', 'symbol', 'wide', 'latin'

# (first, last, category); earlier entries win
RANGES = (
    # kana inside the CJK punctuation block / iteration marks that are letters
    (0x3005, 0x3007, HAN), (0x3021, 0x3029, HAN), (0x3038, 0x303B, HAN),
    (0x3031, 0x3035, KANA),
    (0x3000, 0x303F, PUNCT),
    (0x3040, 0x30FF, KANA), (0x31F0, 0x31FF, KANA), (0xFF66, 0xFF9F, KANA),
    (0x1B000, 0x1B16F, KANA), (0x3190, 0x319F, HAN),
    (0x1100, 0x11FF, HANGUL), (0x3130, 0x318F, HANGUL), (0xA960, 0xA97F, HANGUL),
    (0xAC00, 0xD7AF, HANGUL), (0xD7B0, 0xD7FF, HANGUL), (0xFFA0, 0xFFDC, HANGUL),
    (0x2E80, 0x2FDF, HAN), (0x2FF0, 0x2FFF, HAN), (0x31C0, 0x31EF, HAN),
    (0x3100, 0x312F, HAN), (0x31A0, 0x31BF, HAN),          # bopomofo: like ideographs
    # CJK compatibility squares: katakana words, era names, hours and days stay with
    # the ideographs; the Latin unit squares (㎜ ㎏ ㏋ …) are full-width Latin
    (0x3371, 0x337A, WIDE), (0x3380, 0x33DF, WIDE), (0x33FF, 0x33FF, WIDE),
    (0x3300, 0x33FF, HAN),
    (0x32FF, 0x32FF, HAN),                                  # ㋿ (Reiwa) like ㍻ ㍼ ㍽ ㍾
    (0x3400, 0x4DBF, HAN), (0x4E00, 0x9FFF, HAN), (0xF900, 0xFAFF, HAN),
    (0x20000, 0x3FFFF, HAN),
    (0xFF10, 0xFF19, WIDE), (0xFF21, 0xFF3A, WIDE), (0xFF41, 0xFF5A, WIDE),
    (0xFF01, 0xFF65, PUNCT), (0xFFE0, 0xFFEE, PUNCT),
    (0xFE10, 0xFE1F, PUNCT), (0xFE30, 0xFE4F, PUNCT), (0xFE50, 0xFE6F, PUNCT),
    (0x203B, 0x203B, SYMBOL),                               # ※: a mark like ○ ⊕, not punctuation
    (0x2010, 0x205E, PUNCT),
    (0x3200, 0x32FF, SYMBOL), (0x1F100, 0x1F2FF, SYMBOL),
    (0x2460, 0x24FF, SYMBOL), (0x2776, 0x2793, SYMBOL),
    (0x20DD, 0x20E0, SYMBOL), (0x2295, 0x22A1, SYMBOL),
    (0x2190, 0x21FF, SYMBOL), (0x25A0, 0x25FF, SYMBOL), (0x2600, 0x27BF, SYMBOL),
    (0x2B00, 0x2BFF, SYMBOL),
    (0x2500, 0x259F, WIDE),
)
FULL_WIDTH_ONLY = (PUNCT, SYMBOL, WIDE)


def of_codepoint(u):
    for a, b, c in RANGES:
        if a <= u <= b:
            return c
    return None


def _proportional(u):
    """always a proportional Latin glyph: ASCII, and the letters and figures of
    the Latin, Greek and Cyrillic blocks (Latin-1 symbols such as § ± × ÷ are full
    width in CJK fonts; Ж Ш Ю come close to 1000 in some weights)"""
    if u < 0x80:
        return True
    if (0x80 <= u <= 0x24F or 0x370 <= u <= 0x52F or 0x1E00 <= u <= 0x1FFF
            or 0xFB00 <= u <= 0xFB06):
        import unicodedata
        return unicodedata.category(chr(u))[0] in 'LN'
    return False


def classify(font, p):
    """-> {glyph name: category} for every glyph of the font."""
    hm = font['hmtx']
    full = set(p.cjk_widths)
    out = {}
    # a glyph with several code points takes the category of one in a listed block
    # first: 〈 〉 are both U+2329 / U+232A (unlisted) and U+3008 / U+3009 (CJK
    # punctuation), ／ both U+2215 and U+FF0F
    for u, g in sorted(font.getBestCmap().items(), key=lambda ug: (of_codepoint(ug[0]) is None, ug[0])):
        c = of_codepoint(u)
        if c is None:
            # Mapped full-width non-CJK glyphs (Roman numerals, ℃, ±, ×, ÷ ...) are
            # squashed cleanly like full-width Latin rather than getting Hanzi
            # inner-space fisheye distortion. Latin letters and figures are
            # proportional whatever their width: some land on 1000 or 966 in one
            # weight only (@ in Heavy, % ½ in Bold, ﬃ in Light) and must not
            # change their treatment there.
            c = LATIN if _proportional(u) or hm[g][0] not in full else WIDE
        elif c in FULL_WIDTH_ONLY and hm[g][0] not in full:
            c = LATIN
        out.setdefault(g, c)
    # unmapped glyphs: follow GSUB substitutions from mapped ones
    if 'GSUB' in font:
        fwid = set()
        for fr in font['GSUB'].table.FeatureList.FeatureRecord:
            if fr.FeatureTag == 'fwid':
                fwid.update(fr.Feature.LookupListIndex)
        fwid_targets = {b for st in gsub_subtables(font, fwid)
                        for b in (getattr(st, 'mapping', None) or {}).values()}
        edges = []
        for st in gsub_subtables(font):
            if getattr(st, 'mapping', None):
                edges += [(a, b) for a, b in st.mapping.items()]
            elif getattr(st, 'alternates', None):
                edges += [(a, b) for a, bs in st.alternates.items() for b in bs]
            elif getattr(st, 'ligatures', None):
                edges += [(first, l.LigGlyph) for first, ls in st.ligatures.items() for l in ls]
        changed = True
        while changed:
            changed = False
            for a, b in edges:
                if a in out and b not in out:
                    c = out[a]
                    if c in FULL_WIDTH_ONLY and hm[b][0] not in full:
                        c = LATIN
                    elif c == LATIN and hm[b][0] in full and (hm[a][0] not in full or b in fwid_targets):
                        c = WIDE            # full-width form of a proportional letter
                    out[b] = c
                    changed = True
    for g in font.getGlyphOrder():
        if g not in out:
            out[g] = HAN if hm[g][0] in full else LATIN
    return out


def gsub_subtables(font, lookups=None):
    """the GSUB subtables in lookup order (extension subtables unwrapped);
    lookups: only these lookup indices."""
    if 'GSUB' not in font:
        return
    lk_list = font['GSUB'].table.LookupList.Lookup
    for i in (range(len(lk_list)) if lookups is None else lookups):
        yield from procs.subtables(lk_list[i])


def behaviour(cat, adv, p):
    """-> (zhonggong factor, thicken horizontal strokes?, uniform scaling?)"""
    full = adv in p.cjk_widths and cat != LATIN
    if cat == SYMBOL:
        return 0.0, False, full
    zg = {HAN: 1.0, KANA: p.zhonggong_kana, HANGUL: p.zhonggong_hangul}.get(cat, 0.0)
    thicken = cat in (HAN, KANA, HANGUL, PUNCT)
    return (zg if full else 0.0), thicken, False


def face(cat, adv, p, rule=False):
    """the glyph takes `face_width` (full-width ideographs, kana, hangul), whatever
    its inner-space expansion"""
    return cat in (HAN, KANA, HANGUL) and adv in p.cjk_widths and not rule


# Rules: glyphs that join their neighbours (box drawing, block elements, the
# box-drawing pieces of Misc Technical, wave dash, long dashes). Their horizontal
# lines are not thickened (so they match the vertical ones and each other), and
# corners where an edge runs along the em box are left square.
RULE_RANGES = ((0x2500, 0x259F), (0x23BA, 0x23CC), (0x25E2, 0x25E5), (0x2E3A, 0x2E3B),
               (0x3030, 0x3030), (0x2014, 0x2016), (0xFE31, 0xFE32))


def rule_glyphs(font):
    cmap = font.getBestCmap()
    cps = {u for u in cmap if any(a <= u <= b for a, b in RULE_RANGES)}
    return rigid_glyphs(font, cps)


# Dot punctuation kept undistorted (a round period stays round). The variants
# reached through GSUB (vertical, regional, full/half-width forms) and through
# variation sequences are included.
RIGID_CODEPOINTS = (0x3001, 0x3002, 0xFF0C, 0xFF0E, 0xFF1A, 0xFF1B, 0x30FB, 0xFF61, 0xFF64,
                    0xFF65, 0xFE10, 0xFE11, 0xFE12, 0xFE13, 0xFE14, 0xFE30, 0xFE50, 0xFE51,
                    0xFE52, 0xFE54, 0xFE55, 0x2027,
                    0x00A9, 0x00AE, 0x2117)          # © ® ℗: a ring, kept round like 。


# Leaders and ellipses (… ‥ ⋯ ⋮ ︙): every dot keeps its round shape about its own
# centre, so the dots stay where they were and the total width does not change.
DOT_CODEPOINTS = (0x2025, 0x2026, 0x22EE, 0x22EF, 0xFE19,
                  0x002E, 0x003A, 0x00B7,  # the Latin full stop, colon and middle dot (Chinese 间隔号) too
                  0x2234, 0x2235, 0x2236, 0x2237)   # ∴ ∵ ∶ ∷


def dot_glyphs(font):
    return rigid_glyphs(font, DOT_CODEPOINTS)


def rigid_glyphs(font, codepoints=RIGID_CODEPOINTS):
    cmap = font.getBestCmap()
    out = {cmap[u] for u in codepoints if u in cmap}
    for t in font['cmap'].tables:
        if t.format == 14:
            out |= {g for v, l in t.uvsDict.items() for u, g in l if g and u in codepoints}
    subs = {}
    if 'GSUB' in font:
        for st in gsub_subtables(font):
            if getattr(st, 'mapping', None):
                for a, b in st.mapping.items():
                    subs.setdefault(a, set()).add(b)
            elif getattr(st, 'alternates', None):
                for a, bs in st.alternates.items():
                    subs.setdefault(a, set()).update(bs)
    # follow substitutions, but not into glyphs that have code points of their own
    # outside the list (e.g. fullwidth ， -> proportional Latin comma via hwid)
    mapped = {}
    for u, g in cmap.items():
        mapped.setdefault(g, set()).add(u)
    todo = list(out)
    while todo:
        for b in subs.get(todo.pop(), ()):
            if b in out or (b in mapped and not mapped[b] & set(codepoints)):
                continue
            out.add(b); todo.append(b)
    return out


# Latin ring accents (Å å Ů ů ˚ ̊ ẘ ẙ Å): squashed to latin_ring_scale instead of circular.
LATIN_RING_RANGES = (
    (0x00C5, 0x00C5), (0x00E5, 0x00E5), (0x016E, 0x016F), (0x02DA, 0x02DA),
    (0x030A, 0x030A), (0x1E98, 0x1E99), (0x212B, 0x212B),
)

# Glyphs whose small free-standing rings (handakuten, degree sign, Latin ring accents)
# are handled specially, plus glyphs reached from them through GSUB.
RING_RANGES = ((0x3000, 0x30FF), (0x31F0, 0x31FF), (0xFF61, 0xFF9F), (0x1B000, 0x1B16F),
               (0x00B0, 0x00B0), (0x2103, 0x2103), (0x2109, 0x2109)) + LATIN_RING_RANGES


def _ring_set(font, ranges):
    cmap = font.getBestCmap()
    out = {g for u, g in cmap.items() if any(a <= u <= b for a, b in ranges)}
    if 'GSUB' not in font or not out:
        return out
    singles, ligs = {}, []
    for st in gsub_subtables(font):
        if getattr(st, 'mapping', None):
            for a, b in st.mapping.items():
                singles.setdefault(a, set()).add(b)
        elif getattr(st, 'alternates', None):
            for a, bs in st.alternates.items():
                singles.setdefault(a, set()).update(bs)
        elif getattr(st, 'ligatures', None):
            for first, ls in st.ligatures.items():
                for l in ls:
                    ligs.append(([first] + list(l.Component), l.LigGlyph))
    mapped = set(cmap.values())
    changed = True
    while changed:
        changed = False
        for a in list(out):
            for b in singles.get(a, ()):
                if b not in out and b not in mapped:
                    out.add(b); changed = True
        for comps, lig in ligs:
            if lig not in out and lig not in mapped and all(c in out for c in comps):
                out.add(lig); changed = True
    return out


def ring_glyphs(font):
    return _ring_set(font, RING_RANGES)


def latin_ring_glyphs(font):
    return _ring_set(font, LATIN_RING_RANGES)
