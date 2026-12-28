"""Analysis presets (JSON): every setting of a batch, so the command line runs exactly what the interface ran.

Schema "TomadiPreset/2" (V8):
    {"schema": "TomadiPreset/2",
     "settings": {<every field of sg_v4.Settings>},
     "analysis": {"method": ..., "qc_mode": ..., "independent": true/false},
     "experiment": {<optional statistical choices: design, test, comparisons, plot_level>}}

The experiment ID, name, passage and date belong to a dataset (tomadi_experiment.json), never to a preset:
a preset reused on another dataset must not carry the first experiment's identity.

Validation is strict: an unknown key, a missing setting, a wrong type or an out-of-range value is an error,
never a silent default. "fiji_dir" depends on the computer and may be left empty.
A "TomadiPreset/1" file (V7 era, before the experimental half-max option existed) is read with half_max = false,
which is exactly what it ran; every other rule is the same.
"""
from dataclasses import asdict, fields
from pathlib import Path
import json
import math

SCHEMA = 'TomadiPreset/2'
OLD_SCHEMAS = {'TomadiPreset/1': {'half_max': False}}     # settings added since, with the value the old file ran
ENGINES = ('Fiji native', 'Local multiscale', 'Legacy Python')
SPLIT_METHODS = ('Watershed', 'Progressive split', 'Progressive split V2', 'Half-max (EXPERIMENTAL)')
EXPERIMENT_CHOICES = {'design': ('Matched', 'Independent'), 'test': ('Nonparametric', 'Parametric'),
                      'comparisons': ('Control only', 'All pairs'), 'plot_level': ('Cells / images', 'Wells', 'Experiments'),
                      'stars': ('Lab Prism file (cells: mixed-effects + Dunnett)', 'Biological experiments (Tomadi tests)')}


class PresetError(ValueError):
    pass


def _type_ok(value, kind):
    if kind is bool:
        return isinstance(value, bool)
    if kind is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return isinstance(value, str)


def settings_from_dict(d):
    import sg_v4
    if not isinstance(d, dict):
        raise PresetError('"settings" must be an object')
    names = {f.name: f for f in fields(sg_v4.Settings)}
    unknown, missing = sorted(set(d) - set(names)), sorted(set(names) - set(d))
    if unknown:
        raise PresetError(f'Unknown setting(s): {", ".join(unknown)}')
    if missing:
        raise PresetError(f'Missing setting(s): {", ".join(missing)}')
    for k, f in names.items():
        kind = float if k == 'pixel_um' else f.type          # pixel_um: number or null (calibration from the TIFF)
        if k == 'pixel_um' and d[k] is None:
            continue
        if not _type_ok(d[k], kind):
            raise PresetError(f'Setting "{k}" must be {kind.__name__}, got {d[k]!r}')
    if d['engine'] not in ENGINES:
        raise PresetError(f'"engine" must be one of {ENGINES}')
    if d['split_method'] not in SPLIT_METHODS:
        raise PresetError(f'"split_method" must be one of {SPLIT_METHODS}')
    s = sg_v4.Settings(**{k: (float(v) if (names[k].type is float or k == 'pixel_um') and v is not None else v) for k, v in d.items()})
    try:
        return sg_v4.check_settings(s)
    except ValueError as e:
        raise PresetError(str(e)) from None


def analysis_from_dict(d):
    import sg_v4
    if not isinstance(d, dict):
        raise PresetError('"analysis" must be an object')
    unknown = sorted(set(d) - {'method', 'qc_mode', 'independent'})
    if unknown:
        raise PresetError(f'Unknown analysis key(s): {", ".join(unknown)}')
    if 'method' in d:   # a standard technique or a lab-defined one ("Other..." in the interface)
        try:
            d = {**d, 'method': sg_v4.clean_method(d['method'])}
        except ValueError as e:
            raise PresetError(f'"method": {e}')
    if 'qc_mode' in d and d['qc_mode'] not in sg_v4.QC_MODES:
        raise PresetError(f'"qc_mode" must be one of {sg_v4.QC_MODES}')
    if 'independent' in d and not isinstance(d['independent'], bool):
        raise PresetError('"independent" must be true or false')
    return dict(d)


def experiment_from_dict(d):
    if not isinstance(d, dict):
        raise PresetError('"experiment" must be an object')
    unknown = sorted(set(d) - set(EXPERIMENT_CHOICES))
    if unknown:
        raise PresetError(f'Unknown experiment key(s): {", ".join(unknown)}')
    for k, v in d.items():
        if not isinstance(v, str):
            raise PresetError(f'Experiment "{k}" must be text')
        if k in EXPERIMENT_CHOICES and v not in EXPERIMENT_CHOICES[k]:
            raise PresetError(f'Experiment "{k}" must be one of {EXPERIMENT_CHOICES[k]}')
    return dict(d)


def load(path):
    """(Settings, analysis dict, experiment dict) from a preset file; PresetError on anything doubtful."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise PresetError(f'Cannot read preset {path}: {e}') from None
    if not isinstance(data, dict) or data.get('schema') not in (SCHEMA, *OLD_SCHEMAS):
        raise PresetError(f'{path}: not a {SCHEMA} file')
    unknown = sorted(set(data) - {'schema', 'settings', 'analysis', 'experiment', 'description'})
    if unknown:
        raise PresetError(f'Unknown preset key(s): {", ".join(unknown)}')
    if 'settings' not in data:
        raise PresetError('Preset has no "settings"')
    settings = data['settings']
    if data['schema'] in OLD_SCHEMAS and isinstance(settings, dict):
        added = OLD_SCHEMAS[data['schema']]
        clash = sorted(set(added) & set(settings))
        if clash:
            raise PresetError(f'Setting(s) {", ".join(clash)} did not exist in {data["schema"]}')
        settings = {**settings, **added}
    return (settings_from_dict(settings), analysis_from_dict(data.get('analysis', {})),
            experiment_from_dict(data.get('experiment', {})))


def dump(settings, method, qc_mode, independent, experiment=None, description=''):
    data = {'schema': SCHEMA, 'settings': asdict(settings),
            'analysis': {'method': method, 'qc_mode': qc_mode, 'independent': bool(independent)}}
    if experiment:
        data['experiment'] = {k: experiment[k] for k in EXPERIMENT_CHOICES if k in experiment}
    if description:
        data['description'] = description
    return data


def save(path, *args, **kw):
    data = dump(*args, **kw)
    load_check = json.loads(json.dumps(data))          # what we write must load back identically
    settings_from_dict(load_check['settings']); analysis_from_dict(load_check['analysis'])
    if 'experiment' in load_check:
        experiment_from_dict(load_check['experiment'])
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return data
