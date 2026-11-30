"""Worker processes that leave Ctrl+C to the main process.

On Windows Ctrl+C reaches every process of the console: workers that raise
KeyboardInterrupt on their own leave the main process waiting for them. Here the
workers ignore it; the main process gets it, stops the pool and exits.
"""
import os
import signal
import sys
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager


def start_method():
    """fork on Linux (the workers share the parent's font), spawn elsewhere: macOS
    has fork, but forking after numpy and other native libraries are loaded is not
    safe there (Python's own default is spawn since 3.8); PINGYUAN_START overrides"""
    return os.environ.get('PINGYUAN_START') or ('fork' if sys.platform == 'linux' else 'spawn')


def subtables(lookup):
    """the subtables of a GSUB / GPOS lookup, extension subtables unwrapped (their
    LookupType is then the real one)"""
    return [getattr(st, 'ExtSubTable', st) for st in lookup.SubTable]


def ignore_sigint():
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def init(fn=None, *args):
    """pool initializer: ignore Ctrl+C, then fn(*args)"""
    ignore_sigint()
    if fn is not None:
        fn(*args)


def close(pool, ok=True):
    """a multiprocessing pool: let it finish when all went well, else kill it"""
    if pool is None:
        return
    if ok:
        pool.close()
    else:
        pool.terminate()
    pool.join()


@contextmanager
def executor(n):
    """a ProcessPoolExecutor whose workers ignore Ctrl+C; on any error (Ctrl+C
    included) its workers are killed instead of being waited for"""
    ex = ProcessPoolExecutor(max_workers=max(1, n), initializer=init)
    try:
        yield ex
    except BaseException:
        for p in list((getattr(ex, '_processes', None) or {}).values()):
            p.terminate()
        ex.shutdown(wait=False, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
