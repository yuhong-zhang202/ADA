"""Predeclared capacity geometry tests; no real candidate, ledger or transport."""
import copy
import json

import pytest

from ada.adapters.catalog import digest
from ada.domain.readiness import DataRequirement
from docs.audits import gate_a_reference_capacity as capacity
from scripts import mapping_representation_capacity_preflight as previous
from scripts import relation_reasoning_preflight as neutral


def requirements():
    spec = {'clauses': [{'id': f'S{i}', 'text': f'Neutral clause {i}.'} for i in range(1, 9)]}
    return [DataRequirement.parse(row, {c['id'] for c in spec['clauses']}).record()
            for row in neutral.requirements(spec, 40, 300)]


def test_manifest_locks_inherited_shapes_and_route_counts(tmp_path):
    manifest = capacity.read_manifest()
    geometry = manifest['inherited_geometry']
    assert geometry['requirements_per_case'] == 40
    assert geometry['requirement_padding_characters'] == 300
    assert [(f['id'], f['operations'], f['relations'], f['mapping_targets_per_item'])
            for f in geometry['plan_families']] == list(previous.FAMILIES)
    assert geometry['correction_reason_variants'] == list(capacity.inherited.REASONS)
    route = manifest['mandatory_routes']['suffix_request_count']
    assert sum(v for k, v in route.items() if k != 'total') == route['total'] == 37
    changed = copy.deepcopy(manifest)
    changed['inherited_geometry']['requirements_per_case'] = 20
    path = tmp_path/'changed.json'
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match='predeclared_capacity_manifest_changed'):
        capacity.read_manifest(path)


@pytest.mark.parametrize('profile', capacity.read_manifest()['mandatory_routes']['anchor_profiles'])
def test_anchor_pressure_is_exact_unique_and_preserves_original_fixture(profile):
    reqs = requirements()
    base = {'findings': [{'id': f'I{i}', 'kind': 'uncertain', 'requirement_targets': []}
                         for i in range(40)], 'coverage_note': 'Neutral capacity.'}
    before = digest([base, reqs])
    result = capacity.anchored_critique(base, reqs, profile)
    assert len(result['findings']) == 40
    for finding in result['findings']:
        anchors, targets = finding['requirement_anchors'], finding['requirement_targets']
        assert len(anchors) == profile['anchors_per_finding'] == len(set(anchors))
        assert len(targets) == profile['content_targets_per_finding']
        assert len({(t['requirement_id'], t['field'], t['index']) for t in targets}) == len(targets)
        assert 1 <= len(anchors) + len(targets) <= 8
    assert digest([base, reqs]) == before


@pytest.mark.parametrize('mode', ['heterogeneous_frozen_domains', 'maximum_text_frozen_domains'])
def test_syntax_extreme_preserves_40_valid_requirements_and_declared_lengths(mode):
    reqs = requirements()
    extreme = capacity.extreme_requirements(reqs, mode)
    assert len(extreme) == 40
    assert all(len(row[field]) == 800 for row in extreme
               for field in ('capability', 'description', 'freshness', 'alternative'))
    for row in extreme:
        assert row['id'] not in row['dependencies']
        assert len(row['dependencies']) == len(set(row['dependencies']))
        assert all(len(item) == 300 for field in ('entities', 'information', 'relationships', 'source_conditions', 'acceptance')
                   for item in row[field])
    if mode == 'maximum_text_frozen_domains':
        assert all(len(row[field]) == 20 for row in extreme
                   for field in ('entities', 'information', 'relationships', 'source_conditions', 'dependencies', 'acceptance'))
    else:
        assert len({len(row['information']) for row in extreme}) == 20
        assert len({len(row['relationships']) for row in extreme}) == 21


def test_standard_schema_probe_reports_real_validation_and_invalid_instance():
    pytest.importorskip('jsonschema')
    schema = {'type': 'integer', 'minimum': 0}
    positive = capacity.schema_result(schema, 1)
    negative = capacity.schema_result(schema, -1)
    assert positive['status'] == negative['status'] == 'RAN'
    assert positive['version']
    assert positive['valid'] is True
    assert negative['valid'] is False


def test_schema_cache_checks_identical_schema_once_but_every_instance():
    validator = pytest.importorskip('jsonschema').Draft202012Validator
    from unittest.mock import patch
    capacity._standard_validator.cache_clear()
    schema = {'type': 'integer', 'minimum': 0}
    with patch.object(validator, 'check_schema', wraps=validator.check_schema) as check:
        assert capacity.schema_result(schema, 1)['valid'] is True
        assert capacity.schema_result(copy.deepcopy(schema), -1)['valid'] is False
        assert check.call_count == 1
        assert capacity.schema_result(dict(schema, minimum=2), 1)['valid'] is False
        assert check.call_count == 2


def test_new_cap_requires_explicit_approved_successor_and_preserves_manifest(monkeypatch):
    from ada import cli_gate_a_priority as entry
    before = capacity.read_manifest()
    assert capacity.selected_correction_cap(False) == 190000
    assert capacity.selected_correction_cap(True) == 200000
    assert capacity.read_manifest() == before
    def denied(root):
        raise PermissionError('not_authorized')
    monkeypatch.setattr(entry, 'reference_approval', denied)
    with pytest.raises(PermissionError):
        capacity.selected_correction_cap(True)
    assert capacity.selected_correction_cap(False) == 190000
