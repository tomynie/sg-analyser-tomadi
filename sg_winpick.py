"""Several folders at once (V10): the Windows Explorer folder picker with multi-select (IFileOpenDialog,
no extra package; adapted from Cellpose_Auto_V4/native_windows.py). Elsewhere, or if Windows refuses,
pick_folders_fallback asks for one folder at a time with Tk."""
import os
import uuid
from pathlib import Path


def pick_folders(owner, title='Select folders (Ctrl or Shift for several)', initial=None):
    """List of chosen folders; [] if cancelled. Raises OSError if the native dialog is unavailable."""
    if os.name != 'nt':
        raise OSError('Windows native picker unavailable on this platform')
    import ctypes as c
    from ctypes import wintypes as w
    HR, P, UINT = c.c_long, c.c_void_p, w.UINT

    class GUID(c.Structure):
        _fields_ = [('Data1', c.c_uint32), ('Data2', c.c_uint16), ('Data3', c.c_uint16), ('Data4', c.c_ubyte * 8)]

    def guid(s):
        return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)

    def check(hr):
        if hr < 0:
            raise OSError(f'Windows COM HRESULT 0x{hr & 0xffffffff:08X}')

    def method(obj, index, result, *args):
        vt = c.cast(obj, c.POINTER(c.POINTER(P))).contents
        return c.WINFUNCTYPE(result, P, *args)(vt[index])

    def release(obj):
        if obj.value:
            method(obj, 2, w.ULONG)(obj)
    ole, shell = c.WinDLL('ole32'), c.WinDLL('shell32')
    ole.CoInitializeEx.argtypes = [P, w.DWORD]; ole.CoInitializeEx.restype = HR
    ole.CoUninitialize.argtypes = []; ole.CoUninitialize.restype = None
    ole.CoCreateInstance.argtypes = [c.POINTER(GUID), P, w.DWORD, c.POINTER(GUID), c.POINTER(P)]; ole.CoCreateInstance.restype = HR
    ole.CoTaskMemFree.argtypes = [P]; ole.CoTaskMemFree.restype = None
    shell.SHCreateItemFromParsingName.argtypes = [w.LPCWSTR, P, c.POINTER(GUID), c.POINTER(P)]
    shell.SHCreateItemFromParsingName.restype = HR
    check(ole.CoInitializeEx(None, 2 | 4))          # STA, as the Tk thread
    dlg, array, folder = P(), P(), P()
    try:
        check(ole.CoCreateInstance(c.byref(guid('DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7')), None, 1,
                                   c.byref(guid('D57C7288-D4AD-4768-BE02-9D969532D960')), c.byref(dlg)))
        flags = w.DWORD()
        check(method(dlg, 10, HR, c.POINTER(w.DWORD))(dlg, c.byref(flags)))
        # PICKFOLDERS | FORCEFILESYSTEM | ALLOWMULTISELECT | PATHMUSTEXIST | NOCHANGEDIR
        check(method(dlg, 9, HR, w.DWORD)(dlg, flags.value | 0x20 | 0x40 | 0x200 | 0x800 | 0x8))
        check(method(dlg, 17, HR, w.LPCWSTR)(dlg, title))
        check(method(dlg, 18, HR, w.LPCWSTR)(dlg, 'Open these folders'))
        if initial and Path(initial).is_dir():
            hr = shell.SHCreateItemFromParsingName(str(initial), None, c.byref(guid('43826D1E-E718-42EE-BC55-A1E261C37BFE')),
                                                   c.byref(folder))
            if hr >= 0:
                method(dlg, 12, HR, P)(dlg, folder)
        hr = method(dlg, 3, HR, w.HWND)(dlg, owner)
        if hr & 0xffffffff == 0x800704c7:          # cancelled
            return []
        check(hr)
        check(method(dlg, 27, HR, c.POINTER(P))(dlg, c.byref(array)))
        count = w.DWORD()
        check(method(array, 7, HR, c.POINTER(w.DWORD))(array, c.byref(count)))
        result = []
        for i in range(count.value):
            item, name = P(), P()
            try:
                check(method(array, 8, HR, w.DWORD, c.POINTER(P))(array, i, c.byref(item)))
                check(method(item, 5, HR, UINT, c.POINTER(P))(item, 0x80058000, c.byref(name)))
                if name.value:
                    result.append(c.wstring_at(name))
            finally:
                if name.value:
                    ole.CoTaskMemFree(name)
                release(item)
        return result
    finally:
        release(array); release(folder); release(dlg); ole.CoUninitialize()


def pick_folders_fallback(askdirectory, askyesno):
    """One folder at a time (Tk dialogs), until the person says they are done."""
    out = []
    while True:
        f = askdirectory(title=f'Folder {len(out) + 1} with TIFF and Cellpose masks (Cancel when done)')
        if not f:
            return out
        out.append(f)
        if not askyesno('Several folders', f'{len(out)} folder(s) selected. Add another folder?'):
            return out


def window_handle(root):
    import ctypes as c
    from ctypes import wintypes as w
    user = c.WinDLL('user32')
    user.GetAncestor.argtypes = [w.HWND, w.UINT]; user.GetAncestor.restype = w.HWND
    root.update_idletasks()
    return user.GetAncestor(root.winfo_id(), 2) or root.winfo_id()


def common_root(folders):
    """Folder holding all chosen folders (their relative paths keep the folder names, e.g. Alanine/...).
    Raises ValueError when there is none (different drives) or when a folder is inside another one."""
    paths = [Path(f).resolve() for f in folders]
    if len(set(paths)) != len(paths):
        raise ValueError('The same folder was chosen twice.')
    for a in paths:
        for b in paths:
            if a != b and a in b.parents:
                raise ValueError(f'"{b.name}" is inside "{a.name}": choose one or the other.')
    try:
        root = Path(os.path.commonpath([str(p) for p in paths]))
    except ValueError:
        raise ValueError('The folders are on different drives: put them under one folder first.') from None
    if len(paths) == 1:
        return paths[0]
    return root
