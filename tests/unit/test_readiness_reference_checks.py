"""Refine diagnostics use normal fixture IDs; tool authority stays separate."""
import copy
import json

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import prepare_plan, validate_replacement, claim_once, CLAIM_KEY, ContractRepairError
from ada.adapters.readiness_reference_checks import diagnose_readiness_references, TOOL_EXECUTION_CHECKS
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement
from ada.domain.reference_policy import ANCHORED, LEGACY
from tests.unit.test_reference_anchor_domain import body, record, specification


def setup():
    s = {'phase': 'investigation', 'discovered': True, 'requirements_refined': False,
        'manifest': {'reference_policy': ANCHORED, 'clause_requirement_review': True,
                     'condition_review_mode': 'legacy', 'validation_scope': {'deep_clause_ids': ['TASK-A']}},
        'requirements': [record()], 'tool_calls': 0,
        'evidence': [{'id': 'host-inspection-id', 'tool': 'inspect_source',
                      'observation': {'source': 'neutral', 'rows': [], 'null_counts': {'sensor': 0}}},
                     {'id': 'host-other-id', 'tool': 'retrieve_evidence', 'observation': {'note': 'public'}}]}
    p = {'requirements': [body()], 'condition_reviews': [{'requirement_id': 'R-A',
        'challenge': 'Check normal input sufficiency.', 'disposition': 'retained',
        'rationale': 'Retain this software definition.', 'evidence_ids': ['E1']}]}
    return Action('refine_requirements', p, 'Review the investigated input definitions.', ['E1']), s


class NoSourceRead:
    def __getattribute__(self, name):
        raise AssertionError('The diagnostic may not read hidden source data: ' + name)


def check(action, state):
    return diagnose_readiness_references(action, state, specification(), source=NoSourceRead())


def test_valid_refine_no_source_access_or_input_mutation():
    action, state = setup()
    before = canonical([vars(action), state])
    report = check(action, state)
    assert report.total_errors == 0 and not report.skipped_checks
    assert canonical([vars(action), state]) == before


@pytest.mark.parametrize('fault,path,domain', [
    ('clause', ('parameters', 'requirements', 0, 'specification_refs', 0), ('TASK-A',)),
    ('dependency', ('parameters', 'requirements', 0, 'dependencies', 0), ('R-B', 'R-C')),
    ('top_evidence', ('evidence_ids', 0), ('E1', 'E2')),
    ('note_id', ('parameters', 'condition_reviews', 0, 'requirement_id'), ('R-A',)),
    ('note_evidence', ('parameters', 'condition_reviews', 0, 'evidence_ids', 0), ('E1', 'E2')),
])
def test_invalid_reference_has_exact_wire_path_and_complete_public_domain(fault, path, domain):
    action, state = setup()
    if fault == 'clause': action.parameters['requirements'][0]['specification_refs'] = ['BAD']
    elif fault == 'dependency':
        for identifier in ('R-B', 'R-C'):
            extra = body(identifier); extra['coverage'] = 'not_evaluated'
            state['requirements'].append(DataRequirement.parse(extra, {'TASK-A'}).record())
        action.parameters['requirements'][0]['dependencies'] = ['BAD']
    elif fault == 'top_evidence': action.evidence_ids = ['BAD']
    elif fault == 'note_id': action.parameters['condition_reviews'][0]['requirement_id'] = 'BAD'
    else:
        action.evidence_ids.append('E2')
        action.parameters['condition_reviews'][0]['evidence_ids'] = ['BAD']
    report = check(action, state)
    error = next(e for e in report.errors if e.path == path)
    assert error.target is not None and error.target.values == domain
    assert 'host-inspection-id' not in report.feedback_json and 'host-other-id' not in report.feedback_json


@pytest.mark.parametrize('fault,code', [
    ('empty_dependency_domain', 'readiness_reference_domain_empty'),
    ('missing_deep', 'readiness_deep_updates_missing'),
    ('missing_note', 'readiness_condition_review_count'),
    ('duplicate_note', 'readiness_condition_review_duplicate'),
    ('duplicate_update', 'readiness_duplicate_updates'),
    ('duplicate_note_evidence', 'readiness_condition_evidence_duplicate'),
    ('unresolved_citation_dependency', 'readiness_condition_evidence_depends_on_citations'),
    ('no_investigation_reference', 'readiness_condition_investigation_required'),
])
def test_nonlocal_or_empty_domain_errors_are_located_without_repair_permission(fault, code):
    action, state = setup()
    if fault == 'empty_dependency_domain': action.parameters['requirements'][0]['dependencies'] = ['R-A']
    elif fault == 'missing_deep': action.parameters['requirements'] = []
    elif fault == 'missing_note': action.parameters['condition_reviews'] = []
    elif fault == 'duplicate_note': action.parameters['condition_reviews'] *= 2
    elif fault == 'duplicate_update': action.parameters['requirements'] *= 2
    elif fault == 'duplicate_note_evidence':
        action.parameters['condition_reviews'][0]['evidence_ids'] = ['E1', 'host-inspection-id']
    elif fault == 'unresolved_citation_dependency': action.evidence_ids = ['BAD']
    else:
        action.evidence_ids = ['E2']; action.parameters['condition_reviews'][0]['evidence_ids'] = ['E2']
    report = check(action, state)
    error = next(e for e in report.errors if e.code == code)
    assert error.target is None


@pytest.mark.parametrize('access', ['missing', 'uncited', 'stale', 'current'])
def test_summary_revision_requires_explicit_cited_current_version(access):
    action, state = setup()
    old = body('R-B'); old['coverage'] = 'not_evaluated'
    old = DataRequirement.parse(old, {'TASK-A'}).record(); state['requirements'].append(old)
    update = {k: copy.deepcopy(v) for k, v in old.items() if k != 'version'}
    update['description'] += ' Explicit revision.'
    action.parameters['requirements'].append(update)
    note = copy.deepcopy(action.parameters['condition_reviews'][0]); note.update(requirement_id='R-B', disposition='revised')
    action.parameters['condition_reviews'].append(note)
    if access != 'missing':
        observed = copy.deepcopy(old)
        if access == 'stale': observed['version'] = '0' * 64
        state['evidence'].append({'id': 'host-read-id', 'tool': 'read_requirement',
                                  'observation': {'requirement': observed}})
        if access != 'uncited': action.evidence_ids.append('E3')
    report = check(action, state)
    errors = [e for e in report.errors if e.code == 'readiness_revision_requires_current_full_definition']
    assert bool(errors) == (access != 'current')
    if errors:
        assert errors[0].path == ('parameters', 'requirements', 1) and errors[0].target is None


def test_local_leaf_correction_preserves_business_text_and_full_host_validation():
    action, state = setup()
    action.parameters['condition_reviews'][0]['requirement_id'] = 'BAD'
    report = check(action, state)
    assert report.total_errors == 1
    wire = copy.deepcopy(vars(action))
    plan = prepare_plan(run_id='software-only', parent_request_id='software-only:ada:0',
        parent_status='SETTLED', parent_raw=json.dumps(wire), snapshot_sha256=digest(state), report=report)
    replacement = copy.deepcopy(wire)
    replacement['parameters']['condition_reviews'][0]['requirement_id'] = 'R-A'

    def full(value):
        from ada.agent.readiness import resolve_references, requirement_transition
        parsed = Action.parse(value)
        result = check(parsed, state)
        if result.errors or result.skipped_checks: return result
        requirement_transition(copy.deepcopy(state), resolve_references(parsed, state), specification())
        return []

    validated = validate_replacement(plan, json.dumps(replacement),
        claim=claim_once({}, plan)[CLAIM_KEY], current_snapshot_sha256=digest(state), full_validate=full)
    assert validated == replacement
    replacement['parameters']['requirements'][0]['description'] += ' Unapproved edit.'
    with pytest.raises(ValueError, match='replacement_changed_frozen_content'):
        validate_replacement(plan, json.dumps(replacement), claim=claim_once({}, plan)[CLAIM_KEY],
            current_snapshot_sha256=digest(state), full_validate=full)


def test_legacy_is_not_reinterpreted_and_unknown_policy_is_rejected():
    action, state = setup(); action.evidence_ids = ['BAD']
    for policy in (None, LEGACY):
        if policy is None: state['manifest'].pop('reference_policy')
        else: state['manifest']['reference_policy'] = policy
        assert check(action, state).total_errors == 0
    state['manifest']['reference_policy'] = 'unknown'
    with pytest.raises(ValueError, match='reference_policy_unsupported'):
        check(action, state)


@pytest.mark.parametrize('tool', tuple(TOOL_EXECUTION_CHECKS))
def test_execution_authority_is_not_replaced_by_a_partial_diagnostic(tool):
    _, state = setup()
    action = Action(tool, {'bindings': {'held-deep': []}}, 'Tool validation remains authoritative.', [])
    report = check(action, state)
    assert report.total_errors == 0 and not report.skipped_checks


def test_unprojected_host_ids_are_not_added_to_any_repair_menu(monkeypatch):
    from ada.state import reference_delivery
    action, state = setup()
    state['evidence'].append({'id': 'host-unprojected-id', 'tool': 'read_knowledge', 'observation': {}})
    monkeypatch.setattr(reference_delivery, 'semantic_evidence', lambda s: s['evidence'][:2])
    action.evidence_ids.append('host-unprojected-id')
    assert check(action, state).total_errors == 0  # Keep existing host acceptance.
    action.evidence_ids[-1] = 'UNKNOWN'
    report = check(action, state)
    target = next(e.target for e in report.errors if e.path == ('evidence_ids', 1))
    assert target.values == ('E1', 'E2')
    assert 'host-unprojected-id' not in report.feedback_json


@pytest.mark.parametrize('fault', ['wrong_phase', 'completed_refinement', 'unknown_top_evidence'])
def test_runtime_policy_rejects_before_reference_diagnostics_or_local_repair(monkeypatch, fault):
    from ada.agent.readiness import validate_correction_candidate
    from ada.adapters import readiness_reference_checks
    from ada.adapters.public_contract_checks import diagnose
    action, state = setup()
    if fault == 'wrong_phase': state['phase'] = 'requirements'
    elif fault == 'completed_refinement': state['requirements_refined'] = True
    else: action.evidence_ids = ['UNKNOWN']

    def forbidden(*args, **kwargs):
        raise AssertionError('A denied action cannot enter reference repair diagnostics.')

    monkeypatch.setattr(readiness_reference_checks, 'diagnose_readiness_references', forbidden)
    wire = vars(action)
    with pytest.raises(ValueError, match='host_policy_rejected'):
        validate_correction_candidate(wire, state, specification())
    report = diagnose(wire, {}, host_validate=lambda value:
                      validate_correction_candidate(value, state, specification()))
    assert report.total_errors and all(e.target is None for e in report.errors)
    with pytest.raises(ContractRepairError, match='nonrepairable_contract_error'):
        prepare_plan(run_id='software', parent_request_id='software:ada:0', parent_status='SETTLED',
                     parent_raw=json.dumps(wire), snapshot_sha256=digest(state), report=report)
