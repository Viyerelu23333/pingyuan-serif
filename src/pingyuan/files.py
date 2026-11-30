"""Writing outputs safely, and finding the fonts in a folder."""
import os
from pathlib import Path

# temporary files of compress / hint left behind by an interrupted run
_TMP_SUFFIXES = ('.tmp.otf', '.hint_tmp.otf', '.pre_hint.otf')


def save(obj, dst, close=(), check=None, **kw):
    """obj.save(dst) (a TTFont, a TTCollection, an image): the folder is created,
    and the file is written next to dst first and then moved in place, so an
    interrupted run never leaves a half-written font under the real name.
    close: fonts to close before the move (one may still hold dst open: Windows
    refuses to replace an open file); check(part): raises to keep dst as it was."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + '.part')
    try:
        try:
            obj.save(part, **kw)
        finally:
            for c in close:                      # also when writing failed
                c.close()
        if check is not None:
            check(part)
        os.replace(part, dst)
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:                          # still open (Windows): keep the real error
            pass
    return dst


def write_with(fn, dst):
    """fn(path) writes a file; done as save() does it."""
    class _W:
        def save(self, path):
            fn(str(path))
    return save(_W(), dst)


def otf_files(d):
    """the .otf fonts of a folder, without hidden files and leftover temporaries"""
    return sorted(p for p in Path(d).glob('*.otf')
                  if not p.name.startswith(('_', '.')) and not p.name.endswith(_TMP_SUFFIXES))
