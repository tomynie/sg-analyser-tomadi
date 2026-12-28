"""P0.8 prototype (NOT used by the application): proposed handling of degenerate
and under-powered comparisons, computed next to the current V7 output.

Usage:
    .venv\\Scripts\\python.exe tools\\stats_p08_prototype.py [--r "C:/Program Files/R/R-4.5.2/bin/Rscript.exe"]

Prints the before/after table used in docs/P0.8_PROPOSITION.md and, if R is
given, checks every raw p-value and confidence interval against R.
"""
from pathlib import Path
from math import comb
import itertools, json, subprocess, sys, tempfile
import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sg_experiments as exp  # noqa: E402  (only for DEFAULT)


def v7_module(name):
    """Load a module as it was at tag v7-reference, so the 'V7' column stays the real V7 output."""
    import types
    src = subprocess.run(['git', '-C', str(ROOT), 'show', f'v7-reference:{name}.py'], capture_output=True, text=True,
                         encoding='utf-8', check=True).stdout
    mod = types.ModuleType(f'v7_{name}'); mod.__file__ = f'v7-reference:{name}.py'
    exec(compile(src, mod.__file__, 'exec'), mod.__dict__)
    return mod


V7_EXP = v7_module('sg_experiments')
stars = v7_module('sg_report').stars

ALPHA = 0.05


def smallest_p(test, x, y):
    """Smallest two-sided p the test can ever return with these sample sizes."""
    if test == 'Wilcoxon':                       # exact signed-rank: all differences of one sign
        return min(1., 2 / 2 ** len(x))
    if test == 'Mann-Whitney':                   # exact rank-sum: complete separation
        return min(1., 2 / comb(len(x) + len(y), len(x)))
    return 0.                                    # t tests: no floor


def compare(test, x, y):
    """Raw p (None if not testable), effect B-A, 95% CI (t), reason."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    paired = test in ('Paired t', 'Wilcoxon')
    if paired:
        d = y - x; n = len(d); eff = float(d.mean())
        sd = float(d.std(ddof=1)); se = sd / np.sqrt(n); df = n - 1
    else:
        eff = float(y.mean() - x.mean()); vx, vy = x.var(ddof=1) / len(x), y.var(ddof=1) / len(y)
        se = float(np.sqrt(vx + vy)); df = (vx + vy) ** 2 / (vx ** 2 / (len(x) - 1) + vy ** 2 / (len(y) - 1)) if se > 0 else np.nan
    # Same rule as R's t.test ("data are essentially constant"): the standard error is
    # below 10 machine epsilons of the mean(s). Catches rounding noise, not only exact zeros.
    scale = abs(eff) if paired else max(abs(x.mean()), abs(y.mean()))
    constant = se < 10 * np.finfo(float).eps * scale or se == 0
    ci = (None, None) if constant else (eff - stats.t.ppf(.975, df) * se, eff + stats.t.ppf(.975, df) * se)
    if constant:
        why = 'identical values in every experiment' if eff == 0 else 'zero variance: the same difference in every experiment'
        if test in ('Paired t', 'Welch t'):
            return None, eff, ci, f'Not testable ({why})'
    if test == 'Paired t':
        p = stats.ttest_rel(y, x).pvalue
    elif test == 'Welch t':
        p = stats.ttest_ind(y, x, equal_var=False).pvalue
    elif test == 'Wilcoxon':
        p = 1. if np.all(y == x) else stats.wilcoxon(y, x, alternative='two-sided').pvalue
    else:
        p = 1. if np.ptp(np.r_[x, y]) == 0 else stats.mannwhitneyu(y, x, alternative='two-sided').pvalue
    return float(p), eff, ci, ''


def permutation_p(test, x, y):
    """Exact permutation p (independent check, enumerates every relabelling; ties use midranks)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if test == 'Wilcoxon':
        d = y - x; d = d[d != 0]
        if not len(d):
            return 1.
        r = stats.rankdata(np.abs(d)); obs = r[d > 0].sum()
        sums = np.array([sum(r[i] for i in range(len(d)) if s >> i & 1) for s in range(2 ** len(d))])
    else:
        v = np.r_[x, y]; r = stats.rankdata(v); obs = r[len(x):].sum()
        sums = np.array([r[list(c)].sum() for c in itertools.combinations(range(len(v)), len(y))])
    lo, hi = np.mean(sums <= obs + 1e-9), np.mean(sums >= obs - 1e-9)
    return float(min(1., 2 * min(lo, hi)))


def holm_fixed_m(ps, m):
    """Holm over a family of m planned contrasts; None (not testable) stays None and still counts in m."""
    order = sorted((i for i, p in enumerate(ps) if p is not None), key=lambda i: ps[i])
    out, last = [None] * len(ps), 0.
    for k, i in enumerate(order):
        last = max(last, min(1., (m - k) * ps[i])); out[i] = last
    return out


def proposed(names, repmap, experiment):
    matched = experiment['design'] == 'Matched'; param = experiment['test'] == 'Parametric'
    test = ('Paired t' if param else 'Wilcoxon') if matched else ('Welch t' if param else 'Mann-Whitney')
    control = next((c for c in names if c.casefold() == 'control'), None)
    pairs = [(a, b) for a, b in itertools.combinations(names, 2) if experiment['comparisons'] != 'Control only' or control in (a, b)]
    ids = sorted(set.intersection(*(set(repmap[c]) for c in names))) if matched else None
    vec = (lambda c: [repmap[c][e] for e in ids]) if matched else (lambda c: list(repmap[c].values()))
    rows = [[a, b, *compare(test, vec(a), vec(b))] for a, b in pairs]
    q = holm_fixed_m([r[2] for r in rows], len(rows))
    out = []
    for r, qq in zip(rows, q):
        a, b, p, eff, ci, why = r
        reach = min(1., len(rows) * smallest_p(test, vec(a), vec(b)))
        if p is None:
            concl, sig = why, ''
        elif qq < ALPHA:
            concl, sig = 'Significant', stars(qq)
        elif reach >= ALPHA:
            concl, sig = f'Inconclusive by design (smallest possible adjusted p = {reach:.3g})', 'ns'
        else:
            concl, sig = 'Not significant (CI shows the compatible effects)', 'ns'
        n = len(ids) if matched else f'{len(vec(a))} vs {len(vec(b))}'
        out.append(dict(A=a, B=b, test=test, n=n, p=p, q=qq, sig=sig, effect=eff, ci=ci, reach=reach, conclusion=concl))
    return out


def current(names, repmap, experiment):
    _, _, post, comp, _ = V7_EXP.tests(names, repmap, experiment)
    return [dict(A=a, B=b, test=post, p=p, q=q, sig=stars(q)) for a, b, p, q in comp]


def rep(values, prefix='E'):
    return {f'{prefix}{i + 1}': v for i, v in enumerate(values)}


CTRL = [1.00, 1.30, 0.80]
SCENARIOS = {
    'S1 constant paired difference (+0.1), matched, parametric':
        (['Control', 'Alanine'], {'Control': rep(CTRL), 'Alanine': rep([v + .1 for v in CTRL])}, 'Matched', 'Parametric'),
    'S2 same data, matched, nonparametric':
        (['Control', 'Alanine'], {'Control': rep(CTRL), 'Alanine': rep([v + .1 for v in CTRL])}, 'Matched', 'Nonparametric'),
    'S3 zero variance in both groups, independent, parametric':
        (['Control', 'Alanine'], {'Control': rep([1., 1., 1.], 'C'), 'Alanine': rep([2., 2., 2.], 'A')}, 'Independent', 'Parametric'),
    'S4 typical: 3 experiments, 3 amino acids vs Control, matched, nonparametric':
        (['Control', 'Alanine', 'Glycine', 'Proline'], {'Control': rep(CTRL), 'Alanine': rep([1.5, 1.9, 1.2]),
                                                       'Glycine': rep([1.1, 1.2, .9]), 'Proline': rep([2.0, 2.6, 1.7])}, 'Matched', 'Nonparametric'),
    'S5 same data, matched, parametric':
        (['Control', 'Alanine', 'Glycine', 'Proline'], {'Control': rep(CTRL), 'Alanine': rep([1.5, 1.9, 1.2]),
                                                       'Glycine': rep([1.1, 1.2, .9]), 'Proline': rep([2.0, 2.6, 1.7])}, 'Matched', 'Parametric'),
    'S6 6 experiments, 3 amino acids vs Control, matched, nonparametric':
        (['Control', 'Alanine', 'Glycine', 'Proline'], {'Control': rep([1, 1.3, .8, 1.1, .9, 1.2]), 'Alanine': rep([1.5, 1.9, 1.2, 1.6, 1.3, 1.8]),
                                                       'Glycine': rep([1.1, 1.2, .9, 1.0, 1.0, 1.25]), 'Proline': rep([2, 2.6, 1.7, 2.2, 1.9, 2.5])}, 'Matched', 'Nonparametric'),
    'S7 6 experiments, 1 amino acid vs Control, matched, nonparametric':
        (['Control', 'Alanine'], {'Control': rep([1, 1.3, .8, 1.1, .9, 1.2]), 'Alanine': rep([1.5, 1.9, 1.2, 1.6, 1.3, 1.8])}, 'Matched', 'Nonparametric'),
    'S8 identical values in both conditions, matched, parametric':
        (['Control', 'Alanine'], {'Control': rep(CTRL), 'Alanine': rep(CTRL)}, 'Matched', 'Parametric'),
}


def fmt(v, d=3):
    return '—' if v is None else f'{v:.{d}g}'


def table():
    lines, checks = [], []
    for name, (names, repmap, design, test) in SCENARIOS.items():
        e = {**exp.DEFAULT, 'design': design, 'test': test, 'comparisons': 'Control only'}
        before = {(r['A'], r['B']): r for r in current(names, repmap, e)}
        for r in proposed(names, repmap, e):
            b = before[(r['A'], r['B'])]
            ci = f"[{fmt(r['ci'][0])}, {fmt(r['ci'][1])}]" if r['ci'][0] is not None else '—'
            lines.append(f"| {name.split()[0]} | {r['B']} vs {r['A']} | {b['test']} | {fmt(b['p'])} / {fmt(b['q'])} `{b['sig']}` "
                         f"| {fmt(r['p'])} / {fmt(r['q'])} `{r['sig'] or '—'}` | {fmt(r['effect'])} {ci} | {r['n']} | {r['conclusion']} |")
            x = [repmap[r['A']][k] for k in sorted(repmap[r['A']])]; y = [repmap[r['B']][k] for k in sorted(repmap[r['B']])]
            checks.append(dict(case=f"{name.split()[0]} {r['B']}", test=r['test'], x=x, y=y, p=r['p'], lo=r['ci'][0], hi=r['ci'][1]))
    return lines, checks


R_SCRIPT = r'''
library(jsonlite)
cs <- fromJSON(commandArgs(trailingOnly=TRUE)[1], simplifyVector=FALSE)
out <- lapply(cs, function(c) {
  x <- unlist(c$x); y <- unlist(c$y)
  r <- tryCatch({
    if (c$test == "Paired t") t.test(y, x, paired=TRUE)
    else if (c$test == "Welch t") t.test(y, x)
    else if (c$test == "Wilcoxon") wilcox.test(y, x, paired=TRUE, exact=TRUE)
    else wilcox.test(y, x, exact=TRUE)
  }, error=function(e) NULL)
  if (is.null(r)) list(case=c$case, p=NULL, lo=NULL, hi=NULL, err=TRUE)
  else list(case=c$case, p=r$p.value, lo=if (is.null(r$conf.int)) NULL else r$conf.int[1], hi=if (is.null(r$conf.int)) NULL else r$conf.int[2], err=FALSE)
})
cat(toJSON(out, auto_unbox=TRUE, digits=NA, null="null"))
'''


def against_r(rscript, checks):
    with tempfile.TemporaryDirectory() as d:
        js = Path(d) / 'cases.json'; js.write_text(json.dumps(checks), encoding='utf-8')
        sc = Path(d) / 'check.R'; sc.write_text(R_SCRIPT, encoding='utf-8')
        res = subprocess.run([rscript, str(sc), str(js)], capture_output=True, text=True, timeout=120)
    if res.returncode:
        raise RuntimeError(res.stderr)
    rows = []
    for c, r in zip(checks, json.loads(res.stdout)):
        close = lambda a, b: (a is None and b is None) or (a is not None and b is not None and abs(a - b) <= 1e-9 * max(1, abs(b)))
        p_ok = close(c['p'], r['p']) if not r['err'] else c['p'] is None
        ci_ok = c['test'] not in ('Paired t', 'Welch t') or r['err'] or (close(c['lo'], r['lo']) and close(c['hi'], r['hi']))
        if r['p'] == 'NaN' and c['p'] is None:
            p_ok = ci_ok = True                          # R returns NaN where the prototype says 'not testable'
        perm = permutation_p(c['test'], c['x'], c['y']) if c['test'] in ('Wilcoxon', 'Mann-Whitney') else None
        perm_ok = perm is None or (c['p'] is not None and abs(perm - c['p']) < 1e-12)
        rows.append((c['case'], c['test'], 'p=' + fmt(c['p'], 6), 'R=' + fmt(None if r['err'] or r['p'] == 'NaN' else r['p'], 6),
                     'permutation=' + fmt(perm, 6), 'R OK' if p_ok and ci_ok else 'R differs', 'exact OK' if perm_ok else 'EXACT DIFFERS'))
    return rows


if __name__ == '__main__':
    lines, checks = table()
    print('| Cas | Comparaison | Test | V7 : p brut / p ajusté `étoiles` | Proposé : p brut / p ajusté `étoiles` | Effet B−A [IC 95 %] | n exp. | Conclusion proposée |')
    print('|---|---|---|---|---|---|---|---|')
    print('\n'.join(lines))
    if '--r' in sys.argv:
        print('\nR check (raw p; CI for t tests):')
        for row in against_r(sys.argv[sys.argv.index('--r') + 1], checks):
            print(' ', row)
