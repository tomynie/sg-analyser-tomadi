"""V10 calibration assistant (sg_calibration): same counting as the analysis, correct matching, recovers known
settings, flags a setting that treats control and treated images differently, fair zone drawing."""
import dataclasses

import numpy as np
import pytest

import sg_calibration as c
import sg_detection as det
import sg_v4
from conftest import ROOT

EXAMPLE = ROOT / 'EXAMPLE'
BASE = sg_v4.Settings(engine='Legacy Python', prominence=30)


@pytest.fixture(scope='module')
def images():
    pp, _ = sg_v4.scan(EXAMPLE)
    out = {}
    for p in pp:
        a, m, *_ = sg_v4.load(p, BASE)
        out[p.signal.relative_to(EXAMPLE).as_posix()] = (a, m)
    return out


@pytest.mark.parametrize('settings', [dict(prominence=30), dict(prominence=50, count_min=60), dict(prominence=20, exclude_edge=True)])
def test_counted_points_are_the_analysis_points(images, settings):
    s = dataclasses.replace(BASE, **settings)
    for key, (a, m) in list(images.items())[:2]:
        d = sg_v4.compute(a, m, 1., 1., s, key)
        analysis = {(g[3], g[2]) for g in d['results'][0][1]}
        cs, r = det.signals(a, s)
        assert {tuple(p) for p in c.counted(a, m, s, cs, r).tolist()} == analysis


def test_matching_is_one_to_one_within_tolerance():
    assert c.match([[10, 10], [10, 11]], [[10, 10]]) == (1, 1, 0)          # two detections, one granule
    assert c.match([[10, 10]], [[10, 13]]) == (0, 1, 1)                    # 3 px away: not the same granule
    assert c.match([[0, 0], [5, 5]], [[5, 6], [0, 1]]) == (2, 0, 0)
    assert c.match([], [[1, 1]]) == (0, 0, 1)


def zones_with_truth(images, truth_settings, n=12, seed=1):
    keys = list(images)
    conds = ['Control' if i < 2 else 'Alanine' for i in range(len(keys))]   # each group holds one image rich in granules
    zones, _ = c.pick_zones([(k, cond, images[k][1]) for k, cond in zip(keys, conds)], n=n, seed=seed)
    for z in zones:
        a, m = images[z.image]
        s = dataclasses.replace(BASE, **truth_settings[z.group])
        cs, r = det.signals(a, s)
        z.truth = c.inside(c.counted(a, m, s, cs, r), z).tolist()
        z.done = True
    return zones


def test_recovers_the_settings_that_produced_the_marks(images):
    truth = {'Control': dict(prominence=40, count_min=50), 'Treated': dict(prominence=40, count_min=50)}
    zones = zones_with_truth(images, truth)
    table = c.evaluate(zones, lambda k: images[k], BASE, include=(30, 0))
    res = c.calibrate(zones, table, (30, 0))
    assert [40, 50] in res['plateau'] and res['chosen']['f1'] == 1.0
    assert res['current']['f1'] < 1.0 and res['cross_validated']['f1'] > .95
    assert not any('not detected equally' in w for w in res['warnings'])


def test_flags_settings_that_bias_one_group(images):
    # marks made as if treated granules were much fainter: one setting cannot fit both groups equally
    truth = {'Control': dict(prominence=50, count_min=60), 'Treated': dict(prominence=10, count_min=0)}
    zones = zones_with_truth(images, truth)
    table = c.evaluate(zones, lambda k: images[k], BASE)
    res = c.calibrate(zones, table, (30, 0))
    assert any('not detected equally' in w for w in res['warnings']), res['warnings']


def test_too_few_marks_in_a_group_is_said_not_hidden(images):
    # only the treated zones hold granules: the comparison between groups cannot be made and the report says so
    truth = {'Control': dict(prominence=200, count_min=250), 'Treated': dict(prominence=40, count_min=50)}
    zones = zones_with_truth(images, truth)
    res = c.calibrate(zones, c.evaluate(zones, lambda k: images[k], BASE), (30, 0))
    assert any('per group are needed' in w for w in res['warnings']), res['warnings']
    assert not any('not detected equally' in w for w in res['warnings'])


def test_zones_are_balanced_inside_cells_and_reproducible(images):
    keys = list(images)
    src = [(k, 'Control' if i < 2 else 'Glycine', images[k][1]) for i, k in enumerate(keys)]
    z1, seed = c.pick_zones(src, n=10, seed=7)
    z2, _ = c.pick_zones(src, n=10, seed=7)
    assert [(z.image, z.y, z.x) for z in z1] == [(z.image, z.y, z.x) for z in z2] and seed == 7
    assert sorted(z.group for z in z1).count('Control') == 5
    assert {z.image for z in z1} == set(keys)          # images with sparse cells are not skipped
    for z in z1:
        m = images[z.image][1]
        assert (m[z.y:z.y + z.size, z.x:z.x + z.size] > 0).mean() >= c.MIN_CELL_FRACTION


def test_candidates_do_not_depend_on_the_tested_settings(images):
    key = next(iter(images))
    a, m = images[key]
    z = c.Zone(key, 200, 200, 64, 'Control', 'Control')
    one = c.candidates(a, m, dataclasses.replace(BASE, prominence=80, count_min=90), z)
    two = c.candidates(a, m, dataclasses.replace(BASE, prominence=20, count_min=0, local_min=5), z)
    assert one == two and len(one) > 0


def test_report_round_trip(tmp_path, images):
    zones = zones_with_truth(images, {'Control': dict(prominence=30), 'Treated': dict(prominence=30)}, n=4)
    table = c.evaluate(zones, lambda k: images[k], BASE, prominences=(20, 30), intensities=(0, 40))
    res = c.calibrate(zones, table, (30, 0))
    c.save(tmp_path, zones, 7, BASE, res)
    back, seed = c.load_saved(tmp_path)
    assert seed == 7 and [z.truth for z in back] == [z.truth for z in zones]


def test_assistant_window_marks_computes_and_applies(tmp_path, monkeypatch, images):
    """Drives the window: draw zones, mark by clicking, compute, apply. Marks are saved after every zone."""
    import shutil
    import time
    import tkinter as tk
    from types import SimpleNamespace
    import sg_calibration_ui as ui
    import sg_theme
    data = tmp_path / 'data'
    shutil.copytree(EXAMPLE, data)
    pp, _ = sg_v4.scan(data)
    keys = sorted(p.signal.relative_to(data).as_posix() for p in pp)
    meta = {k: ('Control' if i < 2 else 'Alanine', '') for i, k in enumerate(keys)}
    monkeypatch.setattr(ui.messagebox, 'askyesno', lambda *a, **k: False)
    applied = []
    root = tk.Tk()
    try:
        sg_theme.install(root)
        a = ui.open_assistant(root, sg_theme, data, pp, meta, lambda: BASE, lambda p, i: applied.append((p, i)), sg_v4.load)

        def wait(cond, limit=120):
            end = time.time() + limit
            while not cond():
                assert time.time() < end, 'window did not reach the expected step'
                root.update()
                time.sleep(.02)

        a.n.set(8)
        a.new_zones()
        wait(lambda: hasattr(a, 'canvas') and a.canvas.winfo_exists())
        assert len(a.zones) == 8 and all(z.condition not in a.title.get() for z in a.zones)
        f = a.scale()
        for j in range(len(a.zones)):
            z = a.zones[a.k]
            oy, ox = a.origin(z)
            for y, x in z.candidates[:5]:            # click the first rings: they become granules
                a.click(SimpleNamespace(x=(x - ox + .5) * f, y=(y - oy + .5) * f))
            assert len(z.truth) == min(5, len(z.candidates))
            a.go(1)
        assert c.load_saved(data)[0][0].done          # saved while marking
        a.compute()
        apply_button = lambda: [w for row in a.body.winfo_children() for w in row.winfo_children()
                                if isinstance(w, ui.ttk.Button) and str(w.cget('text')).startswith('Apply')]
        wait(apply_button, 300)
        asked = []
        monkeypatch.setattr(ui.messagebox, 'askyesno', lambda *a, **k: asked.append(1) or True)
        apply_button()[0].invoke()
        import json
        warnings = json.loads((data / c.FILE).read_text(encoding='utf-8'))['result']['warnings']
        assert asked == ([1] if warnings else [])           # a proposal with warnings is confirmed before use
        assert len(applied) == 1 and not a.w.winfo_exists()
        doc = (data / c.FILE).read_text(encoding='utf-8')
        assert '"status": "computed"' in doc and '"chosen"' in doc
    finally:
        root.destroy()
