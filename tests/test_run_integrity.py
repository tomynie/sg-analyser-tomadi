"""P0.4 / R4: a run folder without the _INCOMPLETE suffix always has a complete
manifest.json; any failure leaves the suffix and an INCOMPLETE.txt."""
import json
import shutil
import pytest
import sg_v4
import sg_manifest
from conftest import ROOT

SRC = ROOT / 'EXAMPLE' / 'Alanine'


@pytest.fixture
def data(tmp_path):
    d = tmp_path / 'input' / 'Alanine'
    d.mkdir(parents=True)
    for stem in ('ALA_1.1_001', 'ALA_1.1_002'):
        shutil.copy(SRC / f'{stem}.tif', d)
        shutil.copy(SRC / f'{stem}_seg.npy', d)
    return d.parent


def run(folder, out, **kw):
    pp, log = sg_v4.scan(folder)
    return sg_v4.batch(folder, pp, out, sg_v4.Settings(prominence=3, threshold=45), sg_v4.get_meta(folder, pp), log,
                       runid='20000101_000000_000000_test', **kw)


def test_successful_run_has_verified_manifest(data, tmp_path):
    out = tmp_path / 'SG_V7_run'
    cells, granules, failed = run(data, out)
    assert out.is_dir() and not (tmp_path / 'SG_V7_run_INCOMPLETE').exists()
    assert not (out / 'INCOMPLETE.txt').exists()
    assert sg_manifest.verify(out) == []
    m = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
    assert m['status'] == 'complete' and m['run_id'] == '20000101_000000_000000_test'
    assert m['counts'] == {'images': 2, 'analysed': 2, 'failed': 0, 'cells': cells, 'granules': granules}
    for i in m['inputs']:
        assert i['status'] == 'analysed' and i['error'] is None
        assert i['signal']['sha256'] == sg_manifest.sha256(data / i['signal']['path'])
        assert i['mask']['sha256'] == sg_manifest.sha256(data / i['mask']['path'])
    paths = {o['path'] for o in m['outputs']}
    assert any(p.endswith('.xlsx') for p in paths) and any(p.startswith('Technical_data/Experiment_data_') for p in paths)
    assert m['environment']['packages']['numpy'] and m['settings']['Run ID'] == m['run_id']
    commit = m['application']['git_commit']
    assert commit is None or len(commit) == 40


@pytest.mark.parametrize('module,attr', [('sg_report', 'report'), ('sg_results_v5', 'export_all'), ('sg_prism', 'export'),
                                         ('exp', 'archive'), ('sg_manifest', 'write')])
def test_failure_at_any_export_step_leaves_incomplete_folder(data, tmp_path, monkeypatch, module, attr):
    def boom(*a, **k):
        raise RuntimeError(f'simulated failure in {module}.{attr}')
    monkeypatch.setattr(getattr(sg_v4, module), attr, boom)
    out = tmp_path / 'SG_V7_run'
    with pytest.raises(RuntimeError, match='simulated failure') as e:
        run(data, out)
    work = tmp_path / 'SG_V7_run_INCOMPLETE'
    assert not out.exists()
    assert 'did NOT finish' in (work / 'INCOMPLETE.txt').read_text(encoding='utf-8')
    assert any('INCOMPLETE' in n for n in getattr(e.value, '__notes__', []))
    assert sg_manifest.verify(work) != []


def test_no_analysable_image_is_incomplete(data, tmp_path):
    for f in data.rglob('*_seg.npy'):
        f.write_bytes(b'garbage')
    with pytest.raises(ValueError, match='No cells analyzed'):
        run(data, tmp_path / 'SG_V7_run')
    assert not (tmp_path / 'SG_V7_run').exists() and (tmp_path / 'SG_V7_run_INCOMPLETE' / 'INCOMPLETE.txt').exists()


def test_failed_image_is_recorded_in_manifest(data, tmp_path):
    (data / 'Alanine' / 'ALA_1.1_002_seg.npy').write_bytes(b'garbage')
    out = tmp_path / 'SG_V7_run'
    assert run(data, out)[2] == 1
    m = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
    bad = next(i for i in m['inputs'] if i['image'] == 'Alanine/ALA_1.1_002.tif')
    assert bad['status'] == 'failed' and 'UnsafeMaskFile' in bad['error']
    assert m['counts']['failed'] == 1 and m['counts']['analysed'] == 1


def test_verify_detects_modified_missing_and_extra_files(data, tmp_path):
    out = tmp_path / 'SG_V7_run'
    run(data, out)
    xlsx = next(out.glob('*.xlsx'))
    xlsx.write_bytes(xlsx.read_bytes() + b'x')
    png = next((out / 'Control_images').glob('*.png'))
    png.unlink()
    (out / 'notes.txt').write_text('added later')
    problems = sg_manifest.verify(out)
    assert f'modified: {xlsx.name}' in problems
    assert f'missing: Control_images/{png.name}' in problems
    assert 'not part of the run: notes.txt' in problems
    (out / 'manifest.json').unlink()
    assert sg_manifest.verify(out) == ['manifest.json missing']


def test_existing_output_folder_is_never_overwritten(data, tmp_path):
    for name in ('SG_V7_run', 'SG_V7_run_INCOMPLETE'):
        d = tmp_path / name
        d.mkdir()
        (d / 'keep.txt').write_text('previous run')
        with pytest.raises(FileExistsError):
            run(data, tmp_path / 'SG_V7_run')
        assert [f.name for f in d.iterdir()] == ['keep.txt']
        shutil.rmtree(d)
