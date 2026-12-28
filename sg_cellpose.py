"""Optional Cellpose module (V10): cell masks for the images of a dataset that have none.

Cellpose stays optional: nothing here is imported by the analysis, and Tomadi runs without PyTorch.
Same image preparation and the same default settings as the lab tool Cellpose_Auto_V4 (Cell pause/Cellpose_Auto_V4),
so a mask made here matches one made there with its defaults. Cellpose itself is not reimplemented.

Writes, next to each image, <image>_cp_masks.tif: 16-bit labels (0 = background, one label per cell), which
sg_v4.scan pairs with the image. It is written to a temporary file, read back and compared, then renamed; an existing
mask is never replaced. Every run is recorded in tomadi_cellpose.json (Cellpose / PyTorch versions, model, settings,
SHA-256 of each image and mask, number of cells), so the masks can be traced and redone.
No _seg.npy is written (a pickle file); open the TIFF in Cellpose or Fiji to correct a mask.
"""
import datetime
import hashlib
import inspect
import json
import os
import re
from pathlib import Path

import numpy as np
import tifffile as tif

import sg_v4

LOG = 'tomadi_cellpose.json'
SCHEMA = 'TomadiCellpose/1'
# Defaults of Cellpose_Auto_V4 (lab tool), kept identical on purpose.
DEFAULTS = {'cellprob': -1.0, 'flow': 0.4, 'diameter': None, 'niter': 200, 'lower': 1.0, 'upper': 99.0, 'min_size': 15,
            'batch': 8, 'model': 'Auto', 'device': 'Auto'}
LABELS = {'cellprob': 'Cellprob threshold', 'flow': 'Flow threshold (≤ 0: filter off)', 'diameter': 'Diameter (blank = auto)',
          'niter': 'Niter', 'lower': 'Normalisation percentile low', 'upper': 'Normalisation percentile high',
          'min_size': 'Min size (px)', 'batch': 'Batch size'}
PREFER = ('merged', 'generic', 'g3bp1')
# V10.2: the models offered (the 4 of Cellpose 4 + the lab's own training). 'Auto' (older settings files) = the default
# of the installed Cellpose (cpsam_v2 in Cellpose 4.2: models.CellposeModel(pretrained_model='cpsam_v2')).
HADI = 'Training HADI V1'
HADI_FILE = 'cp4_20261207_172719'            # weights trained by the lab on 2026-12-07 (Cellpose 4, 100 epochs)
MODELS = {'cpsam_v2 (Cellpose 4 default)': 'cpsam_v2', 'cpsam (first version)': 'cpsam', 'cpdino': 'cpdino',
          'cpdino-vitb': 'cpdino-vitb', HADI: HADI_FILE}      # image segmented when several exist: MERGED_MAX first, as in the lab tool


def available():
    """(True, 'Cellpose 4.x | PyTorch y') or (False, reason). Does not load a model."""
    try:
        from importlib.metadata import version
        import torch  # noqa: F401
        ver = version('cellpose')
    except Exception as e:
        return False, f'Cellpose is not installed ({type(e).__name__}). Run INSTALL_CELLPOSE.bat (about 1 GB, once).'
    if ver.split('.')[0] != '4':
        return False, f'Cellpose {ver} found: version 4.x is needed.'
    return True, f'Cellpose {ver} | PyTorch {torch.__version__} | ' + ('CUDA' if torch.cuda.is_available() else 'CPU only')


def clean(cfg):
    """Validated settings (same rules as Cellpose_Auto_V4). Raises ValueError."""
    out = dict(DEFAULTS)
    for k, v in (cfg or {}).items():
        if k not in DEFAULTS:
            continue
        if k in ('model', 'device'):
            out[k] = str(v).strip() or DEFAULTS[k]
        elif k == 'diameter':
            out[k] = None if v in (None, '') or (isinstance(v, str) and not v.strip()) else float(v)
        elif k in ('niter', 'min_size', 'batch'):
            out[k] = int(v)
        else:
            out[k] = float(v)
    if any(isinstance(v, float) and not np.isfinite(v) for v in out.values()) or not 0 <= out['lower'] < out['upper'] <= 100 \
            or out['niter'] < 1 or out['min_size'] < 1 or out['batch'] < 1 or (out['diameter'] is not None and out['diameter'] <= 0):
        raise ValueError('Invalid Cellpose settings.')
    if out['device'] not in ('Auto', 'CPU', 'GPU'):
        raise ValueError('Device must be Auto, CPU or GPU.')
    return out


def hadi_candidates():
    """Places where the Training HADI V1 weights are looked for, in order (the user can also pick the file once)."""
    here = Path(__file__).resolve().parent
    out = [here / 'models' / HADI_FILE]
    for root in (here.parent.parent, here.parent):          # 'Comptage des granules' and 'Création code'
        for pattern in (HADI_FILE, f'models/{HADI_FILE}', f'*/models/{HADI_FILE}', f'*/*/models/{HADI_FILE}'):
            out += sorted(root.glob(pattern))          # shallow: never walks into .venv
    return out


def find_hadi(saved=None):
    """Path of the HADI weights, or None. saved = path remembered in the user settings."""
    for p in ([Path(saved)] if saved else []) + hadi_candidates():
        if p.is_file() and p.stat().st_size > 1_000_000 and not p.name.endswith('.npy'):
            return p
    return None


def resolve_model(choice, hadi_path=None):
    """Value given to Cellpose for a model choice of the list (or an older setting such as 'Auto' or a file path)."""
    if choice in (None, '', 'Auto'):
        return 'Auto'
    if choice == HADI:
        p = find_hadi(hadi_path)
        if p is None:
            raise FileNotFoundError(f'Training HADI V1: weights file "{HADI_FILE}" not found (about 1 GB, in a "models" '
                                    'folder). Choose the file once with "Locate…".')
        return str(p)
    return MODELS.get(choice, choice)


def missing(folder, only=None):
    """Images of the dataset without a cell mask, one per image group (MERGED_MAX preferred), as Paths.
    Uses the same file rules as sg_v4.scan, so after segmentation scan pairs them."""
    folder = Path(folder)
    pairs, _ = sg_v4.scan(folder, only)
    if only:
        folder = folder.resolve()
    paired = {(p.signal.resolve().parent, sg_v4.classify(p.signal.stem)[0]) for p in pairs}
    groups = {}
    for p in sorted({p for r in (only or [folder]) for p in Path(r).rglob('*')}):
        if not p.is_file() or p.suffix.lower() not in ('.tif', '.tiff'):
            continue
        rel = p.relative_to(folder)
        if any(x.startswith(('SG_V', 'Fiji_Audit_')) or x in ('Control_images', 'Graphs', 'Fiji_work', 'Technical_data', 'Prism', 'Tomadi_mask_history')
               for x in rel.parts[:-1]):
            continue
        if re.search(r'_cp_masks$', p.stem, re.I):
            continue
        key, kind = sg_v4.classify(p.stem)
        if kind == 'ignore':
            continue
        groups.setdefault((p.resolve().parent, key), {}).setdefault(kind, []).append(p)
    masked = set()                                 # (folder, key) of every mask file, as scan reads them
    for parent in {k[0] for k in groups}:
        for m in parent.iterdir():
            n = m.name.casefold()
            if n.endswith('_seg.npy'):
                masked.add((parent, sg_v4.classify(m.name[:-8])[0]))
            elif re.search(r'_cp_masks\.(png|tiff?)$', n):
                masked.add((parent, sg_v4.classify(re.sub(r'_cp_masks$', '', m.stem, flags=re.I))[0]))
    out = []
    for (parent, key), g in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if (parent, key) in paired or (parent, key) in masked:
            continue                                   # paired, or a mask exists but the pair is ambiguous (scan reports it)
        kind = next(k for k in PREFER if k in g)
        if len(g[kind]) == 1:
            out.append(g[kind][0])
    return out


def view_image(signal):
    """Image shown while correcting the cells of a pair: its MERGED_MAX if there is one (cells are easier to see),
    else the signal image itself. Same grouping rule as scan (same folder, same classify key)."""
    signal = Path(signal)
    key = sg_v4.classify(signal.stem)[0]
    for kind in PREFER:
        for p in sorted(signal.parent.glob('*.tif*')):
            if p.is_file() and sg_v4.classify(p.stem) == (key, kind):
                return p
    return signal


def mask_path(image):
    return Path(image).with_name(Path(image).stem + '_cp_masks.tif')


def read_image(p):
    """Same preparation as Cellpose_Auto_V4.read_image: TIFF axes read explicitly (a Z-stack is refused), YXC with
    1 to 3 channels, global min-max scaling to 0-255 (as the Cellpose GUI display), padded to 3 channels."""
    with tif.TiffFile(p) as f:
        if len(f.series) != 1:
            raise ValueError('TIFF with several series: export a 2D MAX projection.')
        s = f.series[0]
        a = s.asarray()
        axes = list(s.axes)
    for i in reversed(range(len(axes))):
        if a.shape[i] == 1 and axes[i] not in 'YX':
            a = np.squeeze(a, axis=i)
            axes.pop(i)
    if 'Y' not in axes or 'X' not in axes or any(x not in 'YXCS' for x in axes) or len(axes) > 3:
        raise ValueError(f'2D projection expected, axes {"".join(axes)} {a.shape}.')
    order = [axes.index('Y'), axes.index('X')] + [i for i, x in enumerate(axes) if x not in 'YX']
    a = a.transpose(order)
    if a.ndim == 2:
        a = a[..., None]
    if a.ndim != 3 or not 1 <= a.shape[-1] <= 3:
        raise ValueError(f'2D image with 1 to 3 channels expected: {a.shape}.')
    if not np.isfinite(a).all():
        raise ValueError('Non-finite intensity.')
    a = a.astype(np.float32)
    lo, hi = float(a.min()), float(a.max())
    a -= lo
    if hi > lo:
        a *= 255 / (hi - lo)
    if a.shape[-1] < 3:
        a = np.pad(a, ((0, 0), (0, 0), (0, 3 - a.shape[-1])))
    return a


def labels(m):
    a = np.asarray(m)
    if a.ndim != 2 or a.dtype.kind not in 'uib' or a.size == 0 or a.min() < 0:
        raise ValueError('2D non-negative integer mask expected.')
    if a.max() > 65535:
        raise ValueError('More than 65535 cells: a 16-bit mask would lose labels.')
    return a.astype(np.uint16)


def write_mask(path, m, source):
    """16-bit label TIFF with the image's pixel size; verified, never replaces an existing file."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(f'{path.name} already exists: kept, not replaced.')
    m = labels(m)
    kwargs, meta = {}, {'axes': 'YX'}
    with tif.TiffFile(source) as f:
        tags = f.pages[0].tags
        if 'XResolution' in tags and 'YResolution' in tags:
            kwargs['resolution'] = (tags['XResolution'].value, tags['YResolution'].value)
            if 'ResolutionUnit' in tags:
                kwargs['resolutionunit'] = int(tags['ResolutionUnit'].value)
        unit = (f.imagej_metadata or {}).get('unit')
        if unit:
            meta['unit'] = unit
    tmp = path.with_name(path.stem + '.tmp.tif')
    tif.imwrite(tmp, m, imagej=True, metadata=meta, photometric='minisblack', **kwargs)
    if not np.array_equal(tif.imread(tmp), m):
        tmp.unlink(missing_ok=True)
        raise IOError('Mask verification failed.')
    if path.exists():
        tmp.unlink(missing_ok=True)
        raise FileExistsError(f'{path.name} appeared meanwhile: kept, not replaced.')
    os.replace(tmp, path)
    return path


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


class Segmenter:
    """Loads the model once; segment(image path) -> label array. model_factory/eval are for tests."""
    def __init__(self, cfg, model=None):
        self.cfg = clean(cfg)
        if model is not None:
            self.model, self.info = model, {'cellpose': 'test', 'torch': 'test', 'device': 'test', 'model': 'test'}
            return
        import torch
        from cellpose import models
        from importlib.metadata import version
        ver = version('cellpose')
        if ver.split('.')[0] != '4':
            raise RuntimeError(f'Cellpose {ver} found: version 4.x is needed.')
        cuda = torch.cuda.is_available()
        gpu = self.cfg['device'] == 'GPU' or (self.cfg['device'] == 'Auto' and cuda)
        if gpu and not cuda:
            raise RuntimeError('CUDA is not available: choose Auto or CPU.')
        name = self.cfg['model']
        if name != 'Auto' and not Path(name).is_file() and name not in MODELS.values():
            raise ValueError('Unknown model: ' + name)
        self.model = models.CellposeModel(gpu=gpu, **({} if name == 'Auto' else {'pretrained_model': name}))
        self.info = {'cellpose': ver, 'torch': torch.__version__, 'device': str(self.model.device),
                     'model': str(getattr(self.model, 'pretrained_model', name))}

    def segment(self, path):
        c = self.cfg
        image = read_image(path)
        kwargs = dict(channel_axis=-1, do_3D=False, diameter=c['diameter'], flow_threshold=c['flow'],
                      cellprob_threshold=c['cellprob'], normalize={'normalize': True, 'percentile': [c['lower'], c['upper']]},
                      niter=c['niter'], min_size=c['min_size'], batch_size=c['batch'])
        sig = inspect.signature(self.model.eval)
        unsupported = set(kwargs) - set(sig.parameters)
        if unsupported and not any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values()):
            raise RuntimeError(f'Cellpose API not compatible: {sorted(unsupported)}')
        try:
            import torch
            ctx = torch.inference_mode()
        except ImportError:
            import contextlib
            ctx = contextlib.nullcontext()
        with ctx:
            result = self.model.eval(image, **kwargs)
        m = labels(result[0])
        if m.shape != image.shape[:2]:
            raise ValueError(f'Mask size {m.shape} differs from image {image.shape[:2]}.')
        return m


def run(folder, images, cfg=None, progress=lambda i, n, msg: None, stop=lambda: False, segmenter=None):
    """Segments the images (Paths) and writes their masks. Returns the run record (also appended to tomadi_cellpose.json).
    An image that fails is reported with its error; the others continue."""
    folder = Path(folder)
    seg = segmenter or Segmenter(cfg)
    rec = {'schema': SCHEMA, 'started': datetime.datetime.now().astimezone().isoformat(), **seg.info, 'settings': seg.cfg,
           'images': []}
    for i, p in enumerate(images):
        if stop():
            rec['stopped'] = True
            break
        p = Path(p)
        rel = os.path.relpath(p, folder).replace('\\', '/')
        progress(i, len(images), f'Cellpose {i + 1}/{len(images)}: {p.name}')
        entry = {'image': rel, 'image_sha256': sha256(p)}
        try:
            m = seg.segment(p)
            out = write_mask(mask_path(p), m, p)
            entry.update(mask=os.path.relpath(out, folder).replace('\\', '/'), mask_sha256=sha256(out),
                         cells=int(np.count_nonzero(np.unique(m))), status='done' if m.max() else 'empty')
        except Exception as e:
            entry.update(status='error', error=f'{type(e).__name__}: {e}')
        rec['images'].append(entry)
    progress(len(images), len(images), 'Cellpose finished')
    rec['finished'] = datetime.datetime.now().astimezone().isoformat()
    path = folder / LOG
    try:
        doc = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'schema': SCHEMA, 'runs': []}
        if not isinstance(doc.get('runs'), list):
            doc = {'schema': SCHEMA, 'runs': []}
    except (OSError, ValueError):
        doc = {'schema': SCHEMA, 'runs': []}
    doc['runs'].append(rec)
    path.write_text(json.dumps(doc, indent=1), encoding='utf-8')
    return rec


def summary(rec):
    done = [e for e in rec['images'] if e['status'] == 'done']
    empty = [e for e in rec['images'] if e['status'] == 'empty']
    err = [e for e in rec['images'] if e['status'] == 'error']
    lines = [f'{len(done)} image(s) segmented ({sum(e["cells"] for e in done)} cells), {len(empty)} without any cell, '
             f'{len(err)} error(s).']
    lines += [f'No cell found: {e["image"]}' for e in empty]
    lines += [f'Error: {e["image"]}: {e["error"]}' for e in err]
    lines.append('Check the masks (Cellpose outlines in the viewer) before the batch: they decide which granules belong to which cell.')
    return '\n'.join(lines)
