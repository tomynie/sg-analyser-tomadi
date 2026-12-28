"""Which result files a run writes (V10). Everything is computed as usual; unticked files are removed
before the manifest is written, so the manifest lists exactly what the folder holds and every number is the
same whatever the choice. Control images are not drawn at all when unticked (the slow part).

Always written, cannot be unticked: Technical_data (analysis details, Experiment_data JSON needed to merge
runs later, manual edits, scan and error reports) and manifest.json (traceability).
"""
from pathlib import Path

# key: (label, files relative to the run folder)
OUTPUTS = {
    'condition_workbooks': ('Excel workbook per condition', ['*.xlsx']),
    'global_workbook': ('Global comparison workbook (several conditions)', ['Global_Comparison_*.xlsx']),
    'prism_pzfx': ('Prism file (.pzfx)', ['Prism/*.pzfx', 'Prism/Prism_Results_*.xlsx']),
    'prism_excel': ('Prism import workbook (.xlsx)', ['Prism/Prism_Import_*.xlsx']),
    'graphs_png': ('Figures PNG', ['Graphs/*.png']),
    'graphs_pdf': ('Figures PDF', ['Graphs/*.pdf']),
    'graphs_svg': ('Figures SVG (editable)', ['Graphs/*.svg']),
    'control_images': ('Control images (QC)', ['Control_images/*.png']),
}
ALL = tuple(OUTPUTS)
ALWAYS = 'Technical data (analysis details, experiment archive, edits, scan, errors) and manifest.json'
KEEP_TOP = {'Global_Comparison_', 'Half_max_EXPERIMENTAL'}    # top-level workbooks that are not condition workbooks


def clean(selected):
    """Validated tuple of keys, in the standard order. Raises ValueError on an unknown key."""
    selected = list(selected)
    bad = [k for k in selected if k not in OUTPUTS]
    if bad:
        raise ValueError(f'Unknown output(s): {", ".join(bad)}. Choose among: {", ".join(ALL)}')
    return tuple(k for k in ALL if k in selected)


def parse(text):
    """CLI form: 'all' or comma-separated keys."""
    text = str(text).strip()
    return ALL if text.casefold() == 'all' else clean(x.strip() for x in text.split(',') if x.strip())


def files(out, key):
    out = Path(out)
    found = {p for g in OUTPUTS[key][1] for p in out.glob(g) if p.is_file()}
    if key == 'condition_workbooks':
        found = {p for p in found if not any(p.name.startswith(x) for x in KEEP_TOP)}
    return sorted(found)


def prune(out, selected):
    """Remove the files of unticked outputs; empty folders go too. Returns the removed relative paths."""
    out, selected = Path(out), clean(selected)
    removed = []
    for key in ALL:
        if key not in selected:
            for p in files(out, key):
                p.unlink()
                removed.append(p.relative_to(out).as_posix())
    for d in ('Graphs', 'Prism', 'Control_images'):
        if (out / d).is_dir() and not any((out / d).iterdir()):
            (out / d).rmdir()
    return removed


def describe(selected):
    selected = clean(selected)
    if selected == ALL:
        return 'All outputs'
    return f'{len(selected)}/{len(ALL)} outputs'


def copy_to_condition_folders(out, folder, pp, meta, method, runid):
    """V10.3 option: a COPY of each condition workbook into the folder of that condition's images (e.g. the
    "<Condition> <date technique>" folders made from a .lif). The results folder is not changed (manifest valid).
    A folder holding images of several conditions gets nothing (which workbook would it be?); an existing file is
    never replaced. Returns (copied paths, notes)."""
    import shutil
    import sg_report
    import sg_results_v5
    out, folder = Path(out), Path(folder)
    files = sg_results_v5.condition_files(sg_report.order(meta), method, runid)
    by_folder = {}
    for p in pp:
        key = p.signal.relative_to(folder).as_posix()
        if key in meta:
            by_folder.setdefault(p.signal.parent, set()).add(meta[key][0])
    copied, notes = [], []
    for d, conds in sorted(by_folder.items()):
        if len(conds) != 1:
            notes.append(f'{d.name}: images of several conditions ({", ".join(sorted(conds))}), no workbook copied.')
            continue
        c = next(iter(conds))
        src = out / files.get(c, '')
        if c not in files or not src.is_file():
            notes.append(f'{d.name}: no workbook for {c} in this run.')
            continue
        dst = d / src.name
        if dst.exists():
            notes.append(f'{d.name}: {src.name} already there, not replaced.')
            continue
        shutil.copy2(src, dst)
        copied.append(dst)
    return copied, notes
