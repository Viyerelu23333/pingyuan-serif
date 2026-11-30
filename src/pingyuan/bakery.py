"""Font Bakery's universal profile (OpenType spec, metadata, outline and shaping
checks) as a release check: no FAIL or ERROR apart from the excluded checks.
Statics and the variable font are checked separately: the variable font is its
own family ("Pingyuan Serif SC VF", as in Source Han Serif)."""
import json
import subprocess
import sys
from pathlib import Path
from . import Error

EXCLUDE = {
    # need the internet (and fail offline or when Font Bakery has a newer release)
    'fontdata_namecheck': 'online service',
    'fontbakery_version': 'asks PyPI for the latest Font Bakery',
    # Source Han Serif's own metrics, scaled: hhea 1151/-286 and typo 880/-120
    # (x0.8) differ on purpose (hhea sets the default line gap on macOS), and
    # usWin* do not cover the vertical ⸺ ⸻ forms (1809 / -1049 in the source)
    'os2_metrics_match_hhea': 'inherited from Source Han Serif',
    'family/win_ascent_and_descent': 'inherited from Source Han Serif',
    # the full fonts only (the fixtures have neither): U+20DD COMBINING ENCLOSING
    # CIRCLE has a zero advance in Source Han Serif too, and a 65 535-glyph CJK font
    # is far above the 9 MB the check expects of a web font
    'base_has_width': 'inherited from Source Han Serif',
    'file_size': 'a full CJK font',
}


def run(paths, out_json, timeout=4 * 3600):
    """-> the FAIL / ERROR messages of check-universal on paths (one family). The
    full CJK fonts take 20 minutes or more per family; timeout in seconds."""
    out_json = Path(out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, '-m', 'fontbakery', 'check-universal', '--succinct', '-l', 'FAIL', '--json', str(out_json)]
    for c in EXCLUDE:
        cmd += ['-x', c]
    out_json.unlink(missing_ok=True)             # never read an earlier run's report
    try:
        r = subprocess.run(cmd + [str(p) for p in paths], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Error(f'fontbakery did not finish in {timeout / 3600:.1f} h') from None
    # exit status 1 is "a check failed" (read from the report); anything else, or
    # no report, is Font Bakery itself failing
    if r.returncode not in (0, 1) or not out_json.exists():
        raise Error(f'fontbakery did not run (exit {r.returncode}): {(r.stderr or r.stdout)[-500:]}')
    bad = []

    def walk(x):
        if isinstance(x, dict):
            if x.get('result') in ('FAIL', 'ERROR', 'FATAL') and 'logs' in x:
                for log in x['logs']:
                    if log.get('status') in ('FAIL', 'ERROR', 'FATAL'):
                        m = log.get('message')
                        m = m.get('message', '') if isinstance(m, dict) else str(m)
                        k = x.get('key')
                        k = k[1] if isinstance(k, list) and len(k) > 1 else k
                        bad.append(f'{k} {log.get("status")}: {m[:300]}')
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(json.loads(out_json.read_text(encoding='utf-8')))
    return bad
