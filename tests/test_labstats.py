"""V10.3: Tomadi gives the same Results as the lab's Prism file.

tests/data/lab_heat_shock_2026-11-09.json holds the per-cell values of the two data tables of
"11.09.26 Heat Shock.pzfx" (Prism 8.0.1), read from that file; the expected texts below are the
results Prism stored in the same file (Mixed-effects analysis + Dunnett vs Control)."""
import json

import pytest

import sg_labstats as L
from conftest import ROOT

DATA = json.loads((ROOT / 'tests' / 'data' / 'lab_heat_shock_2026-11-09.json').read_text())

PRISM = {
    'cell': dict(
        title='Mean SG/cell',
        F='F (2.419, 679.0) = 119.6', eps='0.8064', P='<0.0001', row=('0.000', '0.000'), res=('22.88', '523.7'),
        zero=True, subjects='236', missing='98',
        mc=[('14.70', '8.497 to 20.90', 'Yes', '****', '<0.0001'),
            ('40.41', '36.01 to 44.81', 'Yes', '****', '<0.0001'),
            ('9.266', '3.310 to 15.22', 'Yes', '***', '0.0009')],
        details=[('40.56', '25.86', '14.70', '2.614', '236', '214', '5.623', '213'),
                 ('40.56', '0.1457', '40.41', '1.853', '236', '199', '21.80', '198'),
                 ('40.56', '31.29', '9.266', '2.509', '236', '197', '3.693', '196')],
        desc={'Control': ['236', '0', '0.000', '20.25', '36.00', '58.25', '165.0', '40.56', '26.22', '1.707', '37.19', '43.92'],
              'Glycine': ['199', '37', '0.000', '0.000', '0.000', '0.000', '2.000', '0.1457', '0.3812', '0.02702', '0.09244', '0.1990'],
              'Proline': ['197', '39', '1.000', '13.00', '24.00', '42.50', '150.0', '31.29', '25.86', '1.843', '27.66', '34.92']}),
    'area': dict(
        title='Mean SG area',
        F='F (1.684, 340.7) = 33.57', eps='0.5613', P='<0.0001', row=('0.08622', '0.007434'), res=('1.253', '1.571'),
        zero=False, chi='0.02828, 1', Pmatch='0.8665', subjects='236', missing='98',
        mc=[('0.6329', '0.4434 to 0.8223', 'Yes', '****', '<0.0001'),
            ('1.072', '0.6847 to 1.460', 'Yes', '****', '<0.0001'),
            ('0.08384', '-0.1215 to 0.2891', 'No', 'ns', '0.6551')],
        details=[('1.614', '0.9807', '0.6329', '0.07987', '236', '214', '7.924', '213'),
                 ('1.614', '0.5411', '1.072', '0.1634', '236', '199', '6.565', '198'),
                 ('1.614', '1.530', '0.08384', '0.08647', '236', '197', '0.9696', '196')],
        desc={}),
}


def close(got, exp):
    """Same Prism text, or one unit of the last digit apart."""
    for g, e in zip(got, exp):
        if g == e:
            continue
        if g.startswith('<') or e.startswith('<'):
            return False
        unit = 10 ** -(len(e.split('.')[1]) if '.' in e else 0)
        if abs(float(g) - float(e)) > unit * 1.01:
            return False
    return True


def rows_of(res):
    secs = L.result_lines(res)
    return [dict(rows) for _, rows in secs], secs


@pytest.mark.parametrize('table', ['cell', 'area'])
def test_same_results_as_the_lab_prism_file(table):
    want = PRISM[table]
    res = L.analyse(DATA[table], want['title'])
    (tab, mc, desc), secs = rows_of(res)
    assert secs[0][0] == f"Mixed-effects analysis of {want['title']}: Tabular results"
    assert tab['Table Analyzed'] == [want['title']]
    p, s, sig, f, eps = tab[' Treatment (between columns)']
    assert (p, s, sig, f, eps) == (want['P'], '****', 'Yes', want['F'], want['eps'])
    assert tuple(tab[' Individual (between rows)']) == want['row']
    assert tuple(tab[' Residual']) == want['res']
    assert tab[' Number of subjects (rows)'] == [want['subjects']]
    assert tab[' Number of missing values'] == [want['missing']]
    assert tab[' Number of treatments (columns)'] == ['4']
    assert ('Random effect with zero SD was excluded from the model.' in tab) == want['zero']
    if 'chi' in want:
        assert tab[' Chi-square, df'] == [want['chi']] and tab[' P value'] == [want['Pmatch']]
    names = ['Glutamine', 'Glycine', 'Proline']
    lines = [r for _, r in secs[1][1] if r and r[0] not in ('Mean Diff.', 'Mean 1', '1', '3', '0.05')]
    for got, exp in zip(lines[:3], want['mc']):
        # Mean Diff., Significant? and Summary are identical; the CI bounds and the adjusted P can differ by one
        # unit of the last digit (Prism's own approximation of Dunnett's distribution; ours is exact, checked
        # against scipy's multivariate t).
        assert (got[0], got[2], got[3]) == (exp[0], exp[2], exp[3])
        assert close(got[1].split(' to '), exp[1].split(' to ')) and close([got[4]], [exp[4]])
    assert lines[3:6] == [list(x) for x in want['details']]
    assert [k.strip() for k, r in secs[1][1] if k.startswith('  ')][:3] == [f'Control vs. {n}' for n in names]
    columns = desc['']
    for name, values in want['desc'].items():
        j = columns.index(name)
        got = [desc[k][j] for k in ('Number of values', 'Number of missing values', 'Minimum', '25% Percentile', 'Median',
                                    '75% Percentile', 'Maximum', 'Mean', 'Std. Deviation', 'Std. Error of Mean',
                                    'Lower 95% CI', 'Upper 95% CI')]
        assert got == values, name


def test_stars_for_the_graphs_and_control_first():
    res = L.analyse({'Glycine': DATA['area']['Glycine'], 'Control': DATA['area']['Control'],
                     'Proline': DATA['area']['Proline']}, 'Mean SG area')
    assert res['names'][0] == 'Control'
    st = L.stars_vs_control(res)
    assert [(a, b, L.summary(p)) for a, b, p in st] == [('Control', 'Glycine', '****'), ('Control', 'Proline', 'ns')]


def test_not_enough_values_is_said_not_tested():
    res = L.analyse({'Control': [1.0, 2.0], 'Glycine': [3.0]}, 'Mean SG/cell')
    assert 'problem' in res and L.stars_vs_control(res) == []
    assert 'Not enough values' in L.result_lines(res)[0][1][0][0]


def test_missing_values_inside_a_column_are_blank_not_zero():
    a = L.analyse({'Control': [1., 2., 3., 4.], 'Proline': [2., None, 4., 5.]}, 'Mean SG area')
    assert a['descriptive'][1]['n'] == 3 and a['comparisons'][0]['df'] == 2


def test_degenerate_values_say_not_testable_and_never_crash():
    for cols in ({'Control': [2., 2., 2.], 'Glycine': [2., 2., 2.]},
                 {'Control': [1., 2., 3.], 'Glycine': [2., 3., 4.]}):
        res = L.analyse(cols, 'X')
        assert 'problem' in res or 'comparisons' in res
        L.result_lines(res)
    assert 'identical' in L.analyse({'Control': [2., 2.], 'Glycine': [2., 2.]}, 'X')['problem']
