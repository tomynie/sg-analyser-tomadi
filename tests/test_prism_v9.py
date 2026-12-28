"""Prism export (sg_prism), V10.3: like the lab Prism file. Exactly two data tables ("Mean SG/cell",
"Mean SG area"), every condition on one line with Control first, one value per cell; the Results of the lab
analysis (sg_labstats) in the Info sheet and in Prism_Results_<run>.xlsx with the two graphs."""
import xml.etree.ElementTree as ET

import re
import zipfile

import numpy as np
import pytest

import sg_labstats
import sg_prism
import sg_report

NS = {'p': sg_prism.NS}
MATCHED_P = {'design': 'Matched', 'test': 'Parametric', 'comparisons': 'Control only', 'plot_level': 'Cells / images'}
CTRL = {'E1': 1.0, 'E2': 1.4, 'E3': 0.9, 'E4': 1.2}


def dataset(values, cells_per_image=3, experiment_ids=True, no_area=()):
    """values: {condition: {experiment: area}}; every image gets `cells_per_image` cells around that area.
    Cells of the conditions in no_area have no granule (area None)."""
    im, rows, meta = {}, [], {}
    for c, per in values.items():
        for e, v in per.items():
            k = f'{c}/{c} 1.{e[1:]}.tif'
            im[k] = {'condition': c, 'experiment': e if experiment_ids else '', 'well': '1', 'photo': e[1:], 'passage': '', 'date': ''}
            meta[k] = (c, e if experiment_ids else '')
            for j in range(cells_per_image):
                a = v + 0.01 * j; n = 2 + j + int(10 * v) % 7
                rows.append([k, j + 1, 0 if c in no_area else n, 1, 1, 1, n - 1, None if c in no_area else a])
    return im, rows, meta


def run(tmp_path, values, experiment=MATCHED_P, independent=True, **kw):
    im, rows, meta = dataset(values, **kw)
    names, by, sr, rr = sg_report.report(tmp_path, rows, meta, independent, hierarchy=im, experiment=experiment)
    out = sg_prism.export(tmp_path, 'RUN', 'Heat Shock', names, by, rr, sr, meta, matched=True, hierarchy=im,
                          experiment=experiment, settings={'Engine': 'Fiji native', 'prominence': 30, 'threshold': 45, 'Mode': 'Conservative'})
    root = ET.parse(out / 'Tomadi_Prism_RUN.pzfx').getroot()
    tables = {}
    for t in root.findall('p:Table', NS):
        cols = {y.find('p:Title', NS).text: [d.text for d in y.find('p:Subcolumn', NS)] for y in t.findall('p:YColumn', NS)}
        tables[t.find('p:Title', NS).text] = cols
    notes = root.find('p:Info/p:Notes', NS).text
    return tables, notes, by, out


def xlsx(path):
    """Minimal reader (no extra package): {sheet name: (rows [[values]], number of images)}."""
    m = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    r_ns = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
    with zipfile.ZipFile(path) as z:
        shared = [''.join(x.itertext()) for x in ET.fromstring(z.read('xl/sharedStrings.xml')).iter(m + 'si')] \
            if 'xl/sharedStrings.xml' in z.namelist() else []
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))}
        out = {}
        for s in ET.fromstring(z.read('xl/workbook.xml')).iter(m + 'sheet'):
            target = 'xl/' + rels[s.get(r_ns + 'id')]
            rows = []
            for row in ET.fromstring(z.read(target)).iter(m + 'row'):
                vals = {}
                for c in row.iter(m + 'c'):
                    col = re.match(r'[A-Z]+', c.get('r')).group()
                    j = sum((ord(ch) - 64) * 26 ** i for i, ch in enumerate(reversed(col))) - 1
                    v = c.find(m + 'v')
                    vals[j] = None if v is None else shared[int(v.text)] if c.get('t') == 's' else float(v.text)
                rows.append([vals.get(j) for j in range(max(vals) + 1)] if vals else [])
            srels = target.replace('worksheets/', 'worksheets/_rels/') + '.rels'
            images = 0
            if srels in z.namelist():
                for r in ET.fromstring(z.read(srels)):
                    if r.get('Type').endswith('/drawing'):
                        d = 'xl/' + r.get('Target').replace('../', '')
                        images += z.read(d).count(b'<xdr:pic>')
            out[s.get('name')] = (rows, images)
    return out


AAS = ['Alanine', 'Asparagine', 'Glutamine', 'Glycine', 'Proline', 'Threonine', 'Valine', 'Aspartate']


def test_only_the_two_tables_of_the_lab_file_all_conditions_on_one_line(tmp_path):
    values = {'Control': CTRL, **{a: {e: v + i * .1 for e, v in CTRL.items()} for i, a in enumerate(AAS, 1)}}
    tables, notes, by, _ = run(tmp_path, values, independent=False)
    assert list(tables) == ['Mean SG/cell', 'Mean SG area']                       # nothing else, no (1/3)
    for cols in tables.values():
        assert list(cols)[0] == 'Control' and set(cols) == {'Control', *AAS}
        assert all(len(v) == 12 for v in cols.values())                            # one value per cell
    first_cells = [r[2] for r in by['Alanine']]
    assert [float(x) for x in tables['Mean SG/cell']['Alanine']] == first_cells     # order of the images and cells
    assert sg_report.panel_groups(['Control'] + AAS) == [['Control'] + AAS]


def test_results_of_the_lab_analysis_are_in_the_info_sheet_and_the_workbook(tmp_path):
    values = {'Control': CTRL, 'Glycine': {'E1': 1.9, 'E2': 2.6, 'E3': 1.6, 'E4': 2.3}, 'Proline': CTRL}
    tables, notes, by, out = run(tmp_path, values)
    cols = {c: [float(x) for x in v] for c, v in tables['Mean SG area'].items()}
    res = sg_labstats.analyse(cols, 'Mean SG area')
    gly = next(r for r in res['comparisons'] if res['names'][r['column']] == 'Glycine')
    assert 'MIXED-EFFECTS ANALYSIS OF MEAN SG AREA: MULTIPLE COMPARISONS' in notes
    assert f"Control vs. Glycine: {sg_labstats.g4(gly['diff'])}" in notes
    assert 'CAUTION' in notes and 'not independent biological replicates' in notes
    wb = xlsx(out / 'Prism_Results_RUN.xlsx')
    assert list(wb)[:6] == ['Data Mean SG-cell', 'Results Mean SG-cell', 'Graph Mean SG-cell',
                                 'Data Mean SG area', 'Results Mean SG area', 'Graph Mean SG area']
    found = [row for row in wb['Results Mean SG area'][0] if row and row[0] == '  Control vs. Glycine']
    assert found[0][1:6] == [sg_labstats.g4(gly['diff']), f"{sg_labstats.g4(gly['low'])} to {sg_labstats.g4(gly['high'])}",
                             'Yes' if gly['P'] < .05 else 'No', sg_labstats.summary(gly['P']), sg_labstats.p_text(gly['P'])]
    assert wb['Graph Mean SG area'][1] == 1


def test_cells_without_granules_have_no_area_blank_not_zero(tmp_path):
    values = {'Control': CTRL, 'Glycine': CTRL}
    tables, _, _, _ = run(tmp_path, values, no_area=('Glycine',))
    assert tables['Mean SG area']['Glycine'] == [None] * 12                      # blank cells, never 0
    assert [float(x) for x in tables['Mean SG/cell']['Glycine']] == [0.0] * 12


def test_figure_stars_follow_the_lab_analysis_even_without_three_experiments(tmp_path, monkeypatch):
    drawn = []
    real = sg_report.stars
    monkeypatch.setattr(sg_report, 'stars', lambda p: drawn.append(p) or real(p))
    values = {'Control': {'E1': 1.0, 'E2': 1.2}, 'Glycine': {'E1': 3.0, 'E2': 3.5}}
    tables, _, _, _ = run(tmp_path, values)
    cols = {c: [float(x) for x in v] for c, v in tables['Mean SG/cell'].items()}
    p = sg_labstats.analyse(cols, 'Mean SG/cell')['comparisons'][0]['P']
    assert p in drawn                                                             # bracket drawn with the lab P


def test_experiment_stars_option_keeps_the_tomadi_tests(tmp_path, monkeypatch):
    drawn = []
    monkeypatch.setattr(sg_report, 'stars', lambda p: drawn.append(p) or 'ns')
    values = {'Control': {'E1': 1.0, 'E2': 1.2}, 'Glycine': {'E1': 3.0, 'E2': 3.5}}
    run(tmp_path, values, experiment={**MATCHED_P, 'stars': sg_report.EXPERIMENT_STARS})
    assert drawn == []                                                            # < 3 experiments: no test, no star


def test_untestable_comparison_gets_no_bracket_and_no_no(tmp_path):
    """Identical shift on every row (SE of the difference = 0): P undefined -> blank, no 'ns' bracket."""
    res = sg_labstats.analyse({'Control': [1., 2., 3., 4.], 'Glycine': [2., 3., 4., 5.], 'Proline': [1.5, 1.8, 3.9, 4.1]}, 'X')
    gly = next(r for r in res['comparisons'] if res['names'][r['column']] == 'Glycine')
    assert not np.isfinite(gly['P'])
    assert 'Glycine' not in [b for _, b, _ in sg_labstats.stars_vs_control(res)]
    row = next(v for s, rows in sg_labstats.result_lines(res) for t, v in rows if t == '  Control vs. Glycine')
    assert row[2] == '' and row[4] == ''
