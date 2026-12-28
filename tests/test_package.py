"""V10.2: the zip given to other people (tools/make_package.py) and the one-click installer."""
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from conftest import ROOT

pytestmark = pytest.mark.skipif(shutil.which('git') is None or not (ROOT / '.git').exists(), reason='needs the git repository')


def test_package_is_the_last_commit_without_local_files(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('make_package', ROOT / 'tools' / 'make_package.py')
    mp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mp)
    target = mp.build(tmp_path, allow_dirty=True)
    with zipfile.ZipFile(target) as z:
        names = z.namelist()
    top = names[0].split('/')[0]
    tracked = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split('\n')
    committed = set(subprocess.run(['git', 'ls-tree', '-r', '--name-only', 'HEAD'], cwd=ROOT, capture_output=True,
                                   text=True, check=True).stdout.split())
    files = {n[len(top) + 1:] for n in names if not n.endswith('/')}
    assert files == committed | {'models/LISEZ-MOI.txt'}
    assert not any(n.startswith(('.venv', 'dist', 'models/cp4')) or '__pycache__' in n for n in files)
    assert {'INSTALLER.bat', 'COMMENT_INSTALLER.txt', 'Tomadi.pyw', 'requirements-qt.txt'} <= files
    assert tracked


def test_installer_installs_the_new_interface_and_cellpose():
    text = (ROOT / 'INSTALLER.bat').read_bytes()
    assert b'\r\n' in text and text.decode('ascii')                         # cmd.exe: CRLF, plain ASCII
    s = text.decode('ascii')
    assert 'requirements-qt.txt' in s and 'requirements-cellpose.txt' in s and 'make_shortcut.py' in s
    assert 'INSTALLER.bat' in (ROOT / 'INSTALL.bat').read_text()             # old name: same installer
    assert {'dist/', 'models/'} <= set((ROOT / '.gitignore').read_text().split())   # 1.2 GB weights never versioned
