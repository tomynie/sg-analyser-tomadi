"""The 29 live formulas of a workbook, recalculated by the real Microsoft
Excel installed on this PC, must equal the Python values.
Skipped automatically without Excel (non-Windows, CI)."""
import json, math, subprocess
import pytest
import sg_analyzer as old
import sg_workbook
from conftest import ROOT, excel_available
from test_metrics import CASES, row

pytestmark = [pytest.mark.excel, pytest.mark.slow]
SECTION_ROWS = {'Measurement', 'CELLS', 'SG COUNTS', 'SG SIZE'}
SETTINGS = {'Engine': 'test', 'Mode': 'Conservative', 'Stress induction': 'Not specified'}

# Multi-condition workbook (individual=False): exercises the per-condition
# formulas (SUMIF / COUNTIF / AGGREGATE with a condition criterion).
MULTI = {'Control': [row(1, 0, 0, None), row(2, 4, 2, 0.75), row(3, 1, 1, 0.2)],
         'Alanine': [row(4, 7, 0, None), row(5, 2, 2, 1.1), row(6, 3, 1, 2.5)],
         'Glycine': [row(7, 0, 0, None), row(8, 0, 0, None)]}


@pytest.fixture(scope='module')
def recalculated(tmp_path_factory):
    if not excel_available():
        pytest.skip('Microsoft Excel (COM) not available')
    folder = tmp_path_factory.mktemp('excel')
    expected = {}
    for name, rows in CASES.items():
        sg_workbook.export(folder / f'{name}.xlsx', rows, [], SETTINGS, {'img.tif': ('Control', 'E1')}, ['Control'],
                           {'Control': rows}, [], [], [{'Image': 'img.tif'}], [], [], [], individual=True)
        expected[name] = [old.metrics(rows)]
    allrows, meta = [], {}
    for c, rows in MULTI.items():
        rows = [[f'{c}.tif', *r[1:]] for r in rows]
        allrows += rows; meta[f'{c}.tif'] = (c, 'E1'); MULTI[c] = rows
    sg_workbook.export(folder / 'multi.xlsx', allrows, [], SETTINGS, meta, list(MULTI), MULTI, [], [],
                       [{'Image': k} for k in meta], [], [], [], individual=False)
    expected['multi'] = [old.metrics(allrows)] + [old.metrics(MULTI[c]) for c in MULTI]
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'tools' / 'excel_recalc.ps1'), str(folder)],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    out = {}
    for name, groups in expected.items():
        table = json.loads((folder / f'{name}.excel.json').read_text(encoding='utf-8-sig'))
        cells = [x for x in table if x['label'] not in SECTION_ROWS]
        assert len(cells) == 29
        out[name] = (cells, groups)
    return out, r.stdout.strip()


def same(v, py):
    if v in ('', None):
        return py is None
    if isinstance(v, (int, float)) and v > -2e9 and py is not None:
        return math.isclose(v, py, rel_tol=1e-9, abs_tol=1e-12)
    return False                                    # Excel error code (#NAME?, #DIV/0!...)


def test_all_29_formulas_equal_python_in_real_excel(recalculated):
    data, version = recalculated
    bad = []
    for name, (cells, groups) in data.items():
        for g, metrics in enumerate(groups):
            for i, (cell, py) in enumerate(zip(cells, metrics)):
                if not same(cell['values'][g], py):
                    bad.append((name, f'group {g}', i + 1, old.LABELS[i], cell['texts'][g], py))
    assert not bad, f'{version}: ' + '\n'.join(map(str, bad))


def test_min_max_area_indicators_present(recalculated):
    """E1 regression guard: indicators 25-26 must be numbers when sizes exist."""
    data, _ = recalculated
    cells, groups = data['mixed']
    assert cells[24]['values'][0] == pytest.approx(0.2) and cells[25]['values'][0] == pytest.approx(1.1)
