"""The direct charstring encoders in build.py must give the same bytes as the
fontTools pens (run this after upgrading fontTools)."""
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.varLib.cff import CFF2CharStringMergePen
from fontTools.varLib.models import VariationModel
from pingyuan import charstrings
from test_golden import CASES


def _ops(out):
    return [(op, tuple(tuple(pt) for pt in args)) for op, args in out]


def test_t2_matches_pen():
    for c in CASES:
        if len(c['out']) != 1:
            continue
        ops = _ops(c['out'][0])
        for width in (None, 120):
            pen = T2CharStringPen(width, None)
            for op, args in ops:
                getattr(pen, op)(*args)
            cs = pen.getCharString(); cs.compile()
            assert charstrings._t2_bytecode(ops, width) == cs.bytecode, c['name']


def test_cff2_matches_pen():
    model = VariationModel([{}, {'wght': 1.0}], axisOrder=['wght'])
    n = 0
    for c in CASES:
        if len(c['out']) != 2:
            continue
        outs = [_ops(o) for o in c['out']]
        pen = CFF2CharStringMergePen([], c['glyph'], 2, 0)
        for m, ops in enumerate(outs):
            if m:
                pen.restart(m)
            for op, args in ops:
                getattr(pen, op)(*args)
        cs = pen.getCharString(var_model=model, optimize=True); cs.compile(isCFF2=True)
        assert charstrings._cff2_bytecode(outs, model) == cs.bytecode, c['name']
        n += 1
    assert n


def test_fallback_on_mismatch(monkeypatch):
    c = next(c for c in CASES if len(c['out']) == 1)
    ops = _ops(c['out'][0])
    monkeypatch.setattr(charstrings, '_t2_bytecode', lambda ops, width: b'bogus')
    monkeypatch.setitem(charstrings._FAST, 't2', True)
    monkeypatch.setitem(charstrings._fast_checked, 't2', 0)

    class Old:
        private = None; globalSubrs = None
    bc = charstrings._static_bytecode(ops, None, Old())
    assert bc != b'bogus' and charstrings._FAST['t2'] is False
