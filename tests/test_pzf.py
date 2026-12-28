"""V10.3 lab Prism template (sg_pzf): Tomadi's values put in the lab's own Prism file, analyses and graphs kept."""
import json

import pytest

import sg_prism
import sg_pzf
from conftest import ROOT

LAB = json.loads((ROOT / 'tests' / 'data' / 'lab_heat_shock_2026-11-09.json').read_text(encoding='utf-8'))
TEMPLATE = sg_pzf.TEMPLATE.read_bytes()


def test_template_is_read_and_written_back_byte_for_byte():
    assert sg_pzf.serialize(sg_pzf.parse(TEMPLATE)) == TEMPLATE


def test_template_values_are_the_lab_values():
    t = sg_pzf.read_tables(TEMPLATE)
    assert list(t) == ['Mean SG/cell', 'Mean SG area']
    assert t['Mean SG/cell'] == LAB['cell'] and t['Mean SG area'] == LAB['area']


def test_putting_the_lab_values_back_gives_the_lab_file_exactly():
    name = lambda c: 'Glycine ' if c == 'Glycine' else c          # the lab column title has a trailing space
    same = sg_pzf.fill(TEMPLATE, {'Mean SG/cell': {name(c): v for c, v in LAB['cell'].items()},
                                  'Mean SG area': {name(c): v for c, v in LAB['area'].items()}})
    assert same == TEMPLATE


def test_new_values_and_names_only_change_the_data_columns():
    new = {'Mean SG/cell': {'Control': [1, 2, 3], 'Alanine': [4, 5], 'Serine': [6, float('nan')], 'Valine': [7.5]},
           'Mean SG area': {'Control': [.5], 'Alanine': [.25, .75], 'Serine': [1.5], 'Valine': [2.0, 3.0, 4.0]}}
    out = sg_pzf.fill(TEMPLATE, new)
    assert sg_pzf.read_tables(out) == {'Mean SG/cell': {'Control': [1, 2, 3], 'Alanine': [4, 5], 'Serine': [6], 'Valine': [7.5]},
                                       'Mean SG area': new['Mean SG area']}
    # every chunk outside the data columns (analyses, graphs, layouts, info) is unchanged
    def others(data):
        root = sg_pzf.parse(data)
        cols = {id(c) for cs in sg_pzf.data_tables(root).values() for c in cs}
        skip = {id(k) for c in sg_pzf.walk(root) if id(c) in cols for k in sg_pzf.walk(c)}
        return [(c.tag, c.payload) for c in sg_pzf.walk(root) if id(c) not in skip]
    assert others(out) == others(TEMPLATE)


def test_wrong_number_of_conditions_is_refused():
    with pytest.raises(ValueError, match='4 columns'):
        sg_pzf.fill(TEMPLATE, {'Mean SG/cell': {'Control': [1], 'Alanine': [2]}})
    with pytest.raises(ValueError, match='Not a Prism'):
        sg_pzf.parse(b'<?xml version="1.0"?>')


def test_export_writes_the_lab_prism_file_only_when_conditions_match(tmp_path):
    four = [('Mean SG/cell', 'columns', {c: v[:5] for c, v in LAB['cell'].items()}),
            ('Mean SG area', 'columns', {c: v[:5] for c, v in LAB['area'].items()})]
    note = sg_prism.lab_prism(tmp_path, 'RUN', four)
    assert 'Prism/Lab_Prism_RUN.pzfx' in note
    assert sg_pzf.read_tables((tmp_path / 'Lab_Prism_RUN.pzfx').read_bytes())['Mean SG area']['Glycine'] == LAB['area']['Glycine'][:5]
    two = [(n, k, dict(list(cols.items())[:2])) for n, k, cols in four]
    note = sg_prism.lab_prism(tmp_path / 'b', 'RUN', two)
    assert note.startswith('Lab Prism file: not written') and '4 columns' in note
