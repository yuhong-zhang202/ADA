"""Frozen selection domains, exact row identities and bounded key correction."""
import copy
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from ada.adapters import relation_representation as wire
from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import (
    CLAIM_KEY, ContractRepairError, REFERENCE_KEYS_VERSION, build_repair_payload,
    claim_once, prepare_plan, validate_replacement,
)
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.relation_reference_checks import diagnose_references
from ada.adapters.thin_contract import expand_action
from ada.domain.contracts import Action
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_reasoning as workflow
from ada.state.relation_budget import configuration
from tests.unit.test_source_obligations import setup, drafted, critique, req, spec


def projection(state, action, specification=None, *, version=wire.SELECTION_VERSION):
    specification = specification or spec()
    state['manifest'][wire.KEY] = version
    envelope = workflow.context(SimpleNamespace(specification=specification), state)
    model = ReadinessModel(configuration(160000), object())
    model.interface_version = 'thin-contract-v1'; model.bind_reference_policy(ANCHORED)
    payload, binding = model._thin_projection(envelope, 'selection:0')
    value = copy.deepcopy(vars(action)); bound = json.loads(binding.fields_json)
    for key in bound['action']:
        value.pop(key)
    for key in bound['parameters']:
        value['parameters'].pop(key)
    candidate = wire.output_to_wire(value, envelope)
    return envelope, payload, binding, candidate


def expand(value, envelope, binding):
    return expand_action(canonical(value).decode(), binding, envelope,
                         request_id='selection:0', reference_policy=ANCHORED)


def admit(state, action, version=wire.SELECTION_VERSION):
    envelope, payload, binding, value = projection(state, action, version=version)
    assert envelope['state'][wire.KEY] == version
    schema = json.loads(binding.schema_json)
    Draft202012Validator.check_schema(schema)
    assert Draft202012Validator(schema).is_valid(value)
    host = expand(value, envelope, binding)
    check = diagnose(value, schema, reference_policy=ANCHORED, representation=version,
        host_validate=lambda _: diagnose_references(Action(**host), state, spec()))
    assert not check.errors and not check.skipped_checks
    workflow.apply(state, Action(**host), spec())
    state['model_calls'] += 1; state['tool_calls'] += 1
    return envelope, value, host


def test_six_steps_keep_full_content_fixed_rows_critic_isolation_and_no_acceptance():
    state, action = setup()
    original = copy.deepcopy(action.parameters)
    e, value, host = admit(state, action)
    assert all('source' not in row for row in value['parameters']['obligations'])
    assert [row['source_id'] for row in host['parameters']['source_obligations']] == e['state']['normal_source_ids']
    assert host['parameters']['source_obligations'] == original['source_obligations']
    assert host['parameters']['plan']['operations'][0]['basis']['source_ids'] == sorted(e['state']['normal_source_ids'])
    for i, clause in enumerate(('TASK-A', 'TASK-B')):
        body = req(i, clause)
        _, _, decoded = admit(state, Action('draft_related_requirements',
            {'requirements': [body], 'mappings': []}, 'Draft neutral facts.', []))
        assert decoded['parameters']['requirements'][0] == body
    e, value, _ = admit(state, critique(state))
    assert 'relation_plan' not in e['state'] and 'source_obligation_plan' not in e['state']
    assert all('source' not in row for row in value['parameters']['source_reviews'])
    action = Action('revise_relation_content', {'requirements_sha256': digest(state['requirements']),
        'plan_sha256': digest(state['relation_plan']), 'critique_sha256': digest(state['relation_critique']),
        'plan_updates': {'operations': [], 'relations': []}, 'updates': [], 'dispositions': []},
        'Retain neutral content.', [])
    admit(state, action)
    slots = state['relation_staging']['slots']
    admit(state, Action('select_relation_targets', {'staged_sha256': state['relation_staging']['sha256'],
        'selections': [[{'requirement_id': 'R0', 'field': 'description', 'index': None}] for _ in slots]},
        'Select existing content.', []))
    assert state['model_calls'] == 6
    assert state['stop_reason'] == 'RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert not state.get('acceptance')


@pytest.mark.parametrize('selected_id', list(wire.ALIASES) + list(wire.REVERSE))
def test_id_keys_that_are_field_names_are_never_renamed(selected_id):
    state, action = setup(); material = spec()
    material['confirmed_business_reference']['facts'][0]['id'] = selected_id
    material['business_reference_provenance']['source_sha256'] = digest(material['confirmed_business_reference'])
    action.parameters['plan']['operations'][0]['basis']['source_ids'] = [selected_id]
    action.parameters['source_obligations'][-1]['source_id'] = selected_id
    e, _, binding, candidate = projection(state, action, material)
    assert candidate['parameters']['plan']['operations'][0]['basis']['sources'] == {selected_id: True}
    result = expand(candidate, e, binding)
    assert result['parameters']['plan']['operations'][0]['basis']['source_ids'] == [selected_id]


@pytest.mark.parametrize('defect', ['false', 'integer', 'string', 'empty', 'missing_row', 'extra_row', 'source_field', 'duplicate_json'])
def test_invalid_set_or_fixed_rows_are_rejected(defect):
    state, action = setup(); e, _, binding, candidate = projection(state, action)
    selected = candidate['parameters']['plan']['operations'][0]['basis']['sources']
    identifier = next(iter(selected))
    if defect in {'false', 'integer', 'string'}:
        selected[identifier] = {'false': False, 'integer': 1, 'string': 'true'}[defect]
    elif defect == 'empty': selected.clear()
    elif defect == 'missing_row': candidate['parameters']['obligations'].pop()
    elif defect == 'extra_row': candidate['parameters']['obligations'].append(copy.deepcopy(candidate['parameters']['obligations'][0]))
    elif defect == 'source_field': candidate['parameters']['obligations'][0]['source'] = identifier
    raw = canonical(candidate).decode()
    if defect == 'duplicate_json':
        raw = raw.replace('"sources":{', '"sources":{"'+identifier+'":true,', 1)
    with pytest.raises(ValueError):
        expand_action(raw, binding, e, request_id='selection:0', reference_policy=ANCHORED)


def test_duplicate_old_array_is_never_silently_encoded_and_old_binding_cannot_upgrade():
    state, action = setup(); e, _, binding, value = projection(state, action)
    bad = copy.deepcopy(vars(action)); bad['parameters']['plan']['operations'][0]['clause_refs'] *= 2
    with pytest.raises(ValueError, match='members_invalid'):
        wire.output_to_wire(bad, e)
    bound = json.loads(binding.fields_json); bound[wire.KEY]['version'] = wire.VERSION
    with pytest.raises(ValueError, match='binding_mismatch'):
        expand(value, e, replace(binding, fields_json=canonical(bound).decode()))


def key_case(count=1):
    value = {'parameters': {'basis': {'sources': {'A': True, **{f'BAD{i}': True for i in range(count)}}}},
             'reason': 'Preserve business content and choices.'}
    schema = {'type': 'object', 'properties': {'parameters': {'type': 'object', 'properties': {
        'basis': {'type': 'object', 'properties': {'sources': {'type': 'object',
        'properties': {k: {'enum': [True]} for k in ('A', 'B', 'C')}, 'required': [],
        'additionalProperties': False, 'minProperties': 1, 'maxProperties': 3}}}}},
        'reason': {'type': 'string'}}}
    report = diagnose(value, schema, representation=wire.SELECTION_VERSION)
    plan = prepare_plan(run_id='r', parent_request_id='r:ada:0', parent_status='SETTLED',
        parent_raw=canonical(value).decode(), snapshot_sha256='a'*64, report=report, allow_reference_keys=True)
    return value, schema, report, plan


def test_key_correction_full_unused_domain_distinct_assignment_and_frozen_content():
    original, schema, report, plan = key_case(2)
    assert len(report.errors) == 2 and all(e.target.values == ('B', 'C') for e in report.errors)
    assert plan.version == REFERENCE_KEYS_VERSION
    replacement = copy.deepcopy(original)
    replacement['parameters']['basis']['sources'] = {'C': True, 'B': True, 'A': True}
    seen = []
    def validate(value):
        seen.append(value)
        return diagnose(value, schema, representation=wire.SELECTION_VERSION)
    result = validate_replacement(plan, canonical(replacement).decode(), claim=claim_once({}, plan)[CLAIM_KEY],
        current_snapshot_sha256='a'*64, full_validate=validate)
    assert result == replacement and seen == [replacement]
    assert build_repair_payload({'messages': []}, plan)['messages'][-1]['content'].find(REFERENCE_KEYS_VERSION) >= 0
    with pytest.raises(ContractRepairError, match='policy_required'):
        prepare_plan(run_id='r', parent_request_id='r:ada:0', parent_status='SETTLED',
            parent_raw=canonical(original).decode(), snapshot_sha256='a'*64, report=report)
    legacy = diagnose(original, schema, representation=wire.VERSION)
    assert all(e.target is None for e in legacy.errors)


@pytest.mark.parametrize('defect', ['drop', 'add', 'change_valid', 'change_text', 'false', 'unchanged_unknown', 'outside_domain'])
def test_reference_key_mask_rejects_selection_count_or_unlisted_changes(defect):
    original, _, _, plan = key_case()
    changed = copy.deepcopy(original); selected = {'A': True, 'B': True}
    if defect == 'drop': selected.pop('B')
    elif defect == 'add': selected['C'] = True
    elif defect == 'change_valid': selected = {'B': True, 'C': True}
    elif defect == 'change_text': changed['reason'] += ' changed'
    elif defect == 'false': selected['B'] = False
    elif defect == 'unchanged_unknown': selected = original['parameters']['basis']['sources']
    elif defect == 'outside_domain': selected = {'A': True, 'OUTSIDE': True}
    changed['parameters']['basis']['sources'] = selected
    with pytest.raises(ContractRepairError):
        validate_replacement(plan, canonical(changed).decode(), claim=claim_once({}, plan)[CLAIM_KEY],
            current_snapshot_sha256='a'*64, full_validate=lambda _: [])


def test_more_unknown_keys_than_unused_domain_stays_terminal():
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        key_case(3)


def test_fixed_dispositions_restore_each_identity_and_leave_nonset_lists_unchanged():
    state = drafted(); action = critique(state)
    for identifier in ('ISSUE-Z', 'ISSUE-A'):
        action.parameters['critique']['findings'].append({'id': identifier, 'kind': 'uncertain',
            'basis': {'source_ids': ['TASK-A']}, 'requirement_anchors': ['R1', 'R0'],
            'requirement_targets': [], 'missing_or_unsupported': 'Neutral missing fact.',
            'admissible_situation': 'Neutral unresolved situation.', 'affected_scope': 'TASK-A'})
    row = next(r for r in action.parameters['source_reviews'] if r['source_id'] == 'TASK-A')
    row.update(verdict='uncertain', finding_ids=['ISSUE-Z', 'ISSUE-A'])
    admit(state, action)
    update = {k: copy.deepcopy(v) for k, v in state['requirements'][0].items() if k != 'version'}
    update['specification_refs'] *= 2
    update['dependencies'] = ['R1', 'R1']
    rows = [{'issue_id': i, 'decision': 'unresolved', 'basis': {'source_ids': ['TASK-A']},
             'rationale': 'Keep unresolved '+i, 'affected_requirement_ids': ['R0']} for i in ('ISSUE-Z', 'ISSUE-A')]
    action = Action('revise_relation_content', {'requirements_sha256': digest(state['requirements']),
        'plan_sha256': digest(state['relation_plan']), 'critique_sha256': digest(state['relation_critique']),
        'plan_updates': {'operations': [], 'relations': []}, 'updates': [update], 'dispositions': rows},
        'Preserve explicit unresolved issues.', [])
    e, _, binding, candidate = projection(state, action)
    assert all('issue_id' not in r for r in candidate['parameters']['dispositions'])
    decoded = expand(candidate, e, binding)
    assert decoded['parameters']['dispositions'] == rows
    assert decoded['parameters']['updates'] == [update]
    assert not diagnose_references(Action(**decoded), state, spec()).errors
    for count in (1, 3):
        invalid = copy.deepcopy(candidate)
        invalid['parameters']['dispositions'] = [candidate['parameters']['dispositions'][0]] * count
        with pytest.raises(ValueError):
            expand(invalid, e, binding)
    # Fixed row identity does not prove the model put the right content in it.
    candidate['parameters']['dispositions'].reverse()
    changed = expand(candidate, e, binding)
    assert [r['issue_id'] for r in changed['parameters']['dispositions']] == ['ISSUE-Z', 'ISSUE-A']
    assert changed['parameters']['dispositions'][0]['rationale'] == rows[1]['rationale']
