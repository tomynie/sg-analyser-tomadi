"""Cell-mask corrections (V10.2), the rules of the Cellpose GUI, without any window (tested in tests/test_maskedit.py).

A mask is a 2D integer array: 0 = background, one label per cell. Same rules as the Cellpose 4 GUI:
- a new cell is drawn as a closed outline; it is filled, and cropped so that it never overlaps an existing cell;
- Ctrl+click deletes a cell; Ctrl+Y restores the last deleted one; Alt+click on two cells merges them;
- Ctrl+Z undoes the last change; Ctrl+0 clears every cell.
Saving: the file Tomadi reads for the image (_seg.npy if there is one, else _cp_masks.tif) is updated after a copy of
the previous version is kept in Tomadi_mask_history/ next to it (never deleted), and every save is checked by reading
the file back. Saves are recorded in tomadi_cellpose.json.
"""
import datetime
import json
import os
import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HISTORY = 'Tomadi_mask_history'


class Mask:
    """Editable mask with undo (Ctrl+Z) and restore of deleted cells (Ctrl+Y)."""
    LIMIT = 50

    def __init__(self, labels):
        a = np.asarray(labels)
        if a.ndim != 2 or a.dtype.kind not in 'uib':
            raise ValueError('2D integer mask expected.')
        self.m = a.astype(np.int32)
        self.undo_stack, self.removed = [], []
        self.changed = False

    def _push(self):
        self.undo_stack.append(self.m.copy())
        del self.undo_stack[:-self.LIMIT]
        self.changed = True

    def label_at(self, y, x):
        h, w = self.m.shape
        return int(self.m[y, x]) if 0 <= y < h and 0 <= x < w else 0

    def count(self):
        return int(np.count_nonzero(np.unique(self.m)))

    def draw(self, points, brush=1):
        """points: closed outline [(x, y), ...] in pixels. Fills it (plus the outline itself, brush pixels wide) on the
        background only. Returns the new label, or 0 if nothing was left after cropping."""
        if len(points) < 3:
            return 0
        h, w = self.m.shape
        img = Image.new('L', (w, h), 0)
        d = ImageDraw.Draw(img)
        pts = [(float(x), float(y)) for x, y in points]
        d.polygon(pts, fill=1, outline=1)
        if brush > 1:
            d.line(pts + [pts[0]], fill=1, width=int(brush), joint='curve')
        new = (np.asarray(img) > 0) & (self.m == 0)            # cropped: no overlap with existing cells
        if not new.any():
            return 0
        self._push()
        label = int(self.m.max()) + 1
        self.m[new] = label
        return label

    def delete(self, label):
        if label <= 0 or not (self.m == label).any():
            return False
        self._push()
        where = self.m == label
        self.removed.append((label, np.argwhere(where)))
        self.m[where] = 0
        return True

    def restore(self):
        """Ctrl+Y: puts back the last deleted cell (on pixels still free)."""
        while self.removed:
            label, px = self.removed.pop()
            free = self.m[px[:, 0], px[:, 1]] == 0
            if free.any():
                self._push()
                lab = label if not (self.m == label).any() else int(self.m.max()) + 1
                self.m[px[free, 0], px[free, 1]] = lab
                return True
        return False

    def merge(self, a, b):
        """Alt+click on two cells: b becomes part of a (the lower label is kept)."""
        if a <= 0 or b <= 0 or a == b:
            return False
        keep, gone = min(a, b), max(a, b)
        self._push()
        self.m[self.m == gone] = keep
        return True

    def clear(self):
        if not self.m.any():
            return False
        self._push()
        self.m[:] = 0
        return True

    def undo(self):
        if not self.undo_stack:
            return False
        self.m = self.undo_stack.pop()
        self.changed = True
        return True

    # ----- V10.3 tools (brush, eraser, cut, automatic clean-up)
    def paint(self, points, radius, label=0):
        """Brush: adds the stroke (disk of `radius` pixels along the points) to cell `label` (0 = a new cell), on the
        background only: never takes pixels from another cell. Returns the label painted, 0 if nothing changed."""
        stroke = stroke_mask(self.m.shape, points, radius) & (self.m == 0)
        if not stroke.any():
            return 0
        self._push()
        label = int(label) if label and (self.m == label).any() else int(self.m.max()) + 1
        self.m[stroke] = label
        return label

    def erase(self, points, radius, label=0):
        """Eraser: removes the stroke from cell `label` (0 = from every cell). Returns the number of pixels removed."""
        stroke = stroke_mask(self.m.shape, points, radius) & (self.m > 0)
        if label:
            stroke &= self.m == label
        n = int(stroke.sum())
        if n:
            self._push()
            self.m[stroke] = 0
        return n

    def cut(self, p0, p1, width=1):
        """Cut: a line from p0 to p1 (x, y) splits the cell(s) it crosses; each piece becomes its own cell (the
        largest keeps the label). The line pixels go to the background. Returns the number of new cells."""
        from scipy import ndimage as ndi
        line = stroke_mask(self.m.shape, [p0, p1], max(.5, width / 2)) & (self.m > 0)
        labels = [int(v) for v in np.unique(self.m[line]) if v]
        if not labels:
            return 0
        trial = self.m.copy()
        trial[line] = 0
        new, nxt = 0, int(self.m.max()) + 1
        for lab in labels:
            parts, n = ndi.label(trial == lab)
            if n < 2:
                continue
            sizes = np.bincount(parts.ravel())[1:]
            keep = int(np.argmax(sizes)) + 1
            for k in range(1, n + 1):
                if k != keep:
                    trial[parts == k] = nxt
                    nxt += 1
                    new += 1
        if not new:
            return 0                       # the line did not go across: nothing changed
        self._push()
        self.m = trial
        return new

    def clean(self, min_area=50):
        """Automatic clean-up: holes inside a cell filled, stray pieces of a cell (not touching its main part)
        removed, cells smaller than min_area pixels removed. Returns (holes filled px, pieces removed, cells removed)."""
        from scipy import ndimage as ndi
        out = self.m.copy()
        filled = pieces = small = 0
        for lab in [int(v) for v in np.unique(out) if v]:
            cell = out == lab
            parts, n = ndi.label(cell)
            if n > 1:
                sizes = np.bincount(parts.ravel())[1:]
                stray = cell & (parts != int(np.argmax(sizes)) + 1)
                out[stray] = 0
                pieces += n - 1
                cell = out == lab
            full = ndi.binary_fill_holes(cell) & (out == 0)
            if full.any():
                out[full] = lab
                filled += int(full.sum())
            if np.count_nonzero(out == lab) < min_area:
                out[out == lab] = 0
                small += 1
        if not (filled or pieces or small):
            return 0, 0, 0
        self._push()
        self.m = out
        return filled, pieces, small


def stroke_mask(shape, points, radius):
    """Pixels within `radius` of the polyline through points [(x, y), ...] (a round brush)."""
    h, w = shape
    img = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(img)
    pts = [(float(x), float(y)) for x, y in points]
    r = max(float(radius), .5)
    if len(pts) > 1:
        d.line(pts, fill=1, width=max(1, int(round(2 * r))), joint='curve')
    for x, y in pts:
        d.ellipse((x - r + .5, y - r + .5, x + r - .5, y + r - .5), fill=1)
    return np.asarray(img) > 0


def outlines(m):
    """Boolean outline pixels of every cell (4-neighbourhood border)."""
    m = np.asarray(m)
    edge = np.zeros(m.shape, bool)
    edge[:-1, :] |= m[:-1, :] != m[1:, :]
    edge[1:, :] |= m[1:, :] != m[:-1, :]
    edge[:, :-1] |= m[:, :-1] != m[:, 1:]
    edge[:, 1:] |= m[:, 1:] != m[:, :-1]
    return edge & (m > 0)


def relabel(m):
    """Labels 1..n in order of first appearance; keeps 0. Used before saving so labels stay compact."""
    m = np.asarray(m)
    u = np.unique(m)
    u = u[u > 0]
    lut = np.zeros(int(m.max()) + 1 if m.size else 1, np.int64)
    lut[u] = np.arange(1, len(u) + 1)
    return lut[m]


def load(path, trusted=True):
    """Labels from a _cp_masks.tif/.png or a Cellpose _seg.npy (pickle: only trusted lab files)."""
    p = Path(path)
    n = p.name.casefold()
    if n.endswith('_seg.npy'):
        if not trusted:
            raise PermissionError('Cellpose NPY files can execute code when loaded: confirm they are trusted.')
        d = np.load(p, allow_pickle=True).item()
        return np.asarray(d['masks'])
    if n.endswith(('.tif', '.tiff')):
        import tifffile
        return np.asarray(tifffile.imread(p))
    return np.asarray(Image.open(p))


def backup(path):
    """Copies the current file into Tomadi_mask_history/ next to it (kept forever). Returns the copy."""
    p = Path(path)
    hist = p.parent / HISTORY
    hist.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S_%f')
    dst = hist / f'{p.stem}__{stamp}{p.suffix}'
    shutil.copy2(p, dst)
    return dst


def save(path, m, source_image=None, keep_previous=True):
    """Writes the corrected mask into the file Tomadi reads for this image, after a backup of its previous version.
    _seg.npy: masks and outlines are updated, every other key of the Cellpose file is kept. TIFF: 16-bit labels with
    the image's pixel size (as sg_cellpose.write_mask). Verified by reading back. Returns the backup path.
    keep_previous=False: no new history copy (the editor keeps one copy per image and session, then autosaves)."""
    p = Path(path)
    m = relabel(m)
    if m.max() > 65535:
        raise ValueError('More than 65535 cells.')
    old = backup(p) if p.exists() and keep_previous else None
    tmp = p.with_name(p.stem + '.tmp' + p.suffix)
    if p.name.casefold().endswith('_seg.npy'):
        d = np.load(p, allow_pickle=True).item() if p.exists() else {}
        d['masks'] = m.astype(np.uint16 if m.max() < 65536 else np.uint32)
        d['outlines'] = (outlines(m) * m).astype(d['masks'].dtype)
        with open(tmp, 'wb') as f:
            np.save(f, d, allow_pickle=True)
        back = np.load(tmp, allow_pickle=True).item()['masks']
    elif p.suffix.lower() in ('.tif', '.tiff'):
        import tifffile
        kwargs, meta = {}, {'axes': 'YX'}
        if source_image is not None and Path(source_image).is_file():
            with tifffile.TiffFile(source_image) as f:
                tags = f.pages[0].tags
                if 'XResolution' in tags and 'YResolution' in tags:
                    kwargs['resolution'] = (tags['XResolution'].value, tags['YResolution'].value)
                    if 'ResolutionUnit' in tags:
                        kwargs['resolutionunit'] = int(tags['ResolutionUnit'].value)
                unit = (f.imagej_metadata or {}).get('unit')
                if unit:
                    meta['unit'] = unit
        tifffile.imwrite(tmp, m.astype(np.uint16), imagej=True, metadata=meta, photometric='minisblack', **kwargs)
        back = tifffile.imread(tmp)
    else:
        Image.fromarray(m.astype(np.uint16)).save(tmp, format='PNG')
        back = np.asarray(Image.open(tmp))
    if not np.array_equal(np.asarray(back).astype(np.int64), m.astype(np.int64)):
        tmp.unlink(missing_ok=True)
        raise IOError('Mask verification failed: the previous file is unchanged.')
    os.replace(tmp, p)
    return old


def record(folder, image, mask_file, cells, backup_path):
    """Adds the correction to tomadi_cellpose.json of the dataset folder (traceability)."""
    from sg_cellpose import LOG, SCHEMA, sha256
    folder = Path(folder)
    path = folder / LOG
    try:
        doc = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'schema': SCHEMA, 'runs': []}
    except (OSError, ValueError):
        doc = {'schema': SCHEMA, 'runs': []}
    rel = lambda p: os.path.relpath(p, folder).replace('\\', '/') if p else None
    doc.setdefault('corrections', []).append({
        'time': datetime.datetime.now().astimezone().isoformat(), 'image': rel(image), 'mask': rel(mask_file),
        'mask_sha256': sha256(mask_file), 'cells': int(cells), 'previous_version': rel(backup_path)})
    path.write_text(json.dumps(doc, indent=1), encoding='utf-8')
