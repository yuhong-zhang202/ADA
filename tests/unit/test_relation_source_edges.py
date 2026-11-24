"""Single-entry source roles preserve choices, not a claim of semantic coverage."""
import copy
from dataclasses import replace
import json

import pytest
from jsonschema import Draft202012Validator

from ada.adapters import relation_representation as wire
from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import (
    CLAIM_KEY, SOURCE_ROLES_VERSION, ContractRepairError, build_repair_payload,
    claim_once, prepare_plan, validate_replacement,
)
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.relation_reference_checks import diagnose_references
from ada.domain.contracts import Action
from tests.unit.test_relation_selections import projection, expand, admit
from tests.unit.test_source_obligations import setup, drafted, critique, req, spec

VERSION = wire.SOURCE_EDGES_VERSION


def projected(state, action):
    return projection(state, action, version=VERSION)


def test_plan_strict_subset_is_preserved_without_second_model_filled_link_list():
    state, action = setup()
    second = copy.deepcopy(action.parameters['plan']['operations'][0]); second['id'] = 'OP-SECOND'
    action.parameters['plan']['operations'].append(second)
    action.parameters['source_obligations'][0]['operation_ids'].append('OP-SECOND')
    before = copy.deepcopy(action.parameters)
    envelope, _, binding, value = projected(state, action)
    schema = json.loads(binding.schema_json)
    Draft202012Validator.check_schema(schema)
    assert Draft202012Validator(schema).is_valid(value)
    assert all('ops' not in row for row in value['parameters']['obligations'])
    roles = value['parameters']['plan']['operations'][-1]['basis']['sources']
    assert list(roles.values()).count(1) == 1 and list(roles.values()).count(0) == 2
    decoded = expand(value, envelope, binding)
    assert decoded['parameters']['source_obligations'] == before['source_obligations']
    assert set(decoded['parameters']['plan']['operations'][-1]['basis']['source_ids']) == set(roles)
    assert not diagnose_references(Action(**decoded), state, spec()).errors
    assert action.parameters == before


def test_critic_role_zero_retains_basis_without_claiming_a_row_selected_the_finding():
    state = drafted(); action = critique(state)
    sources = [row['source_id'] for row in action.parameters['source_reviews']]
    finding = {'id': 'FIND-A', 'kind': 'uncertain', 'basis': {'source_ids': sources},
        'requirement_anchors': ['R0'], 'requirement_targets': [],
        'missing_or_unsupported': 'A neutral unresolved condition.',
        'admissible_situation': 'The condition is unknown.', 'affected_scope': 'TASK-A'}
    action.parameters['critique']['findings'] = [finding]
    action.parameters['source_reviews'][0].update(verdict='uncertain', finding_ids=['FIND-A'])
    envelope, _, binding, value = projected(state, action)
    assert 'relation_plan' not in envelope['state'] and 'source_obligation_plan' not in envelope['state']
    assert all('finding_ids' not in row for row in value['parameters']['source_reviews'])
    decoded = expand(value, envelope, binding)
    assert decoded['parameters']['source_reviews'] == action.parameters['source_reviews']
    assert not diagnose_references(Action(**decoded), state, spec()).errors
    # Removing all role-1 links must still fail the host's coverage checks.
    value['parameters']['critique']['findings'][0]['basis']['sources'] = dict.fromkeys(sources, 0)
    assert diagnose_references(Action(**expand(value, envelope, binding)), state, spec()).errors


@pytest.mark.parametrize('role', [True, False, 1.0, 0.0, None, '1', 2, -1, [1], [0]])
def test_roles_are_strict_integers_at_public_boundary(role):
    state, action = setup(); envelope, _, binding, value = projected(state, action)
    sources = value['parameters']['plan']['operations'][0]['basis']['sources']
    sources[next(iter(sources))] = role
    report = diagnose(value, json.loads(binding.schema_json), representation=VERSION)
    assert report.errors and all(e.target is None for e in report.errors)
    with pytest.raises(ValueError): expand(value, envelope, binding)


@pytest.mark.parametrize('defect', ['duplicate_declaration', 'duplicate_selection', 'unsupported_edge'])
def test_encoder_refuses_to_repair_inconsistent_old_graphs(defect):
    state, action = setup()
    if defect == 'duplicate_declaration':
        action.parameters['plan']['operations'].append(copy.deepcopy(action.parameters['plan']['operations'][0]))
    elif defect == 'duplicate_selection': action.parameters['source_obligations'][0]['operation_ids'] *= 2
    else: action.parameters['plan']['operations'][0]['basis']['source_ids'].pop(0)
    with pytest.raises(ValueError): projected(state, action)


@pytest.mark.parametrize('defect', ['supplied_links', 'duplicate_declaration', 'duplicate_json', 'binding_version'])
def test_wire_cannot_smuggle_removed_links_or_silently_upgrade_a_binding(defect):
    from ada.adapters.thin_contract import expand_action
    from ada.domain.reference_policy import ANCHORED
    state, action = setup(); envelope, _, binding, value = projected(state, action)
    if defect == 'supplied_links': value['parameters']['obligations'][0]['ops'] = []
    elif defect == 'duplicate_declaration':
        value['parameters']['plan']['operations'].append(copy.deepcopy(value['parameters']['plan']['operations'][0]))
    elif defect == 'binding_version':
        bound = json.loads(binding.fields_json); bound[wire.KEY]['version'] = wire.SELECTION_VERSION
        binding = replace(binding, fields_json=canonical(bound).decode())
    raw = canonical(value).decode()
    if defect == 'duplicate_json': raw = raw.replace('"sources":{', '"sources":{"TASK-A":0,', 1)
    with pytest.raises(ValueError):
        expand_action(raw, binding, envelope, request_id='selection:0', reference_policy=ANCHORED)


def role_repair():
    state, action = setup()
    # Both roles present, with the same complete unused source domain.
    action.parameters['source_obligations'][0].update(applicability='uncertain', operation_ids=[])
    envelope, payload, binding, valid = projected(state, action)
    invalid = copy.deepcopy(valid); sources = invalid['parameters']['plan']['operations'][0]['basis']['sources']
    ids = list(sources)[:2]
    for i, sid in enumerate(ids): sources[f'BAD-{i}'] = sources.pop(sid)
    schema = json.loads(binding.schema_json)
    report = diagnose(invalid, schema, representation=VERSION)
    plan = prepare_plan(run_id='r', parent_request_id='r:ada:0', parent_status='SETTLED',
        parent_raw=canonical(invalid).decode(), snapshot_sha256='a'*64, report=report,
        allow_reference_keys=True, allow_source_roles=True)
    return state, envelope, payload, binding, valid, invalid, report, plan


def test_mixed_roles_full_domain_one_to_one_repair_and_complete_host_validation():
    state, envelope, payload, binding, valid, invalid, report, plan = role_repair()
    assert plan.version == SOURCE_ROLES_VERSION
    assert len(report.errors) == 2 and all(e.target.mode == 'source_role_key' for e in report.errors)
    assert report.errors[0].target.values == report.errors[1].target.values
    assert len(report.errors[0].target.values) == 2
    def full(value):
        return diagnose(value, json.loads(binding.schema_json), representation=VERSION,
            host_validate=lambda v: diagnose_references(Action(**expand(v, envelope, binding)), state, spec()))
    assert validate_replacement(plan, canonical(valid).decode(), claim=claim_once({}, plan)[CLAIM_KEY],
        current_snapshot_sha256='a'*64, full_validate=full) == valid
    assert 'one-to-one role-preserving' in build_repair_payload(payload, plan)['messages'][-1]['content']
    with pytest.raises(ContractRepairError, match='source_role_policy_required'):
        prepare_plan(run_id='r', parent_request_id='r:ada:0', parent_status='SETTLED',
            parent_raw=canonical(invalid).decode(), snapshot_sha256='a'*64, report=report, allow_reference_keys=True)
    # The old version never authorizes an integer-role key correction.
    assert all(e.target is None for e in diagnose(invalid, json.loads(binding.schema_json),
        representation=wire.SELECTION_VERSION).errors)


def test_role_mask_does_not_infer_which_unused_id_the_model_meant():
    _, _, _, _, valid, _, report, plan = role_repair()
    changed = copy.deepcopy(valid); sources = changed['parameters']['plan']['operations'][0]['basis']['sources']
    a, b = report.errors[0].target.values
    sources[a], sources[b] = sources[b], sources[a]
    # Both bijections can be expressed, with original roles retained. A mask
    # alone cannot decide the correct source; full host/semantic checks must.
    assert validate_replacement(plan, canonical(changed).decode(), claim=claim_once({}, plan)[CLAIM_KEY],
        current_snapshot_sha256='a'*64, full_validate=lambda _: []) == changed


@pytest.mark.parametrize('source_id', ['source_ids', 'source_reviews', 'ops'])
def test_source_ids_that_look_like_fields_survive_role_encoding(source_id):
    material = spec(); material['confirmed_business_reference']['facts'][0]['id'] = source_id
    material['business_reference_provenance']['source_sha256'] = digest(material['confirmed_business_reference'])
    state, action = setup()
    for item in action.parameters['plan']['operations']:
        item['basis']['source_ids'] = [source_id if i == 'RULE-X' else i for i in item['basis']['source_ids']]
    action.parameters['source_obligations'][-1]['source_id'] = source_id
    envelope, _, binding, value = projection(state, action, material, version=VERSION)
    assert value['parameters']['plan']['operations'][0]['basis']['sources'][source_id] == 1
    decoded = expand(value, envelope, binding)
    assert source_id in decoded['parameters']['plan']['operations'][0]['basis']['source_ids']
    assert decoded['parameters']['source_obligations'][-1]['source_id'] == source_id
    for bad in (True, 9, [1]):
        changed = copy.deepcopy(value)
        changed['parameters']['plan']['operations'][0]['basis']['sources'][source_id] = bad
        report = diagnose(changed, json.loads(binding.schema_json), representation=VERSION)
        assert report.errors and all(e.target is None for e in report.errors)
        with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
            prepare_plan(run_id='r', parent_request_id='r:ada:0', parent_status='SETTLED',
                parent_raw=canonical(changed).decode(), snapshot_sha256='a'*64, report=report,
                allow_reference_keys=True, allow_source_roles=True)


def test_prompt_distinguishes_derived_source_links_from_required_relation_operations():
    state, action = setup(); _, payload, binding, _ = projected(state, action)
    prompt = payload['messages'][0]['content']
    assert '由你选择 operation_ids，必须引用该来源的操作。' not in prompt
    assert '用操作依据的来源角色1表达逐来源关联选择' in prompt
    assert 'Exception: in parameters.plan.operations[*].basis.sources' in prompt
    assert 'parameters.obligations[*].ops' in prompt and 'plan.relations[*].ops as required' in prompt
    parameters = json.loads(binding.schema_json)['properties']['parameters']['properties']
    assert 'ops' not in parameters['obligations']['items']['properties']
    assert 'ops' in parameters['plan']['properties']['relations']['items']['required']
    state, action = setup(); _, old, _, _ = projection(state, action)
    assert '由你选择 operation_ids，必须引用该来源的操作。' in old['messages'][0]['content']


@pytest.mark.parametrize('defect', ['lost_zero', 'lost_one', 'bool', 'float', 'known_role', 'text', 'drop', 'add', 'unknown'])
def test_role_repair_freezes_roles_known_keys_and_business_content(defect):
    _, _, _, _, valid, _, report, plan = role_repair()
    changed = copy.deepcopy(valid); sources = changed['parameters']['plan']['operations'][0]['basis']['sources']
    domain = report.errors[0].target.values
    zero = next(k for k in domain if sources[k] == 0); one = next(k for k in domain if sources[k] == 1)
    known = next(k for k in sources if k not in domain)
    if defect == 'lost_zero': sources[zero] = 1
    elif defect == 'lost_one': sources[one] = 0
    elif defect == 'bool': sources[zero] = False
    elif defect == 'float': sources[one] = 1.0
    elif defect == 'known_role': sources[known] = 0
    elif defect == 'text': changed['reason'] += ' Changed.'
    elif defect == 'drop': sources.pop(zero)
    elif defect == 'add': sources['EXTRA'] = 0
    else: sources['BAD-0'] = sources.pop(zero)
    with pytest.raises(ContractRepairError):
        validate_replacement(plan, canonical(changed).decode(), claim=claim_once({}, plan)[CLAIM_KEY],
            current_snapshot_sha256='a'*64, full_validate=lambda _: [])


def test_six_steps_keep_receipts_and_all_other_basis_sets_boolean():
    state, action = setup()
    _, value, _ = admit(state, action, VERSION)
    assert all(v is True for r in value['parameters']['plan']['relations'] for v in r['basis']['sources'].values())
    for i, clause in enumerate(('TASK-A', 'TASK-B')):
        action = Action('draft_related_requirements', {'requirements': [req(i, clause)], 'mappings': []},
            'Draft neutral facts.', [])
        _, payload, _, _ = projected(state, action)
        assert 'parameters.plan.' not in payload['messages'][0]['content']
        assert 'parameters.obligations' not in payload['messages'][0]['content']
        admit(state, action, VERSION)
    action = critique(state); _, payload, _, _ = projected(state, action)
    assert 'parameters.source_reviews[*].finding_ids' in payload['messages'][0]['content']
    assert 'Exception: in parameters.critique.findings[*].basis.sources' in payload['messages'][0]['content']
    assert 'parameters.plan.' not in payload['messages'][0]['content']
    admit(state, action, VERSION)
    old_receipts = copy.deepcopy({key: state[key] for key in ('source_obligation_plan', 'source_obligation_review')})
    action = Action('revise_relation_content', {'requirements_sha256': digest(state['requirements']),
        'plan_sha256': digest(state['relation_plan']), 'critique_sha256': digest(state['relation_critique']),
        'plan_updates': {'operations': [], 'relations': []}, 'updates': [], 'dispositions': []}, 'Retain facts.', [])
    _, payload, _, _ = projected(state, action)
    assert 'parameters.plan_updates.relations[*].ops' in payload['messages'][0]['content']
    assert 'parameters.plan.' not in payload['messages'][0]['content']
    assert 'integer 0=basis' not in payload['messages'][0]['content']
    admit(state, action, VERSION)
    assert state['relation_staging']['source_review_receipts'] == old_receipts
    action = Action('select_relation_targets', {'staged_sha256': state['relation_staging']['sha256'],
        'selections': [[{'requirement_id': 'R0', 'field': 'description', 'index': None}]
                       for _ in state['relation_staging']['slots']]}, 'Select actual facts.', [])
    _, payload, _, _ = projected(state, action)
    assert 'parameters.dispositions' not in payload['messages'][0]['content']
    assert 'integer 0=basis' not in payload['messages'][0]['content']
    admit(state, action, VERSION)
    assert state['model_calls'] == 6 and state['stop_reason'] == 'RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert not state.get('acceptance')


def test_missing_plan_selection_can_be_promoted_but_missing_facts_cannot_be_repaired():
    state, action = setup()
    envelope, _, binding, value = projected(state, action)
    source = envelope['state']['normal_source_ids'][0]
    for op in value['parameters']['plan']['operations']:
        if source in op['basis']['sources']:
            op['basis']['sources'][source] = 0

    def check(candidate):
        host = diagnose_references(Action(**expand(candidate, envelope, binding)), state, spec())
        return wire.wire_diagnostics(host, None, binding, candidate, envelope=envelope)

    report = check(value)
    assert [(e.code, e.target.values) for e in report.errors] == [('missing_selected_operation', (source,))]
    kwargs = dict(run_id='offline', parent_request_id='parent', parent_status='SETTLED',
                  parent_raw=canonical(value).decode(), snapshot_sha256=digest(envelope), report=report)
    with pytest.raises(ContractRepairError, match='plan_source_link_policy_required'):
        prepare_plan(**kwargs)
    plan = prepare_plan(**kwargs, allow_source_roles=True)
    fixed = copy.deepcopy(value)
    fixed['parameters']['plan']['operations'][0]['basis']['sources'][source] = 1
    assert validate_replacement(plan, canonical(fixed).decode(), claim=claim_once({},plan)[CLAIM_KEY],
                                current_snapshot_sha256=digest(envelope), full_validate=check) == fixed
    for k in ('available','required','outputs'):
        value['parameters']['obligations'][0][k] = []
    mixed = check(value)
    assert {e.code for e in mixed.errors} == {'missing_selected_operation','missing_obligation_content'}
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        prepare_plan(**dict(kwargs, parent_raw=canonical(value).decode(), report=mixed), allow_source_roles=True)

def test_link_correction_stops_before_spending_when_clause_coverage_is_frozen():
    state, action = setup()
    state['manifest'][wire.KEY] = VERSION
    envelope, _, binding, value = projected(state, action)
    source = envelope['state']['normal_source_ids'][0]
    for op in value['parameters']['plan']['operations']:
        op['clause_refs'] = {'TASK-A': True}
        op['basis']['sources'][source] = 0
    host = diagnose_references(Action(**expand(value, envelope, binding)), state, spec())
    report = wire.wire_diagnostics(host, None, binding, value, envelope=envelope)
    assert {'plan_link_repair_blocked', 'plan_clause_coverage_missing'} <= {e.code for e in report.errors}
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        prepare_plan(run_id='r', parent_request_id='p', parent_status='SETTLED',
                     parent_raw=canonical(value).decode(), snapshot_sha256=digest(envelope),
                     report=report, allow_source_roles=True)
