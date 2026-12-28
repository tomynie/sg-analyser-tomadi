"""Invariants that must hold on real images, for every engine and separation mode
(docs/Tomadi_V7 dossier §9.3). Fiji native is included when Fiji is available."""
import numpy as np
import pytest
import sg_v4
from conftest import find_fiji_dir

ENGINES = [('Local multiscale', 3), ('Legacy Python', 30), ('Fiji native', 30)]


@pytest.fixture(scope='module', params=ENGINES, ids=[e[0] for e in ENGINES])
def computed(request, example_pairs):
    engine, prom = request.param
    kw = {}
    if engine == 'Fiji native':
        fiji = find_fiji_dir()
        if fiji is None:
            pytest.skip('Fiji not available')
        kw['fiji_dir'] = fiji
    s = sg_v4.Settings(engine=engine, prominence=prom, threshold=45, split=True, **kw)
    out = []
    for p in example_pairs[0]:
        a, m, sx, sy = sg_v4.load(p, s)
        out.append((sx, sy, sg_v4.compute(a, m, sx, sy, s, p.key, {})))
    return out


def test_cell_rows_consistent_with_granule_rows(computed):
    for sx, sy, d in computed:
        for rows, gs, *_ in d['results']:
            per = {}
            for g in gs:
                per.setdefault(g[1], []).append(g)
            assert sum(r[2] for r in rows) == len(gs)
            for r in rows:
                mine = per.get(r[1], [])
                areas = [g[5] for g in mine if g[5] is not None]
                assert r[2] == len(mine)                    # SG count
                assert r[3] == int(r[2] > 0)                # SG positive
                assert r[5] == len(areas)                   # measured
                assert r[5] + r[6] == r[2]                  # count = measured + unmeasured
                assert r[4] == int(r[5] > 0)                # used for size
                assert (r[7] is None) == (not areas)
                if areas:
                    assert r[7] == pytest.approx(np.mean(areas))


def test_no_zero_or_negative_area_and_status_consistent(computed):
    with_area = {'Measured', 'Estimated watershed area', 'Estimated progressive area'}
    for sx, sy, d in computed:
        for _, gs, *_ in d['results']:
            for g in gs:
                assert (g[5] is not None) == (g[6] in with_area)
                if g[5] is not None:
                    assert g[5] > 0


def test_count_identical_across_separation_modes(computed):
    for sx, sy, d in computed:
        coords = [sorted((g[1], g[2], g[3]) for g in r[1]) for r in d['results']]
        assert coords[0] == coords[1] == coords[2]


def test_every_granule_belongs_to_the_cell_under_its_peak(computed):
    for sx, sy, d in computed:
        for g in d['results'][0][1]:
            assert d['m'][g[3], g[2]] == g[1]


def test_conservative_area_equals_component_size(computed):
    for sx, sy, d in computed:
        size = np.bincount(d['comp'].ravel())
        for g in d['results'][0][1]:
            if g[6] == 'Measured':
                assert g[5] == pytest.approx(size[d['comp'][g[3], g[2]]] * sx * sy)


def test_split_labels_partition_components_within_one_cell(computed):
    for sx, sy, d in computed:
        comp, m = d['comp'], d['m']
        for labels in (d['ws'], d['progressive']):
            inside = labels > 0
            assert np.all(comp[inside] > 0)                         # never outside threshold area
            for lab in np.unique(labels[inside]):
                cells = np.unique(m[labels == lab])
                assert len(cells) == 1 and cells[0] > 0            # one cell, no mixing
        # Watershed: every valid component is fully assigned (no pixel lost or doubled)
        ws_comps = np.unique(comp[d['ws'] > 0])
        for j in ws_comps:
            assert np.all(d['ws'][comp == j] > 0)


def test_audit_balance(computed):
    exclusions = {'Outside Cellpose cells', 'Excluded border cell', 'Intensity or local contrast filter', 'Shape count filter', 'Manual removal'}
    for sx, sy, d in computed:
        ac = d['audit_counts']
        final = d['results'][0][-1]['count']
        raw = len(d['raw_peaks'])
        assert raw - sum(ac.get(k, 0) for k in exclusions) + ac.get('Manual addition counted', 0) == final
        assert ac.get('Counted engine maximum', 0) + ac.get('Manual addition counted', 0) == final
