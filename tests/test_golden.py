"""glyph.process must reproduce the stored outputs exactly (see make_golden.py)."""
import json
from pathlib import Path
import pytest
from fontTools.pens.recordingPen import RecordingPen
from pingyuan import config, glyph

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((Path(__file__).with_name('golden') / 'glyphs.json').read_text(encoding='utf-8'))
P = config.load(ROOT / 'config' / 'default.toml')


def _norm(x):
    return json.loads(json.dumps(x))


@pytest.mark.parametrize('c', CASES, ids=[c['name'] for c in CASES])
def test_glyph(c):
    recs = []
    for value in c['src']:
        r = RecordingPen(); r.value = [(op, tuple(tuple(pt) for pt in args)) for op, args in value]
        recs.append(r)
    kw = dict(c['flags'])
    if kw.get('narrow') is not None:
        kw['narrow'] = tuple(kw['narrow'])
    res = glyph.process(recs, tuple(c['ts']), c['adv'], P, **kw)
    assert _norm(None if res is None else res[0]) == c['out']
