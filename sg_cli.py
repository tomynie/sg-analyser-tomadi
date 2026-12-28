"""Tomadi command line: the same analysis as the interface, with every setting from a preset.

    python sg_cli.py run --input DATA --output RESULTS --trusted-cellpose --preset protocol.json
    python sg_cli.py preset protocol.json [--engine "Fiji native" --prominence 30 ...]
    python sg_cli.py verify RESULTS/SG_V10_...

"run" goes through the same steps as "Run batch analysis" in the interface: pairing (scan), conditions
(conditions.csv), experiment (tomadi_experiment.json), manual corrections (tomhadi_manual_edits.json, same
validity rules), the same pre-run checks, then sg_v4.batch. Where the interface would ask a question, the
command line stops (exit code 2) unless the matching --allow-... option is given.

Exit codes: 0 done; 1 done but some images failed; 2 refused before running; 3 the run failed (the folder
keeps its _INCOMPLETE suffix).
"""
from dataclasses import fields, replace
from pathlib import Path
import argparse
import json
import os
import sys

import sg_v4
import sg_conditions
import sg_outputs
import sg_preset
import sg_corrections
import sg_manifest
import sg_experiments as exp

NO_ENGINE = ('No preset and no --engine: choose the protocol explicitly, e.g. --preset protocol.json '
             '(File > Save settings as preset… in the interface) or --engine "Fiji native". '
             'There is no implicit default: the engines give different counts (audit S3).')


def default_prominence(engine):
    """The interface's rule when the engine is chosen (engine_changed): 3 for Local multiscale, else 30."""
    return 3 if engine == 'Local multiscale' else 30


class Refused(Exception):
    """A check the interface would have asked about; the run does not start."""


def fiji_from_environment():
    d = os.environ.get('TOMADI_FIJI', '')
    if not d:
        try:
            d = json.loads((Path.home() / '.sg_tomhadi_v4.json').read_text()).get('fiji_dir', '')   # saved by the interface
        except (OSError, ValueError):
            d = ''
    return d


def add_setting_options(p):
    g = p.add_argument_group('settings (override the preset)')
    g.add_argument('--preset', type=Path, help='TomadiPreset/2 (or V7-era /1) JSON file (File > Save settings as preset… in the interface)')
    g.add_argument('--engine', choices=sg_preset.ENGINES)
    g.add_argument('--fiji-dir', help='Fiji.app folder (else TOMADI_FIJI, else the folder saved by the interface)')
    g.add_argument('--prominence', type=int)
    g.add_argument('--threshold', type=int)
    g.add_argument('--channel', type=int)
    g.add_argument('--pixel-um', type=float, help='pixel size in µm (default: TIFF calibration)')
    g.add_argument('--split', action=argparse.BooleanOptionalAction, default=None)
    g.add_argument('--split-method', choices=sg_preset.SPLIT_METHODS)
    g.add_argument('--half-max', action=argparse.BooleanOptionalAction, default=None,
                   help='EXPERIMENTAL: also write Half_max_EXPERIMENTAL.xlsx (docs/HALF_MAX_DEFINITION.md); changes no other output')
    g.add_argument('--set', action='append', default=[], metavar='KEY=VALUE',
                   help='any other setting, JSON value, e.g. --set min_circularity=0.6 --set strict=true')
    g.add_argument('--method', type=sg_v4.clean_method, help=f'stress induction label: {", ".join(sg_v4.METHODS)} or your own technique name '
                   '(default: preset, else from the folder name, as the interface)')
    g.add_argument('--qc-mode', choices=sg_v4.QC_MODES)
    g.add_argument('--independent', action=argparse.BooleanOptionalAction, default=None,
                   help='the experiment IDs are truly independent biological experiments (enables eligible tests)')
    for k, choices in sg_preset.EXPERIMENT_CHOICES.items():
        g.add_argument('--' + k.replace('_', '-'), choices=choices, dest='exp_' + k)


def resolve_settings(args, out=print):
    """(Settings, analysis, experiment overrides) from preset + explicit options, validated like a preset."""
    if args.preset:
        s, analysis, exp_over = sg_preset.load(args.preset)
    else:
        if args.engine is None:
            raise sg_preset.PresetError(NO_ENGINE)
        s, analysis, exp_over = sg_v4.Settings(engine=args.engine, prominence=default_prominence(args.engine)), {}, {}
    d = {f.name: getattr(s, f.name) for f in fields(s)}
    for k in ('engine', 'fiji_dir', 'prominence', 'threshold', 'channel', 'pixel_um', 'split', 'split_method', 'half_max'):
        v = getattr(args, k)
        if v is not None:
            d[k] = v
    for item in args.set:
        k, sep, v = item.partition('=')
        if not sep or k not in d:
            raise sg_preset.PresetError(f'--set {item}: expected KEY=VALUE with KEY one of {", ".join(d)}')
        try:
            d[k] = json.loads(v)
        except ValueError:
            d[k] = v                                     # plain text (engine name, folder…)
    if d['engine'] == 'Fiji native' and not d['fiji_dir']:
        d['fiji_dir'] = fiji_from_environment()
    s = sg_preset.settings_from_dict(d)
    if s.engine == 'Fiji native' and not s.fiji_dir:
        raise sg_preset.PresetError('Fiji native engine: no Fiji folder (use --fiji-dir or set TOMADI_FIJI)')
    analysis = dict(analysis)
    for k in ('method', 'qc_mode', 'independent'):
        if getattr(args, k) is not None:
            analysis[k] = getattr(args, k)
    exp_over = dict(exp_over)
    for k in sg_preset.EXPERIMENT_CHOICES:
        if getattr(args, 'exp_' + k) is not None:
            exp_over[k] = getattr(args, 'exp_' + k)
    return s, analysis, exp_over


def prepare(folder, s, analysis, exp_over, *, experiment_id=None, allow_inactive=False, allow_method_mismatch=False,
            allow_unrecognised=False, only=None, out=print):
    """Everything the interface does between opening the dataset and starting the batch."""
    folder = Path(folder)
    if only:   # several folders at once (as the interface): sub-folders of --input
        only = [o if Path(o).is_absolute() else folder / o for o in only]
        bad = [str(o) for o in only if not Path(o).is_dir() or folder.resolve() not in Path(o).resolve().parents]
        if bad:
            raise Refused('--only must name existing sub-folders of --input: ' + ', '.join(bad))
    pp, log = sg_v4.scan(folder, only)
    if not pp:
        raise Refused(f'No valid image/mask pairs in {folder}.')
    detections = sg_v4.detect_conditions(folder, pp)
    meta = sg_v4.get_meta(folder, pp, detections=detections)
    for key, d in sorted(detections.items()):
        if d.status == 'typo':
            out(f'Condition: {key}: {d.note}')
    blocked = sg_conditions.blocking(detections)
    if blocked:   # same rule as the interface: a person chooses (conditions.csv), or the run is explicitly allowed
        text = f'{len(blocked)} image(s) without a recognised condition:\n  ' + '\n  '.join(
            f'{k}: {detections[k].note}' for k in blocked[:20]) + ('\n  ...' if len(blocked) > 20 else '')
        if not allow_unrecognised:
            raise Refused(text + '\nWrite their condition in conditions.csv (Image,Condition) or use the Conditions table of the '
                          'interface, or rerun with --allow-unrecognised-conditions to use the names as read.')
        out('WARNING: ' + text)
    experiment = sg_v4.load_experiment(folder)
    experiment.update(exp_over)
    if experiment_id is not None:
        experiment['id'] = experiment_id
    edits = sg_corrections.Store.load(folder / sg_corrections.FILENAME)
    for n in edits.notes:
        out('Manual corrections: ' + n)
    method = analysis.get('method') or sg_v4.method_from_folder(folder)
    hints = sg_v4.stress_hints(folder, pp)
    if len(hints) > 1:
        raise Refused('Both Heat Shock and arsenite appear in the file paths. Analyze them in separate runs to avoid mixing controls.')
    if hints and method != 'Not specified' and method not in hints and not allow_method_mismatch:
        raise Refused(f'The stress method "{method}" differs from the file names ({", ".join(sorted(hints))}). '
                      'Use --allow-method-mismatch to keep this label.')
    if edits.has_any():
        out('Checking manual corrections...')
        report = sg_v4.inactive_corrections(folder, pp, s, edits)
        if report:
            text = f'{len(report)} image(s) have corrections that will NOT be applied:\n  ' + '\n  '.join(report)
            if not allow_inactive:
                raise Refused(text + '\nOpen them in the interface and use "Reapply valid points", '
                              'or rerun with --allow-inactive-corrections to continue without them.')
            out('WARNING: ' + text)
    independent = bool(analysis.get('independent', False))
    return dict(folder=folder, pp=pp, log=log, meta=meta, experiment=experiment, edits=edits, method=method,
                qc_mode=analysis.get('qc_mode', 'Essential'), independent=independent)


def summary(job, s):
    counts = sg_v4.condition_counts(job['meta'])
    lines = [f'{len(job["pp"])} image(s): ' + ', '.join(f'{c}: {n}' for c, n in sorted(counts.items())),
             f'Stress induction: {job["method"]}',
             f'Engine: {s.engine}, prominence {s.prominence}, threshold {s.threshold}; mode: '
             + (s.split_method + ' (surfaces estimated)' if s.split else 'Conservative'),
             f'QC images: {job["qc_mode"]}; independent experiments confirmed: {"yes" if job["independent"] else "no"}',
             'Results are provisional.']
    e = job['experiment']
    if job['independent']:
        w = exp.design_warning(sorted(counts), e, sg_v4.experiment_count(job['meta'], e))
        if w:
            lines.append(w)
    return lines


def run(args, out=print):
    s, analysis, exp_over = resolve_settings(args, out)
    job = prepare(args.input, s, analysis, exp_over, experiment_id=args.experiment_id,
                  allow_inactive=args.allow_inactive_corrections, allow_method_mismatch=args.allow_method_mismatch,
                  allow_unrecognised=args.allow_unrecognised_conditions, only=args.only, out=out)
    for line in summary(job, s):
        out(line)
    if args.dry_run:
        out('Dry run: nothing analysed.')
        return 0
    rid = args.run_id or sg_v4.run_id(job['method'])
    dest = Path(args.run_folder) if getattr(args, 'run_folder', None) else Path(args.output) / ('SG_V10_' + rid)
    try:
        n, c, e = sg_v4.batch(job['folder'], list(job['pp']), dest, s, dict(job['meta']), list(job['log']), job['independent'],
                              job['edits'].copy(), progress=out, method=job['method'], runid=rid, qc_mode=job['qc_mode'],
                              experiment=dict(job['experiment']), outputs=args.outputs)
    except Exception as exc:
        out(f'RUN FAILED: {exc}')
        return 3
    out(f'{n} cells, {c} maxima, {e} failed image(s).')
    out(f'Results: {dest}')
    return 1 if e else 0


def write_preset(args, out=print):
    s, analysis, exp_over = resolve_settings(args, out)
    analysis = {'method': 'Not specified', 'qc_mode': 'Essential', 'independent': False, **analysis}
    sg_preset.save(args.file, replace(s, fiji_dir=s.fiji_dir if args.keep_fiji_dir else ''), analysis['method'],
                   analysis['qc_mode'], analysis['independent'], exp_over, description=args.description or '')
    out(f'Preset written: {args.file}')
    return 0


def verify(args, out=print):
    ok = True
    for f in args.folders:
        problems = sg_manifest.verify(f)
        out(f'{f}: ' + ('OK' if not problems else f'{len(problems)} problem(s)'))
        for p in problems:
            out('    ' + p)
        ok &= not problems
    return 0 if ok else 1


def parser():
    p = argparse.ArgumentParser(prog='sg_cli', description=__doc__.split('\n\n')[0])
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run', help='analyse a dataset (same code as "Run batch analysis")')
    r.add_argument('--input', type=Path, required=True, help='folder with the TIFF images and Cellpose _seg.npy masks')
    r.add_argument('--output', type=Path, required=True, help='parent folder; the run goes into SG_V10_<run id>')
    r.add_argument('--trusted-cellpose', action='store_true', required=True,
                   help='required: confirms the _seg.npy files come from your lab (same question as the interface)')
    r.add_argument('--experiment-id', help='overrides the ID of tomadi_experiment.json')
    r.add_argument('--allow-inactive-corrections', action='store_true', help='run even if some manual corrections cannot be applied')
    r.add_argument('--allow-method-mismatch', action='store_true', help='keep a stress label that differs from the file names')
    r.add_argument('--outputs', type=sg_outputs.parse, default=None, metavar='LIST',
                   help='files to write: all (default) or a comma list of ' + ', '.join(sg_outputs.ALL)
                   + '; technical data and manifest.json are always written')
    r.add_argument('--only', action='append', type=Path, metavar='SUBFOLDER',
                   help='read only this sub-folder of --input (repeat for several, e.g. --only Alanine --only Glycine)')
    r.add_argument('--allow-unrecognised-conditions', action='store_true',
                   help='analyse images whose condition is unknown, ambiguous or conflicting, with the name as read')
    r.add_argument('--dry-run', action='store_true', help='checks and summary only')
    r.add_argument('--run-id', help=argparse.SUPPRESS)
    r.add_argument('--run-folder', type=Path, help=argparse.SUPPRESS)       # exact run folder (V7 entry point)
    add_setting_options(r)
    w = sub.add_parser('preset', help='write a preset file from options')
    w.add_argument('file', type=Path)
    w.add_argument('--description')
    w.add_argument('--keep-fiji-dir', action='store_true', help='store this computer\'s Fiji folder in the preset')
    add_setting_options(w)
    v = sub.add_parser('verify', help='check that run folders are complete and unmodified (manifest.json)')
    v.add_argument('folders', nargs='+', type=Path)
    return p


def legacy(args, out=print):
    """V7 entry point `sg_v4.py --input … --output …`: same options and run-folder layout as V7 (the run is
    written into --output itself), but through the checks above, so manual corrections are applied
    (V7 ignored them silently) and the experiment file is read. It now needs --engine (presets: sg_cli.py run)."""
    argv = ['run', '--input', str(args.input), '--output', str(Path(args.output).parent), '--run-folder', str(args.output),
            '--trusted-cellpose', '--threshold', str(args.threshold), '--split' if args.split else '--no-split', '--split-method', args.split_method,
            '--method', args.method]
    if args.engine is None:
        out('REFUSED: the V7 command needs --engine (the V7 default was --engine "Local multiscale" --prominence 3). '
            'For a preset, use: sg_cli.py run --preset …')
        return 2
    argv += ['--engine', args.engine]
    if args.prominence is not None:
        argv += ['--prominence', str(args.prominence)]
    return main(argv, out)


def main(argv=None, out=print):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    p = parser()
    args = p.parse_args(argv)
    try:
        return {'run': run, 'preset': write_preset, 'verify': verify}[args.command](args, out)
    except (Refused, sg_preset.PresetError, FileExistsError) as e:
        out(f'REFUSED: {e}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
