"""Counting, attribution and area logic of sg_v4.compute on exact synthetic fields.

Engine: Legacy Python (h-maxima on raw, deterministic, no Fiji needed);
with flat disks + a unique centre pixel it finds exactly the disk centres.
"""
import numpy as np
import pytest
import sg_v4
from synthetic import Granule, disk_field

CONS, WS, PROG = 0, 1, 2


def run(f, sx=1.0, sy=1.0, edits=None, **kw):
    s = sg_v4.Settings(**{'engine': 'Legacy Python', 'prominence': 20, 'threshold': 50, **kw})
    return sg_v4.compute(f.a, f.m, sx, sy, s, 'synthetic', edits or {})


def granules(d, mode=CONS):
    return {(g[3], g[2]): g for g in d['results'][mode][1]}   # (y, x) -> granule row


ONE_CELL = [(1, (2, 62, 2, 62))]


def test_isolated_disks_are_counted_and_measured_exactly():
    f = disk_field(cells=ONE_CELL, granules=[Granule(15, 15, 3), Granule(15, 40, 2), Granule(40, 20, 4, value=150), Granule(45, 45, 1.5)])
    d = run(f)
    g = granules(d)
    assert set(g) == {t['center'] for t in f.truth}
    for t in f.truth:
        row = g[t['center']]
        assert row[6] == 'Measured'
        assert row[5] == pytest.approx(t['pixels'])
    rows = d['results'][CONS][0]
    assert rows == [['synthetic', 1, 4, 1, 1, 4, 0, pytest.approx(np.mean([t['pixels'] for t in f.truth]))]]


def test_area_uses_anisotropic_calibration():
    f = disk_field(cells=ONE_CELL, granules=[Granule(30, 30, 3)])
    d = run(f, sx=0.5, sy=0.25)
    assert granules(d)[(30, 30)][5] == pytest.approx(f.truth[0]['pixels'] * 0.5 * 0.25)


def test_peak_below_area_threshold_is_counted_without_area():
    f = disk_field(cells=ONE_CELL, granules=[Granule(30, 30, 2, value=40)])
    row = granules(run(f))[(30, 30)]
    assert row[6] == 'Below size threshold' and row[5] is None
    assert run(f)['results'][CONS][0][0][2:4] == [1, 1]


def test_component_crossing_two_cells_is_counted_not_measured():
    f = disk_field(cells=[(1, (2, 62, 2, 32)), (2, (2, 62, 32, 62))], granules=[Granule(20, 31, 3)])
    d = run(f)
    row = granules(d)[(20, 31)]
    assert row[1] == 1 and row[6] == 'Component crosses cell boundary' and row[5] is None


def test_component_touching_image_edge_is_not_measured():
    f = disk_field(cells=[(1, (0, 30, 0, 64))], granules=[Granule(1, 20, 3)])
    row = granules(run(f))[(1, 20)]
    assert row[6] == 'Component touches image edge' and row[5] is None


def test_peak_outside_cells_is_not_counted_and_is_audited():
    f = disk_field(cells=[(1, (30, 62, 30, 62))], granules=[Granule(8, 8, 2), Granule(45, 45, 2)])
    d = run(f)
    assert set(granules(d)) == {(45, 45)}
    assert d['audit_counts'] == {'Outside Cellpose cells': 1, 'Counted engine maximum': 1}


def test_cell_without_granule_keeps_a_zero_row():
    f = disk_field(cells=[(1, (2, 30, 2, 62)), (2, (34, 62, 2, 62))], granules=[Granule(15, 15, 2)])
    rows = {r[1]: r for r in run(f)['results'][CONS][0]}
    assert rows[2][2:] == [0, 0, 0, 0, 0, None]


def test_min_area_filter_affects_size_not_count():
    f = disk_field(cells=ONE_CELL, granules=[Granule(30, 30, 1)])          # 5 pixels
    row = granules(run(f, min_pixels=6))[(30, 30)]
    assert row[6] == 'Below minimum area' and row[5] is None


def test_count_min_filter_rejects_dim_peaks_and_audits_them():
    f = disk_field(cells=ONE_CELL, granules=[Granule(15, 15, 2, value=200), Granule(40, 40, 2, value=120)])
    d = run(f, count_min=150)
    assert set(granules(d)) == {(15, 15)}
    assert d['audit_counts']['Intensity or local contrast filter'] == 1


def test_shape_count_filter_only_when_enabled():
    f = disk_field(cells=ONE_CELL, granules=[Granule(30, 30, 4)])          # 49 pixels
    row = granules(run(f, max_pixels=30))[(30, 30)]
    assert row[6] == 'Fails shape filter'                                  # counted, no area
    d = run(f, max_pixels=30, reject_shape_count=True)
    assert granules(d) == {} and d['audit_counts'] == {'Shape count filter': 1}


@pytest.fixture
def cluster():
    """Two disks (29 and 13 px) joined by a bridge at 60 > threshold 50."""
    f = disk_field(cells=ONE_CELL, granules=[Granule(20, 15, 3), Granule(20, 40, 2, value=120)], bridges=[(0, 1, 60)])
    return f, run(f, split=True)


def test_cluster_counts_identical_in_all_modes(cluster):
    f, d = cluster
    keys = [set(granules(d, m)) for m in (CONS, WS, PROG)]
    assert keys[0] == keys[1] == keys[2] == {(20, 15), (20, 40)}


def test_cluster_conservative_measures_nothing(cluster):
    f, d = cluster
    assert {g[6] for g in granules(d, CONS).values()} == {'Multiple maxima in component'}


def test_cluster_watershed_partitions_whole_component(cluster):
    f, d = cluster
    comp_area = int((d['comp'] == d['comp'][20, 15]).sum())
    areas = [granules(d, WS)[t['center']][5] for t in f.truth]
    assert sum(areas) == pytest.approx(comp_area)
    assert all(a >= t['pixels'] for a, t in zip(areas, f.truth))


def test_cluster_progressive_cores_equal_true_disks(cluster):
    f, d = cluster
    comp_area = int((d['comp'] == d['comp'][20, 15]).sum())
    details = {(r[4], r[3]): r for r in d['cluster_details']}
    for t in f.truth:
        r = details[t['center']]
        assert r[6] == 61.0                       # first level above the bridge
        assert r[7] == pytest.approx(t['pixels'])  # resolved core = generating disk
    assert sum(granules(d, PROG)[t['center']][5] for t in f.truth) == pytest.approx(comp_area)


def test_progressive_refuses_unseparable_peaks():
    """A manual point on the plateau of the same disk cannot be isolated."""
    f = disk_field(cells=ONE_CELL, granules=[Granule(30, 30, 4)])
    d = run(f, split=True, edits={'add': [[30, 32]]})
    g = granules(d, PROG)
    assert {r[6] for r in g.values()} == {'Progressive separation unresolved'}
    assert all(r[5] is None for r in g.values())


def test_manual_add_and_remove():
    f = disk_field(cells=[(1, (2, 30, 2, 62))], granules=[Granule(15, 15, 2), Granule(15, 40, 2)])
    assert len(granules(run(f, edits={'add': [[25, 50]]}))) == 3
    assert len(granules(run(f, edits={'add': [[50, 50]]}))) == 2          # outside any cell: ignored
    d = run(f, edits={'remove': [[15, 40]]})
    assert set(granules(d)) == {(15, 15)} and d['audit_counts']['Manual removal'] == 1


def test_border_cell_exclusion():
    f = disk_field(cells=[(1, (0, 20, 0, 64)), (2, (30, 60, 5, 60))], granules=[Granule(10, 30, 2), Granule(45, 30, 2)])
    d = run(f, exclude_edge=True)
    assert [r[1] for r in d['results'][CONS][0]] == [2]
    assert d['audit_counts']['Excluded border cell'] == 1


def test_audit_label_for_manual_addition_on_filtered_peak():
    """E6 (fixed in P0.7): a raw peak removed by the intensity filter and added back by hand
    gets two audit rows (filter exclusion, then manual addition); the balance still holds."""
    f = disk_field(cells=ONE_CELL, granules=[Granule(15, 15, 2, value=120), Granule(40, 40, 2, value=200)])
    d = run(f, count_min=150, edits={'add': [[15, 15]]})
    rows = [r for r in d['audit_rows'] if (r[2], r[1]) == (15, 15)]
    assert [(r[5], r[6]) for r in rows] == [('Engine', 'Intensity or local contrast filter'),
                                            ('Manual addition', 'Manual addition counted')]
    ac, raw = d['audit_counts'], len(d['raw_peaks'])
    excluded = sum(ac.get(k, 0) for k in ('Outside Cellpose cells', 'Excluded border cell', 'Intensity or local contrast filter',
                                          'Shape count filter', 'Manual removal'))
    assert raw - excluded + ac.get('Manual addition counted', 0) == d['results'][0][-1]['count'] == 2
