"""Manual corrections (P0.6, fixes E5): valid while image, mask and automatic maxima are unchanged."""
import json
import shutil
from dataclasses import replace
import numpy as np
import pytest
import sg_v4
import sg_corrections as sc
from sg_corrections import Store
from synthetic import Granule, disk_field
from conftest import ROOT

ONE_CELL = [(1, (2, 62, 2, 62))]
BASE = sg_v4.Settings(engine='Legacy Python', prominence=20, threshold=50)
IDS = ('sig-sha', 'mask-sha')


def field():
    return disk_field(cells=ONE_CELL, granules=[Granule(15, 15, 2), Granule(40, 40, 2), Granule(15, 45, 2, value=120)])


def run(f, s, store=None, key='img', ids=IDS, v7=()):
    resolve = (lambda fp, n: store.resolve(key, *ids, fp, n, v7)) if store is not None else None
    return sg_v4.compute(f.a, f.m, 1.0, 1.0, s, key, resolve=resolve)


def corrected(f, s):
    """Store with one correction made on the preview of settings s: remove (15,15), add (30,20)."""
    d = run(f, s)
    store = Store()
    e = store.entry_for_edit('img', *IDS, d['auto_fingerprint'], len(d['auto_peaks']))
    e['remove'].append([15, 15]); e['add'].append([30, 20])
    return store, d['results'][0][-1]['count']


# ---- V7 signature (kept only to migrate V7 files) --------------------------------------------

def test_v7_signature_ignores_separation_method():
    a = sg_v4.Settings()
    assert sg_v4.signature(a) == sg_v4.signature(sg_v4.Settings(split=True, split_method='Progressive split'))


def test_v7_signature_changes_with_detection_settings():
    a = sg_v4.Settings()
    for change in ({'prominence': 4}, {'engine': 'Fiji native'}, {'channel': 1}, {'count_min': 5}, {'strict': True}):
        assert sg_v4.signature(a) != sg_v4.signature(sg_v4.Settings(**change))


# ---- E5 fixed: what keeps corrections active -------------------------------------------------

@pytest.mark.parametrize('change', [{'threshold': 60}, {'min_pixels': 3}, {'max_pixels': 50}, {'min_circularity': .5},
                                    {'corrected_area': True}, {'split': True, 'split_method': 'Progressive split'},
                                    {'fiji_dir': 'D:/Tools/Fiji.app'}])
def test_corrections_survive_settings_that_do_not_change_maxima(change):
    f = field()
    store, before = corrected(f, BASE)
    d = run(f, replace(BASE, **change), store)
    assert d['corrections_status'] == 'Applied (+1, -1)'
    assert d['applied_edits'] == {'add': [[30, 20]], 'remove': [[15, 15]]}
    assert {(r[5], r[6]) for r in d['audit_rows'] if (r[2], r[1]) in ((15, 15), (30, 20))} == {
        ('Engine', 'Manual removal'), ('Manual addition', 'Manual addition counted')}


def test_count_with_correction_is_identical_to_v7_mechanism():
    f = field()
    store, _ = corrected(f, BASE)
    new = run(f, BASE, store)
    old = sg_v4.compute(f.a, f.m, 1.0, 1.0, BASE, 'img', {'add': [[30, 20]], 'remove': [[15, 15]]})
    assert new['results'][0][:2] == old['results'][0][:2] and new['audit_rows'] == old['audit_rows']


def test_detection_change_deactivates_with_reason():
    f = field()
    store, _ = corrected(f, BASE)
    auto = run(f, replace(BASE, count_min=130))                       # removes the dim granule from detection
    d = run(f, replace(BASE, count_min=130), store)
    assert d['corrections_status'].startswith('Inactive: detection changed (2 maxima now, 3 when corrected)')
    assert d['results'][0][:2] == auto['results'][0][:2] and d['applied_edits'] == {}


@pytest.mark.parametrize('ids,reason', [(('other', 'mask-sha'), 'image file changed'), (('sig-sha', 'other'), 'mask file changed')])
def test_replaced_image_or_mask_deactivates(ids, reason):
    f = field()
    store, _ = corrected(f, BASE)
    assert run(f, BASE, store, ids=ids)['corrections_status'] == f'Inactive: {reason}'


def test_no_corrections_status_none():
    assert run(field(), BASE, Store())['corrections_status'] == 'None'


def test_fingerprint_depends_on_points_only():
    p = np.array([[3, 4], [1, 2]])
    assert sc.fingerprint(p, (10, 10)) == sc.fingerprint(p[::-1], (10, 10))
    assert sc.fingerprint(p, (10, 10)) != sc.fingerprint(p[:1], (10, 10))
    assert sc.fingerprint(p, (10, 10)) != sc.fingerprint(p, (10, 11))
    assert sc.fingerprint(np.zeros((0, 2)), (10, 10)) == sc.fingerprint([], (10, 10))


# ---- Reapply valid points (explicit user action) ---------------------------------------------

def test_reapply_keeps_only_points_still_valid():
    f = field()
    store, _ = corrected(f, BASE)
    e = store.images['img'][0]
    e['remove'].append([15, 45]); e['add'] += [[40, 40], [0, 0]]       # (40,40) is detected; (0,0) is outside the cell
    s2 = replace(BASE, count_min=130)                                    # (15,45) no longer detected
    d = run(f, s2, store)
    src = store.inactive_sources('img', *IDS, d['auto_fingerprint'])
    assert len(src) == 1
    _, preview = store.reapply('img', src[0], *IDS, d['auto_fingerprint'], d['auto_peaks'], f.m, dry_run=True)
    assert preview == {'removals kept': 1, 'removals dropped': 1, 'additions kept': 1, 'additions dropped': 2}
    assert len(store.images['img']) == 1                                 # dry run changes nothing
    new, _ = store.reapply('img', src[0], *IDS, d['auto_fingerprint'], d['auto_peaks'], f.m)
    assert new['add'] == [[30, 20]] and new['remove'] == [[15, 15]] and new['origin'].startswith('Reapplied')
    assert e['remove'] == [[15, 15], [15, 45]]                           # source left untouched
    assert run(f, s2, store)['corrections_status'] == 'Applied (+1, -1)'
    assert run(f, BASE, store)['corrections_status'] == 'Applied (+3, -2)'   # original detection: original correction
    with pytest.raises(ValueError, match='already has corrections'):
        store.reapply('img', src[0], *IDS, d['auto_fingerprint'], d['auto_peaks'], f.m)


# ---- V7 files ---------------------------------------------------------------------------------

def v7_file(path, settings, key='img', edits=None):
    path.write_text(json.dumps({key: {sg_v4.signature(settings): edits or {'add': [[30, 20]], 'remove': [[15, 15]]}}}), encoding='utf-8')


def test_v7_file_converted_with_byte_identical_backup(tmp_path):
    p = tmp_path / sc.FILENAME
    v7_file(p, BASE)
    raw = p.read_bytes()
    store = Store.load(p)
    assert (tmp_path / sc.BACKUP).read_bytes() == raw and store.notes and store.images == {}
    store.save(p)
    assert json.loads(p.read_text(encoding='utf-8'))['schema'] == sc.SCHEMA
    Store.load(p)                                                        # new format: backup not rewritten
    assert (tmp_path / sc.BACKUP).read_bytes() == raw


def test_v7_entry_with_same_settings_is_migrated_and_gives_v7_result(tmp_path):
    f = field()
    p = tmp_path / sc.FILENAME
    v7_file(p, BASE)
    store = Store.load(p)
    d = run(f, BASE, store, v7=[sg_v4.signature(BASE)])
    old = sg_v4.compute(f.a, f.m, 1.0, 1.0, BASE, 'img', {'add': [[30, 20]], 'remove': [[15, 15]]})
    assert d['corrections_status'] == 'Applied (+1, -1)' and d['results'][0][:2] == old['results'][0][:2]
    assert store.legacy == {} and store.images['img'][0]['origin'] == 'V7 file (same settings)'


def test_v7_entry_with_other_settings_is_kept_and_reported(tmp_path):
    f = field()
    p = tmp_path / sc.FILENAME
    v7_file(p, replace(BASE, prominence=25))
    store = Store.load(p)
    d = run(f, BASE, store, v7=[sg_v4.signature(BASE)])
    assert d['corrections_status'] == 'Inactive: V7 corrections, original settings unknown'
    assert store.legacy and d['applied_edits'] == {}
    src = store.inactive_sources('img', *IDS, d['auto_fingerprint'])
    assert src[0][0] == 'legacy'
    store.reapply('img', src[0], *IDS, d['auto_fingerprint'], d['auto_peaks'], f.m)
    assert run(f, BASE, store)['corrections_status'] == 'Applied (+1, -1)' and store.legacy   # V7 entry still kept


def test_unknown_file_format_is_refused(tmp_path):
    p = tmp_path / sc.FILENAME
    p.write_text(json.dumps({'schema': 'Other/9'}), encoding='utf-8')
    with pytest.raises(ValueError, match='unknown corrections format'):
        Store.load(p)


# ---- Batch: real files, hashes, exports --------------------------------------------------------

@pytest.fixture
def data(tmp_path):
    d = tmp_path / 'input' / 'Alanine'
    d.mkdir(parents=True)
    for stem in ('ALA_1.1_001', 'ALA_1.1_002'):
        shutil.copy(ROOT / 'EXAMPLE' / 'Alanine' / f'{stem}.tif', d)
        shutil.copy(ROOT / 'EXAMPLE' / 'Alanine' / f'{stem}_seg.npy', d)
    return d.parent


def batch(folder, out, store, s):
    pp, log = sg_v4.scan(folder)
    sg_v4.batch(folder, pp, out, s, sg_v4.get_meta(folder, pp), log, edits=store)
    return json.loads((out / 'manifest.json').read_text(encoding='utf-8'))


def test_batch_applies_checks_files_and_reports(data, tmp_path):
    import sg_manifest
    s = sg_v4.Settings(prominence=3, threshold=45)
    pp, _ = sg_v4.scan(data)
    p = next(x for x in pp if x.signal.name == 'ALA_1.1_001.tif')
    a, m, sx, sy = sg_v4.load(p, s)
    d = sg_v4.compute(a, m, sx, sy, s, 'Alanine/ALA_1.1_001.tif')
    store = Store()
    e = store.entry_for_edit('Alanine/ALA_1.1_001.tif', sg_manifest.sha256(p.signal), sg_manifest.sha256(p.mask),
                             d['auto_fingerprint'], len(d['auto_peaks']))
    e['remove'].append(d['auto_peaks'][0].tolist())
    # Area threshold changed after correcting: still applied.
    m1 = batch(data, tmp_path / 'r1', store.copy(), replace(s, threshold=60))
    status = {i['image']: i['manual_corrections'] for i in m1['inputs']}
    assert status == {'Alanine/ALA_1.1_001.tif': 'Applied (+0, -1)', 'Alanine/ALA_1.1_002.tif': 'None'}
    assert m1['settings']['Manual correction images'] == 1
    # Signal file replaced (one byte appended): not applied, reason given.
    with open(p.signal, 'ab') as fh:
        fh.write(b'\0')
    m2 = batch(data, tmp_path / 'r2', store.copy(), s)
    assert {i['image']: i['manual_corrections'] for i in m2['inputs']}['Alanine/ALA_1.1_001.tif'] == 'Inactive: image file changed'
    assert m2['settings']['Manual correction images'] == 0
