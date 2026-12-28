"""V10 file names: ISO date + technique + time + random code, and lab-defined techniques ("Other...")."""
import datetime
import os
import re

import pytest

import sg_naming
import sg_preset
import sg_v4


def test_run_id_is_iso_date_technique_time_code():
    now = datetime.datetime(2026, 12, 7, 14, 35, 12)
    rid = sg_naming.run_id('Heat Shock', now)
    assert re.fullmatch(r'2026-12-07_HeatShock_143512_[0-9a-f]{6}', rid)
    assert sg_naming.run_id('Sodium arsenite (As)', now).startswith('2026-12-07_Arsenite_')
    assert sg_naming.run_id('Not specified', now).startswith('2026-12-07_NoTechnique_')
    assert sg_naming.run_id('Glucose starvation 2h', now).startswith('2026-12-07_GlucoseStarvation2h_')


def test_run_ids_never_repeat_within_the_same_second():
    now = datetime.datetime(2026, 12, 7, 14, 35, 12)
    # 6 random hex digits: 16.7 million codes per second; 50 runs in one second collide with p < 1e-4
    assert len({sg_naming.run_id("Heat Shock", now) for _ in range(50)}) == 50


@pytest.mark.parametrize('label', ['Heat/Shock: 42°C', 'é è', '***'])
def test_slug_is_windows_safe(label):
    assert re.fullmatch(r'[A-Za-z0-9]+', sg_naming.slug(label))


def test_pattern_recognises_old_and_new_run_ids():
    rx = re.compile(sg_naming.RUN_ID_PATTERN)
    assert rx.fullmatch(sg_naming.run_id('Heat Shock'))
    assert rx.fullmatch('20261207_143512_123456_0123abcd')   # V7-V9 archives stay recognised


def test_custom_technique_is_cleaned_and_validated():
    assert sg_v4.clean_method('  Osmotic   stress ') == 'Osmotic stress'
    assert sg_v4.clean_method('Heat Shock') == 'Heat Shock'
    assert sg_v4.clean_method('a\nb') == 'a b'   # line breaks become single spaces
    for bad in ('', '   ', 'x' * 41, 'a\x00b', sg_v4.OTHER_METHOD):
        with pytest.raises(ValueError):
            sg_v4.clean_method(bad)


def test_preset_accepts_custom_technique_but_not_empty():
    assert sg_preset.analysis_from_dict({'method': ' Osmotic stress'})['method'] == 'Osmotic stress'
    with pytest.raises(sg_preset.PresetError):
        sg_preset.analysis_from_dict({'method': ''})


def test_gui_other_technique_and_hover_help(tmp_path, monkeypatch):
    """Real window (one window per test process: Tk on Windows may fail to start a second one).
    1. Choose "Other...", type a name: it is selected, listed and saved in the user config; cancelling
       the next "Other..." puts the previous technique back.
    2. Every button, box, slider and field explains itself on hover (no control left without help)."""
    tk = pytest.importorskip('tkinter')
    from pathlib import Path
    from tkinter import filedialog, messagebox, simpledialog, ttk
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(filedialog, 'askdirectory', lambda *a, **k: '')          # no dataset at start-up
    for f in ('showinfo', 'showwarning', 'showerror'):
        monkeypatch.setattr(messagebox, f, lambda *a, **k: None)
    answers = iter(['  Osmotic   stress ', None])
    monkeypatch.setattr(simpledialog, 'askstring', lambda *a, **k: next(answers))
    seen, orig = {}, tk.Tk.mainloop
    import sg_tooltips
    real, got = sg_tooltips.install, {}
    monkeypatch.setattr(sg_tooltips, 'install', lambda *a, **k: got.setdefault('r', real(*a, **k)))

    def widgets(w):
        yield w
        for c in w.winfo_children():
            yield from widgets(c)

    def script(root):
        box = next(w for w in widgets(root) if isinstance(w, ttk.Combobox) and 'Heat Shock' in w.cget('values'))
        for _ in range(2):
            box.set(sg_v4.OTHER_METHOD)
            box.event_generate('<<ComboboxSelected>>')
            root.update()
            seen.setdefault('after', []).append(box.get())
        seen['values'] = list(box.cget('values'))
        seen['cursor'] = str(root.cget('cursor'))
        root.destroy()

    monkeypatch.setattr(tk.Tk, 'mainloop', lambda self, *a: (self.after(300, script, self), orig(self, *a)))
    sg_v4.gui()
    assert seen['after'] == ['Osmotic stress', 'Osmotic stress']
    assert seen['values'][-2:] == ['Osmotic stress', sg_v4.OTHER_METHOD]
    import json
    assert json.loads((tmp_path / '.sg_tomhadi_v4.json').read_text())['custom_methods'] == ['Osmotic stress']
    assert got['r'][1] == [], [w.winfo_class() for w in got['r'][1]]
    if os.name == 'nt':
        assert seen['cursor'].endswith('arrow.cur')


def test_marker_never_covers_the_detected_pixel():
    """V10 reticle: the 2x2 display block of the maximum and its direct neighbours stay untouched."""
    import numpy as np
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (40, 40))
    sg_v4.marker(ImageDraw.Draw(img), 20, 20, '#aaffaa')
    a = np.array(img)
    assert not a[19:23, 19:23].any() and a.any()

def test_cursor_path_is_usable_by_tk():
    """Tk refuses '@path' with spaces, accents or backslashes (it did in this project folder); the window
    itself is checked in test_gui_other_technique_and_hover_help (Tk rejects a bad cursor with an error)."""
    from pathlib import Path
    spec = sg_v4.cursor_spec(Path(sg_v4.__file__).resolve().parent / 'arrow.cur')
    if spec is None:
        pytest.skip('custom cursors are Windows only')
    assert spec.isascii() and ' ' not in spec and '\\' not in spec and Path(spec[1:]).is_file()
