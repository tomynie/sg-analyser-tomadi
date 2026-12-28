"""The 29 reference indicators (sg_analyzer.metrics), checked against
independent hand/numpy calculations, including edge cases."""
import math
import numpy as np
import pytest
import sg_analyzer as old


def row(cell, count, measured, area):
    return ['img.tif', cell, count, int(count > 0), int(measured > 0), measured, count - measured, area]


def expected(rows):
    c = np.array([r[2] for r in rows], float); pos = c[c > 0]
    a = np.array([r[7] for r in rows if r[7] is not None], float)
    N, P, K, T = len(c), len(pos), len(a), c.sum()
    M = sum(r[5] for r in rows); U = T - M
    d = lambda x, y: x / y if y else None
    sd = lambda x: float(np.std(x, ddof=1)) if len(x) > 1 else None
    sem = lambda x: sd(x) / math.sqrt(len(x)) if len(x) > 1 else None
    mean = lambda x: float(np.mean(x)) if len(x) else None
    mn = lambda x: float(np.min(x)) if len(x) else None
    mx = lambda x: float(np.max(x)) if len(x) else None
    return [N, P, N - P, d(P, N), d(N - P, N), K, N - K, d(K, N), T, mean(c), sd(c), sem(c), mn(c), mx(c),
            mean(pos), sd(pos), sem(pos), M, U, d(M, T), d(U, T), mean(a), sd(a), sem(a), mn(a), mx(a),
            d(M, K), d(U, N), d(K, P)]


CASES = {
    'mixed': [row(1, 0, 0, None), row(2, 4, 2, 0.75), row(3, 1, 1, 0.2), row(4, 7, 0, None), row(5, 2, 2, 1.1)],
    'one_cell_zero': [row(1, 0, 0, None)],
    'one_cell_measured': [row(1, 3, 1, 0.5)],
    'no_area_at_all': [row(1, 2, 0, None), row(2, 0, 0, None), row(3, 5, 0, None)],
    'all_zero': [row(i, 0, 0, None) for i in range(1, 5)],
}


@pytest.mark.parametrize('name', CASES)
def test_29_metrics(name):
    got, exp = old.metrics(CASES[name]), expected(CASES[name])
    assert len(got) == len(old.LABELS) == 29
    for i, (g, e) in enumerate(zip(got, exp)):
        assert (g is None) == (e is None), (i + 1, old.LABELS[i], g, e)
        if e is not None:
            assert g == pytest.approx(e), (i + 1, old.LABELS[i])


def test_mixed_case_hand_values():
    m = old.metrics(CASES['mixed'])
    assert m[:9] == [5, 4, 1, 0.8, 0.2, 3, 2, 0.6, 14]
    assert m[14] == 3.5 and m[17:19] == [5, 9]
    assert m[21] == pytest.approx((0.75 + 0.2 + 1.1) / 3)
    assert m[26] == pytest.approx(5 / 3) and m[27] == pytest.approx(9 / 5) and m[28] == pytest.approx(3 / 4)


def test_sections_and_formats_unchanged():
    assert old.PERCENT == {3, 4, 7, 19, 20, 28}
    assert old.INTEGER == {0, 1, 2, 5, 6, 8, 12, 13, 17, 18}
    assert old.HEAD == ['Image', 'Cell ID', 'SG Count', 'SG Positive', 'Cell Used For Size', 'SGs Measured For Size', 'SGs Not Measured', 'Mean SG Area (µm²)']
