"""Manual corrections, tied to what the user actually saw (P0.6, fixes E5).

A correction (points added / removed) stays valid while three things are unchanged:
the signal image file, the Cellpose mask file, and the list of automatic maxima
it was made on. Settings that do not change the maxima (area threshold, split
method, Fiji folder...) therefore no longer deactivate corrections, and a
replaced image or mask is detected.

File ``tomhadi_manual_edits.json`` (schema TomadiCorrections/2)::

    {"schema": ..., "images": {image: [entry, ...]}, "legacy": {image: {v7_signature: {"add": [], "remove": []}}}}

entry = {signal_sha256, mask_sha256, auto_peaks_sha256, n_auto_peaks, add, remove, origin, created, modified}.
A V7 file is converted on load; its original bytes are kept in
``tomhadi_manual_edits.v7-backup.json``. V7 entries move from ``legacy`` to
``images`` only when they match the current settings (exactly what V7 applied)
or when the user explicitly re-applies them. Nothing is ever deleted silently.
"""
from pathlib import Path
import copy, datetime, hashlib, json
import numpy as np

SCHEMA = 'TomadiCorrections/2'
FILENAME = 'tomhadi_manual_edits.json'
BACKUP = 'tomhadi_manual_edits.v7-backup.json'


def fingerprint(auto_peaks, shape):
    """SHA-256 of the image shape and the sorted (y, x) automatic maxima."""
    pts = sorted(map(tuple, np.asarray(auto_peaks, dtype=np.int64).reshape(-1, 2).tolist()))
    h = hashlib.sha256(np.asarray(shape, dtype='<i8').tobytes())
    h.update(np.asarray(pts, dtype='<i4').reshape(-1, 2).tobytes())
    return h.hexdigest()


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _has(e):
    return bool(e.get('add') or e.get('remove'))


def applied_label(e):
    return f"Applied (+{len(e.get('add', []))}, -{len(e.get('remove', []))})"


class Store:
    def __init__(self, images=None, legacy=None):
        self.images = images or {}
        self.legacy = legacy or {}
        self.notes = []                                   # messages for the user (conversion, ...)

    # ---- file ----------------------------------------------------------------
    @classmethod
    def load(cls, path):
        path = Path(path)
        if not path.exists():
            return cls()
        raw = path.read_bytes()
        data = json.loads(raw.decode('utf-8'))
        if isinstance(data, dict) and data.get('schema') == SCHEMA:
            return cls(data.get('images', {}), data.get('legacy', {}))
        if not isinstance(data, dict) or 'schema' in data:
            raise ValueError(f'{path}: unknown corrections format')
        # V7 format: {image: {settings_signature: {"add": [...], "remove": [...]}}}
        backup = path.with_name(BACKUP)
        if not backup.exists():
            backup.write_bytes(raw)
        legacy = {k: {sig: {'add': list(e.get('add', [])), 'remove': list(e.get('remove', []))}
                      for sig, e in v.items() if _has(e)} for k, v in data.items()}
        store = cls({}, {k: v for k, v in legacy.items() if v})
        store.notes.append(f'V7 corrections file converted ({len(store.legacy)} image(s)); original kept as {backup.name}.')
        return store

    def save(self, path):
        path = Path(path)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps({'schema': SCHEMA, 'images': self.images, 'legacy': self.legacy}, indent=1), encoding='utf-8')
        tmp.replace(path)

    # ---- queries ----------------------------------------------------------------
    def has_any(self, key=None):
        keys = [key] if key is not None else set(self.images) | set(self.legacy)
        return any(any(_has(e) for e in self.images.get(k, [])) or bool(self.legacy.get(k)) for k in keys)

    def keys(self):
        return sorted(k for k in set(self.images) | set(self.legacy) if self.has_any(k))

    def find(self, key, signal, mask, fp):
        return next((e for e in self.images.get(key, []) if (e['signal_sha256'], e['mask_sha256'], e['auto_peaks_sha256']) == (signal, mask, fp)), None)

    # ---- edits ----------------------------------------------------------------
    def entry_for_edit(self, key, signal, mask, fp, n_auto, origin='manual'):
        e = self.find(key, signal, mask, fp)
        if e is None:
            e = {'signal_sha256': signal, 'mask_sha256': mask, 'auto_peaks_sha256': fp, 'n_auto_peaks': int(n_auto),
                 'add': [], 'remove': [], 'origin': origin, 'created': _now(), 'modified': _now()}
            self.images.setdefault(key, []).append(e)
        return e

    def touch(self, e):
        e['modified'] = _now()

    def clear(self, key):
        self.images.pop(key, None)
        self.legacy.pop(key, None)

    def migrate(self, key, signal, mask, fp, n_auto, v7_signatures):
        """Move V7 entries made with the current settings (what V7 would apply) to the new format."""
        for sig in [s for s in self.legacy.get(key, {}) if s in set(v7_signatures)]:
            if self.find(key, signal, mask, fp) is not None:
                continue                                  # a new-format correction already exists: keep V7 one apart
            old = self.legacy[key].pop(sig)
            e = self.entry_for_edit(key, signal, mask, fp, n_auto, origin='V7 file (same settings)')
            e['add'], e['remove'] = list(old['add']), list(old['remove'])
        if key in self.legacy and not self.legacy[key]:
            self.legacy.pop(key)

    def resolve(self, key, signal, mask, fp, n_auto, v7_signatures=()):
        """(edits to apply, status text). Never guesses: anything not matching exactly is inactive."""
        self.migrate(key, signal, mask, fp, n_auto, v7_signatures)
        e = self.find(key, signal, mask, fp)
        if e is not None and _has(e):
            return {'add': [list(p) for p in e['add']], 'remove': [list(p) for p in e['remove']]}, applied_label(e)
        others = [x for x in self.images.get(key, []) if _has(x) and x is not e]
        if others:
            if any(x['signal_sha256'] == signal and x['mask_sha256'] == mask for x in others):
                x = max((x for x in others if x['signal_sha256'] == signal and x['mask_sha256'] == mask), key=lambda x: x['modified'])
                return {}, f"Inactive: detection changed ({n_auto} maxima now, {x['n_auto_peaks']} when corrected)"
            if any(x['signal_sha256'] == signal for x in others):
                return {}, 'Inactive: mask file changed'
            return {}, 'Inactive: image file changed'
        if self.legacy.get(key):
            return {}, 'Inactive: V7 corrections, original settings unknown'
        return {}, 'None'

    def inactive_sources(self, key, signal, mask, fp):
        """Corrections of this image that do not apply now, most recent first (for 'Reapply valid points')."""
        out = [('entry', x) for x in sorted(self.images.get(key, []), key=lambda x: x['modified'], reverse=True)
               if _has(x) and (x['signal_sha256'], x['mask_sha256'], x['auto_peaks_sha256']) != (signal, mask, fp)]
        out += [('legacy', sig) for sig in self.legacy.get(key, {})]
        return out

    def reapply(self, key, source, signal, mask, fp, auto_peaks, m, dry_run=False):
        """Explicit user action: keep the points of an inactive correction that are still valid
        on the current detection. Removals kept only if that maximum still exists; additions kept
        only if not already detected and inside a cell. Returns (entry or None, report)."""
        kind, ref = source
        old = ref if kind == 'entry' else self.legacy[key][ref]
        auto = set(map(tuple, np.asarray(auto_peaks, dtype=int).reshape(-1, 2).tolist()))
        H, W = m.shape
        keep_rm = [list(p) for p in old['remove'] if tuple(p) in auto]
        keep_add = [list(p) for p in old['add'] if tuple(p) not in auto and 0 <= p[0] < H and 0 <= p[1] < W and m[p[0], p[1]] > 0]
        report = {'removals kept': len(keep_rm), 'removals dropped': len(old['remove']) - len(keep_rm),
                  'additions kept': len(keep_add), 'additions dropped': len(old['add']) - len(keep_add)}
        current = self.find(key, signal, mask, fp)
        if current is not None and _has(current):
            raise ValueError('This image already has corrections for the current detection. Clear them first.')
        if dry_run:
            return None, report
        e = self.entry_for_edit(key, signal, mask, fp, len(auto),
                                origin='Reapplied valid points from ' + (f"correction of {old.get('modified', '?')}" if kind == 'entry' else 'V7 file'))
        e['add'], e['remove'] = keep_add, keep_rm
        e['reapply_report'] = report                      # the source correction itself is left untouched
        return e, report

    def copy(self):
        return copy.deepcopy(self)
