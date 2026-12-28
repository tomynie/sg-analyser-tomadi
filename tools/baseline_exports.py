"""Run the full V7 batch export on EXAMPLE and snapshot every workbook.

Usage:
    .venv\\Scripts\\python.exe tools\\baseline_exports.py baseline\\v7_example_exports.json

Writes outputs to baseline/runs/<config>/ (git-ignored) with a fixed run ID,
then reads every .xlsx (cached values and formulas, straight from the XML, no
Excel needed) and the experiment archive. Run-ID and timestamp strings are
normalized so two runs of identical code give identical snapshots.
"""
from pathlib import Path
import sys, json, re, shutil, zipfile, hashlib
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sg_v4  # noqa: E402
import sg_naming  # noqa: E402

RUNID = '20000101_000000_000000_baseline'
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
VOLATILE = [(re.compile(sg_naming.RUN_ID_PATTERN), 'RUNID'),   # V7-V9 and V10 run IDs
            (re.compile(re.escape(RUNID)), 'RUNID'),
            (re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?([+-]\d{2}:\d{2})?'), 'TIMESTAMP'),
            (re.compile(re.escape(str(ROOT)).replace('\\\\', '[\\\\/]'), re.I), 'ROOT')]


def norm(s):
    for rx, rep in VOLATILE:
        s = rx.sub(rep, s)
    return s


def read_xlsx(path):
    z = zipfile.ZipFile(path)
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', NS):
            shared.append(''.join(t.text or '' for t in si.iter('{%s}t' % NS['m'])))
    wb = ET.fromstring(z.read('xl/workbook.xml'))
    rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    target = {r.get('Id'): r.get('Target') for r in rels}
    sheets = {}
    for sh in wb.find('m:sheets', NS):
        rid = sh.get('{%s}id' % NS['r'])
        xml = ET.fromstring(z.read('xl/' + target[rid].lstrip('/').removeprefix('xl/')))
        cells = {}
        for c in xml.iter('{%s}c' % NS['m']):
            f = c.find('m:f', NS); v = c.find('m:v', NS); t = c.get('t')
            val = None if v is None else v.text
            if t == 's' and val is not None:
                val = shared[int(val)]
            elif t == 'str' or t == 'inlineStr':
                val = val if val is not None else ''.join(x.text or '' for x in c.iter('{%s}t' % NS['m']))
            entry = {}
            if val not in (None, ''):
                entry['v'] = norm(val)
            if f is not None and f.text:
                entry['f'] = norm(f.text)
            if entry:
                cells[c.get('r')] = entry
        sheets[sh.get('name')] = cells
    return sheets


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def sheet_snapshot(cells):
    """Values: one digest per column (a change is located to a column).
    Formulas: kept in full, cell by cell. Small sheets: values kept in full."""
    cols = {}
    for ref, e in cells.items():
        col = re.match(r'[A-Z]+', ref).group()
        row = int(ref[len(col):])
        if 'v' in e:
            cols.setdefault(col, []).append((row, e['v']))
    snap = {'n_cells': len(cells),
            'values': {c: digest(sorted(v)) for c, v in cols.items()},
            'formulas': {ref: e['f'] for ref, e in cells.items() if 'f' in e}}
    if len(cells) <= 400:
        snap['contents'] = {ref: e['v'] for ref, e in cells.items() if 'v' in e}
    return snap


def main(out):
    result = snapshot(ROOT / 'baseline' / 'runs')
    Path(out).write_text(json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False), encoding='utf-8')


def snapshot(runs_dir, verbose=True):
    """Run the three export configurations into runs_dir and return the normalized snapshot."""
    runs_dir = Path(runs_dir)
    configs = {
        'conservative': sg_v4.Settings(prominence=3, threshold=45),
        'watershed': sg_v4.Settings(prominence=3, threshold=45, split=True, split_method='Watershed'),
        'progressive': sg_v4.Settings(prominence=3, threshold=45, split=True, split_method='Progressive split'),
    }
    result = {}
    for name, s in configs.items():
        dest = runs_dir / name
        if dest.exists():
            shutil.rmtree(dest)
        folder = ROOT / 'EXAMPLE'
        pp, log = sg_v4.scan(folder)
        ret = sg_v4.batch(folder, pp, dest, s, sg_v4.get_meta(folder, pp), log, runid=RUNID)
        files = sorted(p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file())
        books = {}
        for x in sorted(dest.rglob('*.xlsx')):
            sheets = read_xlsx(x)
            books[norm(x.relative_to(dest).as_posix())] = {'sheets': {k: sheet_snapshot(v) for k, v in sheets.items()}}
        archive = json.loads(next((dest / 'Technical_data').glob('Experiment_data_*.json')).read_text(encoding='utf-8'))
        result[name] = {'batch_return': list(ret), 'files': [norm(f) for f in files], 'workbooks': books,
                        'archive_cells_sha256': digest(archive['cells']),
                        'archive_images': archive['images'], 'archive_settings': archive['settings']}
        if verbose:
            print(name, ret, len(files), 'files')
    return result


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'baseline' / 'v7_example_exports.json')
