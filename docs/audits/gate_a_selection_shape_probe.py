"""Offline design measurements, never a production codec or capacity admission.

Read saved, neutral/normal pressure requests; reproject their intact contexts
through the current adapter. Compare two proposed set shapes and fixed row IDs.
Output measurements use abstract shapes, not corrected business candidates.
No provider, ledger, credentials, evaluation files or runtime changes.
"""
import argparse
import copy
from hashlib import sha256
import itertools
import json
from pathlib import Path
import socket
from unittest.mock import patch

from ada.adapters.catalog import canonical
from ada.adapters import relation_representation as representation
from ada.adapters.relation_reasoning import unpack_repeated_text
from docs.audits.gate_a_reference_capacity import adapter, implementation_hashes
from scripts.audit_text_capacity_preflight import sizes, never_connect

FIELDS = {'sources', 'clause_refs', 'anchors'}
CAPS = {'plan': 20000, 'draft': 120000, 'critique': 100000,
        'repair': 160000, 'mapping': 100000}
LEGEND = (
    'Design measurement only. Each set field uses its complete frozen ID domain. '
    'Flags: exactly one 0 or 1 per domain position; 1 selects that ID, 0 does not. '
    'Keyed: selected IDs are object keys with value true; omitted IDs are unselected. '
    'Retain existing minimum/maximum selection counts. Decode in frozen domain order. '
    'Source rows follow normal_source_ids exactly; disposition rows follow frozen findings exactly. '
    'No source/issue ID is generated for those rows. Other content, lists and host rules are unchanged. '
    'These structural selections never prove semantic correctness.'
)


def transformed_schema(schema, mode, domains):
    result = copy.deepcopy(schema)
    for key, child in result.get('properties', {}).items():
        enum = child.get('items', {}).get('enum')
        # Already fixed singleton selections and empty lists need no new form.
        if (key in FIELDS and child.get('type') == 'array' and enum
                and (len(enum) > 1 or child.get('maxItems', 0) > 1)):
            if key in domains and domains[key] != enum:
                raise ValueError('probe_requires_one_frozen_domain_per_field')
            domains[key] = enum
            if mode == 'flags':
                changed = {'type': 'array', 'items': {'enum': [0, 1]},
                           'minItems': len(enum), 'maxItems': len(enum)}
            else:
                changed = {'type': 'object', 'properties': {i: {'enum': [True]} for i in enum},
                           'required': [], 'additionalProperties': False,
                           'minProperties': child.get('minItems', 0),
                           'maxProperties': min(child['maxItems'], len(enum))}
            result['properties'][key] = changed
        else:
            result['properties'][key] = transformed_schema(child, mode, domains)
    if isinstance(result.get('items'), dict):
        result['items'] = transformed_schema(result['items'], mode, domains)
    for key in ('anyOf', 'allOf', 'oneOf'):
        if key in result:
            result[key] = [transformed_schema(child, mode, domains) for child in result[key]]
    return result


def fixed_rows(schema):
    parameters = schema['properties']['parameters']['properties']
    for key, identity in [('obligations', 'source'), ('source_reviews', 'source'),
                          ('dispositions', 'issue_id')]:
        if key in parameters:
            row = parameters[key]['items']
            row['properties'].pop(identity)
            row['required'].remove(identity)


def abstract_output(value, domains, mode):
    """Length experiment only: flags are placeholders, not chosen answers.

    Invalid original reference strings remain in keyed shapes. Flags have fixed
    length irrespective of selections. Neither result is validated or executed.
    Do not reinterpret this as a repair of the inherited invalid candidates.
    """
    if isinstance(value, dict):
        result = {}
        for key, child in value.items():
            if key in domains:
                if not isinstance(child, list) or not all(isinstance(x, str) for x in child):
                    raise ValueError('probe_reference_shape_not_measured')
                if len(set(child)) != len(child):
                    raise ValueError('probe_will_not_deduplicate')
                result[key] = ([0] * len(domains[key]) if mode == 'flags'
                               else {identifier: True for identifier in child})
            else:
                result[key] = abstract_output(child, domains, mode)
        return result
    if isinstance(value, list):
        return [abstract_output(child, domains, mode) for child in value]
    return value


def subset_checks():
    """Every subset in small generic domains round-trips without choosing one."""
    from jsonschema import Draft202012Validator
    count = 0
    for n in range(9):
        domain = [f'ID{i}' for i in range(n)]
        for flags in itertools.product((0, 1), repeat=n):
            selected = [i for i, flag in zip(domain, flags) if flag]
            keyed = {i: True for i in selected}
            assert [i for i in domain if i in keyed] == selected
            assert [int(i in keyed) for i in domain] == list(flags)
            count += 1
    # These are generic schema probes, not reconstructed business answers.
    base = {'type': 'object', 'properties': {'sources': {'type': 'array',
        'items': {'enum': ['A', 'B', 'C']}, 'minItems': 1, 'maxItems': 2}},
        'required': ['sources'], 'additionalProperties': False}
    proposed = transformed_schema(base, 'keyed', {})
    validator = Draft202012Validator(proposed)
    expected = [({'A': True}, True), ({'C': True, 'A': True}, True), ({}, False),
        ({'A': True, 'B': True, 'C': True}, False), ({'unknown': True}, False),
        ({'A': False}, False), ({'A': 1}, False), ({'A': 'true'}, False)]
    for value, valid in expected:
        assert validator.is_valid({'sources': value}) == valid
    retained = {'specification_refs': ['A', 'A'], 'dependencies': ['R1', 'R1']}
    assert abstract_output(retained, {'sources': ['A']}, 'keyed') == retained
    unchanged = {'properties': {key: {'type': 'array', 'items': {'enum': sorted(set(values))},
        'minItems': 0, 'maxItems': 20} for key, values in retained.items()}}
    assert transformed_schema(unchanged, 'keyed', {}) == unchanged
    return {'enumerated_subsets': count, 'domain_sizes': list(range(9)),
            'generic_schema_boundary_examples': len(expected),
            'specification_refs_and_dependencies_unchanged': True,
            'membership_preserved': True, 'original_array_order_preserved': False,
            'scope': 'pure representation math, no runtime/decoder/model acceptance'}


def probe(directory):
    result = []
    for phase, cap in CAPS.items():
        for suffix in ('ordinary', 'largest_parent', 'correction'):
            path = directory / f'relation_{phase}_{suffix}.json'
            raw = path.read_bytes(); saved = json.loads(raw)
            user = json.loads(saved['messages'][1]['content'])
            envelope = unpack_repeated_text(user) if 'text_locations' in user else user['context']
            envelope['state'][representation.KEY] = representation.VERSION
            model = adapter(cap); request_id = 'offline-selection-design:' + path.stem
            model.bind_thin_request(request_id)
            # Saved pressure contexts have no live knowledge catalog. Exercise
            # serializers only; this is explicitly not an authority/admission test.
            with patch.object(model, '_check_knowledge', lambda _: None):
                current, binding = model._thin_projection(envelope, request_id)
            assert representation.restore_context(json.loads(current['messages'][1]['content'])) == envelope
            base_schema = json.loads(binding.schema_json)
            feedback = json.loads(saved['messages'][-1]['content']) if len(saved['messages']) > 2 else None
            base_output = representation.rename_fields(feedback['original_candidate']) if feedback else None
            row = {'case': path.stem, 'source_sha256': sha256(raw).hexdigest(),
                   'phase': phase, 'input_cap': cap, 'current_input': sizes(current),
                   'schema_fields': sorted(base_schema['properties']), 'alternatives': {}}
            if base_output is not None:
                row['current_parent_characters'] = len(canonical(base_output).decode())
            for mode in ('flags', 'keyed'):
                domains = {}; schema = transformed_schema(base_schema, mode, domains)
                fixed_rows(schema)
                from jsonschema import Draft202012Validator
                from ada.adapters.readiness_schema import validate_native_schema
                Draft202012Validator.check_schema(schema)
                validate_native_schema(schema)
                candidate = copy.deepcopy(current)
                candidate['response_format']['json_schema']['schema'] = schema
                candidate['messages'][0]['content'] += '\n' + LEGEND
                content = json.loads(candidate['messages'][1]['content'])
                content['selection_domains'] = domains
                # Explicitly include disposition identity order as well as the
                # existing normal_source_ids; no implicit source/issue lookup.
                if phase == 'repair':
                    content['disposition_slots'] = [x['id'] for x in envelope['state']['relation_critique']['findings']]
                candidate['messages'][1]['content'] = canonical(content).decode()
                measured = sizes(candidate)
                measured.update(domain_counts={key: len(ids) for key, ids in domains.items()},
                    input_size_within_margin=measured['conservative_input_tokens'] * 10 <= cap * 9
                        and measured['wire_bytes'] * 10 <= 262144 * 9,
                    runtime_compatible=False, provider_generation_verified=False)
                measured['standard_schema_and_documented_native_keywords_checked'] = True
                if base_output is not None:
                    shaped = abstract_output(base_output, domains, mode)
                    parameters = shaped['parameters']
                    for key, identity in [('obligations', 'source'), ('source_reviews', 'source'),
                                          ('dispositions', 'issue_id')]:
                        for item in parameters.get(key, []):
                            item.pop(identity)
                    measured['abstract_parent_characters'] = len(canonical(shaped).decode())
                    measured['parent_length_within_read_cap'] = measured['abstract_parent_characters'] <= 65536
                    # Original error feedback is kept literally as a size
                    # illustration; a new codec/mask is NOT implemented here.
                    new_feedback = copy.deepcopy(feedback)
                    new_feedback['original_candidate'] = shaped
                    correction = copy.deepcopy(candidate)
                    correction['messages'].append({'role': 'user', 'content': canonical(new_feedback).decode()})
                    measured['illustrative_correction_input'] = sizes(correction)
                    measured['correction_mask_validated'] = False
                row['alternatives'][mode] = measured
            result.append(row)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--saved-dir', type=Path, action='append', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    before = implementation_hashes()
    with patch.object(socket.socket, 'connect', never_connect):
        reports = [{'label': p.name, 'rows': probe(p)} for p in args.saved_dir]
    assert before == implementation_hashes()
    report = {'version': 'selection-shape-design-probe-v1', 'status': 'DESIGN_MEASUREMENT_ONLY',
        'audit_sha256': sha256(Path(__file__).read_bytes()).hexdigest(),
        'model_api_calls': 0, 'runtime_modified': False, 'capacity_go': False,
        'live_knowledge_authority_checked': False,
        'full_861_matrix_rerun': False, 'semantic_acceptance': False,
        'implementation_sha256': before, 'subset_checks': subset_checks(), 'reports': reports}
    with args.output.open('x') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2); stream.write('\n')
    print(json.dumps({'status': report['status'], 'saved_requests': sum(len(x['rows']) for x in reports)}))


if __name__ == '__main__':
    main()
