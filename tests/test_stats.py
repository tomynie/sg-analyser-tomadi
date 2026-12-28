"""Hierarchical aggregation, eligibility checks and statistical tests
(sg_experiments), compared with scipy calls and hand calculations."""
import itertools
import numpy as np
import pytest
from scipy import stats
import sg_experiments as exp
import sg_report

MATCHED_P = {'design': 'Matched', 'test': 'Parametric', 'comparisons': 'Control only'}
MATCHED_NP = {**MATCHED_P, 'test': 'Nonparametric'}
INDEP_P = {'design': 'Independent', 'test': 'Parametric', 'comparisons': 'Control only'}
INDEP_NP = {**INDEP_P, 'test': 'Nonparametric'}


def holm(p):
    """Independent textbook implementation."""
    m = len(p); order = np.argsort(p); q = np.empty(m); run = 0.
    for k, i in enumerate(order):
        run = max(run, min(1., (m - k) * p[i])); q[i] = run
    return q


def test_holm_hand_values():
    comp = exp.adjusted([['a', 'b', 0.01, None], ['a', 'c', 0.04, None], ['a', 'd', 0.03, None]])
    assert [c[3] for c in comp] == pytest.approx([0.03, 0.06, 0.06])


def test_holm_matches_reference_on_random_pvalues():
    rng = np.random.default_rng(1)
    for _ in range(50):
        p = rng.uniform(0, 0.2, rng.integers(1, 8))
        comp = exp.adjusted([['x', 'y', float(v), None] for v in p])
        assert [c[3] for c in comp] == pytest.approx(list(holm(p)))


DATA = {'Control': {'E1': 1.0, 'E2': 1.4, 'E3': 0.9, 'E4': 1.2},
        'Alanine': {'E1': 1.6, 'E2': 2.1, 'E3': 1.3, 'E4': 1.5},
        'Glycine': {'E1': 1.1, 'E2': 1.2, 'E3': 1.0, 'E4': 1.6}}
NAMES = ['Control', 'Alanine', 'Glycine']


def vec(c, ids=('E1', 'E2', 'E3', 'E4')):
    return np.array([DATA[c][e] for e in ids])


def test_matched_parametric_pairs_are_paired_t_with_holm():
    omnibus, p, post, comp, note = exp.tests(NAMES, DATA, MATCHED_P)
    raw = [stats.ttest_rel(vec('Control'), vec(b)).pvalue for b in ('Alanine', 'Glycine')]
    assert [c[:2] for c in comp] == [['Control', 'Alanine'], ['Control', 'Glycine']]
    assert [c[2] for c in comp] == pytest.approx(raw)
    assert [c[3] for c in comp] == pytest.approx(list(holm(np.array(raw))))
    assert omnibus == 'Repeated-measures ANOVA' and post == 'Paired t-Holm'


def test_rm_anova_with_two_groups_equals_paired_t():
    two = {k: DATA[k] for k in ('Control', 'Alanine')}
    _, p, _, comp, _ = exp.tests(['Control', 'Alanine'], two, MATCHED_P)
    assert p == pytest.approx(comp[0][2])


def test_matched_nonparametric_uses_friedman_and_wilcoxon():
    omnibus, p, post, comp, _ = exp.tests(NAMES, DATA, MATCHED_NP)
    assert p == pytest.approx(stats.friedmanchisquare(*[vec(c) for c in NAMES]).pvalue)
    assert comp[0][2] == pytest.approx(stats.wilcoxon(vec('Control'), vec('Alanine')).pvalue)


def test_matched_uses_complete_cases_only():
    data = {c: dict(v) for c, v in DATA.items()}
    del data['Glycine']['E4']
    _, _, _, comp, note = exp.tests(NAMES, data, MATCHED_P)
    ids = ('E1', 'E2', 'E3')
    assert comp[0][2] == pytest.approx(stats.ttest_rel(vec('Control', ids), vec('Alanine', ids)).pvalue)
    assert note.startswith('3 complete matched experiments')


def test_independent_tests():
    data = {'Control': {'A': 1.0, 'B': 1.3, 'C': 0.8}, 'Alanine': {'D': 2.0, 'E': 1.7, 'F': 2.4}}
    x, y = np.array([1.0, 1.3, 0.8]), np.array([2.0, 1.7, 2.4])
    assert exp.tests(['Control', 'Alanine'], data, INDEP_P)[3][0][2] == pytest.approx(stats.ttest_ind(x, y, equal_var=False).pvalue)
    assert exp.tests(['Control', 'Alanine'], data, INDEP_NP)[3][0][2] == pytest.approx(stats.mannwhitneyu(x, y).pvalue)


@pytest.mark.parametrize('data,design,match', [
    ({'Control': {'E1': 1, 'E2': 2}, 'Alanine': {'E1': 1, 'E2': 3}}, MATCHED_P, 'Fewer than 3 complete'),
    ({'Control': {'A': 1, 'B': 2, 'C': 3}, 'Alanine': {'A': 2, 'E': 3, 'F': 4}}, INDEP_P, 'Shared experiment IDs'),
    ({'Alanine': {'A': 1, 'B': 2, 'C': 3}, 'Glycine': {'D': 2, 'E': 3, 'F': 4}}, INDEP_P, 'No Control'),
])
def test_tests_refuse_ineligible_designs(data, design, match):
    with pytest.raises(ValueError, match=match):
        exp.tests(list(data), data, design)


def test_stars_thresholds():
    assert [sg_report.stars(p) for p in (0.2, 0.05, 0.049, 0.0099, 0.00099, 0.000099)] == ['ns', 'ns', '*', '**', '***', '****']


# ---------- P0.8: degenerate and under-powered comparisons ----------

C3 = [1.00, 1.30, 0.80]
r3 = lambda v, pre='E': {f'{pre}{i + 1}': x for i, x in enumerate(v)}


@pytest.mark.parametrize('design,data', [
    (MATCHED_P, {'Control': r3(C3), 'Alanine': r3([v + .1 for v in C3])}),                    # rounding noise, not exact zero
    (MATCHED_P, {'Control': {'E1': 1.0, 'E2': 2.0, 'E3': 3.0}, 'Alanine': {'E1': 1.5, 'E2': 2.5, 'E3': 3.5}}),
    (INDEP_P, {'Control': r3([1., 1., 1.], 'C'), 'Alanine': r3([2., 2., 2.], 'A')}),
    (MATCHED_P, {'Control': r3(C3), 'Alanine': r3(C3)}),
])
def test_degenerate_comparisons_are_not_testable_and_get_no_stars(design, data):
    """E2 (fixed in P0.8): V7 gave p = 0 or 1e-31, i.e. ****."""
    comp = exp.tests(['Control', 'Alanine'], data, design)[3]
    a, b, p, q, info = comp[0]
    assert p is None and q is None and info['conclusion'].startswith('Not testable')
    assert info['ci_low'] is None and info['ci_high'] is None


def test_rm_anova_omnibus_not_testable_on_constant_shifts():
    data = {'Control': r3(C3), 'Alanine': r3([v + .1 for v in C3]), 'Glycine': r3([v + .2 for v in C3])}
    omnibus, p, _, comp, note = exp.tests(['Control', 'Alanine', 'Glycine'], data, MATCHED_P)
    assert p is None and note.startswith('Omnibus not testable') and all(c[3] is None for c in comp)


def test_holm_family_keeps_not_testable_contrasts():
    data = {'Control': r3(C3), 'Alanine': r3([v + .1 for v in C3]), 'Glycine': r3([1.5, 1.9, 1.2])}
    comp = exp.tests(['Control', 'Alanine', 'Glycine'], data, MATCHED_P)[3]
    p = stats.ttest_rel([1.5, 1.9, 1.2], C3).pvalue
    assert comp[0][2] is None and comp[1][3] == pytest.approx(min(1, 2 * p))   # m = 2, not 1


def test_inconclusive_by_design_with_three_experiments():
    data = {'Control': r3(C3), 'Alanine': r3([1.5, 1.9, 1.2]), 'Glycine': r3([1.1, 1.2, .9]), 'Proline': r3([2.0, 2.6, 1.7])}
    comp = exp.tests(list(data), data, MATCHED_NP)[3]
    for c in comp:
        assert c[4]['smallest_adjusted_p'] == pytest.approx(0.75)
        assert c[4]['conclusion'] == 'Inconclusive by design (smallest possible adjusted p = 0.75)'
    ala = comp[0][4]
    assert ala['effect'] == pytest.approx(0.5) and ala['experiments'] == '3'
    h = stats.t.ppf(.975, 2) * np.std([.5, .6, .4], ddof=1) / np.sqrt(3)
    assert (ala['ci_low'], ala['ci_high']) == pytest.approx((0.5 - h, 0.5 + h))


def test_normal_comparisons_unchanged_and_concluded():
    omnibus, p, post, comp, note = exp.tests(NAMES, DATA, MATCHED_P)
    raw = [stats.ttest_rel(vec('Control'), vec(b)).pvalue for b in ('Alanine', 'Glycine')]
    assert [c[2] for c in comp] == pytest.approx(raw) and [c[3] for c in comp] == pytest.approx(list(holm(np.array(raw))))
    assert [c[4]['conclusion'] for c in comp] == ['Significant', 'Not significant (see 95% CI for compatible effects)']
    assert comp[0][4]['smallest_adjusted_p'] == 0.


def test_mann_whitney_asymptotic_significance_is_flagged():
    """New finding: with ties, scipy's Mann-Whitney 3 vs 3 uses a normal approximation (p = 0.047)
    although the exact test cannot go below 0.10. Kept as computed (needs approval) but flagged."""
    data = {'Control': r3([1, 1, 1], 'C'), 'Alanine': r3([2, 2, 2], 'A')}
    a, b, p, q, info = exp.tests(['Control', 'Alanine'], data, INDEP_NP)[3][0]
    assert p == pytest.approx(stats.mannwhitneyu([1, 1, 1], [2, 2, 2]).pvalue) and p < 0.05
    assert info['smallest_adjusted_p'] == pytest.approx(0.1)
    assert info['conclusion'].startswith('Significant only with the asymptotic approximation')


def test_reachable_before_analysis():
    assert exp.reachable(3, 3, MATCHED_NP) == pytest.approx(0.75)
    assert exp.reachable(6, 1, MATCHED_NP) == pytest.approx(0.03125)
    assert exp.reachable(3, 1, INDEP_NP) == pytest.approx(0.1)
    assert exp.reachable(3, 3, MATCHED_P) == 0.


def test_wilcoxon_floor_with_few_experiments():
    """E3, documented fact (not a code defect): smallest two-sided p of a paired
    Wilcoxon is 2/2^n, so n <= 5 experiments can never reach p < 0.05."""
    for n, floor in [(3, 0.25), (4, 0.125), (5, 0.0625), (6, 0.03125)]:
        x = np.arange(1., n + 1); y = x + np.arange(1., n + 1)
        assert stats.wilcoxon(x, y).pvalue == pytest.approx(floor)


# ---------- aggregation ----------

def cell(img, area=None, count=0):
    measured = int(area is not None)
    return [img, 1, count, int(count > 0), measured, measured, count - measured, area]


def meta(cond, e, w, p):
    return {'condition': cond, 'experiment': e, 'well': w, 'photo': p, 'passage': '', 'date': ''}


def test_summarize_pools_cells_per_well_then_weights_wells_equally():
    im = {'a': meta('Control', 'E1', '1', '1'), 'b': meta('Control', 'E1', '1', '2'), 'c': meta('Control', 'E1', '2', '1')}
    rows = [cell('a', 1.0), cell('a', 1.0), cell('b', 1.0), cell('b', None), cell('c', 10.0)]
    images, wells, exps = exp.summarize(rows, im)
    area_wells = [w for w in wells if w[0] == 'Mean_SG_area']
    assert area_wells == [['Mean_SG_area', 'E1', 'Control', '1', 3, 1.0], ['Mean_SG_area', 'E1', 'Control', '2', 1, 10.0]]
    area_exp = [e for e in exps if e[0] == 'Mean_SG_area']
    assert area_exp == [['Mean_SG_area', 'Control', 'E1', 4, 5.5]]        # (1 + 10) / 2, not cell-weighted 3.25


def test_summarize_percent_positive_includes_zero_cells():
    im = {'a': meta('Control', 'E1', '1', '1')}
    rows = [cell('a', None, 2), cell('a', None, 0), cell('a', None, 0), cell('a', None, 1)]
    _, _, exps = exp.summarize(rows, im)
    assert [e for e in exps if e[0] == 'SG_positive_percent'] == [['SG_positive_percent', 'Control', 'E1', 4, 50.0]]


@pytest.mark.parametrize('change,message', [
    (lambda im: im['b'].update(experiment=''), 'Experiment IDs missing'),
    (lambda im: im['b'].update(well=''), 'well/photo'),
    (lambda im: im['b'].update(well='1', photo='1'), 'Duplicate experiment/condition/well/photo'),
    (lambda im: [m.update(signal_sha256='same') for m in im.values()], 'Identical source image'),
])
def test_issue_blocks_inference(change, message):
    im = {'a': meta('Control', 'E1', '1', '1'), 'b': meta('Control', 'E1', '1', '2')}
    assert exp.issue(im) == ''
    change(im)
    assert message in exp.issue(im)


def test_image_summaries_say_which_levels_each_image_enters():
    """E7 (fixed in P0.7): images left out of the well/experiment levels are flagged, not dropped silently."""
    im = {'ok': meta('Control', 'E1', '1', '1'), 'noexp': meta('Control', '', '2', '1'),
          'nowell': meta('Control', 'E1', '', ''), 'empty': meta('Control', 'E1', '3', '1')}
    rows = [cell('ok', 1.0), cell('noexp', 2.0), cell('nowell', 3.0), cell('empty', None)]
    images, wells, exps = exp.summarize(rows, im)
    status = {r[5]: r[8] for r in images if r[0] == 'Mean_SG_area'}
    assert status == {'ok': 'Well + experiment', 'noexp': 'Well only (experiment ID missing)',
                      'nowell': 'Not included (well/photo not recognized)', 'empty': 'Not included (no eligible cells)'}
    # The status agrees with what the well and experiment levels really contain.
    assert sum(w[4] for w in wells if w[0] == 'Mean_SG_area') == 2
    assert sum(e[3] for e in exps if e[0] == 'Mean_SG_area') == 1
    assert exp.missing_from_level(images, 'Mean_SG_area', 'Wells') == ['nowell']
    assert exp.missing_from_level(images, 'Mean_SG_area', 'Experiments') == ['noexp', 'nowell']
    assert exp.missing_from_level(images, 'Mean_SG_area', 'Cells / images') == []


# ---------- P0.8: warning before analysis, end-to-end report, agreement with R ----------

def test_design_warning_before_analysis():
    names = ['Control', 'Alanine', 'Glycine']
    assert exp.design_warning(names, MATCHED_P, 3) == ''                    # parametric: no floor
    assert exp.design_warning(names, MATCHED_NP, 1) == ''                   # < 3 experiments: no p-values anyway
    assert exp.design_warning(names, MATCHED_NP, 7) == ''                   # 2 * 2/2^7 = 0.031 < 0.05
    w = exp.design_warning(names, MATCHED_NP, 3)
    assert w.startswith('WARNING: with 3 experiments') and 'smallest possible adjusted p = 0.5' in w and 'At least 7' in w
    assert 'at least 7 experiments' in exp.design_warning(names, MATCHED_NP)  # Experiment Manager (count unknown)
    assert 'smallest possible adjusted p = 0.2' in exp.design_warning(names, INDEP_NP, 3)


def test_report_end_to_end_not_testable_and_figures(tmp_path):
    """A constant shift (Alanine = Control + 0.5 in every experiment) is reported as not testable,
    with no stars and no bracket, while the other comparison is tested normally."""
    ctrl = {'E1': 1.0, 'E2': 1.4, 'E3': 0.9, 'E4': 1.2}
    values = {'Control': ctrl, 'Alanine': {e: v + .5 for e, v in ctrl.items()}, 'Glycine': DATA['Glycine']}
    im, rows, m = {}, [], {}
    for c, per in values.items():
        for e, v in per.items():
            k = f'{c}/{e}.tif'
            im[k] = meta(c, e, '1', '1'); m[k] = (c, e)
            rows += [cell(k, v, 1), cell(k, v, 1)]
    names, by, sr, rr = sg_report.report(tmp_path, rows, m, independent=True, hierarchy=im, experiment=MATCHED_P)
    area = [r for r in sr if r[0] == 'Mean_SG_area']
    assert all(len(r) == len(sg_report.STATS_HEAD) for r in sr)
    ala = next(r for r in area if r[3] == 'Alanine')
    gly = next(r for r in area if r[3] == 'Glycine')
    assert ala[4] is None and ala[5] is None and ala[6] == '' and ala[12].startswith('Not testable')
    assert ala[7] == pytest.approx(0.5) and ala[10] == '4'
    assert gly[4] == pytest.approx(stats.ttest_rel(vec('Control'), vec('Glycine')).pvalue)
    assert gly[5] == pytest.approx(2 * gly[4])                               # Holm, fixed family m = 2 (P0.8)
    for stem in ('Mean_SG_area', 'SG_count_per_cell', 'SG_positive_percent'):
        for ext in ('png', 'pdf', 'svg'):
            assert (tmp_path / 'Graphs' / f'{stem}.{ext}').stat().st_size > 0


def rscript():
    import glob, os, shutil
    found = os.environ.get('RSCRIPT') or shutil.which('Rscript') or next(iter(sorted(glob.glob('C:/Program Files/R/*/bin/Rscript.exe'))[::-1]), None)
    return found if found and os.path.exists(found) else None


@pytest.mark.skipif(rscript() is None, reason='R not installed (set RSCRIPT to Rscript)')
def test_paired_t_ci_and_exact_wilcoxon_agree_with_r():
    import json, subprocess
    c, a, g = (','.join(map(str, vec(x))) for x in ('Control', 'Alanine', 'Glycine'))
    code = (f'c<-c({c});a<-c({a});g<-c({g});'
            't1<-t.test(a,c,paired=TRUE);t2<-t.test(g,c,paired=TRUE);w<-wilcox.test(a,c,paired=TRUE,exact=TRUE);'
            'cat(sprintf("%.15g",c(t1$p.value,t1$conf.int,t2$p.value,t2$conf.int,w$p.value)),sep=" ")')
    r = [float(x) for x in subprocess.run([rscript(), '-e', code], capture_output=True, text=True, check=True).stdout.split()]
    comp = exp.tests(NAMES, DATA, MATCHED_P)[3]
    for (_, _, p, _, info), (rp, lo, hi) in zip(comp, (r[0:3], r[3:6])):
        assert p == pytest.approx(rp, rel=1e-10)
        assert (info['ci_low'], info['ci_high']) == pytest.approx((lo, hi), rel=1e-10)
    wil = exp.tests(NAMES, DATA, MATCHED_NP)[3][0]
    assert wil[2] == pytest.approx(r[6], rel=1e-12)                         # no ties: exact, identical to R
