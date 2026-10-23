"""Synthetic lossless-context tests; no real run, credentials or model calls."""
import copy
from dataclasses import replace
import json

import pytest

from ada.adapters.catalog import canonical
from ada.adapters.cloud import ModelCallError
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.readiness_projection import compact_repeated_context, expand_repeated_context, METADATA
from tests.unit.test_gate_a import config


def requirement(rid):
    text = 'A documented generic input fact. ' * 8
    return {'id': rid, 'capability': 'Generic capability', 'description': text * 2,
            'entities': ['input record'], 'information': [text, 'Another fact. ' + text[:200]],
            'relationships': [text], 'freshness': text, 'source_conditions': [text],
            'dependencies': [], 'acceptance': [text], 'criticality': 'critical',
            'alternative': text, 'specification_refs': ['X'], 'coverage': 'deep'}


def envelope():
    definitions = [requirement('R' + str(i)) for i in range(3)]
    return {'role': 'ada', 'specification': {'clauses': [{'id': 'X', 'text': 'A generic operation.'}]},
        'documents': {}, 'observations': [], 'state': {
            'phase': 'investigation', 'requirements': definitions,
            'full_definition_ids': [r['id'] for r in definitions], 'deep_definitions_complete': True,
            'validation_scope': {'deep_clause_ids': ['X']}, 'requirement_traceability_required': True,
            'analysis_reference_mode': 'field_pointer_v2', 'condition_review_required': True,
            'known_evidence': [{'id': 'E1', 'tool': 'inspect_source'}],
            'rejected_proposal': {'tool': 'refine_requirements', 'reason': 'Investigate generic uncertainty',
                'evidence_ids': ['E1'], 'parameters': {'requirements': copy.deepcopy(definitions),
                'resolutions': [], 'exclusions': [], 'condition_reviews': []}},
            'last_error': {'tool': 'refine_requirements', 'reason': 'generic_contract_error'}}}


def model(limit=65536):
    # The projection reads only this nonexistent test variable, never a real key.
    return ReadinessModel(replace(config(), credential_ref='env:ADA_PROJECTION_UNIT_TEST_KEY',
                                 max_input_bytes=limit, max_input_tokens=100000), None)


def message_content(payload):
    return json.loads(payload['messages'][1]['content'])


def test_rejected_requirements_roundtrip_without_mutating_input():
    original = envelope()
    saved = copy.deepcopy(original)
    compact = compact_repeated_context(original)
    assert compact is not original and len(canonical(compact)) < len(canonical(original))
    assert compact['state'][METADATA]['rejected_requirement_indices'] == [0, 1, 2]
    row = compact['state']['rejected_proposal']['parameters']['requirements'][0]
    assert row['current_requirement_id'] == 'R0' and row['literal_fields'] == {}
    assert set(row['copy_fields']) == set(saved['state']['requirements'][0])
    assert canonical(expand_repeated_context(compact)) == canonical(original)
    assert original == saved


def test_missing_new_and_malformed_fields_remain_exactly_as_rejected():
    original = envelope()
    rows = original['state']['rejected_proposal']['parameters']['requirements']
    rows[0].pop('acceptance')
    rows[0]['new_unknown_field'] = {'nested': [None, False, 1]}
    rows[0]['relationships'] = None
    rows.extend([None, 'malformed row', {'id': 'UNKNOWN', 'information': []}])
    compact = compact_repeated_context(original)
    encoded = compact['state']['rejected_proposal']['parameters']['requirements'][0]
    assert 'acceptance' not in encoded['copy_fields'] and 'acceptance' not in encoded['literal_fields']
    assert encoded['literal_fields']['relationships'] is None
    assert encoded['literal_fields']['new_unknown_field'] == {'nested': [None, False, 1]}
    assert compact['state']['rejected_proposal']['parameters']['requirements'][3:] == rows[3:]
    assert canonical(expand_repeated_context(compact)) == canonical(original)


@pytest.mark.parametrize('current,rejected', [(True, 1), (False, 0), (1, 1.0), ([True], [1])])
def test_copy_fields_compare_canonical_types_not_python_equality(current, rejected):
    original = envelope()
    original['state']['requirements'][0]['information'] = current
    original['state']['rejected_proposal']['parameters']['requirements'][0]['information'] = rejected
    compact = compact_repeated_context(original)
    encoded = compact['state']['rejected_proposal']['parameters']['requirements'][0]
    assert 'information' not in encoded['copy_fields']
    assert canonical(encoded['literal_fields']['information']) == canonical(rejected)
    assert canonical(expand_repeated_context(compact)) == canonical(original)


@pytest.mark.parametrize('attack', ['not_marked_full', 'summary_despite_mark', 'duplicate_id'])
def test_summary_and_ambiguous_current_definitions_are_not_reference_sources(attack):
    original = envelope()
    if attack == 'not_marked_full':
        original['state']['full_definition_ids'] = []
    elif attack == 'summary_despite_mark':
        original['state']['requirements'] = [{'id': r['id'], 'capability': r['capability']}
                                            for r in original['state']['requirements']]
    else:
        original['state']['requirements'] += copy.deepcopy(original['state']['requirements'])
    assert compact_repeated_context(original) == original


@pytest.mark.parametrize('malformed', [None, 'wrong', [], {'parameters': None},
    {'parameters': {'requirements': 'wrong'}}, {'parameters': {'requirements': [None, False, 3]}}])
def test_malformed_rejected_structure_is_not_repaired(malformed):
    original = envelope()
    original['state']['rejected_proposal'] = malformed
    assert compact_repeated_context(original) == original


def trace_envelope():
    original = envelope()
    original['state']['rejected_proposal'] = None
    r = original['state']['requirements'][0]
    original['state']['analysis_resolution'] = {'resolutions': [
        {'analysis_id': 'A' + str(i), 'targets': [
            {'requirement_id': 'R0', 'field': 'information', 'index': None, 'quote': copy.deepcopy(r['information'])},
            {'requirement_id': 'R0', 'field': 'description', 'index': None, 'quote': r['description']},
            {'requirement_id': 'R0', 'field': 'information', 'index': 1, 'quote': r['information'][1]},
            {'requirement_id': 'R0', 'field': 'acceptance', 'index': None, 'quote': ['stale old text ' * 30]},
        ]} for i in range(4)], 'semantic_acceptance': False}
    return original


def test_exact_trace_quotes_can_be_referenced_but_stale_quotes_remain_literal():
    original = trace_envelope()
    saved = copy.deepcopy(original)
    assert compact_repeated_context(original) == original
    compact = compact_repeated_context(original, include_trace_quotes=True)
    assert compact['state'][METADATA]['trace_quote_paths'] == [[ri, ti] for ri in range(4) for ti in range(3)]
    assert compact['state']['analysis_resolution']['resolutions'][0]['targets'][3]['quote'] == ['stale old text ' * 30]
    assert canonical(expand_repeated_context(compact)) == canonical(original)
    assert original == saved


@pytest.mark.parametrize('value,quote,index', [([True], [1], None), ([0], [False], None),
    (['a long value ' * 30], 'a long value ' * 30, True), (['a long value ' * 30], 'a long value ' * 30, -1)])
def test_trace_quote_types_and_pointer_indexes_are_strict(value, quote, index):
    original = trace_envelope()
    original['state']['requirements'][0]['information'] = value
    target = {'requirement_id': 'R0', 'field': 'information', 'index': index, 'quote': quote}
    original['state']['analysis_resolution']['resolutions'][0]['targets'].append(copy.deepcopy(target))
    compact = compact_repeated_context(original, include_trace_quotes=True)
    assert compact['state']['analysis_resolution']['resolutions'][0]['targets'][-1] == target
    assert canonical(expand_repeated_context(compact)) == canonical(original)


def test_unmarked_literal_encoding_like_objects_are_not_expanded():
    original = envelope()
    marker_like = {'current_requirement_id': 'R0', 'copy_fields': ['id'], 'literal_fields': {}}
    original['state']['rejected_proposal']['parameters']['requirements'].append(marker_like)
    compact = compact_repeated_context(original)
    assert compact['state'][METADATA]['rejected_requirement_indices'] == [0, 1, 2]
    assert canonical(expand_repeated_context(compact)) == canonical(original)


def test_rules_statistics_and_explicit_retrieval_are_preserved():
    original = envelope()
    original['state']['discovery'] = {'rules': {'business_rule': 'Documented rule'}, 'sources': ['generic-source']}
    original['observations'] = [
        {'id': 'E1', 'tool': 'profile_source', 'observation': {'rows': 50, 'distinct': 17}},
        {'id': 'E2', 'tool': 'retrieve_evidence', 'observation': {'rows': [{'field': str(i)} for i in range(10)]}},
    ]
    compact = compact_repeated_context(original)
    assert compact['observations'] == original['observations']
    assert compact['state']['discovery'] == original['state']['discovery']
    assert compact['state']['requirements'] == original['state']['requirements']
    assert canonical(expand_repeated_context(compact)) == canonical(original)


def test_reload_sorting_keeps_projection_and_roundtrip_deterministic():
    original = envelope()
    original['state']['analysis_resolution'] = trace_envelope()['state']['analysis_resolution']
    reloaded = json.loads(json.dumps(original, sort_keys=True))
    left = compact_repeated_context(original, include_trace_quotes=True)
    right = compact_repeated_context(reloaded, include_trace_quotes=True)
    assert canonical(left) == canonical(right)
    assert canonical(expand_repeated_context(right)) == canonical(original)


def test_already_sendable_payload_does_not_invoke_compaction(monkeypatch):
    original = envelope()
    expected = model().project(original)
    assert METADATA not in message_content(expected)['context']['state']
    budget = len(canonical(expected['messages'])) + 1
    def forbidden(*args, **kwargs):
        pytest.fail('sendable payload unnecessarily compacted')
    monkeypatch.setattr('ada.adapters.readiness_projection.compact_repeated_context', forbidden)
    assert model(budget).project(original) == expected


def test_over_budget_projection_fits_without_altering_schema_or_original_context():
    original = envelope()
    baseline = model().project(original)
    full = message_content(baseline)
    compact = compact_repeated_context(full['context'])
    saved = copy.deepcopy(original)
    candidate = copy.deepcopy(full)
    candidate['context'] = compact
    messages = copy.deepcopy(baseline['messages'])
    messages[1]['content'] = json.dumps(candidate, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    budget = len(canonical(messages)) + 1
    assert budget < len(canonical(baseline['messages']))
    projected = model(budget).project(original)
    assert len(canonical(projected['messages'])) <= budget
    assert projected['response_format'] == baseline['response_format']
    assert expand_repeated_context(message_content(projected)['context']) == full['context']
    token_limited = replace(model().config,
        max_input_tokens=budget + len(canonical(baseline['response_format'])) + 1024)
    assert ReadinessModel(token_limited, None).project(original) == projected
    assert original == saved


def test_optional_trace_deduplication_is_used_only_if_needed():
    original = trace_envelope()
    baseline = model().project(original)
    content = message_content(baseline)
    content['context'] = compact_repeated_context(content['context'], include_trace_quotes=True)
    messages = copy.deepcopy(baseline['messages'])
    messages[1]['content'] = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    budget = len(canonical(messages)) + 1
    projected = model(budget).project(original)
    assert message_content(projected)['context']['state'][METADATA]['trace_quote_paths']
    assert expand_repeated_context(message_content(projected)['context']) == message_content(baseline)['context']


def test_irreducible_explicit_retrieval_still_stops_at_original_limit():
    original = envelope()
    original['observations'] = [{'id': 'E2', 'tool': 'retrieve_evidence',
                                 'observation': {'rows': [{'payload': 'x' * 60000}]}}]
    saved = copy.deepcopy(original)
    with pytest.raises(ModelCallError, match='input_projection_too_large'):
        model(20000).project(original)
    assert original == saved
