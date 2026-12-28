"""V10.2: split a Leica .lif file (straight from the microscope) into one folder per condition, ready for Tomadi.

For every image ("Ctrl 1.1", "Gly 2.2"...) three TIFFs are written, named like the lab's Fiji exports so that the
rest of Tomadi reads them unchanged:
    <image>_MERGED_MAX_<lif name>.tif       maximum projection of every channel (ImageJ composite)
    <image>_G3BP1_MAX_<lif name>.tif        maximum projection of the G3BP1 channel only
    <image>_ORIGINAL_ZSTACK_<lif name>.tif  every plane, untouched (ImageJ hyperstack Z, C, Y, X)
The <lif name> ("12.9.2026 As") carries the date and the technique, so every file can be identified on its own.
Layout:  <lif name>/<Condition> <lif name>/<files>,  plus tomadi_lif_import.json (what was done, from what).

The pixels are copied, never rescaled: same bit depth, same values (the maximum projection only takes, for each
pixel, the brightest plane). The calibration comes from the .lif: pixel size = length / (number of pixels - 1),
which is what Leica LAS X and Fiji (Bio-Formats) give.

Reader written from the published LIF layout (no extra package): a header block holding an XML description
(UTF-16), then one memory block per data set:
    int32 0x70 | int32 length | byte 0x2A | size (int32 in version 1, int64 in version 2) | byte 0x2A |
    int32 n | UTF-16 block id (n characters) | data (size bytes)
Each image of the XML names its memory block and gives, per channel and per dimension, the byte offset of one step
("BytesInc"), so any pixel is read as  base + c*inc_c + x*inc_x + y*inc_y + z*inc_z.
"""
from pathlib import Path
import datetime, json, re, struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
import numpy as np

KINDS = ('MERGED_MAX', 'G3BP1_MAX', 'ORIGINAL_ZSTACK')
DIM = {1: 'x', 2: 'y', 3: 'z', 4: 't', 10: 'tile'}
LUT_RGB = {'red': (1, 0, 0), 'green': (0, 1, 0), 'blue': (0, 0, 1), 'gray': (1, 1, 1), 'grey': (1, 1, 1),
           'cyan': (0, 1, 1), 'magenta': (1, 0, 1), 'yellow': (1, 1, 0)}


@dataclass
class Channel:
    lut: str
    bits: int
    inc: int
    dye: str = ''


@dataclass
class Image:
    name: str                 # name in LAS X ("Ctrl 1.1")
    path: str                 # folders above it in the .lif ("12.9.2026 As/Ctrl 1.1")
    block: str
    size: int
    channels: list
    dims: dict                # {'x': (n, inc, length_m), ...}
    problem: str = ''         # why it cannot be exported ('' = fine)
    extra: dict = field(default_factory=dict)

    @property
    def shape(self):
        return tuple(self.dims.get(k, (1, 0, 0))[0] for k in ('z', 'y', 'x'))

    def pixel_um(self, axis='x'):
        n, _, length = self.dims.get(axis, (1, 0, 0))
        return length * 1e6 / (n - 1) if n > 1 and length > 0 else None

    @property
    def dtype(self):
        return np.uint8 if max(c.bits for c in self.channels) <= 8 else np.uint16


def _header(f):
    magic, _ = struct.unpack('<ii', f.read(8))
    if magic != 0x70 or f.read(1) != b'\x2a':
        raise ValueError('Not a Leica .lif file (bad header).')
    n = struct.unpack('<i', f.read(4))[0]
    return f.read(2 * n).decode('utf-16-le')


def read_xml(path):
    with open(path, 'rb') as f:
        return _header(f)


def blocks(path, version):
    """{block id: (data offset, size)}, by walking the memory blocks (the data is skipped, not read)."""
    out = {}
    with open(path, 'rb') as f:
        end = f.seek(0, 2)
        f.seek(0)
        _header(f)
        while f.tell() < end:
            head = f.read(9)
            if len(head) < 9:
                break
            magic, _, star = struct.unpack('<iiB', head)
            if magic != 0x70 or star != 0x2a:
                raise ValueError(f'Damaged .lif file: unexpected bytes at offset {f.tell() - 9}.')
            size = struct.unpack('<q' if version >= 2 else '<i', f.read(8 if version >= 2 else 4))[0]
            if f.read(1) != b'\x2a':
                raise ValueError('Damaged .lif file: memory block header.')
            n = struct.unpack('<i', f.read(4))[0]
            key = f.read(2 * n).decode('utf-16-le')
            out[key] = (f.tell(), size)
            f.seek(size, 1)
    return out


def _f(e, key, default=0.0):
    try:
        return float(e.get(key, default))
    except (TypeError, ValueError):
        return default


def images(path):
    """Every image of the .lif, in the order of LAS X. Images that cannot be exported carry a `problem`."""
    xml = read_xml(path)
    root = ET.fromstring(xml)
    version = int(root.get('Version', '2') or 2)
    out = []

    def walk(element, parents):
        name = element.get('Name', '')
        data = element.find('Data/Image')
        memory = element.find('Memory')
        here = parents + [name]
        if data is not None and memory is not None and int(memory.get('Size', '0') or 0) > 0:
            desc = data.find('ImageDescription')
            chans = []
            for c in desc.findall('Channels/ChannelDescription'):
                chans.append(Channel(c.get('LUTName', ''), int(c.get('Resolution', '8')), int(c.get('BytesInc', '0'))))
            dims = {}
            for d in desc.findall('Dimensions/DimensionDescription'):
                dims[DIM.get(int(d.get('DimID')), 'dim' + d.get('DimID'))] = (int(d.get('NumberOfElements')), int(d.get('BytesInc')), _f(d, 'Length'))
            dyes = [d.get('DyeName', '') for d in element.iter('WideFieldChannelInfo')] or \
                   [s.get('DyeName', '') for s in element.iter('MultiBand') if s.get('DyeName')]
            for c, dye in zip(chans, dyes):
                c.dye = dye
            img = Image(safe(name), '/'.join(here), memory.get('MemoryBlockID'), int(memory.get('Size')), chans, dims)
            extra = [k for k, (n, _, _) in dims.items() if k not in ('x', 'y', 'z') and n > 1]
            if extra:
                img.problem = 'has ' + ' and '.join(f'{dims[k][0]} {k}' for k in extra) + ' (only single-position Z-stacks are split)'
            elif not chans or 'x' not in dims or 'y' not in dims:
                img.problem = 'no image data'
            elif any(c.bits > 16 for c in chans):
                img.problem = 'more than 16 bits per pixel'
            out.append(img)
        for child in element.findall('Children/Element'):
            walk(child, here)

    for top in root.iter('Element'):
        walk(top, [])
        break
    return out, version


def pixels(path, img, offsets):
    """Array (Z, C, Y, X) of an image, read straight from the file (values unchanged)."""
    start, size = offsets[img.block]
    if size < img.size:
        raise ValueError(f'{img.name}: data block shorter than announced (file truncated?).')
    dt = np.dtype(img.dtype).newbyteorder('<')
    item = dt.itemsize
    nz, inc_z, _ = img.dims.get('z', (1, 0, 0))
    ny, inc_y, _ = img.dims['y']
    nx, inc_x, _ = img.dims['x']
    span = max(c.inc for c in img.channels) + (nz - 1) * inc_z + (ny - 1) * inc_y + (nx - 1) * inc_x + item
    if span > size:
        raise ValueError(f'{img.name}: the description does not fit the data block.')
    raw = np.memmap(path, dtype=np.uint8, mode='r', offset=start, shape=(span,))
    planes = []
    for c in img.channels:
        view = np.lib.stride_tricks.as_strided(raw[c.inc:].view(np.uint8), shape=(nz, ny, nx, item),
                                               strides=(inc_z or 1, inc_y, inc_x, 1))
        planes.append(np.ascontiguousarray(view).view(dt).reshape(nz, ny, nx))
    del raw
    return np.stack(planes, axis=1).astype(img.dtype, copy=False)


def g3bp1_channel(img):
    """Index of the G3BP1 channel: the green one (Alexa 488 in the lab's acquisitions). None when unclear."""
    green = [i for i, c in enumerate(img.channels) if c.lut.casefold() == 'green' or '488' in c.dye]
    if len(green) == 1:
        return green[0]
    return 1 if len(img.channels) == 2 and not green else None


def safe(name):
    """Image name usable in a Windows file name (LAS X allows trailing spaces and characters like / or :)."""
    name = ''.join('-' if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name)
    return re.sub(r'\s+', ' ', name).strip(' .') or 'image'


def label(stem):
    """Folder/file label of a .lif: its name without spaces at the ends ("12.9.2026 As ")."""
    return safe(stem)


def _luts(img):
    out = []
    for c in img.channels:
        r, g, b = LUT_RGB.get(c.lut.casefold(), (1, 1, 1))
        ramp = np.arange(256, dtype=np.uint8)
        out.append(np.stack([ramp * r, ramp * g, ramp * b]).astype(np.uint8))
    return out


def write_tifs(folder, img, data, tag, channel):
    """The three TIFFs of one image. Returns their paths. Written to a temporary name first, then renamed."""
    import tifffile
    px = img.pixel_um('x') or 1.0
    py = img.pixel_um('y') or px
    pz = img.pixel_um('z')
    res = (1 / px, 1 / py)
    meta = {'unit': 'micron'}
    if pz:
        meta['spacing'] = pz
    mx = data.max(axis=0)                                     # (C, Y, X) maximum projection
    files = {
        'MERGED_MAX': (mx, {**meta, 'axes': 'CYX', 'mode': 'composite', 'LUTs': _luts(img)}),
        'G3BP1_MAX': (mx[channel], {**meta, 'axes': 'YX'}),
        'ORIGINAL_ZSTACK': (data, {**meta, 'axes': 'ZCYX', 'mode': 'grayscale'}),
    }
    out = []
    for kind in KINDS:
        array, m = files[kind]
        target = Path(folder) / f'{img.name}_{kind}_{tag}.tif'
        tmp = target.with_name(target.name + '.part')
        tifffile.imwrite(tmp, array, imagej=True, resolution=res, metadata=m)
        tmp.replace(target)
        out.append(target)
    return out


def _conditions_files(root, folders, names, tag):
    import csv
    rows = {}
    for image, c in names.items():
        rows.setdefault(c, []).append(f'{image}_G3BP1_MAX_{tag}.tif')
    with open(root / 'conditions.csv', 'w', newline='', encoding='utf-8') as h:
        w = csv.writer(h)
        w.writerow(['Image', 'Condition', 'Replicate'])
        for c, files in rows.items():
            for f in files:
                w.writerow([f'{folders[c].name}/{f}', c, ''])
    for c, files in rows.items():
        with open(folders[c] / 'conditions.csv', 'w', newline='', encoding='utf-8') as h:
            w = csv.writer(h)
            w.writerow(['Image', 'Condition', 'Replicate'])
            for f in files:
                w.writerow([f, c, ''])


def plan(path, custom=None):
    """What a split would do, without writing: [(image, condition detection)] and the images skipped.
    custom: condition spellings confirmed by the lab (sg_v4.condition_aliases())."""
    import sg_conditions
    found, _ = images(path)
    seen = {}
    for img in found:                       # two images with the same name in LAS X: "Ctrl 1.1", "Ctrl 1.1 (2)"
        k = seen[img.name.casefold()] = seen.get(img.name.casefold(), 0) + 1
        if k > 1:
            img.name = f'{img.name} ({k})'
    rows = [(img, sg_conditions.detect(Path(img.name + '.tif'), custom)) for img in found if not img.problem]
    return rows, [img for img in found if img.problem]


def split(path, out_root=None, conditions=None, channel=None, progress=None, custom=None):
    """Split the .lif. conditions: {image name: condition} for the images whose condition was not found or was
    corrected by the user. channel: G3BP1 channel index for every image (None = the green one).
    Returns (root folder, {condition: folder}, summary dict). Never overwrites: a new root is made if needed."""
    path = Path(path)
    tag = label(path.stem)
    found, version = images(path)
    offsets = blocks(path, version)
    rows, skipped = plan(path, custom)
    conditions = dict(conditions or {})
    names = {}
    for img, det in rows:
        c = conditions.get(img.name) or det.condition
        if not c or det.status in ('ambiguous', 'unknown', 'conflict') and img.name not in conditions:
            raise ValueError(f'Condition of "{img.name}" not known: choose it first.')
        names[img.name] = c
    base = Path(out_root) if out_root else path.parent
    root = base / tag
    k = 2
    while root.exists() and any(root.iterdir()):
        root = base / f'{tag} ({k})'; k += 1
    root.mkdir(parents=True, exist_ok=True)
    folders, written, log = {}, [], []
    for i, (img, det) in enumerate(rows, 1):
        c = names[img.name]
        ch = channel if channel is not None else g3bp1_channel(img)
        if ch is None or ch >= len(img.channels):
            raise ValueError(f'{img.name}: cannot tell which channel is G3BP1; choose it.')
        folder = folders.setdefault(c, root / f'{c} {tag}')
        folder.mkdir(exist_ok=True)
        if progress:
            progress(i, len(rows), img.name)
        data = pixels(path, img, offsets)
        written += write_tifs(folder, img, data, tag, ch)
        log.append({'image': img.name, 'lif_path': img.path, 'condition': c, 'condition_found_by': det.status if img.name not in conditions else 'user',
                    'shape_zcyx': list(data.shape), 'bits': max(x.bits for x in img.channels), 'g3bp1_channel': ch,
                    'channels': [{'lut': x.lut, 'dye': x.dye} for x in img.channels],
                    'pixel_um': img.pixel_um('x'), 'z_step_um': img.pixel_um('z')})
    summary = {'source': str(path), 'source_bytes': path.stat().st_size, 'label': tag,
               'date': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
               'images': log, 'skipped': [{'image': s.name, 'reason': s.problem} for s in skipped],
               'files_per_image': [f'<image>_{k}_{tag}.tif' for k in KINDS]}
    # The conditions chosen here are written where Tomadi reads them first (conditions.csv: Image, Condition), in the
    # root (several folders opened together) and in each condition folder (one folder opened alone): never asked again.
    _conditions_files(root, folders, names, tag)
    (root / 'tomadi_lif_import.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
    return root, folders, summary
