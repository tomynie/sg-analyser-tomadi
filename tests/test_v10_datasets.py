"""V10 dataset handling: condition recognition (typos, ambiguous codes, conflicts, unknown names block the run),
several folders at once, choice of output files, display preferences."""
import json
import shutil
from pathlib import Path

import pytest

import sg_conditions as sc
import sg_display
import sg_manifest
import sg_outputs
import sg_v4
import sg_winpick
from conftest import ROOT

EXAMPLE = ROOT / 'EXAMPLE'


@pytest.mark.parametrize('rel, condition, status', [
    ('Alanine/ALA_1.1_001.tif', 'Alanine', 'exact'),                     # EXAMPLE layout: unchanged
    ('Pro 1.1_MERGED_MAX_12.2.2026 Heat Shock.tif', 'Proline', 'exact'),  # real lab file names
    ('Ctrl 1.1_MERGED_MAX.tif', 'Control', 'exact'),
    ('Contrôle/a_1.tif', 'Control', 'exact'),                             # accents ignored
    ('x/Alanin/a_1.tif', 'Alanine', 'typo'),
    ('Contrl 2.1_MERGED.tif', 'Control', 'typo'),
    ('Glycinne/z.tif', 'Glycine', 'typo'),
    ('Gla 1.tif', 'Gla', 'unknown'),                                      # 3-letter codes are never guessed
    ('Glu 1.1.tif', 'Glu', 'ambiguous'),                                  # Glutamine or Glutamate
    ('Glutamine/Glu 1.tif', 'Glutamine', 'exact'),                        # the folder settles it
    ('Alanine/GLY_1.tif', 'Alanine', 'conflict'),
    ('X12_1.1_004.tif', 'X12', 'unknown'),
])
def test_condition_recognition(rel, condition, status):
    d = sc.detect(rel)
    assert (d.condition, d.status) == (condition, status), d


def test_folder_name_is_never_split_into_words():
    # this lab's folder holds Pro and Ctrl images: the folder must not label the Ctrl images as Proline
    assert sc.detect('12.2.2026 Pro Heat Shock/Ctrl 1.1_MERGED_MAX.tif').condition == 'Control'


def test_lab_spellings_are_remembered_and_win():
    assert sc.detect('Glu 1.tif', {'glu': 'Glutamine'}) == sc.Detection('Glutamine', 'exact', 'Glu')
    assert sc.rememberable('Glu') and sc.rememberable('Alanin')
    assert not sc.rememberable('X12') and not sc.rememberable('A') and not sc.rememberable('ab_c')


def test_only_conflict_ambiguous_and_unknown_block():
    det = {k: sc.detect(k) for k in ('Alanine/a.tif', 'Alanin/b.tif', 'Glu/c.tif', 'X12_d.tif')}
    assert sc.blocking(det) == ['Glu/c.tif', 'X12_d.tif']


def dataset(tmp_path, layout):
    """Copies of EXAMPLE image/mask pairs under the given relative names."""
    src = sorted(EXAMPLE.rglob('*_seg.npy'))
    for i, rel in enumerate(layout):
        mask = src[i % len(src)]
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(mask.with_name(mask.name[:-8] + '.tif'), target.with_name(target.name + '.tif'))
        shutil.copy(mask, target.with_name(target.name + '_seg.npy'))
    return tmp_path


def test_conditions_csv_wins_and_example_is_unchanged(tmp_path):
    pp, _ = sg_v4.scan(EXAMPLE)
    assert set(sg_v4.get_meta(EXAMPLE, pp, custom={}).values()) == {('Alanine', '')}
    data = dataset(tmp_path, ['Glu/GLU_1.1_001'])
    (data / 'conditions.csv').write_text('Image,Condition,Replicate\nGlu/GLU_1.1_001.tif,Glutamine,E1\n', encoding='utf-8')
    pp, _ = sg_v4.scan(data)
    det = sg_v4.detect_conditions(data, pp, custom={})
    assert det['Glu/GLU_1.1_001.tif'].status == 'csv' and not sc.blocking(det)
    assert sg_v4.get_meta(data, pp, custom={}) == {'Glu/GLU_1.1_001.tif': ('Glutamine', 'E1')}


def test_cli_refuses_unrecognised_conditions_unless_allowed(tmp_path, monkeypatch):
    import sg_cli
    monkeypatch.setattr(sg_v4, 'condition_aliases', lambda: {})
    data = dataset(tmp_path / 'in', ['Alanine/ALA_1.1_001', 'Glu/GLU_1.1_002'])
    base = ['run', '--input', str(data), '--output', str(tmp_path / 'out'), '--trusted-cellpose',
            '--engine', 'Local multiscale', '--prominence', '3', '--dry-run']
    lines = []
    assert sg_cli.main(base, lines.append) == 2
    assert any('Glu' in x and 'Glutamate' in x for x in lines)
    assert sg_cli.main(base + ['--allow-unrecognised-conditions'], lines.append) == 0
    lines.clear()
    assert sg_cli.main(base + ['--only', 'Alanine'], lines.append) == 0      # the Glu folder is not read
    assert any('1 image(s): Alanine: 1' in x for x in lines), lines


def test_several_folders_read_only_the_chosen_ones(tmp_path):
    data = dataset(tmp_path, ['Alanine/ALA_1.1_001', 'Glycine/GLY_1.1_002', 'Proline/PRO_1.1_003'])
    base = sg_winpick.common_root([data / 'Alanine', data / 'Proline'])
    assert base == data.resolve()
    pp, log = sg_v4.scan(base, [data / 'Alanine', data / 'Proline'])
    assert [p.signal.relative_to(base).as_posix() for p in pp] == ['Alanine/ALA_1.1_001.tif', 'Proline/PRO_1.1_003.tif']
    assert not any('Glycine' in x for x in log)
    for bad in ([data / 'Alanine', data / 'Alanine'], [data, data / 'Alanine']):
        with pytest.raises(ValueError):
            sg_winpick.common_root(bad)


def test_output_choice_removes_only_unticked_files(tmp_path):
    pp, log = sg_v4.scan(EXAMPLE)
    s = sg_v4.Settings(prominence=3, engine='Local multiscale')
    meta = sg_v4.get_meta(EXAMPLE, pp, custom={})
    sg_v4.batch(EXAMPLE, pp, tmp_path / 'all', s, meta, log, runid='R1')
    sg_v4.batch(EXAMPLE, pp, tmp_path / 'some', s, meta, log, runid='R1', outputs=['prism_pzfx', 'graphs_svg'])
    files = lambda d: {p.relative_to(d).as_posix() for p in d.rglob('*') if p.is_file()}
    every, some = files(tmp_path / 'all'), files(tmp_path / 'some')
    assert some == {f for f in every if f.startswith('Technical_data/') or f.endswith(('.pzfx', '.svg')) or f.startswith('Prism/Prism_Results_') or f == 'manifest.json'}
    assert not any(f.startswith('Control_images/') for f in some)
    assert sg_manifest.verify(tmp_path / 'some') == []               # the manifest lists exactly what is there
    m_all = json.loads((tmp_path / 'all' / 'manifest.json').read_text(encoding='utf-8'))['settings']
    m_some = json.loads((tmp_path / 'some' / 'manifest.json').read_text(encoding='utf-8'))['settings']
    assert 'Outputs written' not in m_all                         # default run: settings as before
    assert m_some['Outputs written'].startswith('Prism file (.pzfx); Figures SVG') and m_some['Control images'] == 'Not written'
    a = json.loads(next((tmp_path / 'all' / 'Technical_data').glob('Experiment_data_*.json')).read_text(encoding='utf-8'))
    b = json.loads(next((tmp_path / 'some' / 'Technical_data').glob('Experiment_data_*.json')).read_text(encoding='utf-8'))
    assert a['cells'] == b['cells']                                 # same numbers whatever is ticked


def test_output_names_are_validated():
    assert sg_outputs.parse('all') == sg_outputs.ALL
    assert sg_outputs.parse('graphs_svg, prism_pzfx') == ('prism_pzfx', 'graphs_svg')
    with pytest.raises(ValueError):
        sg_outputs.parse('prism, excel')


def test_display_preferences_are_cleaned():
    assert sg_display.clean(None) == sg_display.DEFAULT
    p = sg_display.clean({'info': ['cells', 'bogus'], 'legend': 'yes', 'views': []})
    assert p['info'] == ['cells'] and p['legend'] is True and p['views'] == ['Original']
    parts = {'cells': '3 cells', 'calibration': '0.1 µm/pixel', 'watershed': 'Watershed: 2'}
    assert sg_display.info_text(parts, {'info': ['cells', 'calibration']}) == '3 cells | 0.1 µm/pixel'


def test_copy_condition_workbook_into_each_condition_folder(tmp_path):
    """V10.3 option: a copy of each condition workbook goes next to that condition's images; the results folder
    is unchanged (manifest still valid); a mixed folder gets nothing; nothing is ever replaced."""
    data = dataset(tmp_path / 'data', ['Control/CTRL_1.1_001', 'Glycine/GLY_1.1_002', 'Mixed/PRO_1.1_003', 'Mixed/CTRL_1.2_004'])
    pp, log = sg_v4.scan(data)
    meta = sg_v4.get_meta(data, pp, custom={})
    meta = {k: (('Proline' if 'PRO' in k else 'Control' if 'CTRL' in k else 'Glycine'), '') for k in meta}
    out = tmp_path / 'run'
    sg_v4.batch(data, pp, out, sg_v4.Settings(prominence=3, engine='Local multiscale'), meta, log, runid='R1', method='Heat Shock')
    copied, notes = sg_outputs.copy_to_condition_folders(out, data, pp, meta, 'Heat Shock', 'R1')
    assert sorted(p.relative_to(data).as_posix() for p in copied) == [
        'Control/Heat_Shock_Control_R1.xlsx', 'Glycine/Heat_Shock_Glycine_R1.xlsx']
    assert all((out / p.name).read_bytes() == p.read_bytes() for p in copied)
    assert any('Mixed' in n and 'several conditions' in n for n in notes)
    assert sg_manifest.verify(out) == []
    again, notes = sg_outputs.copy_to_condition_folders(out, data, pp, meta, 'Heat Shock', 'R1')
    assert again == [] and sum('not replaced' in n for n in notes) == 2
