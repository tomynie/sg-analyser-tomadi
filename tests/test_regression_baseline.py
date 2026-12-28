"""Non-regression against the V7 reference baseline (baseline/*.json, tag v7-reference).

Any change of a coordinate, status, area, cell row, worksheet cell or formula
makes these tests fail and names what changed. A deliberate scientific change
must come with a new, reviewed baseline file, never with an edited test.
"""
import json
import re
import pytest
import sg_v4
from conftest import BASELINE, find_fiji_dir

REF = json.loads((BASELINE / 'v7_example_baseline.json').read_text(encoding='utf-8'))
CONFIGS = {
    'local_multiscale_p3_t45': dict(prominence=3, threshold=45),
    'legacy_python_p30_t45': dict(prominence=30, threshold=45, engine='Legacy Python'),
    'fiji_native_p30_t45': dict(prominence=30, threshold=45, engine='Fiji native'),
}


def diff(a, b, path=''):
    """List of human-readable differences between two JSON-like objects."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f'{path}/{k}: only in ' + ('new' if k in a else 'reference'))
            else:
                out += diff(a[k], b[k], f'{path}/{k}')
        return out
    return [] if a == b else [f'{path}: {b!r} -> {a!r}']


SETTINGS_ADDED_SINCE_V7 = {'half_max': False}           # V8: EXPERIMENTAL extra output, off = V7 behaviour


@pytest.mark.parametrize('name', CONFIGS)
def test_engine_results_identical_to_v7_reference(name):
    import make_baseline
    kw = dict(CONFIGS[name])
    if kw.get('engine') == 'Fiji native':
        fiji = find_fiji_dir()
        if fiji is None:
            pytest.skip('Fiji not available')
        kw['fiji_dir'] = fiji
    got = json.loads(json.dumps(make_baseline.run(sg_v4.Settings(**kw)), sort_keys=True, default=float))
    got['settings'].pop('fiji_dir', None)
    for k, off in SETTINGS_ADDED_SINCE_V7.items():
        assert got['settings'].pop(k) == off                # new options stay off in the reference runs
    changes = diff(got, REF['runs'][name])
    assert not changes, f'{len(changes)} difference(s) vs V7 reference:\n' + '\n'.join(changes[:40])


# Every intended difference between the exports of the current code and V7.
# (regex on the difference path, step, reason). Anything else fails the test,
# and every entry must still match at least one difference (no stale entries).
ALLOWED_EXPORT_CHANGES = [
    (r"/sheets/SG Analysis/formulas/M3[12]: '[^']*_xlfn\.(MIN|MAX)IFS\([^']*' -> '[^']*AGGREGATE\(1[45],6,",
     'P0.2', 'E1: MINIFS/MAXIFS (#NAME? before Excel 2019) replaced by AGGREGATE; cached values unchanged'),
    (r"/sheets/Image summaries/(contents/I\d+: only in new|values/I: only in new|n_cells: 92 -> 105)",
     'P0.7', "E7: new 'Hierarchy levels' column (column I) in Image summaries; other columns unchanged"),
    (r"/sheets/(Image QC/(contents/AB\d+: only in new|values/AB: only in new|n_cells: 135 -> 140)"
     r"|Run details/(contents/AB(5[5-9]|60): only in new|values/AB: only in new|n_cells: 264 -> 269))",
     'P0.6', "new last column 'Manual corrections' in the image QC table (EXAMPLE: None everywhere)"),
    (r"/sheets/(Comparisons|Adjusted comparisons)/", 'P0.8',
     'test tables gain Effect, 95% CI, experiments used, smallest reachable adjusted p and Conclusion; Note moves from H to N '
     '(exact check: test_test_tables_only_gain_columns)'),
    (r"/sheets/(Overview/contents/A1: 'SG ANALYSER TOMADI V7 \| RESULTS OVERVIEW' -> 'SG ANALYSER TOMADI V10 \| RESULTS OVERVIEW'"
     r"|Read me/contents/A1: 'GRAPH PAD PRISM \| TOMADI V7' -> 'GRAPH PAD PRISM \| TOMADI V10'"
     r"|(Run details|Settings)/contents/B\d+: 'Tomadi V7 PROVISIONAL' -> 'Tomadi V10 PROVISIONAL'"
     r"|(Overview|Read me)/values/A: |(Run details|Settings)/values/B: )", 'V8/V9/V10',
     'version label only (banner, Prism read me, Version setting); the column digests follow these cells, every other cell is checked one by one'),
    (r"/sheets/Figures/(contents/A\d+: only in (new|reference)|values/A: )", 'V10.2',
     'figures redrawn like the lab Prism graphs (taller): the section titles of the Figures sheet move down a few rows; '
     'same titles, no number in this sheet'),
    (r"^/\w+/workbooks/Prism/Prism_Results_RUNID\.xlsx: only in new$", 'V10.3',
     'new Prism Results workbook (lab analysis computed by Tomadi + the 2 graphs); every V7 workbook unchanged'),
    (r"^/\w+/files: ", 'P0.4', 'manifest.json added to every run folder (exact file-list check: test_file_list_only_adds_manifest)'),
]
FILES_ADDED_SINCE_V7 = {'manifest.json', 'Prism/Prism_Results_RUNID.xlsx'}   # V10.3: Prism Results workbook


@pytest.fixture(scope='module')
def export_changes(tmp_path_factory):
    import baseline_exports
    ref = json.loads((BASELINE / 'v7_example_exports.json').read_text(encoding='utf-8'))
    got = json.loads(json.dumps(baseline_exports.snapshot(tmp_path_factory.mktemp('exports'), verbose=False),
                                sort_keys=True, ensure_ascii=False))
    return diff(got, ref), got, ref


@pytest.mark.slow
def test_exports_identical_to_v7_except_documented_changes(export_changes):
    export_changes, _, _ = export_changes
    unexpected = [c for c in export_changes if not any(re.search(rx, c) for rx, _, _ in ALLOWED_EXPORT_CHANGES)]
    assert not unexpected, f'{len(unexpected)} undocumented difference(s) vs V7 reference:\n' + '\n'.join(unexpected[:40])


@pytest.mark.slow
def test_documented_export_changes_actually_happen(export_changes):
    export_changes, _, _ = export_changes
    stale = [(step, why) for rx, step, why in ALLOWED_EXPORT_CHANGES if not any(re.search(rx, c) for c in export_changes)]
    assert not stale, f'Documented changes not observed: {stale}'


@pytest.mark.slow
def test_file_list_only_adds_manifest(export_changes):
    """Every V7 output file is still produced, and the only new files are the documented ones."""
    _, got, ref = export_changes
    for config in ref:
        new, old = set(got[config]['files']), set(ref[config]['files'])
        assert old <= new, f'{config}: files no longer produced: {sorted(old - new)}'
        assert new - old == FILES_ADDED_SINCE_V7, f'{config}: unexpected new files: {sorted(new - old - FILES_ADDED_SINCE_V7)}'


@pytest.mark.slow
def test_test_tables_only_gain_columns(export_changes):
    """P0.8: in the inferential-test tables every V7 cell is unchanged, except the Note of test rows,
    which moves from column H to column N (the new columns H-M are inserted before it)."""
    _, got, ref = export_changes
    checked = 0
    for config in ref:
        for book, v in ref[config]['workbooks'].items():
            for sheet in ('Comparisons', 'Adjusted comparisons'):
                if sheet not in v['sheets']:
                    continue
                old, new = v['sheets'][sheet]['contents'], got[config]['workbooks'][book]['sheets'][sheet]['contents']
                test_rows = {int(k[1:]) for k, x in old.items() if k[0] == 'B' and x in ('Test', 'Not tested')}
                for k, x in old.items():
                    col, row = k[0], int(k[1:])
                    if col == 'H' and row in test_rows:
                        assert new.get(f'N{row}') == x, (config, book, sheet, k)
                        assert new.get(k) == ('Effect (B−A)' if x == 'Note' else None), (config, book, sheet, k)
                    else:
                        assert new.get(k) == x, (config, book, sheet, k)
                    checked += 1
    assert checked > 0
