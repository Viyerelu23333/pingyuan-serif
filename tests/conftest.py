import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest                                     # noqa: E402


@pytest.fixture(scope='session')
def built(tmp_path_factory):
    """the fixture fonts built once per test run: {'Regular' | 'Heavy' | 'VF': path}"""
    from fixture_build import build_all
    return build_all(tmp_path_factory.mktemp('built'))
