"""hint: run only where a hinter (psautohint or otfautohint) is installed."""
import shutil
import pytest
from pingyuan import Error
from fontTools.ttLib import TTFont
from fixture_build import SRC, P, build_one
from pingyuan import build, hint

pytestmark = pytest.mark.skipif(not (shutil.which('psautohint') or shutil.which('otfautohint')),
                                reason='no psautohint / otfautohint')


def test_hint_needs_zones(tmp_path):
    """the fixture source keeps no alignment zones: a clear message, no traceback"""
    d = tmp_path / 'fonts'
    build_one('Regular', d / f'{P.ps_name}SC-Regular.otf')
    with pytest.raises(Error, match='alignment zones'):
        hint.run(d, SRC['Regular'], P, region='SC', out=tmp_path / 'hinted')


def test_hint(tmp_path):
    src = tmp_path / 'src.otf'
    f = TTFont(SRC['Regular'])
    for fd in f['CFF '].cff.topDictIndex[0].FDArray:
        fd.Private.BlueValues = [-14, 0, 536, 550, 714, 728]
        fd.Private.StdVW, fd.Private.StdHW = 90, 40
    f.save(src)
    d = tmp_path / 'fonts'
    build_one('Regular', d / f'{P.ps_name}SC-Regular.otf')
    build_one('Heavy', d / f'{P.ps_name}SC-Heavy.otf')           # two fonts: two processes with psautohint
    build.build_static(build.open_font(SRC['Regular']), d / f'{P.ps_name}TC-Regular.otf', P, workers=1,
                       region='TC')                              # hinted once with SC Regular
    hint.run(d, src, P, region='SC,TC', out=tmp_path / 'hinted', processes=2)
    tc = TTFont(tmp_path / 'hinted' / f'{P.ps_name}TC-Regular.otf')
    sc = TTFont(tmp_path / 'hinted' / f'{P.ps_name}SC-Regular.otf')
    assert tc['CFF '].cff.fontNames == [f'{P.ps_name}TC-Regular']
    g = sc.getBestCmap()[ord('永')]
    assert tc['CFF '].cff.topDictIndex[0].CharStrings[g].bytecode == sc['CFF '].cff.topDictIndex[0].CharStrings[g].bytecode
    out = TTFont(tmp_path / 'hinted' / f'{P.ps_name}SC-Regular.otf')
    fds = out['CFF '].cff.topDictIndex[0].FDArray
    assert all(len(fd.Private.BlueValues) == 6 for fd in fds)
    assert 'GDEF' in out and 'GPOS' in out
    cs = out['CFF '].cff.topDictIndex[0].CharStrings
    for g in list(cs.keys())[:200]:
        cs[g].decompile()
    assert any(any(op in ('hstem', 'hstemhm', 'vstem', 'vstemhm')
               for op in cs[g].program) for g in list(cs.keys())[:200])
