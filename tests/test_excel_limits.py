"""P0.3 / E4: XlsxWriter silently drops writes beyond Excel's 1,048,576 rows.
Every large table must be paginated (granules) or refused explicitly (cells).
The limit is lowered with monkeypatch so no million-row file is written."""
import pytest
import xlsxwriter
import sg_workbook
import sg_results_v5
from baseline_exports import read_xlsx
from test_metrics import row

SETTINGS = {'Engine': 'test', 'Mode': 'Conservative', 'Stress induction': 'Not specified'}
CELLS = [row(1, 2, 1, 0.5), row(2, 0, 0, None), row(3, 1, 1, 0.3)]


def export(path, cells, granules):
    sg_workbook.export(path, cells, granules, SETTINGS, {'img.tif': ('Control', 'E1')}, ['Control'],
                       {'Control': cells}, [], [], [{'Image': 'img.tif'}], [], [], [], individual=True)


def test_real_limit_is_excel_limit():
    assert sg_workbook.EXCEL_MAX_ROWS == 1048576
    sg_workbook.check_rows('x', 1048575)                # last valid 0-based row
    with pytest.raises(ValueError, match='1,048,577 rows'):
        sg_workbook.check_rows('x', 1048576)


def test_granules_are_paginated_without_loss(tmp_path, monkeypatch):
    monkeypatch.setattr(sg_workbook, 'EXCEL_MAX_ROWS', 40)
    granules = [['img.tif', 1, i, i, 100 + i, 0.1, 'Isolated'] for i in range(100)]
    export(tmp_path / 'g.xlsx', CELLS, granules)
    sheets = read_xlsx(tmp_path / 'g.xlsx')
    parts = [n for n in sheets if n == 'Granules' or n.startswith('Granules ')]
    assert parts == ['Granules', 'Granules 2', 'Granules 3']
    xs = []
    for n in parts:
        rows = {int(ref[1:]) for ref in sheets[n] if ref.startswith('C') and int(ref[1:]) > 3}
        assert max(rows) <= 40                          # 1-based row numbers within the (lowered) limit
        xs += [int(float(sheets[n][f'C{r}']['v'])) for r in sorted(rows)]
    assert xs == list(range(100))                       # every granule exactly once, in order


def test_small_export_has_single_granules_sheet(tmp_path):
    export(tmp_path / 's.xlsx', CELLS, [['img.tif', 1, 5, 5, 120, 0.2, 'Isolated']])
    assert [n for n in read_xlsx(tmp_path / 's.xlsx') if n.startswith('Granules')] == ['Granules']


def test_too_many_cells_is_an_explicit_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sg_workbook, 'EXCEL_MAX_ROWS', 8)
    cells = [row(i, 1, 1, 0.2) for i in range(1, 11)]
    with pytest.raises(ValueError, match="sheet 'SG Analysis'.*Nothing was truncated"):
        export(tmp_path / 'c.xlsx', cells, [])


def test_generic_results_table_refuses_overflow(tmp_path, monkeypatch):
    monkeypatch.setattr(sg_workbook, 'EXCEL_MAX_ROWS', 5)
    with xlsxwriter.Workbook(str(tmp_path / 't.xlsx')) as w:
        head = w.add_format()
        sg_results_v5.table(w.add_worksheet('Fits'), ['a'], [[i] for i in range(4)], head)
        with pytest.raises(ValueError, match="sheet 'Cells'"):
            sg_results_v5.table(w.add_worksheet('Cells'), ['a'], [[i] for i in range(5)], head)
