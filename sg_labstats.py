"""The lab's Prism analysis, computed by Tomadi (V10.3).

The lab Prism file (11.09.26 Heat Shock.pzfx, Prism 8.0.1) analyses each data table ("Mean SG/cell",
"Mean SG area": one column per condition, one value per cell) with:
    Mixed-effects analysis (REML), matching across rows, no sphericity assumed (Geisser-Greenhouse),
    then Dunnett's multiple comparisons test, every condition against Control.
This module gives the same numbers as Prism, so the Results and the stars of the graphs are there even
without Prism. It was checked number by number against the results stored in the lab file
(tests/test_labstats.py, data extracted from that file).

What Prism does (found by matching its results):
  * row i of every column is treated as the same "subject" (matching across rows);
  * random intercept per row + residual, fitted by REML; a random effect estimated at zero is excluded
    ("Random effect with zero SD was excluded from the model");
  * fixed effect: Wald F (type III); DFn = (k - 1) * epsilon and DFd = residual df * epsilon, where epsilon
    is the Geisser-Greenhouse epsilon of the column covariance matrix (pairwise complete rows) and the
    residual df is N - k without random effect, N - rows - k + 1 with it;
  * "Was the matching effective?": REML likelihood ratio test, chi-square with 1 df;
  * Dunnett, each comparison with its own variance (no sphericity): Mean Diff. = difference of the column
    means; SE = sqrt(s2 / 2 * (1/n1 + 1/n2)), s2 = sum((row difference - Mean Diff.)^2) / DF over the rows
    where both values exist;
    DF = number of such rows - 1; q = Mean Diff. / SE; adjusted P and 95% CI from Dunnett's distribution
    (correlation sqrt(ni nj / ((ni + n0)(nj + n0))), that comparison's DF).

Scientific caution (written in the outputs): matching rows pairs cells that have nothing to do with each
other (row 1 of Control and row 1 of Glutamine are not the same cell), so the results depend on the order of
the cells in the table, and cells are not independent biological replicates. Tomadi keeps the cells in the
order of the images and of the cells in each image. This is the analysis of the lab file, reproduced on
purpose; the experiment-level tests of Tomadi stay in the comparison workbook.
"""
import math

import numpy as np
from scipy import optimize, stats

ALPHA = .05
_x, _w = np.polynomial.legendre.leggauss(160)
_ZGRID = (9 * _x, 9 * _w)                     # z in [-9, 9]
_SGRID = ((_x + 1) / 2, _w / 2)                # [0, 1], scaled in _dunnett_cdf


def p_text(p):
    """Prism 8 P value text."""
    if p is None or not math.isfinite(p):
        return ''
    if p < 1e-4:
        return '<0.0001'
    if p > .9999:
        return '>0.9999'
    return f'{p:.4f}' if p < .1 else f'{p:.4f}'


def summary(p):
    """GraphPad summary: ns, *, **, ***, ****."""
    if p is None or not math.isfinite(p):
        return ''
    return '****' if p < 1e-4 else '***' if p < 1e-3 else '**' if p < .01 else '*' if p < .05 else 'ns'


def g4(x):
    """Prism's 4 significant digits (14.70, 0.6329, 0.08384, 119.6, 0.000)."""
    if x is None or not math.isfinite(x):
        return ''
    if x == 0:
        return '0.000'
    s = f'{x:.4g}'
    if 'e' in s:
        return f'{x:.3e}'
    digits = len(s.replace('-', '').replace('.', '').lstrip('0'))
    if '.' not in s and digits < 4:
        s += '.' + '0' * (4 - digits)
    elif '.' in s and digits < 4:
        s += '0' * (4 - digits)
    return s


def matrix(columns):
    """{name: values} -> (names, Y rows x columns with NaN where there is no value)."""
    names = list(columns)
    n = max((len(v) for v in columns.values()), default=0)
    y = np.full((n, len(names)), np.nan)
    for j, c in enumerate(names):
        v = np.array([np.nan if x is None else float(x) for x in columns[c]], float)
        y[:len(v), j] = v
    return names, y


def describe(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    n = len(v)
    if not n:
        return dict(n=0)
    sd = float(v.std(ddof=1)) if n > 1 else float('nan')
    sem = sd / math.sqrt(n) if n > 1 else float('nan')
    t = stats.t.ppf(.975, n - 1) if n > 1 else float('nan')
    q1, med, q3 = np.percentile(v, [25, 50, 75], method='weibull') if n > 1 else (v[0], v[0], v[0])
    return dict(n=n, min=float(v.min()), q1=float(q1), median=float(med), q3=float(q3), max=float(v.max()),
                mean=float(v.mean()), sd=sd, sem=sem, ci_low=float(v.mean() - t * sem), ci_high=float(v.mean() + t * sem))


def gg_epsilon(y):
    """Geisser-Greenhouse epsilon of the covariance matrix (pairwise complete rows)."""
    k = y.shape[1]
    s = np.empty((k, k))
    for i in range(k):
        for j in range(k):
            m = np.isfinite(y[:, i]) & np.isfinite(y[:, j])
            s[i, j] = np.cov(y[m, i], y[m, j])[0, 1] if m.sum() > 1 else 0.
    c = np.eye(k) - 1 / k
    sc = c @ s @ c
    den = (k - 1) * np.sum(sc * sc)
    return float(np.trace(sc) ** 2 / den) if den > 0 else 1.


def _reml(y, with_subject):
    """REML fit of value = column mean + row effect + residual. Returns (loglik, beta, cov_beta, var_row, var_res)."""
    rows = [(np.flatnonzero(np.isfinite(r)), r[np.isfinite(r)]) for r in y]
    rows = [(j, v) for j, v in rows if len(j)]
    k = y.shape[1]
    nobs = sum(len(j) for j, _ in rows)

    def fit(log_ratio):
        lam = math.exp(log_ratio) if with_subject else 0.
        a = np.zeros((k, k))
        b = np.zeros(k)
        logdet = 0.
        for j, v in rows:
            m = len(j)
            w = lam / (1 + m * lam)                       # V/s2 = I + lam J  ->  inverse = I - w J
            x = np.zeros((m, k))
            x[np.arange(m), j] = 1
            xs = x.sum(0)
            a += x.T @ x - w * np.outer(xs, xs)
            b += x.T @ v - w * xs * v.sum()
            logdet += math.log(1 + m * lam)
        beta = np.linalg.solve(a, b)
        q = 0.
        for j, v in rows:
            r = v - beta[j]
            m = len(j)
            q += r @ r - lam / (1 + m * lam) * r.sum() ** 2
        p = k
        s2 = q / (nobs - p)
        ll = -.5 * ((nobs - p) * math.log(2 * math.pi * s2) + logdet + np.linalg.slogdet(a)[1] + (nobs - p))
        return ll, beta, s2 * np.linalg.inv(a), lam * s2, s2

    if not with_subject:
        return fit(0.)
    res = optimize.minimize_scalar(lambda t: -fit(t)[0], bounds=(-25, 10), method='bounded', options={'xatol': 1e-10})
    return fit(res.x)


def mixed_effects(y):
    """Tabular results of Prism's mixed-effects analysis (dict)."""
    n_rows = int(np.isfinite(y).any(1).sum())
    k = y.shape[1]
    nobs = int(np.isfinite(y).sum())
    null = _reml(y, False)
    full = _reml(y, True)
    var_row = full[3]
    zero = var_row <= 1e-10 * max(full[4], 1e-300)
    ll, beta, cov, var_row, var_res = null if zero else full
    if zero:
        var_row = 0.
    chi2 = max(0., 2 * (full[0] - null[0]))
    l = np.hstack([np.ones((k - 1, 1)), -np.eye(k - 1)])  # first column against each other one: treatment effect
    lb = l @ beta
    f = float(lb @ np.linalg.solve(l @ cov @ l.T, lb) / (k - 1))
    eps = gg_epsilon(y)
    df_res = nobs - k if zero else nobs - n_rows - k + 1
    dfn, dfd = (k - 1) * eps, df_res * eps
    p = float(stats.f.sf(f, dfn, dfd))
    p_match = float(stats.chi2.sf(chi2, 1))
    return dict(F=f, DFn=dfn, DFd=dfd, epsilon=eps, P=p, var_row=var_row, var_res=var_res, chi2=chi2, P_match=p_match,
                zero_row_effect=zero, treatments=k, subjects=n_rows, missing=n_rows * k - nobs, nobs=nobs)


def _dunnett_cdf(c, lams, df):
    """P(max |T_i| <= c) for Dunnett's distribution with correlation lam_i lam_j (df degrees of freedom)."""
    lams = np.asarray(lams, float)[:, None, None]
    den = np.sqrt(1 - lams ** 2)
    z, wz = _ZGRID
    if math.isfinite(df):
        # s = chi(df) / sqrt(df): Gauss-Legendre nodes on its (narrow) support
        lo, hi = max(1e-6, 1 - 10 / math.sqrt(2 * df)), 1 + 12 / math.sqrt(2 * df)
        x, w = _SGRID
        s = lo + (hi - lo) * x
        logd = math.log(2) + (df / 2) * math.log(df / 2) - math.lgamma(df / 2) + (df - 1) * np.log(s) - df * s * s / 2
        ws = w * (hi - lo) * np.exp(logd)
    else:
        s, ws = np.array([1.]), np.array([1.])
    zz, ss = z[None, :, None], s[None, None, :]
    inner = np.prod(stats.norm.cdf((lams * zz + c * ss) / den) - stats.norm.cdf((lams * zz - c * ss) / den), axis=0)
    return float(np.einsum('i,j,ij->', wz * stats.norm.pdf(z), ws, inner))


def dunnett(y, control=0):
    """Dunnett against column `control`, one variance per comparison (Prism, no sphericity)."""
    k = y.shape[1]
    counts = np.isfinite(y).sum(0)
    others = [j for j in range(k) if j != control]
    n0 = counts[control]
    lams = [math.sqrt(counts[j] / (counts[j] + n0)) for j in others]
    out = []
    for j in others:
        a, b = y[:, control], y[:, j]
        m1, m2 = np.nanmean(a), np.nanmean(b)
        both = np.isfinite(a) & np.isfinite(b)
        d = a[both] - b[both]
        df = int(both.sum()) - 1
        diff = m1 - m2
        # spread of the row differences around the difference of the column means (not around their own mean)
        s2 = float(((d - diff) ** 2).sum() / df) if df > 0 else float('nan')
        se = math.sqrt(s2 / 2 * (1 / counts[control] + 1 / counts[j])) if df > 0 else float('nan')
        q = diff / se if se > 0 else float('nan')
        if math.isfinite(q):
            p = max(0., min(1., 1 - _dunnett_cdf(abs(q), lams, df)))
            crit = optimize.brentq(lambda c: _dunnett_cdf(c, lams, df) - (1 - ALPHA), .5, 10, xtol=1e-9)
        else:
            p, crit = float('nan'), float('nan')
        out.append(dict(column=j, mean1=float(m1), mean2=float(m2), diff=float(diff), se=se, n1=int(counts[control]),
                        n2=int(counts[j]), q=q, df=df, P=p, low=diff - crit * se, high=diff + crit * se))
    return out


def analyse(columns, title):
    """Everything Prism shows for one data table: {'tabular','comparisons','descriptive','names','title'}."""
    names, y = matrix(columns)
    ctrl = next((i for i, c in enumerate(names) if c.casefold() == 'control'), 0)
    order = [ctrl] + [i for i in range(len(names)) if i != ctrl]
    names = [names[i] for i in order]
    y = y[:, order]
    res = dict(title=title, names=names, descriptive=[describe(y[:, j]) for j in range(len(names))])
    usable = [j for j in range(len(names)) if np.isfinite(y[:, j]).sum() > 1]
    if len(names) < 2 or 0 not in usable or len(usable) < 2:
        res['problem'] = 'Not enough values: at least Control and one other condition with 2 values each are needed.'
        return res
    keep = usable
    names = [names[j] for j in keep]
    y = y[:, keep]
    res['names'] = names
    res['descriptive'] = [describe(y[:, j]) for j in range(len(names))]
    finite = y[np.isfinite(y)]
    if finite.size and np.all(finite == finite[0]):
        res['problem'] = 'Not testable: every value is identical (no variation).'
        return res
    try:
        with np.errstate(all='ignore'):
            res['tabular'] = mixed_effects(y)
            res['comparisons'] = dunnett(y, 0)
    except (ValueError, ZeroDivisionError, np.linalg.LinAlgError) as e:   # degenerate data: say so, never crash the run
        res.pop('tabular', None); res.pop('comparisons', None)
        res['problem'] = f'Not testable: the model cannot be fitted on these values ({e}).'
    return res


def stars_vs_control(res):
    """[(control, other, P)] for the brackets of the graphs (same order as the columns)."""
    if 'comparisons' not in res:
        return []
    c0 = res['names'][0]
    return [(c0, res['names'][r['column']], r['P']) for r in res['comparisons']
            if r['P'] is not None and math.isfinite(r['P'])]          # untestable: no bracket, never 'ns'


def result_lines(res):
    """The Results sheets of Prism, as (section, [(row title, [values...])]) with Prism's texts and number formats."""
    t, comp, names = res.get('tabular'), res.get('comparisons', []), res['names']
    if t is None:
        return [('Mixed-effects analysis of ' + res['title'], [(res.get('problem', ''), [])])]
    yes = lambda p: '' if p is None or not math.isfinite(p) else 'Yes' if p < ALPHA else 'No'   # untestable: blank, never 'No'
    tab = [('Table Analyzed', [res['title']]),
           ('', []),
           ('Mixed-effects model (REML)', ['Matching: Across row']),
           (' Assume sphericity?', ['No']),
           (' Alpha', ['0.05']),
           ('', []),
           ('Fixed effect (type III)', ['P value', 'P value summary', 'Statistically significant (P < 0.05)?', 'F (DFn, DFd)', "Geisser-Greenhouse's epsilon"]),
           (' Treatment (between columns)', [p_text(t['P']), summary(t['P']), yes(t['P']),
                                            f"F ({g4(t['DFn'])}, {g4(t['DFd'])}) = {g4(t['F'])}", g4(t['epsilon'])]),
           ('', []),
           ('Random effects', ['SD', 'Variance']),
           (' Individual (between rows)', [g4(math.sqrt(t['var_row'])), g4(t['var_row'])]),
           (' Residual', [g4(math.sqrt(t['var_res'])), g4(t['var_res'])]),
           ('', []),
           ('Was the matching effective?', []),
           (' Chi-square, df', [f"{g4(t['chi2'])}, 1"]),
           (' P value', [p_text(t['P_match'])]),
           (' P value summary', [summary(t['P_match'])]),
           (' Is there significant matching (P < 0.05)?', [yes(t['P_match'])]),
           ('', []),
           ('Data summary', []),
           (' Number of treatments (columns)', [str(t['treatments'])]),
           (' Number of subjects (rows)', [str(t['subjects'])]),
           (' Number of missing values', [str(t['missing'])])]
    if t['zero_row_effect']:
        tab.append(('Random effect with zero SD was excluded from the model.', []))
    mc = [('Number of families', ['1']),
          ('Number of comparisons per family', [str(len(comp))]),
          ('Alpha', ['0.05']),
          ('', []),
          ("Dunnett's multiple comparisons test", ['Mean Diff.', '95.00% CI of diff.', 'Significant?', 'Summary', 'Adjusted P Value'])]
    for r in comp:
        mc.append((f'  {names[0]} vs. {names[r["column"]]}', [g4(r['diff']), f"{g4(r['low'])} to {g4(r['high'])}",
                                                              yes(r['P']), summary(r['P']), p_text(r['P'])]))
    mc += [('', []), ('Test details', ['Mean 1', 'Mean 2', 'Mean Diff.', 'SE of diff.', 'N1', 'N2', 'q', 'DF'])]
    for r in comp:
        mc.append((f'  {names[0]} vs. {names[r["column"]]}', [g4(r['mean1']), g4(r['mean2']), g4(r['diff']), g4(r['se']),
                                                              str(r['n1']), str(r['n2']), g4(r['q']), str(r['df'])]))
    labels = [('Number of values', 'n', str), ('Number of missing values', None, None), ('Minimum', 'min', g4), ('25% Percentile', 'q1', g4),
              ('Median', 'median', g4), ('75% Percentile', 'q3', g4), ('Maximum', 'max', g4), ('Mean', 'mean', g4),
              ('Std. Deviation', 'sd', g4), ('Std. Error of Mean', 'sem', g4), ('Lower 95% CI', 'ci_low', g4), ('Upper 95% CI', 'ci_high', g4)]
    rows = max(d.get('n', 0) for d in res['descriptive'])
    ds = [('', names)]
    for label, key, fmt in labels:
        if key is None:
            ds.append((label, [str(rows - d.get('n', 0)) for d in res['descriptive']]))
        else:
            ds.append((label, [fmt(d[key]) if key in d else '' for d in res['descriptive']]))
    return [('Mixed-effects analysis of ' + res['title'] + ': Tabular results', tab),
            ('Mixed-effects analysis of ' + res['title'] + ': Multiple comparisons', mc),
            ('Mixed-effects analysis of ' + res['title'] + ': Descriptive statistics', ds)]
