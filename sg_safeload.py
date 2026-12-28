"""Safe reading of Cellpose ``*_seg.npy`` files.

A ``_seg.npy`` file is a pickled Python dict. ``np.load(..., allow_pickle=True)``
executes any code embedded in a pickle, so a malicious or corrupted file found
in a data folder could run commands on the lab PC. This loader only lets the
pickle rebuild numpy arrays, dtypes, scalars and plain Python containers; any
other object makes it raise ``UnsafeMaskFile`` before anything is executed.
"""
import io
import pickle
import numpy as np

_NUMPY_MODULES = ('numpy.core.multiarray', 'numpy._core.multiarray', 'numpy.core.numeric', 'numpy._core.numeric')
_ALLOWED = {('numpy', 'ndarray'), ('numpy', 'dtype')}
_ALLOWED |= {(m, n) for m in _NUMPY_MODULES for n in ('_reconstruct', 'scalar', '_frombuffer')}
_ALLOWED |= {('builtins', n) for n in ('list', 'dict', 'tuple', 'set', 'frozenset', 'slice', 'complex', 'bytearray',
                                       'int', 'float', 'str', 'bool', 'bytes')}
_ALLOWED |= {('collections', 'OrderedDict'), ('_codecs', 'encode')}   # _codecs.encode: bytes in protocol-2 pickles


class UnsafeMaskFile(ValueError):
    """The file contains something other than plain arrays and containers."""


class _Restricted(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in _ALLOWED:
            return super().find_class(module, name)
        if module.startswith('numpy') and name.startswith('dtype') or module == 'numpy.dtypes':
            return super().find_class(module, name)          # numpy >= 1.25 dtype classes (Float64DType, ...)
        raise UnsafeMaskFile(f'refused object {module}.{name}')


def load_npy_dict(path):
    """Return the dict stored in a pickled ``.npy`` file, refusing anything executable."""
    with open(path, 'rb') as f:
        try:
            version = np.lib.format.read_magic(f)
            reader = {(1, 0): np.lib.format.read_array_header_1_0, (2, 0): np.lib.format.read_array_header_2_0}.get(version)
            if reader is None:
                raise UnsafeMaskFile(f'unsupported .npy version {version}')
            shape, _, dtype = reader(f)
        except UnsafeMaskFile:
            raise
        except Exception as e:
            raise UnsafeMaskFile(f'not a valid .npy file ({e})') from None
        if dtype != np.dtype(object) or shape != ():
            raise UnsafeMaskFile(f'expected a Cellpose dict, found an array {dtype} {shape}')
        try:
            obj = _Restricted(io.BytesIO(f.read())).load()
        except UnsafeMaskFile:
            raise
        except Exception as e:
            raise UnsafeMaskFile(f'unreadable pickle: {type(e).__name__}: {e}') from None
    if isinstance(obj, np.ndarray) and obj.dtype == object and obj.shape == ():
        obj = obj.item()                                     # np.save wraps the dict in a 0-d object array
    if not isinstance(obj, dict):
        raise UnsafeMaskFile(f'expected a dict, found {type(obj).__name__}')
    return obj


def load_cellpose_masks(path):
    """Label image (2-D integer array) of a Cellpose ``_seg.npy`` file."""
    try:
        d = load_npy_dict(path)
    except UnsafeMaskFile as e:
        raise UnsafeMaskFile(f'{path}: not loaded for safety ({e}). Re-save the masks from Cellpose or export them as TIFF.') from None
    if 'masks' not in d:
        raise ValueError(f'{path}: no "masks" entry (keys: {", ".join(map(str, d))})')
    return np.asarray(d['masks'])
