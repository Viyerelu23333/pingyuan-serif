"""Comparison images: they draw, and the originals are not cut off at the top."""
import numpy as np
import pytest
from PIL import Image
from fixture_build import SRC
from pingyuan import render


def test_stack_keeps_tops(tmp_path, built):
    out = tmp_path / 's.png'
    render.stack(out, '永', None, [('src', SRC['Regular']), ('new', built['Regular'])], mode='fill', size=200)
    a = np.asarray(Image.open(out).convert('L'))
    cell = a[21:219, 21:219] < 250               # the first cell (pad 20) inside its frame
    assert cell.any() and not cell[0].any() and not cell[-1].any()


def test_grid_and_crop(tmp_path, built):
    render.grid(tmp_path / 'g.png', '永H', 400, [('src', SRC['Regular']), ('new', built['Regular'])], size=100)
    render.crop(tmp_path / 'c.png', '永', 400, (0, 0, 500, 500), [('new', built['Regular'])], zoom=0.5)
    for f in ('g.png', 'c.png'):
        assert (np.asarray(Image.open(tmp_path / f).convert('L')) < 128).any()


def test_cli_tools(built, tmp_path):
    """the review tools from the command line, end to end on the fixtures:
    reference -> qa-counters, qa-outline -> sheet, grid / stack / crop, and the specimen page
    (its output folders are made on the way)"""
    import json
    from pingyuan import cli
    pytest.importorskip('scipy')
    ref = tmp_path / 'ref' / 'ref.otf'
    cli.main(['reference', str(SRC['VF']), str(ref), '--workers', '1', '--region', 'SC'])
    js = tmp_path / 'qa' / 'counters.json'
    cli.main(['qa-counters', str(ref), str(built['VF']), '--out', str(js), '--workers', '1'])
    assert json.loads(js.read_text(encoding='utf-8'))
    ol = tmp_path / 'qa' / 'outline.json'
    cli.main(['qa-outline', str(SRC['VF']), '--out', str(ol), '--workers', '1', '--region', 'SC'])
    cli.main(['sheet', str(ol), str(ref), str(built['VF']), str(tmp_path / 'img' / 'sheet.png'),
              '--select', 'top', '--limit', '8'])
    fonts = [f'src={SRC["Regular"]}', f'new={built["Regular"]}']
    cli.main(['grid', str(tmp_path / 'img' / 'g.png'), '永あ', *fonts])
    cli.main(['stack', str(tmp_path / 'img' / 's.png'), '永', *fonts])
    cli.main(['crop', str(tmp_path / 'img' / 'c.png'), '永', '0,0,500,500', *fonts])
    cli.main(['specimen', str(built['Regular']), str(SRC['Regular']), str(tmp_path / 'spec' / 'x' / 'spec.html')])
    for f in ('img/sheet.png', 'img/g.png', 'img/s.png', 'img/c.png', 'spec/x/spec.html'):
        assert (tmp_path / f).stat().st_size > 0, f
