"""Design-only neutral schema sizing; no new workflow or live model invocation.

Tests two proposed wire representations against the existing schema interpreter.
Schema-only sizes are lower bounds, never complete-request capacity admission.
No original ledger, business candidate, evaluation, secret or network access.
"""
import copy
from hashlib import sha256
import json
from pathlib import Path
import socket
from unittest.mock import patch

from jsonschema import Draft202012Validator

from ada.adapters.catalog import canonical, digest
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.relation_contract_v2 import _frozen_target_branches
from ada.adapters.relation_reasoning import requirement_shape
from ada.adapters.thin_contract import _relax
from ada.domain.relation_contract_v2 import TARGET
from docs.audits.gate_a_reference_capacity import extreme_requirements, read_manifest
from scripts.rag_pilot_preflight import fixture_requirements


def forbidden(*args, **kwargs):
    raise AssertionError('design_probe_network_forbidden')


def probe():
    manifest = read_manifest()
    requirements = fixture_requirements(40, 300)
    profiles = [('mandatory_neutral', requirements),
                ('heterogeneous_syntax_extreme',
                 extreme_requirements(requirements, 'heterogeneous_frozen_domains'))]
    sizes = []
    for profile, values in profiles:
        target = {'anyOf': _frozen_target_branches(TARGET, values, requirement_shape())}
        row = {'type': 'array', 'minItems': 1, 'maxItems': 8, 'items': target}
        for count in (12, 48, 96):
            keys = [f'PLAN-{i}' for i in range(count)]
            variants = {
                'keyed': {'type': 'object', 'additionalProperties': False,
                          'required': keys, 'properties': {key: row for key in keys}},
                'positional': {'type': 'array', 'minItems': count,
                               'maxItems': count, 'items': row},
            }
            for name, schema in variants.items():
                schema = _relax(schema)
                Draft202012Validator.check_schema(schema)
                # Even this omits all business context, model settings and tools.
                wrapper = {'response_format': {'type': 'json_schema', 'json_schema': {
                    'name': 'proposed_mapping_selection', 'strict': True, 'schema': schema}}}
                lower_bound = len(canonical(wrapper)) + 512
                sizes.append({'profile': profile, 'plan_items': count, 'shape': name,
                    'schema_sha256': digest(schema), 'schema_only_bytes': len(canonical(schema)),
                    'wrapper_only_conservative_tokens': lower_bound,
                    'wrapper_alone_exceeds_160k_with_10pct_margin': lower_bound > 144000,
                    'schema_alone_exceeds_256KiB': len(canonical(schema)) > 262144})

    target = {'anyOf': _frozen_target_branches(TARGET, requirements, requirement_shape())}
    schema = _relax({'type': 'array', 'minItems': 2, 'maxItems': 2,
        'items': {'type': 'array', 'minItems': 1, 'maxItems': 8, 'items': target}})
    valid = [[{'requirement_id': 'R1', 'field': 'information', 'index': 0}],
             [{'requirement_id': 'R2', 'field': 'information', 'index': 1}]]
    variants = {'valid': (valid, True), 'reordered_targets_still_structural_only': (valid[::-1], True)}
    for name, field, value in (
        ('plan_id_used_as_requirement', 'requirement_id', 'PLAN-0'),
        ('unknown_field', 'field', 'invented'),
        ('wrong_index_type', 'index', None),
        ('index_outside_frozen_list', 'index', 2),
    ):
        candidate = copy.deepcopy(valid)
        candidate[0][0][field] = value
        variants[name] = (candidate, False)
    variants.update(missing_slot=(valid[:1], False), extra_slot=(valid + valid[:1], False),
                    empty_target_list=([[], valid[1]], False))
    cases = []
    standard = Draft202012Validator(schema)
    for name, (candidate, expected) in variants.items():
        standard_ok = standard.is_valid(candidate)
        report = diagnose(candidate, schema)
        local_ok = not report.errors and not report.skipped_checks
        assert standard_ok == local_ok == expected, name
        cases.append({'case': name, 'standard_schema_accepts': standard_ok,
                      'existing_public_interpreter_accepts': local_ok,
                      'expected_structural_result': expected})
    return {'version': 'mapping-split-design-shape-probe-v1',
        'manifest_sha256': sha256(Path('docs/audits/gate_a_reference_capacity_manifest.json').read_bytes()).hexdigest(),
        'inherited_requirements': manifest['inherited_geometry']['requirements_per_case'],
        'sizing': sizes, 'structural_cases': cases, 'model_api_calls': 0,
        'new_runtime_implemented': False, 'original_ledger_read_or_written': False,
        'business_output_or_evaluation_read': False, 'full_payload_capacity_validated': False,
        'semantic_acceptance': False, 'independent_design_review': False,
        'limitations': [
            'Positional slots require a future immutable order/version/hash binding and exact host expansion.',
            'Reordering valid targets remains structurally legal; correct semantic relationships require independent review.',
            'No live provider schema decoding or new workflow, correction, persistence or recovery was tested.',
            'Full normal context and original-wire correction capacity still require future implementation testing.',
        ]}


if __name__ == '__main__':
    with patch.object(socket.socket, 'connect', forbidden), patch.object(socket, 'create_connection', forbidden):
        result = probe()
    result['script_sha256'] = sha256(Path(__file__).read_bytes()).hexdigest()
    Path('docs/reports/gate_a_mapping_split_shape_probe.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'sizing_cases': len(result['sizing']),
                      'structural_cases': len(result['structural_cases']),
                      'full_payload_capacity_validated': False, 'model_api_calls': 0}))
