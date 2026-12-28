"""Run manifest: what was analysed, with what, and which files the run produced.

``manifest.json`` is written last, inside the run folder, just before the folder
loses its ``_INCOMPLETE`` suffix. A folder without the suffix therefore always
has a complete manifest. ``verify(folder)`` re-checks every output against it.
"""
from pathlib import Path
import datetime, hashlib, importlib.metadata, json, platform, subprocess, sys

SCHEMA = 'TomadiManifest/1'
NAME = 'manifest.json'
ROOT = Path(__file__).resolve().parent
PACKAGES = ('numpy', 'scipy', 'scikit-image', 'tifffile', 'Pillow', 'XlsxWriter', 'matplotlib')


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def entry(path, root):
    path = Path(path)
    return {'path': path.relative_to(root).as_posix(), 'bytes': path.stat().st_size, 'sha256': sha256(path)}


def code_version():
    """Git commit of the application code, and whether it had uncommitted changes (None outside git)."""
    try:
        head = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=10)
        if head.returncode:
            return {'git_commit': None, 'uncommitted_changes': None}
        dirty = subprocess.run(['git', '-C', str(ROOT), 'status', '--porcelain', '--untracked-files=no'],
                               capture_output=True, text=True, timeout=10)
        return {'git_commit': head.stdout.strip(), 'uncommitted_changes': bool(dirty.stdout.strip())}
    except (OSError, subprocess.SubprocessError):
        return {'git_commit': None, 'uncommitted_changes': None}


def environment():
    pk = {}
    for name in PACKAGES:
        try:
            pk[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pk[name] = None
    return {'python': sys.version.split()[0], 'platform': platform.platform(), 'packages': pk}


def write(out, *, runid, version, settings, folder, pairs, used, errors, edits, counts, corrections=None):
    """Write out/manifest.json. pairs: scan() pairs; used: analysed image keys; errors: 'name | message' strings."""
    out, folder = Path(out), Path(folder)
    failed = {e.split(' | ', 1)[0]: e.split(' | ', 1)[-1] for e in errors}
    inputs = []
    for p in pairs:
        key = p.signal.relative_to(folder).as_posix()
        inputs.append({'image': key, 'signal': entry(p.signal, folder), 'mask': entry(p.mask, folder),
                       'status': 'analysed' if key in used else 'failed', 'error': failed.get(key),
                       'manual_corrections': (corrections or {}).get(key)})
    outputs = [entry(f, out) for f in sorted(out.rglob('*')) if f.is_file() and f.name != NAME]
    data = {'schema': SCHEMA, 'status': 'complete', 'run_id': runid,
            'finished': datetime.datetime.now().astimezone().isoformat(),
            'application': {'name': 'SG Analyser Tomadi', 'version': version, **code_version()},
            'environment': environment(),
            'input_folder': str(folder), 'counts': counts,
            'manual_corrections_sha256': hashlib.sha256(json.dumps(edits or {}, sort_keys=True).encode()).hexdigest(),
            'settings': settings, 'inputs': inputs, 'outputs': outputs}
    tmp = out / (NAME + '.tmp')
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    tmp.replace(out / NAME)
    return out / NAME


def verify(folder):
    """List of problems (empty = every output present and unmodified, nothing added)."""
    folder = Path(folder)
    if folder.name.endswith('_INCOMPLETE'):
        return ['run folder is marked _INCOMPLETE']
    try:
        m = json.loads((folder / NAME).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return [f'{NAME} missing']
    except ValueError as e:
        return [f'{NAME} unreadable: {e}']
    if m.get('schema') != SCHEMA or m.get('status') != 'complete':
        return [f'{NAME}: unexpected schema/status {m.get("schema")}/{m.get("status")}']
    problems = []
    listed = {o['path']: o for o in m['outputs']}
    present = {f.relative_to(folder).as_posix() for f in folder.rglob('*') if f.is_file() and f.name != NAME}
    for path in sorted(listed.keys() - present):
        problems.append(f'missing: {path}')
    for path in sorted(present - listed.keys()):
        problems.append(f'not part of the run: {path}')
    for path in sorted(listed.keys() & present):
        if sha256(folder / path) != listed[path]['sha256']:
            problems.append(f'modified: {path}')
    return problems
