"""Builds the zip to give Tomadi to someone else (V10.2):  dist/SG_Analyser_Tomadi_V10_<date>_<commit>.zip

    .venv\\Scripts\\python.exe tools\\make_package.py              (or double-click MAKE_PACKAGE.bat)
    .venv\\Scripts\\python.exe tools\\make_package.py --with-hadi  (adds the Training HADI V1 weights, 1.2 GB)

Content = exactly the last commit (git archive): never this PC's .venv, caches, results or private settings, and
never uncommitted changes (refused unless --allow-dirty). Plus an empty "models" folder that tells where to put the
weights, and the weights themselves with --with-hadi. The zip is checked by reading it back.
"""
import argparse
import datetime
import io
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MODELS_README = """Dossier du modele Training HADI V1
==================================
Copie ici le fichier cp4_20261207_172719 (sans extension, environ 1,2 Go).
Tomadi le trouve tout seul (page Cells, modele "Training HADI V1").
"""


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, check=True).stdout


def build(out_dir=None, with_hadi=False, allow_dirty=False):
    dirty = git('status', '--porcelain', '--untracked-files=no').decode().strip()
    if dirty and not allow_dirty:
        raise SystemExit('Uncommitted changes: commit them first (the package is the last commit).\n' + dirty)
    commit = git('rev-parse', '--short', 'HEAD').decode().strip()
    name = f'SG_Analyser_Tomadi_V10_{datetime.date.today():%Y-%m-%d}_{commit}'
    out_dir = Path(out_dir or ROOT / 'dist')
    out_dir.mkdir(exist_ok=True)
    target = out_dir / f'{name}.zip'
    hadi = None
    if with_hadi:
        import sg_cellpose
        hadi = sg_cellpose.find_hadi()
        if hadi is None:
            raise SystemExit('Training HADI V1 weights not found on this PC.')
    archive = zipfile.ZipFile(io.BytesIO(git('archive', '--format=zip', f'--prefix={name}/', 'HEAD')))
    tmp = target.with_suffix('.part')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for info in archive.infolist():
            z.writestr(info, archive.read(info))
        z.writestr(f'{name}/models/LISEZ-MOI.txt', MODELS_README)
        if hadi is not None:
            z.write(hadi, f'{name}/models/{Path(hadi).name}', compress_type=zipfile.ZIP_STORED)
    with zipfile.ZipFile(tmp) as z:                       # read back: every file present and intact
        bad = z.testzip()
        names = set(z.namelist())
    if bad:
        raise SystemExit(f'Damaged entry in the zip: {bad}')
    for must in ('INSTALLER.bat', 'Tomadi.pyw', 'sg_qt.py', 'requirements-qt.txt', 'COMMENT_INSTALLER.txt', 'models/LISEZ-MOI.txt'):
        if f'{name}/{must}' not in names:
            raise SystemExit(f'Missing in the package: {must}')
    if any('/.venv/' in n or '__pycache__' in n for n in names):
        raise SystemExit('The package would contain a local environment or cache.')
    tmp.replace(target)
    return target


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--with-hadi', action='store_true', help='add the Training HADI V1 weights (1.2 GB)')
    p.add_argument('--allow-dirty', action='store_true', help='package even with uncommitted changes (not recommended)')
    p.add_argument('--out', help='folder for the zip (default: dist)')
    a = p.parse_args()
    target = build(a.out, a.with_hadi, a.allow_dirty)
    print(f'Package ready: {target}  ({target.stat().st_size / 1e6:.0f} MB)')


if __name__ == '__main__':
    main()
