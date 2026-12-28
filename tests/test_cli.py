"""P0.9: command line = interface. Presets are validated strictly; the CLI refuses what the interface would
ask about; a CLI run with the preset saved by the interface gives the same results as the interface batch."""
import json
import shutil
import subprocess
import sys
import numpy as np
import pytest
from conftest import ROOT, EXAMPLE
import sg_v4
import sg_cli
import sg_preset
import sg_corrections as sc

TEXT = ('.csv', '.json', '.txt', '.md', '.pzfx', '.html', '.tsv')


def contents(dest, *volatile_paths):
    """Everything a run folder says, normalized for run ID, timestamps and the output path:
    every workbook cell (value and formula), every text file, and the list of files."""
    import baseline_exports as be

    def n(s):
        for p in volatile_paths:
            for form in (str(p), str(p).replace('\\', '/'), json.dumps(str(p))[1:-1]):
                s = s.replace(form, 'OUT')
        return be.norm(s)
    out = {'files': sorted(n(p.relative_to(dest).as_posix()) for p in dest.rglob('*') if p.is_file())}
    for p in sorted(dest.rglob('*')):
        key = n(p.relative_to(dest).as_posix())
        if p.suffix == '.xlsx':
            out[key] = {sh: {r: {k: n(v) for k, v in e.items()} for r, e in cells.items()} for sh, cells in be.read_xlsx(p).items()}
        elif p.suffix in TEXT and p.name != 'manifest.json':
            out[key] = n(p.read_text(encoding='utf-8', errors='replace'))
    m = json.loads((dest / 'manifest.json').read_text(encoding='utf-8'))
    out['manifest'] = {k: m[k] for k in ('inputs', 'counts')} | {'settings': json.loads(n(json.dumps(m['settings'])))}
    return out


def first_difference(a, b, path=''):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f'{path}/{k}: only in ' + ('first' if k in a else 'second')
            d = first_difference(a[k], b[k], f'{path}/{k}')
            if d:
                return d
        return None
    return None if a == b else f'{path}: {str(a)[:200]!r} != {str(b)[:200]!r}'


def cli(*argv):
    lines = []
    code = sg_cli.main([str(a) for a in argv], out=lines.append)
    return code, '\n'.join(map(str, lines))


# ---------- presets ----------

def test_preset_round_trip(tmp_path):
    s = sg_v4.Settings(engine='Fiji native', prominence=30, pixel_um=0.4815, split=True, split_method='Progressive split',
                       min_circularity=0.6, fiji_dir='C:/Fiji')
    f = tmp_path / 'p.json'
    sg_preset.save(f, s, 'Heat Shock', 'All views', True, {'design': 'Independent', 'id': 'E7', 'name': 'x'})
    got, analysis, experiment = sg_preset.load(f)
    assert got == s
    assert analysis == {'method': 'Heat Shock', 'qc_mode': 'All views', 'independent': True}
    assert experiment == {'design': 'Independent'}                 # the experiment identity never goes into a preset


@pytest.mark.parametrize('change,message', [
    (lambda d: d['settings'].update(foo=1), 'Unknown setting'),
    (lambda d: d['settings'].pop('threshold'), 'Missing setting'),
    (lambda d: d['settings'].update(prominence=True), 'must be int'),
    (lambda d: d['settings'].update(prominence=2.5), 'must be int'),
    (lambda d: d['settings'].update(prominence=0), 'out of range'),
    (lambda d: d['settings'].update(pixel_um=-1), 'Invalid calibration'),
    (lambda d: d['settings'].update(engine='Imaris'), '"engine" must be one of'),
    (lambda d: d['settings'].update(split='yes'), 'must be bool'),
    (lambda d: d['analysis'].update(qc_mode='Some'), '"qc_mode" must be one of'),
    (lambda d: d['analysis'].update(independent='true'), 'true or false'),
    (lambda d: d.update(experiment={'id': 'E1'}), 'Unknown experiment key'),
    (lambda d: d.update(experiment={'test': 'Bayesian'}), 'must be one of'),
    (lambda d: d.update(schema='TomadiPreset/0'), 'not a TomadiPreset/2'),
    (lambda d: d.update(extra=1), 'Unknown preset key'),
])
def test_preset_rejects_anything_doubtful(tmp_path, change, message):
    f = tmp_path / 'p.json'
    d = sg_preset.dump(sg_v4.Settings(), 'Not specified', 'Essential', False)
    change(d)
    f.write_text(json.dumps(d), encoding='utf-8')
    with pytest.raises(sg_preset.PresetError, match=message):
        sg_preset.load(f)


def test_options_override_preset(tmp_path):
    f = tmp_path / 'p.json'
    sg_preset.save(f, sg_v4.Settings(prominence=30, engine='Legacy Python'), 'Heat Shock', 'Essential', True, {'test': 'Parametric'})
    args = sg_cli.parser().parse_args(['run', '--input', 'x', '--output', 'y', '--trusted-cellpose', '--preset', str(f),
                                       '--threshold', '50', '--set', 'min_circularity=0.5', '--no-independent', '--design', 'Independent'])
    s, analysis, experiment = sg_cli.resolve_settings(args, out=lambda *_: None)
    assert (s.prominence, s.threshold, s.min_circularity, s.engine) == (30, 50, 0.5, 'Legacy Python')
    assert analysis == {'method': 'Heat Shock', 'qc_mode': 'Essential', 'independent': False}
    assert experiment == {'test': 'Parametric', 'design': 'Independent'}


def test_preset_command_writes_a_loadable_preset(tmp_path):
    code, _ = cli('preset', tmp_path / 'p.json', '--engine', 'Legacy Python', '--prominence', '30', '--qc-mode', 'All views')
    assert code == 0
    s, analysis, _ = sg_preset.load(tmp_path / 'p.json')
    assert (s.engine, s.prominence, s.fiji_dir) == ('Legacy Python', 30, '') and analysis['qc_mode'] == 'All views'


# ---------- refusals (where the interface asks a question) ----------

def test_no_implicit_engine(tmp_path):
    """Decision after P0.9: without a preset, the engine must be named (no silent Local multiscale p3)."""
    code, text = cli('run', '--input', EXAMPLE, '--output', tmp_path, '--trusted-cellpose', '--dry-run')
    assert code == 2 and 'No preset and no --engine' in text
    assert cli('preset', tmp_path / 'p.json')[0] == 2 and not (tmp_path / 'p.json').exists()
    r = subprocess.run([sys.executable, str(ROOT / 'sg_v4.py'), '--input', str(EXAMPLE), '--output', str(tmp_path / 'r'),
                        '--trusted-cellpose'], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 2 and 'needs --engine' in r.stdout and not (tmp_path / 'r').exists()


@pytest.mark.parametrize('engine,prominence', [('Local multiscale', 3), ('Fiji native', 30), ('Legacy Python', 30)])
def test_engine_without_prominence_uses_the_interface_rule(engine, prominence):
    args = sg_cli.parser().parse_args(['run', '--input', 'x', '--output', 'y', '--trusted-cellpose', '--engine', engine,
                                       '--fiji-dir', 'C:/Fiji'])
    s, _, _ = sg_cli.resolve_settings(args, out=lambda *_: None)
    assert (s.engine, s.prominence, s.threshold) == (engine, prominence, 45)


def dataset(tmp_path, name='data', n=2):
    data = tmp_path / name / 'Alanine'
    data.mkdir(parents=True)
    for stem in ('ALA_1.1_001', 'ALA_1.1_002', 'ALA_1.2_003', 'ALA_1.2_004')[:n]:
        shutil.copy(EXAMPLE / 'Alanine' / f'{stem}.tif', data)
        shutil.copy(EXAMPLE / 'Alanine' / f'{stem}_seg.npy', data)
    return data.parent


def test_refuses_without_pairs(tmp_path):
    (tmp_path / 'empty').mkdir()
    code, text = cli('run', '--input', tmp_path / 'empty', '--output', tmp_path, '--trusted-cellpose', '--engine', 'Legacy Python')
    assert code == 2 and 'No valid image/mask pairs' in text


def test_trusted_cellpose_is_required(tmp_path):
    with pytest.raises(SystemExit):
        sg_cli.main(['run', '--input', str(tmp_path), '--output', str(tmp_path)])


def test_refuses_mixed_or_mismatching_stress_methods(tmp_path):
    data = dataset(tmp_path)
    (data / 'Alanine' / 'ALA_1.1_001.tif').rename(data / 'Alanine' / 'ALA_1.1_001_heatshock.tif')
    (data / 'Alanine' / 'ALA_1.1_001_seg.npy').rename(data / 'Alanine' / 'ALA_1.1_001_heatshock_seg.npy')
    base = ['run', '--input', data, '--output', tmp_path, '--trusted-cellpose', '--engine', 'Legacy Python', '--dry-run']
    code, text = cli(*base, '--method', 'Sodium arsenite (As)')
    assert code == 2 and 'differs from the file names' in text
    assert cli(*base, '--method', 'Sodium arsenite (As)', '--allow-method-mismatch')[0] == 0
    (data / 'Alanine' / 'ALA_1.1_002.tif').rename(data / 'Alanine' / 'ALA_1.1_002_arsenite.tif')
    (data / 'Alanine' / 'ALA_1.1_002_seg.npy').rename(data / 'Alanine' / 'ALA_1.1_002_arsenite_seg.npy')
    code, text = cli(*base)
    assert code == 2 and 'Both Heat Shock and arsenite' in text


def test_inactive_corrections_stop_the_run_unless_allowed(tmp_path):
    """V7's CLI ignored manual corrections silently; now they follow the same rules as the interface."""
    data = dataset(tmp_path)
    from sg_safeload import load_cellpose_masks
    m = load_cellpose_masks(data / 'Alanine' / 'ALA_1.1_001_seg.npy')
    ys, xs = np.nonzero(m == np.bincount(m[m > 0]).argmax())
    (data / sc.FILENAME).write_text(json.dumps({'Alanine/ALA_1.1_001.tif': {'0' * 64: {'add': [[int(ys[0]), int(xs[0])]], 'remove': []}}}), encoding='utf-8')
    base = ['run', '--input', data, '--output', tmp_path / 'out', '--trusted-cellpose', '--engine', 'Legacy Python', '--prominence', '30']
    (tmp_path / 'out').mkdir()
    code, text = cli(*base)
    assert code == 2 and 'will NOT be applied' in text and 'Alanine/ALA_1.1_001.tif: Inactive' in text
    assert not any((tmp_path / 'out').iterdir())                                     # nothing started
    code, text = cli(*base, '--allow-inactive-corrections', '--run-id', '20000101_000000_000000_test')
    assert code == 0, text
    manifest = json.loads(next((tmp_path / 'out').glob('SG_V10_*/manifest.json')).read_text(encoding='utf-8'))
    assert {i['image']: i['manual_corrections'] for i in manifest['inputs']}['Alanine/ALA_1.1_001.tif'].startswith('Inactive')


def test_corrections_made_with_these_settings_are_applied(tmp_path):
    data = dataset(tmp_path, n=1)
    s = sg_v4.Settings(engine='Legacy Python', prominence=30)
    from sg_safeload import load_cellpose_masks
    m = load_cellpose_masks(data / 'Alanine' / 'ALA_1.1_001_seg.npy')
    ys, xs = np.nonzero(m == np.bincount(m[m > 0]).argmax())
    pt = [int(ys[len(ys) // 2]), int(xs[len(xs) // 2])]
    (data / sc.FILENAME).write_text(json.dumps({'Alanine/ALA_1.1_001.tif': {sg_v4.signature(s): {'add': [pt], 'remove': []}}}), encoding='utf-8')
    (tmp_path / 'out').mkdir()
    code, text = cli('run', '--input', data, '--output', tmp_path / 'out', '--trusted-cellpose', '--engine', 'Legacy Python', '--prominence', '30')
    assert code == 0, text
    manifest = json.loads(next((tmp_path / 'out').glob('SG_V10_*/manifest.json')).read_text(encoding='utf-8'))
    assert manifest['inputs'][0]['manual_corrections'] == 'Applied (+1, -0)'


# ---------- same results ----------

@pytest.mark.slow
def test_v7_entry_point_gives_the_v7_cli_result(tmp_path):
    """`sg_v4.py --input … --output …` (V7 command) still writes the same run as V7's direct batch call."""
    out = tmp_path / 'legacy_run'
    r = subprocess.run([sys.executable, str(ROOT / 'sg_v4.py'), '--input', str(EXAMPLE), '--output', str(out), '--trusted-cellpose',
                        '--engine', 'Local multiscale', '--prominence', '3', '--threshold', '45'], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    ref = tmp_path / 'direct'
    pp, log = sg_v4.scan(EXAMPLE)
    sg_v4.batch(EXAMPLE, pp, ref, sg_v4.Settings(prominence=3, threshold=45), sg_v4.get_meta(EXAMPLE, pp), log)
    d = first_difference(contents(out, out), contents(ref, ref))
    assert d is None, d


@pytest.mark.slow
def test_fiji_engine_from_cli_equals_direct_batch(tmp_path, fiji_dir):
    s = sg_v4.Settings(engine='Fiji native', prominence=30, threshold=45, fiji_dir=fiji_dir)
    (tmp_path / 'cli').mkdir()
    code, text = cli('run', '--input', EXAMPLE, '--output', tmp_path / 'cli', '--trusted-cellpose', '--engine', 'Fiji native',
                     '--fiji-dir', fiji_dir, '--prominence', '30', '--method', 'Not specified')
    assert code == 0, text
    run = next((tmp_path / 'cli').glob('SG_V10_*'))
    ref = tmp_path / 'direct'
    pp, log = sg_v4.scan(EXAMPLE)
    sg_v4.batch(EXAMPLE, pp, ref, s, sg_v4.get_meta(EXAMPLE, pp), log, edits=sc.Store())
    d = first_difference(contents(run, run), contents(ref, ref))
    assert d is None, d


@pytest.mark.slow
def test_cli_with_interface_preset_equals_interface_batch(tmp_path, monkeypatch):
    """Drive the real window: open a dataset, change settings, save the preset, run the batch.
    Then run the CLI with that preset: every cell of every workbook, every text file and the
    manifest's per-image records must be identical (run ID, timestamps and output path aside)."""
    tk = pytest.importorskip('tkinter')
    from tkinter import filedialog, messagebox, ttk
    data = dataset(tmp_path, n=4)
    (data / 'tomadi_experiment.json').write_text(json.dumps({'id': 'EXP-12', 'design': 'Independent'}), encoding='utf-8')
    out_gui, out_cli = tmp_path / 'gui', tmp_path / 'cli'
    out_gui.mkdir(); out_cli.mkdir()
    preset = tmp_path / 'protocol.json'
    monkeypatch.setattr(filedialog, 'askdirectory', lambda title='', **k: str(data) if title.startswith('Folder containing') else str(out_gui))
    monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **k: str(preset))
    monkeypatch.setattr(messagebox, 'askyesno', lambda title, *a, **k: title != 'Results')       # never open Excel
    for f in ('showinfo', 'showwarning', 'showerror'):
        monkeypatch.setattr(messagebox, f, lambda *a, **k: None)
    state = {'errors': [], 'steps': []}
    orig = tk.Tk.mainloop

    def widgets(w):
        yield w
        for c in w.winfo_children():
            yield from widgets(c)

    def script(root):
        root.report_callback_exception = lambda *e: state['errors'].append(''.join(__import__('traceback').format_exception(*e)))
        bars = [w for w in root.winfo_children() if isinstance(w, ttk.Label) and str(w.cget('textvariable'))]
        status = lambda: ' || '.join(str(root.getvar(str(w.cget('textvariable')))) for w in bars)
        button = lambda text: next(w for w in widgets(root) if isinstance(w, ttk.Button) and w.cget('text') == text)

        def wait(pred, then, timeout=900):
            def tick(n=0):
                if pred():
                    then()
                elif n > timeout:
                    state['steps'].append(f'TIMEOUT; status={status()!r}'); root.destroy()
                else:
                    root.after(100, tick, n + 1)
            tick()

        def loaded():
            qc = next(w for w in widgets(root) if isinstance(w, ttk.Combobox) and 'All views' in root.tk.splitlist(w.cget('values')))
            root.setvar(str(qc.cget('textvariable')), 'All views')                 # a non-default choice the preset must carry
            menu = root.nametowidget(root.cget('menu'))
            file_menu = root.nametowidget(menu.entrycget(menu.index('File'), 'menu'))
            file_menu.invoke(file_menu.index('Save settings as preset…'))
            button('Run batch analysis').invoke()
            wait(lambda: any(out_gui.glob('SG_V10_*/manifest.json')), lambda: root.after(1500, root.destroy), timeout=1800)

        root.after(800, lambda: wait(lambda: 'Preview ready' in status(), loaded))

    def mainloop(self, *a):
        script(self)
        orig(self, *a)
    monkeypatch.setattr(tk.Tk, 'mainloop', mainloop)
    sg_v4.gui()
    assert not state['errors'], '\n'.join(state['errors'])
    assert preset.exists(), state['steps']
    s, analysis, experiment = sg_preset.load(preset)
    assert analysis['qc_mode'] == 'All views' and experiment['design'] == 'Independent' and s.fiji_dir == ''
    gui_run = next(out_gui.glob('SG_V10_*'))

    code, text = cli('run', '--input', data, '--output', out_cli, '--trusted-cellpose', '--preset', preset)
    assert code == 0, text
    cli_run = next(out_cli.glob('SG_V10_*'))
    a, b = contents(gui_run, gui_run), contents(cli_run, cli_run)
    d = first_difference(a, b)
    assert d is None, d
    assert len(a['files']) > 10 and any(k.endswith('.xlsx') for k in a)
    assert 'EXP-12' in json.dumps(a)                                             # experiment file read by both
