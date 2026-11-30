"""Font Bakery's universal profile on the fixture builds (pingyuan.bakery): no FAIL
or ERROR apart from the excluded checks."""
import pytest

pytest.importorskip('fontbakery')
from pingyuan import bakery  # noqa: E402


def test_fontbakery_static(built, tmp_path):
    bad = bakery.run([built['Regular'], built['Heavy']], tmp_path / 'static.json')
    assert not bad, '\n'.join(bad)


def test_fontbakery_variable(built, tmp_path):
    bad = bakery.run([built['VF']], tmp_path / 'vf.json')
    assert not bad, '\n'.join(bad)
