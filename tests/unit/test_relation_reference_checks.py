"""Neutral reference contracts only; no model, ledger, source records or answers."""
import copy
import json

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import (CLAIM_KEY, ContractRepairError, claim_once,
                                         prepare_plan, validate_replacement)
from ada.adapters.relation_reference_checks import diagnose_repair_references as diagnose
from ada.domain import relation_contract_v2 as contract
from ada.domain.readiness import DataRequirement
from scripts.priority_interface_preflight import build, _seed_plan, _seed_requirement, _seed_critique


@pytest.fixture
def fixture():
    case = build('priority-interface-repair')
    r1 = DataRequirement.parse(_seed_requirement(), {'TASK-A'}).record()
    r2_body = _seed_requirement(); r2_body['id'] = 'REQ-B'
    r2 = DataRequirement.parse(r2_body, {'TASK-A'}).record()
    plan = _seed_plan()
    op = copy.deepcopy(plan['operations'][0]); op['id'] = 'OP-B'; plan['operations'].append(op)
    state = {'phase': 'relation_repair', 'manifest': copy.deepcopy(case.manifest),
             'requirements': [r1, r2], 'relation_plan': plan, 'relation_critique': _seed_critique()}
    target = {'requirement_id': 'REQ-A', 'field': 'information', 'index': 0}
    p = {'requirements_sha256': digest(state['requirements']), 'plan_sha256': digest(plan),
         'critique_sha256': digest(state['relation_critique']),
         'plan_updates': {'operations': [], 'relations': []}, 'updates': [],
         'mappings': [{'item_id': identifier, 'targets': [copy.deepcopy(target)]} for identifier in ('OP-A', 'OP-B')],
         'dispositions': [{'issue_id': 'ISSUE-A', 'decision': 'unresolved',
              'basis': {'source_ids': ['TASK-A']}, 'rationale': 'Retain software uncertainty.',
              'affected_requirement_ids': ['REQ-A']}]}
    return p, state, case.source.specification


def targets(report):
    return {error.path: error.target for error in report.errors if error.target is not None}


def repair_plan(p, state, spec):
    report = diagnose(p, state, spec)
    return prepare_plan(run_id='software', parent_request_id='software:ada:0',
        parent_status='SETTLED', parent_raw=canonical({'parameters': p}).decode(),
        snapshot_sha256=digest(state), report=report)


def replace_candidate(plan, p, state, spec):
    return validate_replacement(plan, canonical({'parameters': p}).decode(),
        claim=claim_once({}, plan)[CLAIM_KEY], current_snapshot_sha256=digest(state),
        full_validate=lambda value: diagnose(value['parameters'], state, spec))


def test_valid_repair_runs_original_host_check_without_mutating_input(fixture):
    p, state, spec = fixture
    before = canonical(fixture)
    report = diagnose(p, state, spec)
    assert not report.errors and not report.skipped_checks and not report.truncated
    contract.apply_repair(copy.deepcopy(state), p, spec)
    assert canonical(fixture) == before


def test_map_1_existing_wrong_reference_has_complete_local_domain(fixture):
    p, state, spec = fixture
    p['mappings'][0]['item_id'] = 'MAP-1'
    report = diagnose(p, state, spec)
    assert report.total_errors == 1
    error = report.errors[0]
    assert error.path == ('parameters', 'mappings', 0, 'item_id')
    assert error.target.values == ('OP-A', 'OP-B')
    assert error.target.mode == 'reference'
    plan = repair_plan(p, state, spec)
    p['mappings'][0]['item_id'] = 'OP-A'
    assert replace_candidate(plan, p, state, spec)['parameters'] == p


@pytest.mark.parametrize('mode', ['duplicate_selection', 'business_text', 'delete_row', 'new_field'])
def test_local_mask_and_final_host_check_reject_unapproved_changes(fixture, mode):
    p, state, spec = fixture
    p['mappings'][0]['item_id'] = 'MAP-1'; plan = repair_plan(p, state, spec)
    p['mappings'][0]['item_id'] = 'OP-B' if mode == 'duplicate_selection' else 'OP-A'
    if mode == 'business_text': p['dispositions'][0]['rationale'] = 'Rewritten beyond the mask.'
    elif mode == 'delete_row': p['mappings'].pop()
    elif mode == 'new_field': p['new_field'] = 'unapproved'
    with pytest.raises(ContractRepairError): replace_candidate(plan, p, state, spec)


def add_objects(p):
    op = copy.deepcopy(_seed_plan()['operations'][0]); op['id'] = 'OP-C'
    p['plan_updates']['operations'] = [op]
    p['plan_updates']['relations'] = [{'id': 'LINK-C', 'operation_ids': ['OP-C'],
        'basis': {'source_ids': ['TASK-A']}, 'kind': 'comparison',
        'description': 'Neutral relation used to test object domains.',
        'operands': ['Neutral input'], 'object_unit_scope': 'Neutral scope',
        'time_perspective': 'Neutral snapshot', 'trigger_alternatives_unknowns': 'Unknown alternative.'}]
    req = _seed_requirement(); req['id'] = 'REQ-C'
    p['updates'] = [req]
    p['mappings'] += [{'item_id': identifier, 'targets': [
        {'requirement_id': 'REQ-C', 'field': 'description', 'index': None}]} for identifier in ('OP-C', 'LINK-C')]


def test_new_legal_entities_are_preserved_and_in_every_reference_domain(fixture):
    p, state, spec = fixture
    add_objects(p)
    assert diagnose(p, state, spec).total_errors == 0
    p['mappings'][0]['item_id'] = 'MAP-1'
    p['plan_updates']['relations'][0]['operation_ids'][0] = 'MISSING-OP'
    p['mappings'][0]['targets'][0]['requirement_id'] = 'MISSING-REQ'
    p['updates'][0]['dependencies'] = ['REQ-C']
    p['dispositions'][0]['affected_requirement_ids'] = ['MISSING-AFFECTED']
    p['dispositions'][0]['issue_id'] = 'MISSING-ISSUE'
    report = diagnose(p, state, spec)
    assert report.total_errors == 6 and all(e.target for e in report.errors)
    masks = targets(report)
    assert masks[('parameters', 'mappings', 0, 'item_id')].values == ('OP-A', 'OP-B', 'OP-C', 'LINK-C')
    assert masks[('parameters', 'plan_updates', 'relations', 0, 'operation_ids', 0)].values == ('OP-A', 'OP-B', 'OP-C')
    assert masks[('parameters', 'mappings', 0, 'targets', 0, 'requirement_id')].values == ('REQ-A', 'REQ-B', 'REQ-C')
    assert masks[('parameters', 'updates', 0, 'dependencies', 0)].values == ('REQ-A', 'REQ-B')
    assert masks[('parameters', 'dispositions', 0, 'affected_requirement_ids', 0)].values == ('REQ-A', 'REQ-B', 'REQ-C')
    assert masks[('parameters', 'dispositions', 0, 'issue_id')].values == ('ISSUE-A',)
    plan = repair_plan(p, state, spec)
    p['mappings'][0]['item_id'] = 'OP-A'
    p['plan_updates']['relations'][0]['operation_ids'][0] = 'OP-C'
    p['mappings'][0]['targets'][0]['requirement_id'] = 'REQ-C'
    p['updates'][0]['dependencies'] = ['REQ-B']
    p['dispositions'][0]['affected_requirement_ids'] = ['REQ-C']
    p['dispositions'][0]['issue_id'] = 'ISSUE-A'
    assert replace_candidate(plan, p, state, spec)['parameters'] == p


@pytest.mark.parametrize('field,index,domain', [('information', 19, (0, 1)),
    ('information', -1, (0, 1)), ('description', 0, (None,))])
def test_actual_field_index_domain_is_complete_not_generic_0_to_19(fixture, field, index, domain):
    p, state, spec = fixture
    target = p['mappings'][0]['targets'][0]; target.update(field=field, index=index)
    report = diagnose(p, state, spec)
    assert report.total_errors == 1
    assert report.errors[0].target.values == domain


def test_unknown_requirement_with_index_valid_in_all_requirements_is_local(fixture):
    p, state, spec = fixture
    p['mappings'][0]['targets'][0]['requirement_id'] = 'MISSING'
    report = diagnose(p, state, spec)
    assert report.total_errors == 1 and report.errors[0].target.values == ('REQ-A', 'REQ-B')


@pytest.mark.parametrize('mode', ['unknown_requirement_index', 'unknown_field', 'empty_field'])
def test_unknown_dependent_domain_is_terminal_not_just_a_skipped_check(fixture, mode):
    p, state, spec = fixture
    target = p['mappings'][0]['targets'][0]
    if mode == 'unknown_requirement_index': target.update(requirement_id='MISSING', index=19)
    elif mode == 'unknown_field': target['field'] = 'MISSING-FIELD'
    else: target.update(field='dependencies', index=0)
    report = diagnose(p, state, spec)
    assert any(e.target is None for e in report.errors)
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        repair_plan(p, state, spec)


def test_unknown_requirement_domain_not_narrowed_to_first_requirement(fixture):
    p, state, spec = fixture
    req = _seed_requirement(); req['id'] = 'REQ-B'; req['information'] = ['One item only']
    p['updates'] = [req]
    p['mappings'][0]['targets'][0].update(requirement_id='MISSING', index=1)
    report = diagnose(p, state, spec)
    mask = targets(report)[('parameters', 'mappings', 0, 'targets', 0, 'requirement_id')]
    assert mask.values == ('REQ-A', 'REQ-B')
    assert any(e.code == 'target_index_depends_on_unknown_requirement' and e.target is None for e in report.errors)


@pytest.mark.parametrize('defect', ['missing_mapping', 'duplicate_mapping', 'missing_disposition',
    'duplicate_issue', 'accept_without_update', 'changed_scope', 'bad_source', 'bad_hash',
    'duplicate_definition', 'cross_category_duplicate', 'unknown_business_kind', 'missing_business_field'])
def test_global_or_semantic_contract_defects_do_not_become_reference_repairs(fixture, defect):
    p, state, spec = fixture
    p['mappings'][0]['item_id'] = 'MAP-1'
    if defect == 'missing_mapping': p['mappings'].pop()
    elif defect == 'duplicate_mapping': p['mappings'][1]['item_id'] = 'MAP-1'
    elif defect == 'missing_disposition': p['dispositions'] = []
    elif defect == 'duplicate_issue': p['dispositions'] += copy.deepcopy(p['dispositions'])
    elif defect == 'accept_without_update':
        p['dispositions'][0].update(decision='accept', affected_requirement_ids=['MISSING'])
    elif defect == 'changed_scope':
        req = _seed_requirement(); req['coverage'] = 'not_evaluated'; p['updates'] = [req]
    elif defect == 'bad_source': p['dispositions'][0]['basis']['source_ids'] = ['NO-SOURCE']
    elif defect == 'bad_hash': p['requirements_sha256'] = '0' * 64
    elif defect == 'duplicate_definition': p['updates'] = [_seed_requirement(), _seed_requirement()]
    elif defect == 'cross_category_duplicate': add_objects(p); p['plan_updates']['relations'][0]['id'] = 'OP-A'
    elif defect == 'unknown_business_kind': add_objects(p); p['plan_updates']['relations'][0]['kind'] = 'invented'
    else: req = _seed_requirement(); req.pop('description'); p['updates'] = [req]
    report = diagnose(p, state, spec)
    assert any(e.target is None for e in report.errors), report
    with pytest.raises(ContractRepairError): repair_plan(p, state, spec)


def test_no_missing_business_definition_is_synthesized_for_empty_dependency_domain(fixture):
    p, state, spec = fixture
    state['requirements'] = state['requirements'][:1]
    p['requirements_sha256'] = digest(state['requirements'])
    req = _seed_requirement(); req['dependencies'] = ['REQ-A']; p['updates'] = [req]
    report = diagnose(p, state, spec)
    assert any(e.code == 'reference_domain_empty' and e.target is None for e in report.errors)


def test_unresolved_and_reject_do_not_require_business_definition_changes(fixture):
    p, state, spec = fixture
    for decision in ('unresolved', 'reject_with_basis'):
        p['dispositions'][0]['decision'] = decision
        assert diagnose(p, state, spec).total_errors == 0


@pytest.mark.parametrize('keep_unchanged_reference', [False, True])
def test_accepted_unknown_reference_can_select_changed_requirement_from_full_domain(fixture, keep_unchanged_reference):
    p, state, spec = fixture
    update = _seed_requirement(); update['description'] += ' Updated neutral definition.'
    p['updates'] = [update]
    affected = ['REQ-B', 'MISSING'] if keep_unchanged_reference else ['MISSING']
    p['dispositions'][0].update(decision='accept', affected_requirement_ids=affected)
    before = canonical(p)
    report = diagnose(p, state, spec)
    assert report.total_errors == 1
    assert report.errors[0].target.values == ('REQ-A', 'REQ-B')
    assert report.errors[0].path == ('parameters', 'dispositions', 0,
                                     'affected_requirement_ids', len(affected) - 1)
    assert canonical(p) == before
    plan = repair_plan(p, state, spec)
    p['dispositions'][0]['affected_requirement_ids'][-1] = 'REQ-A'
    assert replace_candidate(plan, p, state, spec)['parameters'] == p
    contract.apply_repair(copy.deepcopy(state), p, spec)


@pytest.mark.parametrize('identical_update', [False, True])
def test_accepted_unknown_reference_without_actual_change_remains_terminal(fixture, identical_update):
    p, state, spec = fixture
    if identical_update:
        p['updates'] = [_seed_requirement()]
    p['dispositions'][0].update(decision='accept', affected_requirement_ids=['MISSING'])
    report = diagnose(p, state, spec)
    assert any(e.code == 'accepted_issue_change_not_established' and e.target is None
               for e in report.errors)
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        repair_plan(p, state, spec)


def test_accepted_known_unchanged_reference_is_not_reopened_for_repair(fixture):
    p, state, spec = fixture
    update = _seed_requirement(); update['description'] += ' Updated neutral definition.'
    p['updates'] = [update]
    p['dispositions'][0].update(decision='accept', affected_requirement_ids=['REQ-B'])
    # A separate reference failure must not make this legal, unchanged ID editable.
    p['mappings'][0]['item_id'] = 'MAP-1'
    report = diagnose(p, state, spec)
    assert set(targets(report)) == {('parameters', 'mappings', 0, 'item_id')}
    assert any(e.code == 'accepted_issue_change_not_established' and e.target is None
               for e in report.errors)
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        repair_plan(p, state, spec)


def test_accepted_unknown_reference_selecting_unchanged_is_rejected_by_full_host(fixture):
    p, state, spec = fixture
    update = _seed_requirement(); update['description'] += ' Updated neutral definition.'
    p['updates'] = [update]
    p['dispositions'][0].update(decision='accept', affected_requirement_ids=['MISSING'])
    plan = repair_plan(p, state, spec)
    p['dispositions'][0]['affected_requirement_ids'] = ['REQ-B']
    with pytest.raises(ValueError, match='relation_accepted_issue_without_change'):
        contract.apply_repair(copy.deepcopy(state), p, spec)
    with pytest.raises(ContractRepairError, match='replacement_failed_complete_host_validation'):
        replace_candidate(plan, p, state, spec)


def test_batch_error_count_and_feedback_limits_never_silently_allow_subset(fixture):
    p, state, spec = fixture
    # All these existing dependency slots may choose REQ-B. No definitions are
    # missing; repeated dependency values are permitted by the original host.
    req_a = _seed_requirement(); req_a['dependencies'] = ['UNKNOWN-A-' + str(i) for i in range(20)]
    req_b = _seed_requirement(); req_b['id'] = 'REQ-B'
    req_b['dependencies'] = ['UNKNOWN-B-' + str(i) for i in range(20)]
    p['updates'] = [req_a, req_b]
    report = diagnose(p, state, spec)
    assert report.total_errors == 40 and report.truncated
    assert len(report.errors) <= 32 and len(report.feedback_json.encode()) <= 8192
    with pytest.raises(ContractRepairError, match='complete_error_report_required'):
        repair_plan(p, state, spec)


def test_long_complete_reference_domains_trigger_feedback_byte_stop(fixture):
    p, state, spec = fixture
    for i in range(38):
        req = _seed_requirement(); req['id'] = 'NewRequirement_' + str(i) + '_' + 'x' * 18
        p['updates'].append(req)
    req = _seed_requirement(); req['dependencies'] = ['MISSING-' + str(i) for i in range(10)]
    p['updates'].append(req)
    report = diagnose(p, state, spec)
    assert report.total_errors == 10 and report.truncated
    assert len(report.feedback_json.encode()) <= 8192
    with pytest.raises(ContractRepairError, match='complete_error_report_required'):
        repair_plan(p, state, spec)


@pytest.mark.parametrize('kind', ['target', 'known_and_unknown_target', 'operation', 'affected'])
def test_corrections_with_provably_no_distinct_result_are_terminal(fixture, kind):
    p, state, spec = fixture
    state['requirements'] = state['requirements'][:1]
    p['requirements_sha256'] = digest(state['requirements'])
    if kind in {'target', 'known_and_unknown_target'}:
        p['mappings'][0]['targets'] = [
            {'requirement_id': identifier, 'field': 'freshness', 'index': None}
            for identifier in (('UNKNOWN-A', 'UNKNOWN-B') if kind == 'target' else ('REQ-A', 'UNKNOWN-A'))]
    elif kind == 'affected':
        p['dispositions'][0]['affected_requirement_ids'] = ['UNKNOWN-A', 'UNKNOWN-B']
    else:
        state['relation_plan']['operations'] = state['relation_plan']['operations'][:1]
        p['plan_sha256'] = digest(state['relation_plan'])
        p['mappings'] = p['mappings'][:1]
        p['plan_updates']['relations'] = [{
            'id': 'LINK-X', 'operation_ids': ['UNKNOWN-A', 'UNKNOWN-B'],
            'basis': {'source_ids': ['TASK-A']}, 'kind': 'comparison',
            'description': 'Software cardinality check.', 'operands': ['Neutral input'],
            'object_unit_scope': 'Neutral scope', 'time_perspective': 'Neutral snapshot',
            'trigger_alternatives_unknowns': 'Unknown alternative.'}]
        p['mappings'].append({'item_id': 'LINK-X', 'targets': copy.deepcopy(p['mappings'][0]['targets'])})
    report = diagnose(p, state, spec)
    assert any('no_distinct_selection' in e.code and e.target is None for e in report.errors), report
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        repair_plan(p, state, spec)


def test_multiple_unknown_targets_keep_all_ids_when_a_distinct_selection_exists(fixture):
    p, state, spec = fixture
    p['mappings'][0]['targets'] = [
        {'requirement_id': identifier, 'field': 'freshness', 'index': None}
        for identifier in ('UNKNOWN-A', 'UNKNOWN-B')]
    report = diagnose(p, state, spec)
    assert report.total_errors == 2 and all(e.target for e in report.errors)
    assert all(e.target.values == ('REQ-A', 'REQ-B') for e in report.errors)
    plan = repair_plan(p, state, spec)
    for target, identifier in zip(p['mappings'][0]['targets'], ('REQ-A', 'REQ-B')):
        target['requirement_id'] = identifier
    assert replace_candidate(plan, p, state, spec)['parameters'] == p
