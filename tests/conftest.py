"""Shared fixtures. Tests never modify EXAMPLE or the baseline files."""
from pathlib import Path
import json, os, sys, shutil
import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tools', ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

EXAMPLE = ROOT / 'EXAMPLE'
BASELINE = ROOT / 'baseline'


def find_fiji_dir():
    """TOMADI_FIJI environment variable, else the folder saved by the V7 GUI."""
    cand = os.environ.get('TOMADI_FIJI')
    if not cand:
        cfg = Path.home() / '.sg_tomhadi_v4.json'
        try:
            cand = json.loads(cfg.read_text()).get('fiji_dir', '')
        except (OSError, ValueError):
            cand = ''
    if not cand:
        return None
    try:
        import sg_detection
        sg_detection.find_fiji(cand)
    except Exception:
        return None
    return cand


@pytest.fixture(scope='session')
def fiji_dir():
    d = find_fiji_dir()
    if d is None:
        pytest.skip('No usable Fiji installation (set TOMADI_FIJI)')
    return d


@pytest.fixture(scope='session')
def example_pairs():
    if not EXAMPLE.exists():
        pytest.skip('needs the lab dataset (EXAMPLE/), not distributed')
    import sg_v4
    pairs, log = sg_v4.scan(EXAMPLE)
    return pairs, log


def excel_available():
    if os.name != 'nt' or shutil.which('powershell') is None:
        return False
    import subprocess
    r = subprocess.run(['powershell', '-NoProfile', '-Command',
                        "try{$x=New-Object -ComObject Excel.Application;$x.Quit();'ok'}catch{'no'}"],
                       capture_output=True, text=True, timeout=120)
    return r.stdout.strip().endswith('ok')


@pytest.fixture(autouse=True)
def _never_open_files_on_screen(monkeypatch):
    """Tests answer 'yes' to dialogs; 'Open the results?' must not open Excel or Explorer on the user's screen."""
    import os
    monkeypatch.setattr(os, 'startfile', lambda *a, **k: None, raising=False)


# The lab dataset (EXAMPLE images and masks), the V7 reference exports (baseline/), the lab's Prism file
# (templates/) and its per-cell values (tests/data/) are not distributed: tests that need them are skipped.
LAB_DATA_TESTS = {'test_area_methods', 'test_calibration', 'test_cellpose', 'test_cells_qt', 'test_cli', 'test_corrections',
                  'test_excel_limits', 'test_fiji_native', 'test_gui_corrections', 'test_halfmax_app', 'test_labstats',
                  'test_maskedit', 'test_pzf', 'test_qt', 'test_regression_baseline', 'test_run_integrity', 'test_safeload',
                  'test_v10_datasets', 'test_invariants_example'}

# Not collected at all without the lab data (some read it when they are imported).
collect_ignore = [] if EXAMPLE.exists() and BASELINE.exists() else [f'{name}.py' for name in sorted(LAB_DATA_TESTS)]
