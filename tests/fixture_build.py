"""The fixture fonts (tests/fixtures) and how test_build / test_fontbakery build them."""
from pathlib import Path
from pingyuan import build, config

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).with_name('fixtures')
SRC = {w: FIX / f'FixtureSerifSC-{w}.otf' for w in ('Regular', 'Heavy', 'VF')}
SRC_TC = FIX / 'FixtureSerifTC-Regular.otf'        # punctuation, centred stops
P = config.load(ROOT / 'config' / 'default.toml')


def build_one(w, out, p=P):
    src = build.open_font(SRC[w])
    try:
        if w == 'VF':
            build.build_variable(src, out, p, workers=1, region='SC')
        else:
            build.build_static(src, out, p, workers=1, region='SC')
    finally:
        src.close()
    return out


def build_all(d):
    """Regular, Heavy and the variable font, named like a release"""
    out = {w: build_one(w, d / f'{P.ps_name}SC-{w}.otf') for w in ('Regular', 'Heavy')}
    out['VF'] = build_one('VF', d / f'{P.ps_name}SCVF.otf')
    return out
