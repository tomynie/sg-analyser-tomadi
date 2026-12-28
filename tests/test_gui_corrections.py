"""Drives the real Tk window (dialogs replaced by scripted answers): open a dataset
whose V7 corrections file was made with other settings, see the inactive status,
use 'Reapply valid points', save, run a batch. Marked slow (about 20 s)."""
import json
import shutil
import numpy as np
import pytest
from conftest import ROOT

pytestmark = pytest.mark.slow


def widgets(w):
    yield w
    for c in w.winfo_children():
        yield from widgets(c)


def test_gui_v7_file_reapply_save_and_batch(tmp_path, monkeypatch):
    tk = pytest.importorskip('tkinter')
    from tkinter import filedialog, messagebox, ttk
    import sg_v4
    import sg_corrections as sc
    from sg_safeload import load_cellpose_masks

    data = tmp_path / 'input' / 'Alanine'
    data.mkdir(parents=True)
    for stem in ('ALA_1.1_001', 'ALA_1.1_002'):
        shutil.copy(ROOT / 'EXAMPLE' / 'Alanine' / f'{stem}.tif', data)
        shutil.copy(ROOT / 'EXAMPLE' / 'Alanine' / f'{stem}_seg.npy', data)
    m = load_cellpose_masks(data / 'ALA_1.1_001_seg.npy')
    ys, xs = np.nonzero(m == np.bincount(m[m > 0]).argmax())        # a pixel deep inside the largest cell
    inside = [int(ys[len(ys) // 2]), int(xs[len(xs) // 2])]
    v7 = {'Alanine/ALA_1.1_001.tif': {'0' * 64: {'add': [inside], 'remove': [[0, 0]]}}}
    (data.parent / sc.FILENAME).write_text(json.dumps(v7), encoding='utf-8')

    outdir = tmp_path / 'out'
    outdir.mkdir()
    dir_calls, asked, infos = [], [], []
    def askdirectory(title='', **k):                 # answered by dialog title
        dir_calls.append(title)
        return str(data.parent) if title.startswith('Folder containing') else str(outdir)
    monkeypatch.setattr(filedialog, 'askdirectory', askdirectory)
    monkeypatch.setattr(messagebox, 'askyesno', lambda title, msg, **k: asked.append((title, msg)) or title != 'Results')   # never open Excel
    for f in ('showinfo', 'showwarning', 'showerror'):
        monkeypatch.setattr(messagebox, f, lambda title, msg, _f=f, **k: infos.append((_f, title, msg)))

    state = {'errors': [], 'steps': []}
    orig = tk.Tk.mainloop

    def script(root):
        root.report_callback_exception = lambda *e: state['errors'].append(''.join(__import__('traceback').format_exception(*e)))
        bars = [w for w in root.winfo_children() if isinstance(w, ttk.Label) and str(w.cget('textvariable'))]
        status = lambda: ' || '.join(str(root.getvar(str(w.cget('textvariable')))) for w in bars)   # status + file bars
        button = lambda text: next(w for w in widgets(root) if isinstance(w, ttk.Button) and w.cget('text') == text)
        def wait(pred, then, timeout=600):
            def tick(n=0):
                if pred():
                    then()
                elif n > timeout:
                    state['steps'].append(f'TIMEOUT; status={status()!r}'); root.destroy()
                else:
                    root.after(100, tick, n + 1)
            tick()

        def open_dataset():                          # the app asks for the dataset folder by itself at start-up
            wait(lambda: 'Manual corrections:' in status(), check_inactive)

        def check_inactive():
            state['steps'].append(('preview', status()))
            button('Reapply valid points…').invoke()
            wait(lambda: 'Applied' in status(), saved)

        def saved():
            state['steps'].append(('after reapply', status()))
            button('Save corrections').invoke()
            button('Run batch analysis').invoke()
            wait(lambda: any(outdir.glob('SG_V10_*/manifest.json')), lambda: root.after(1500, root.destroy), timeout=1200)

        root.after(800, open_dataset)

    def mainloop(self, *a):
        script(self)
        orig(self, *a)

    monkeypatch.setattr(tk.Tk, 'mainloop', mainloop)
    sg_v4.gui()

    assert dir_calls == ['Folder containing TIFF and Cellpose masks', 'Output folder'], (dir_calls, state['steps'], infos)
    assert not state['errors'], '\n'.join(state['errors']) + f'\nsteps={state["steps"]}'
    assert state['steps'][0][1].split(' || ')[-1].endswith('Manual corrections: Inactive: V7 corrections, original settings unknown. Use "Reapply valid points" to carry them over.'), state['steps']
    reapply_msg = next(msg for title, msg in asked if title == 'Reapply valid points')
    assert 'V7 corrections file' in reapply_msg and 'Additions kept: 1' in reapply_msg and 'Removals kept: 0 (dropped: 1' in reapply_msg
    assert 'Manual corrections: Applied (+1, -0)' in state['steps'][1][1]
    saved = json.loads((data.parent / sc.FILENAME).read_text(encoding='utf-8'))
    assert saved['schema'] == sc.SCHEMA and saved['legacy'] == v7                  # V7 entry kept
    assert json.loads((data.parent / sc.BACKUP).read_text(encoding='utf-8')) == v7  # byte-identical backup
    assert [e['add'] for e in saved['images']['Alanine/ALA_1.1_001.tif'] if e['add']] == [[inside]]
    manifest = json.loads(next(outdir.glob('SG_V10_*/manifest.json')).read_text(encoding='utf-8'))
    assert {i['image']: i['manual_corrections'] for i in manifest['inputs']} == {
        'Alanine/ALA_1.1_001.tif': 'Applied (+1, -0)', 'Alanine/ALA_1.1_002.tif': 'None'}
    assert not any(t == 'Inactive corrections' for t, _ in asked)                 # nothing inactive left at batch time
