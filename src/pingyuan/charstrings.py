"""CFF / CFF2 charstrings of the transformed outlines.

The per-glyph output of glyph.process (integer moveTo / lineTo / curveTo ops) is
encoded here. The direct encoders produce the same bytes as fontTools'
T2CharStringPen and CFF2CharStringMergePen, without the pen objects; the pens
remain the reference (see _fast_ok and tests/test_encoders.py).
"""
import time
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.varLib.cff import CFF2CharStringMergePen
from fontTools.varLib.cff import maxStackLimit as cff2MaxStack
from fontTools.cffLib.specializer import specializeCommands, commandsToProgram
from fontTools.misc.arrayTools import unionRect
from fontTools.misc.bezierTools import calcCubicBounds
from fontTools.misc.psCharStrings import T2CharString, encodeIntT2
from fontTools.misc.roundTools import otRound


def _log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def _bounds_of_ops(ops):
    """Exact Bezier bounding box (matching BoundsPen / charString.calcBounds) and
    control-point maximum Y (matching ControlBoundsPen) in one pass.
    BoundsPen's own steps (updateBounds / pointInRect / unionRect /
    calcCubicBounds, inlined, in the same order) without the pen dispatch; ops
    are moveTo / lineTo / curveTo (3 points) / closePath / endPath."""
    if not ops or ops[0][0] != 'moveTo':
        return _bounds_of_ops_pen(ops)
    x, y = ops[0][1][0]
    x0 = x1 = x
    y0 = y1 = my = y
    cur = None
    for op, args in ops:
        if op == 'curveTo':
            if len(args) != 3:
                return _bounds_of_ops_pen(ops)
            c1, c2, pt = args
            x, y = pt
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
            if not (x0 <= c1[0] <= x1 and y0 <= c1[1] <= y1 and x0 <= c2[0] <= x1 and y0 <= c2[1] <= y1):
                x0, y0, x1, y1 = unionRect((x0, y0, x1, y1), calcCubicBounds(cur, c1, c2, pt))
            cur = pt
            if c1[1] > my:
                my = c1[1]
            if c2[1] > my:
                my = c2[1]
            if y > my:
                my = y
        elif op == 'lineTo' or op == 'moveTo':
            pt, = args
            x, y = pt
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
            cur = pt
            if y > my:
                my = y
        elif op in ('closePath', 'endPath'):
            cur = None
        else:
            return _bounds_of_ops_pen(ops)
    return my, (x0, y0, x1, y1)


def _bounds_of_ops_pen(ops):
    bp = BoundsPen(None)
    my = None
    for op, args in ops:
        getattr(bp, op)(*args)
        for _, y in args:
            if my is None or y > my:
                my = y
    return my, bp.bounds


_T2_OPS = {name: bytes(code) for name, code in T2CharString.opcodes.items()}
_T2_INT = {}


def _t2_bytecode(ops, width):
    """Bytecode of the CFF charstring that T2CharStringPen(width, None) drawn with
    `ops` gives after getCharString() + compile(): the same relative commands
    and the same specializer, without the pen and T2CharString objects; ints are
    encoded with the same encoder (memoized). Falls back to the pen when a
    coordinate is not an int (ops from process() are already rounded)."""
    cmds = []
    px = py = 0
    try:
        for op, args in ops:
            if op == 'curveTo':
                (x1, y1), (x2, y2), (x3, y3) = args
                cmds.append(('rrcurveto', [x1 - px, y1 - py, x2 - x1, y2 - y1, x3 - x2, y3 - y2]))
                px, py = x3, y3
            elif op == 'lineTo':
                (x, y), = args
                cmds.append(('rlineto', [x - px, y - py]))
                px, py = x, y
            elif op == 'moveTo':
                (x, y), = args
                cmds.append(('rmoveto', [x - px, y - py]))
                px, py = x, y
            elif op not in ('closePath', 'endPath'):
                raise ValueError(op)
    except ValueError:
        return None
    program = commandsToProgram(specializeCommands(cmds, generalizeFirst=False, maxstack=48))
    if width is not None:
        program.insert(0, otRound(width))
    program.append('endchar')
    return _t2_compile(program)


_PEN_OPS = {'moveTo': 'rmoveto', 'lineTo': 'rlineto', 'curveTo': 'rrcurveto'}


def _two_master_ints(model):
    """True if model.getDeltas((a, b)) of ints a, b is exactly [a, b - a] (the
    two-master model of the variable build)."""
    return (model.deltaWeights == [{}, {0: 1.0}] and list(model.reverseMapping) == [0, 1])


def _cff2_bytecode(outs, model):
    """Bytecode of the blended CFF2 charstring that CFF2CharStringMergePen gives
    for the masters `outs` (getCharString(var_model=model, optimize=True) +
    compile(isCFF2=True)): the same relative commands, the same blend arguments
    and the same specializer, without the pen. None (use the pen) unless there
    are two masters with int coordinates and the same operators."""
    if len(outs) != 2 or len(outs[0]) != len(outs[1]) or not _two_master_ints(model):
        return None
    cmds = []
    ax = ay = bx = by = 0
    for (op, A), (opb, B) in zip(outs[0], outs[1]):
        name = _PEN_OPS.get(op)
        if name is None or op != opb or len(A) != len(B):
            if op in ('closePath', 'endPath') and op == opb:
                continue
            return None
        if name == 'rrcurveto' and len(A) != 3:
            return None
        args = []
        for (x, y), (u, v) in zip(A, B):
            if type(x) is not int or type(y) is not int or type(u) is not int or type(v) is not int:
                return None
            # pen: relative coordinates per master; merge: equal -> the value,
            # else [default, delta, 1] (getDeltas of ints on this model)
            dx, dy, du, dv = x - ax, y - ay, u - bx, v - by
            args.append(dx if dx == du else [dx, du - dx, 1])
            args.append(dy if dy == dv else [dy, dv - dy, 1])
            ax, ay, bx, by = x, y, u, v
        cmds.append([name, args])
    program = commandsToProgram(specializeCommands(cmds, generalizeFirst=False, maxstack=cff2MaxStack))
    if program and program[-1] in ('return', 'endchar'):
        program = program[:-1]
    return _t2_compile(program)


def _t2_compile(program):
    """T2CharString.compile() of a program of ints and plain operators (no masks)
    with the same encoders; None for anything else."""
    out = []
    enc = _T2_INT
    for tok in program:
        if type(tok) is int:
            code = enc.get(tok)
            if code is None:
                code = enc[tok] = encodeIntT2(tok)
            out.append(code)
        elif type(tok) is str and tok not in ('hintmask', 'cntrmask') and tok in _T2_OPS:
            out.append(_T2_OPS[tok])
        else:
            return None
    return b''.join(out)


def _ops_are_int(ops):
    for _, args in ops:
        for x, y in args:
            if type(x) is not int or type(y) is not int:
                return False
    return True


# The direct encoders above reproduce what the fontTools pens produce. Each process
# checks its first glyphs against the pens and keeps using the pens if a fontTools
# version encodes differently (then only the speed-up is lost).
_FAST = {'t2': True, 'cff2': True}
_FAST_CHECKS = 32
_fast_checked = {'t2': 0, 'cff2': 0}


def _fast_ok(kind, fast, slow):
    if _fast_checked[kind] >= _FAST_CHECKS or fast is None:
        return
    _fast_checked[kind] += 1
    if fast != slow():
        _FAST[kind] = False
        _log(f'note: direct {kind} encoding differs from fontTools {__import__("fontTools").version}; using the pens')


def _static_bytecode(ops, width, old):
    def pen_bytecode():
        pen = T2CharStringPen(width, None)
        for op, args in ops:
            getattr(pen, op)(*args)
        cs = pen.getCharString(private=old.private, globalSubrs=old.globalSubrs)
        cs.compile()
        return cs.bytecode
    bc = _t2_bytecode(ops, width) if _FAST['t2'] and _ops_are_int(ops) else None
    _fast_ok('t2', bc, pen_bytecode)
    if bc is None or not _FAST['t2']:
        bc = pen_bytecode()
    return bc


def static(ops, adv, old):
    """bytecode of a static (CFF) glyph; old: the source charstring (private dict)."""
    priv = old.private
    width = None if adv == priv.defaultWidthX else adv - priv.nominalWidthX
    return _static_bytecode(ops, width, old)


def variable(g, outs, old, model):
    """bytecode of a two-master CFF2 glyph."""
    def pen_bytecode():
        pen = CFF2CharStringMergePen([], g, 2, 0)
        for m, ops in enumerate(outs):
            if m:
                pen.restart(m)
            for op, args in ops:
                getattr(pen, op)(*args)
        cs = pen.getCharString(private=old.private, globalSubrs=old.globalSubrs,
                               var_model=model, optimize=True)
        cs.compile(isCFF2=True)
        return cs.bytecode
    bc = _cff2_bytecode(outs, model) if _FAST['cff2'] else None
    _fast_ok('cff2', bc, pen_bytecode)
    if bc is None or not _FAST['cff2']:
        bc = pen_bytecode()
    return bc


bounds = _bounds_of_ops
