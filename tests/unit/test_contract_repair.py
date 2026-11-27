"""Neutral examples: no business answers, model transport or stage ledger."""
import copy
from dataclasses import replace
import hashlib
import json

import pytest

from ada.adapters.contract_repair import (
    CLAIM_KEY, MAX_ERRORS, MAX_FEEDBACK_BYTES, ContractCheck, ContractError,
    ContractRepairError, RepairTarget, build_repair_payload, claim_once,
    collect_errors, pointer, prepare_plan, report_errors, validate_replacement,
)


SNAPSHOT = 'a' * 64


def candidate():
    return {'reason': 'Preserve this explanation.', 'parameters': {
        'definition': 'This complete business definition must not change.',
        'sources': ['PUBLIC-A', 'PUBLIC-B'], 'target': 'BAD',
        'conditions': ['First condition.', 'Second condition.']}}


def reference_error(path=('parameters', 'target'), values=('PUBLIC-A', 'PUBLIC-B')):
    return ContractError(path, 'unknown_public_reference',
                         'Select one identifier from the complete public reference set.',
                         'reference', RepairTarget(path, 'reference', values))


def make_plan(value=None, errors=None, **kwargs):
    value = candidate() if value is None else value
    arguments = dict(run_id='run-1', parent_request_id='run-1:ada:2',
                     parent_status='SETTLED', parent_raw=json.dumps(value),
                     snapshot_sha256=SNAPSHOT,
                     report=report_errors([reference_error()] if errors is None else errors))
    arguments.update(kwargs)
    return prepare_plan(**arguments)


def validate(plan, value, **kwargs):
    arguments = dict(claim=claim_once({}, plan)[CLAIM_KEY],
                     current_snapshot_sha256=SNAPSHOT, full_validate=lambda value: [])
    arguments.update(kwargs)
    return validate_replacement(plan, json.dumps(value), **arguments)


def test_reference_repair_preserves_complete_original_and_full_revalidates():
    original = candidate()
    raw = json.dumps(original, indent=2)
    plan = make_plan(original, parent_raw=raw)
    fixed = copy.deepcopy(original)
    fixed['parameters']['target'] = 'PUBLIC-B'
    observed = []
    result = validate(plan, fixed, full_validate=lambda value: observed.append(value) or [])
    assert result == fixed and observed == [fixed]
    assert plan.parent_raw_sha256 == hashlib.sha256(raw.encode()).hexdigest()
    assert json.loads(plan.candidate_json) == original
    result['parameters']['target'] = 'CHANGED'
    assert json.loads(plan.candidate_json) == original


@pytest.mark.parametrize('change', [
    lambda value: value['parameters'].update(definition='An invented new condition.'),
    lambda value: value.update(reason='A different analysis.'),
    lambda value: value['parameters']['conditions'].reverse(),
    lambda value: value['parameters'].update(extra='Unexpected'),
    lambda value: value['parameters']['sources'].append('PUBLIC-C'),
])
def test_valid_other_fields_cannot_change_during_reference_repair(change):
    plan = make_plan()
    fixed = candidate()
    fixed['parameters']['target'] = 'PUBLIC-A'
    change(fixed)
    with pytest.raises(ContractRepairError, match='changed_frozen_content'):
        validate(plan, fixed)


@pytest.mark.parametrize('value', ['UNKNOWN', [], {}, True, 1.0, None])
def test_reference_must_be_scalar_in_the_full_public_domain(value):
    fixed = candidate()
    fixed['parameters']['target'] = value
    with pytest.raises(ContractRepairError, match='outside_public_domain'):
        validate(make_plan(), fixed)


@pytest.mark.parametrize('old_index', [True, 1.5, -1, 'one', None])
def test_invalid_reference_index_can_be_reselected_without_touching_other_fields(old_index):
    original = {'index': old_index, 'description': 'same'}
    error = reference_error(('index',), (0, 1, 2))
    plan = make_plan(original, [error])
    assert validate(plan, {'index': 1, 'description': 'same'}) == {'index': 1, 'description': 'same'}


@pytest.mark.parametrize('mode,original,fixed', [
    ('wrap_singleton', {'field': 'exact unchanged content'}, {'field': ['exact unchanged content']}),
    ('wrap_singleton', {'field': {'text': 'same'}}, {'field': [{'text': 'same'}]}),
    ('unwrap_singleton', {'field': ['exact unchanged content']}, {'field': 'exact unchanged content'}),
])
def test_lossless_local_type_packaging(mode, original, fixed):
    error = ContractError(('field',), 'type_packaging', 'Use the stated singleton packaging.',
                          'type', RepairTarget(('field',), mode))
    plan = make_plan(original, [error])
    assert validate(plan, fixed) == fixed
    changed = {'field': ['different content']}
    with pytest.raises(ContractRepairError, match='changed_frozen_content'):
        validate(plan, changed)


def test_unique_key_rename_preserves_entire_original_value():
    original = {'requrements': [{'definition': 'Preserve all text.'}], 'reason': 'same'}
    error = ContractError(('requrements',), 'known_key_typo', 'The public key is requirements.',
                          target=RepairTarget(('requrements',), 'rename_key', destination='requirements'))
    plan = make_plan(original, [error])
    fixed = {'requirements': original['requrements'], 'reason': 'same'}
    assert validate(plan, fixed) == fixed
    fixed['requirements'][0]['definition'] = 'revised'
    with pytest.raises(ContractRepairError, match='changed_frozen_content'):
        validate(plan, fixed)


def test_existing_destination_and_ambiguous_parents_are_not_repairable():
    error = ContractError(('old',), 'typo', 'Use key new.',
                          target=RepairTarget(('old',), 'rename_key', destination='new'))
    with pytest.raises(ContractRepairError, match='ambiguous_key'):
        make_plan({'old': 'text', 'new': 'other'}, [error])
    error = ContractError(('outer', 'new'), 'missing_reference', 'Supply a public reference.',
                          'reference', RepairTarget(('outer', 'new'), 'insert_reference', ('PUBLIC-A',)))
    with pytest.raises(ContractRepairError, match='unsafe_reference_insertion'):
        make_plan({'outer': []}, [error])


def test_missing_required_reference_is_explicit_but_business_text_is_not():
    original = {'definition': 'Already present'}
    error = ContractError(('source',), 'missing_public_reference', 'A public source ID is required.',
                          'reference', RepairTarget(('source',), 'insert_reference', ('PUBLIC-A', 'PUBLIC-B')))
    plan = make_plan(original, [error])
    assert validate(plan, dict(original, source='PUBLIC-A')) == dict(original, source='PUBLIC-A')
    missing_business = ContractError(('definition',), 'required_business_definition',
                                     'A complete business definition is required.')
    with pytest.raises(ContractRepairError, match='nonrepairable'):
        make_plan({}, [missing_business])


@pytest.mark.parametrize('status', ['UNKNOWN', 'PENDING', 'FAILED', ''])
def test_only_known_settled_parent_can_be_repaired(status):
    with pytest.raises(ContractRepairError, match='settled_complete_parent'):
        make_plan(parent_status=status)


@pytest.mark.parametrize('raw', ['{', '{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}', '{"a":1e999}'])
def test_ambiguous_invalid_or_nonfinite_json_cannot_be_repaired(raw):
    with pytest.raises(ContractRepairError):
        make_plan(parent_raw=raw)


def test_truncated_response_never_qualifies():
    with pytest.raises(ContractRepairError, match='settled_complete_parent'):
        make_plan(response_complete=False)


def test_claim_consumes_one_slot_without_mutating_callers_state():
    plan = make_plan()
    original = {'run_id': 'run-1', 'model_calls': 7}
    claimed = claim_once(original, plan)
    assert CLAIM_KEY not in original and claimed['model_calls'] == 7
    with pytest.raises(ContractRepairError, match='already_claimed'):
        claim_once(claimed, plan)
    other = make_plan(parent_request_id='run-1:ada:3')
    with pytest.raises(ContractRepairError, match='already_claimed'):
        claim_once(claimed, other)
    with pytest.raises(ContractRepairError, match='run_mismatch'):
        claim_once({'run_id': 'different'}, plan)


def test_claim_parent_raw_and_snapshot_are_frozen():
    plan = make_plan()
    fixed = candidate()
    fixed['parameters']['target'] = 'PUBLIC-A'
    altered = claim_once({}, plan)[CLAIM_KEY]
    altered['parent_raw_sha256'] = 'b' * 64
    with pytest.raises(ContractRepairError, match='claim_mismatch'):
        validate(plan, fixed, claim=altered)
    with pytest.raises(ContractRepairError, match='snapshot_changed'):
        validate(plan, fixed, current_snapshot_sha256='b' * 64)
    with pytest.raises(ContractRepairError, match='plan_changed'):
        validate(replace(plan, candidate_json='{}'), fixed)


def test_complete_host_validation_is_required_after_local_edits():
    plan = make_plan()
    fixed = candidate()
    fixed['parameters']['target'] = 'PUBLIC-A'
    semantic = ContractError(('parameters',), 'remaining_host_rule',
                             'The complete authoritative rule still fails.', 'global')
    with pytest.raises(ContractRepairError, match='failed_complete_host_validation'):
        validate(plan, fixed, full_validate=lambda value: [semantic])

    def failure(value):
        raise ValueError('private validator detail must never be exposed')
    with pytest.raises(ContractRepairError, match='complete_host_revalidation_failed') as caught:
        validate(plan, fixed, full_validate=failure)
    assert 'private validator' not in str(caught.value)


def test_feedback_cap_marks_overflow_and_forbids_repair():
    errors = [reference_error(('references', index)) for index in range(MAX_ERRORS + 1)]
    report = report_errors(errors)
    assert report.truncated and report.total_errors == MAX_ERRORS + 1
    assert len(report.errors) <= MAX_ERRORS
    assert len(report.feedback_json.encode()) <= MAX_FEEDBACK_BYTES
    with pytest.raises(ContractRepairError, match='complete_error_report'):
        make_plan(report=report)
    error = replace(reference_error(), rule='公开规则' * 3000)
    report = report_errors([error])
    assert report.truncated and report.total_errors == 1 and not report.errors
    assert len(report.feedback_json.encode()) <= MAX_FEEDBACK_BYTES


def test_error_report_is_deterministic_and_tampering_is_detected():
    one = reference_error(('one',))
    two = reference_error(('two',))
    assert report_errors([one, two]) == report_errors([two, one])
    report = report_errors([reference_error()])
    with pytest.raises(ContractRepairError, match='error_report_changed'):
        make_plan(report=replace(report, feedback_json='{}'))


def test_collection_checks_independent_errors_and_records_dependency_skip():
    original = {'bad_parent': 'scalar', 'other': 'BAD'}
    calls = []
    bad = ContractError(('bad_parent',), 'parent_type', 'Expected an object.',
                        'type', dependent_checks_skipped=True)
    checks = [
        ContractCheck('shape', lambda value: [bad]),
        ContractCheck('dependent_reference', lambda value: calls.append('dependent') or [],
                      dependencies=(('bad_parent', 'source'),)),
        ContractCheck('independent_reference', lambda value: [reference_error(('other',))]),
    ]
    report = collect_errors(original, checks)
    assert report.total_errors == 2 and not calls
    assert report.skipped_checks == ('dependent_reference:invalid_parent',)
    assert original == {'bad_parent': 'scalar', 'other': 'BAD'}


def test_unknown_validator_exception_is_nonrepairable_and_not_disclosed():
    def failure(value):
        raise ValueError('secret internal business answer')
    report = collect_errors(candidate(), [ContractCheck('full', failure)])
    assert report.errors[0].code == 'unlocatable_host_validation_failure'
    assert 'secret' not in report.feedback_json
    with pytest.raises(ContractRepairError, match='nonrepairable'):
        make_plan(report=report)


def test_validation_checks_cannot_mutate_the_original():
    original = candidate()
    def mutate(value):
        value['parameters']['definition'] = 'changed'
        return []
    assert not collect_errors(original, [ContractCheck('mutating', mutate)]).errors
    assert original == candidate()


def test_overlapping_paths_cannot_open_a_business_subtree():
    original = {'field': {'source': 'BAD'}}
    outer = ContractError(('field',), 'packaging', 'Wrap the original value.',
                          'type', RepairTarget(('field',), 'wrap_singleton'))
    inner = reference_error(('field', 'source'))
    with pytest.raises(ContractRepairError, match='overlapping_repair_targets'):
        make_plan(original, [outer, inner])
    with pytest.raises(ContractRepairError, match='unsafe_repair_target'):
        RepairTarget((), 'wrap_singleton')


def test_pointer_preserves_typed_paths_and_escapes_display():
    assert pointer(('a/b', '~source', 0)) == '/a~1b/~0source/0'
    with pytest.raises(ContractRepairError, match='invalid_field_path'):
        RepairTarget(('field', True), 'reference', ('PUBLIC-A',))


def test_payload_keeps_full_context_schema_candidate_and_public_feedback():
    original = candidate()
    original['parameters']['definition'] = '完整业务文本' * 20000
    plan = make_plan(original)
    source = {'model': 'fixed-model', 'messages': [
        {'role': 'system', 'content': 'Complete normal system message.'},
        {'role': 'user', 'content': '{"context":"complete"}'}],
        'response_format': {'type': 'json_schema', 'json_schema': {'schema': {'type': 'object'}}},
        'max_completion_tokens': 12288}
    before = copy.deepcopy(source)
    payload = build_repair_payload(source, plan)
    assert source == before
    assert payload['messages'][:-1] == source['messages']
    assert payload['response_format'] == source['response_format']
    correction = json.loads(payload['messages'][-1]['content'])
    assert correction['original_candidate'] == original
    assert correction['errors'] == json.loads(plan.feedback_json)
    assert correction['allowed_targets'] == json.loads(plan.targets_json)
    assert len(json.dumps(payload).encode()) > 262144  # Deliberately not truncated to fit.
    for private in ('parent_raw_sha256', 'snapshot_sha256', 'parent_request_id', 'plan_sha256', 'run_id'):
        assert private not in correction


def test_repair_payload_rejects_tampered_plan():
    with pytest.raises(ContractRepairError, match='plan_changed'):
        build_repair_payload({'messages': []}, replace(make_plan(), targets_json='[]'))


def test_link_only_planning_cannot_fall_back_to_a_full_action_correction():
    with pytest.raises(ContractRepairError, match='plan_link_patch_requires_only_missing_operation_links'):
        make_plan(compact_plan_links=True)
