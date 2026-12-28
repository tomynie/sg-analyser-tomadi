"""V8: EXPERIMENTAL half-max area as an opt-in extra output (Settings.half_max, docs/HALF_MAX_DEFINITION.md).
Off by default; when on, it adds a workbook and control images and changes nothing else."""
import json
import pytest
from conftest import EXAMPLE
import sg_v4
import sg_preset
import sg_halfmax
from test_cli import cli, contents


def test_off_by_default_and_not_part_of_the_corrections_signature():
    assert sg_v4.Settings().half_max is False
    assert sg_v4.signature(sg_v4.Settings(half_max=True)) == sg_v4.signature(sg_v4.Settings())   # corrections stay valid


def test_v7_era_preset_runs_without_half_max(tmp_path):
    d = sg_preset.dump(sg_v4.Settings(engine='Fiji native', prominence=30), 'Not specified', 'Essential', False)
    d['schema'] = 'TomadiPreset/1'; d['settings'].pop('half_max')
    f = tmp_path / 'old.json'; f.write_text(json.dumps(d), encoding='utf-8')
    assert sg_preset.load(f)[0] == sg_v4.Settings(engine='Fiji native', prominence=30, half_max=False)
    d['settings']['half_max'] = True                                       # did not exist in /1: refused
    f.write_text(json.dumps(d), encoding='utf-8')
    with pytest.raises(sg_preset.PresetError, match='did not exist'):
        sg_preset.load(f)


def test_new_preset_needs_half_max(tmp_path):
    d = sg_preset.dump(sg_v4.Settings(), 'Not specified', 'Essential', False); d['settings'].pop('half_max')
    f = tmp_path / 'p.json'; f.write_text(json.dumps(d), encoding='utf-8')
    with pytest.raises(sg_preset.PresetError, match='Missing setting'):
        sg_preset.load(f)


def test_cli_option(tmp_path):
    for flag, expect in (('--half-max', True), ('--no-half-max', False)):
        code, text = cli('preset', tmp_path / 'p.json', '--engine', 'Fiji native', flag)
        assert code == 0, text
        assert sg_preset.load(tmp_path / 'p.json')[0].half_max is expect


KEY = 'Half-max area (EXPERIMENTAL)'


def as_rows(book):
    """{sheet: [row, ...]} with each row a tuple of (column, cell properties), in row order."""
    import re
    out = {}
    for sheet, cells in book.items():
        rows = {}
        for ref, props in cells.items():
            col, row = re.fullmatch(r'([A-Z]+)(\d+)', ref).groups()
            rows.setdefault(int(row), []).append((col, tuple(sorted(props.items()))))
        out[sheet] = [tuple(sorted(rows[r])) for r in sorted(rows)]
    return out


@pytest.mark.slow
def test_half_max_only_adds_its_own_outputs(tmp_path):
    """Same run with and without the option: identical except the half-max workbook, its control images and
    one settings row saying the option was on (that row moves the rows below it, hence the row-wise check)."""
    pp, log = sg_v4.scan(EXAMPLE); meta = sg_v4.get_meta(EXAMPLE, pp)
    s = sg_v4.Settings(engine='Legacy Python', prominence=30, threshold=45, split=True)
    off, on = tmp_path / 'off', tmp_path / 'on'
    sg_v4.batch(EXAMPLE, pp, off, s, meta, log)
    sg_v4.batch(EXAMPLE, pp, on, sg_v4.Settings(**{**s.__dict__, 'half_max': True}), meta, log)
    a, b = contents(off, off), contents(on, on)
    added = set(b['files']) - set(a['files'])
    assert set(a['files']) <= set(b['files'])
    assert added == {sg_halfmax.WORKBOOK} | {f for f in added if f.startswith('Control_images/') and f.endswith('_Half-max_EXPERIMENTAL.png')}
    assert len(added) == 1 + len(pp)
    assert b['manifest']['settings'].pop(KEY).endswith(sg_halfmax.WORKBOOK) and KEY not in a['manifest']['settings']
    assert a['manifest'] == b['manifest']
    marked = 0
    for name in set(a) - {'files', 'manifest'}:
        if not isinstance(a[name], dict):
            assert a[name] == b[name], name
            continue
        ra, rb = as_rows(a[name]), as_rows(b[name])
        for sheet in set(ra) | set(rb):
            keep = [r for r in rb[sheet] if not any(KEY in str(props) for _, props in r)]
            marked += len(rb[sheet]) - len(keep)
            assert ra[sheet] == keep, (name, sheet)
    assert marked >= 1                                                      # the run says the option was on
    book = as_rows(b[sg_halfmax.WORKBOOK])
    statuses = {dict(props).get('v') for row in book['Granules'][1:] for col, props in row if col == 'I'}
    assert {sg_halfmax.FULL, sg_halfmax.LIMITED} <= statuses
    assert len(book['Images']) == 1 + len(pp)


# --- Half-max as a selectable separation / size method (results[3]) -------------------------------------------

def _example(method, split=True):
    p = sg_v4.scan(EXAMPLE)[0][0]
    s = sg_v4.Settings(engine='Legacy Python', prominence=30, threshold=45, split=split, split_method=method)
    a, m, sx, sy = sg_v4.load(p, s)
    return s, sg_v4.compute(a, m, sx, sy, s, p.signal.name)


def test_half_max_method_only_computed_when_selected():
    assert len(_example('Watershed')[1]['results']) == 3               # other methods: nothing added, nothing slower
    s, d = _example(sg_v4.HALF_MAX)
    assert len(d['results']) == 4 and sg_v4.selected_result(s) == 3
    assert sg_v4.selected_result(sg_v4.Settings(split=False, split_method=sg_v4.HALF_MAX)) == 0   # box unticked: Conservative


def test_half_max_method_counts_the_same_granules_and_only_changes_sizes():
    _, w = _example('Watershed'); _, h = _example(sg_v4.HALF_MAX)
    gw, gh = w['results'][1][1], h['results'][3][1]
    assert [g[:5] for g in gw] == [g[:5] for g in gh]                  # same granules, cells, positions, intensities
    assert [r[:5] for r in w['results'][1][0]] == [r[:5] for r in h['results'][3][0]]   # same counts per cell
    statuses = {g[6] for g in gh}
    assert sg_halfmax.FULL in statuses and sg_halfmax.LIMITED in statuses
    full = [g[5] for g in gh if g[6] == sg_halfmax.FULL and g[5] is not None]
    assert full and all(a > 0 for a in full)


def test_half_max_method_never_below_the_threshold():
    """Guard of the definition: no half-max pixel is below the raw area threshold."""
    _, h = _example(sg_v4.HALF_MAX)
    assert (h['halfmax'] > 0).any() and not ((h['fg'] == 0) & (h['halfmax'] > 0)).any()


def test_half_max_method_in_presets_and_cli(tmp_path):
    assert sg_v4.HALF_MAX in sg_preset.SPLIT_METHODS
    code, text = cli('preset', tmp_path / 'p.json', '--engine', 'Fiji native', '--split', '--split-method', sg_v4.HALF_MAX)
    assert code == 0, text
    assert sg_preset.load(tmp_path / 'p.json')[0].split_method == sg_v4.HALF_MAX


def test_half_max_method_render():
    _, d = _example(sg_v4.HALF_MAX)
    assert sg_v4.render(d, sg_v4.HALF_MAX).size == (d['a'].shape[1] * 2, d['a'].shape[0] * 2)
    _, w = _example('Watershed')
    sg_v4.render(w, sg_v4.HALF_MAX)                                     # not computed: falls back, no crash
