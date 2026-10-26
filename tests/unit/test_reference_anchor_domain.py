"""Neutral synthetic anchor contracts; no rejected output, provider or answers."""
import copy
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.relation_reasoning import requirement_shape
from ada.domain import relation_contract_v2 as contract
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement
from ada.domain.reference_policy import ANCHORED, LEGACY, metadata, policy_from_manifest, validate_policy
from ada.state import relation_contract_v2 as workflow


def specification():
    return {'version': 'neutral-anchor-spec-v1',
            'clauses': [{'id': 'TASK-A', 'text': 'Compare observations with documented sensor bounds.'}]}


def body(identifier='R-A'):
    return {'id': identifier, 'capability': 'Sensor comparison',
        'description': 'Read the documented input snapshot.', 'entities': ['Sensor'],
        'information': ['Observation', 'Documented bound'], 'relationships': [],
        'freshness': 'Use the requested snapshot.', 'source_conditions': ['Documented normal authority'],
        'dependencies': [], 'acceptance': ['Both input facts are evidenced.'],
        'criticality': 'critical', 'alternative': 'Unknown if either fact is unavailable.',
        'specification_refs': ['TASK-A'], 'coverage': 'deep'}


def record(identifier='R-A'):
    return DataRequirement.parse(body(identifier), {'TASK-A'}).record()


def finding(kind='missing_relation', *, anchors=None, targets=None):
    return {'id': 'F-A', 'kind': kind, 'basis': {'source_ids': ['TASK-A']},
        'requirement_targets': [] if targets is None else targets,
        'requirement_anchors': ['R-A'] if anchors is None else anchors,
        'missing_or_unsupported': 'The correspondence between the inputs needs examination.',
        'admissible_situation': 'The input facts may describe different sensors.',
        'affected_scope': 'Input correspondence'}


def critique(**kwargs):
    return {'findings': [finding(**kwargs)], 'coverage_note': 'Neutral software contract fixture.'}


def target(field='information', index=0, identifier='R-A'):
    return {'requirement_id': identifier, 'field': field, 'index': index}


def plan():
    return {'operations': [{'id': 'OP-A', 'basis': {'source_ids': ['TASK-A']},
        'clause_refs': ['TASK-A'], 'action': 'Compare the two documented inputs.',
        'input_facts': ['Observation', 'Bound'], 'computed_outputs': ['Comparison result'],
        'applicability': 'Requested sensor snapshot.'}], 'relations': []}


def state(phase='relation_critique', *, policy=ANCHORED):
    manifest = {'relation_reasoning': contract.VERSION,
        'validation_scope': {'deep_clause_ids': ['TASK-A']}, 'plan': {'max_proposals_per_run': 5}}
    if policy is not None:
        manifest['reference_policy'] = policy
    return {'phase': phase, 'manifest': manifest, 'requirements': [record()],
        'model_calls': 0, 'tool_calls': 0, 'method_reference': {'id': 'neutral-method'},
        'relation_plan': plan(), 'relation_mappings': [{'item_id': 'OP-A', 'targets': [target()]}]}


def critique_action(value):
    return Action('critique_relations', {'requirements_sha256': digest([record()]), 'critique': value},
                  'Review the normal input definitions.', [])


def repair_action(s, *, changed=True, decision='accept'):
    changed_body = body()
    changed_body['relationships'] = ['Observation and bound identify the same sensor and snapshot.']
    return Action('repair_relations', {
        'requirements_sha256': digest(s['requirements']), 'plan_sha256': digest(s['relation_plan']),
        'critique_sha256': digest(s['relation_critique']),
        'plan_updates': {'operations': [], 'relations': []},
        'updates': [changed_body] if changed else [],
        'mappings': [{'item_id': 'OP-A', 'targets': [target('relationships', 0) if changed else target()]}],
        'dispositions': [{'issue_id': 'F-A', 'decision': decision,
            'basis': {'source_ids': ['TASK-A']}, 'rationale': 'Address the selected finding.',
            'affected_requirement_ids': ['R-A']}]}, 'Apply the explicit candidate revision.', [])


@pytest.mark.parametrize('invalid', [None, '', 'unknown', True, 1, [], {}, [ANCHORED, LEGACY]])
def test_explicit_invalid_policy_is_not_legacy(invalid):
    with pytest.raises(ValueError, match='reference_policy_unsupported'):
        validate_policy(invalid)
    with pytest.raises(ValueError, match='reference_policy_unsupported'):
        policy_from_manifest({'reference_policy': invalid})
    with pytest.raises(ValueError, match='reference_policy_unsupported'):
        metadata(invalid)


def test_trusted_policy_defaults_and_metadata():
    assert policy_from_manifest({}) == LEGACY
    assert policy_from_manifest({'reference_policy': ANCHORED}) == ANCHORED
    assert metadata(LEGACY) == {} and metadata(ANCHORED) == {'reference_policy': ANCHORED}
    with pytest.raises(ValueError, match='reference_manifest_required'):
        policy_from_manifest(None)


def test_anchor_binds_exact_whole_record_version_and_hash_without_inventing_content():
    requirements = [record()]
    receipt = contract.validate_critique(critique(), requirements, specification(), reference_policy=ANCHORED)
    anchor = receipt['findings'][0]['anchors'][0]
    assert anchor == {'requirement_id': 'R-A', 'requirement_version': requirements[0]['version'],
        'requirement_sha256': digest(requirements[0]), 'requirement': requirements[0],
        'origin': 'host_selected_requirement_anchor_binding'}
    assert anchor['requirement']['relationships'] == []
    assert receipt['reference_policy'] == ANCHORED and receipt['formal_acceptance'] is False
    assert receipt['findings'][0]['targets'] == []
    requirements[0]['relationships'].append('A later mutation is not the frozen original.')
    assert anchor['requirement']['relationships'] == []


@pytest.mark.parametrize('kind,anchors,targets,accepted', [
    ('missing_relation', ['R-A'], [], True), ('missing_relation', [], [target()], True),
    ('missing_relation', [], [], False),
    ('unsupported_condition', ['R-A'], [], False),
    ('unsupported_condition', [], [target('description', None)], True),
    ('missing_requirement', [], [], True), ('uncertain', [], [], True),
    ('missing_requirement', ['R-A'], [], True), ('uncertain', ['R-A'], [target()], True),
])
def test_finding_kind_keeps_content_and_anchor_meanings_separate(kind, anchors, targets, accepted):
    args = (critique(kind=kind, anchors=anchors, targets=targets), [record()], specification())
    if accepted:
        assert not contract.validate_critique(*args, reference_policy=ANCHORED)['formal_acceptance']
    else:
        with pytest.raises(ValueError, match='relation_issue_reference_required'):
            contract.validate_critique(*args, reference_policy=ANCHORED)


@pytest.mark.parametrize('fault', ['unknown_anchor', 'duplicate_anchor', 'too_many_combined',
    'empty_list_content', 'bad_scalar_index', 'unknown_content_id', 'stale_version', 'ambiguous_id'])
def test_legal_anchor_never_hides_other_invalid_references(fault):
    value = critique()
    requirements = [record()]
    issue = value['findings'][0]
    if fault == 'unknown_anchor': issue['requirement_anchors'] = ['R-UNKNOWN']
    elif fault == 'duplicate_anchor': issue['requirement_anchors'] *= 2
    elif fault == 'too_many_combined': issue['requirement_targets'] = [target()] * 8
    elif fault == 'empty_list_content': issue['requirement_targets'] = [target('relationships', 0)]
    elif fault == 'bad_scalar_index': issue['requirement_targets'] = [target('description', 0)]
    elif fault == 'unknown_content_id': issue['requirement_targets'] = [target(identifier='R-UNKNOWN')]
    elif fault == 'stale_version': requirements[0]['description'] += ' Changed without new version.'
    else: requirements.append(copy.deepcopy(requirements[0]))
    before = canonical([value, requirements])
    with pytest.raises(ValueError):
        contract.validate_critique(value, requirements, specification(), reference_policy=ANCHORED)
    assert canonical([value, requirements]) == before


def test_anchor_and_content_for_same_requirement_both_count_at_limit():
    value = critique(targets=[target()] * 7)
    result = contract.validate_critique(value, [record()], specification(), reference_policy=ANCHORED)
    assert len(result['findings'][0]['anchors']) + len(result['findings'][0]['targets']) == 8


@pytest.mark.parametrize('kind', ['missing_requirement', 'uncertain'])
def test_empty_candidate_keeps_wholly_missing_requirement_expressible(kind):
    value = critique(kind=kind, anchors=[])
    assert contract.validate_critique(value, [], specification(), reference_policy=ANCHORED)['findings']
    value['findings'][0]['requirement_anchors'] = ['R-A']
    with pytest.raises(ValueError, match='anchor_requirement_missing'):
        contract.validate_critique(value, [], specification(), reference_policy=ANCHORED)


def test_legacy_contract_receipt_and_default_context_stay_exact():
    value = critique(targets=[target()])
    value['findings'][0].pop('requirement_anchors')
    receipt = contract.validate_critique(value, [record()], specification())
    assert receipt == {'findings': [{'issue_id': 'F-A',
        'basis': contract.bind_basis({'source_ids': ['TASK-A']}, specification()),
        'targets': [contract.bind_target(target(), [record()])]}],
        'requirements_sha256': digest([record()]), 'formal_acceptance': False}
    assert canonical(receipt) == canonical(contract.validate_critique(
        value, [record()], specification(), reference_policy=LEGACY))
    assert contract.critique_schema() == contract.CRITIQUE
    assert contract.critique_schema(reference_policy=ANCHORED) != contract.CRITIQUE
    for tool in contract.TOOLS:
        assert contract.parameters_schema(tool, requirement_shape()) == contract.parameters_schema(
            tool, requirement_shape(), reference_policy=LEGACY)
    source = SimpleNamespace(specification=specification())
    assert workflow.context(source, state(policy=None)) == workflow.context(source, state(policy=LEGACY))
    assert 'reference_policy' not in workflow.context(source, state(policy=None))['state']


def test_no_implicit_conversion_between_legacy_and_anchored_contracts():
    with pytest.raises(ValueError, match='relation_object_shape'):
        contract.validate_critique(critique(), [record()], specification())
    value = critique()
    value['findings'][0].pop('requirement_anchors')
    with pytest.raises(ValueError, match='relation_object_shape'):
        contract.validate_critique(value, [record()], specification(), reference_policy=ANCHORED)


@pytest.mark.parametrize('phase', ['relation_plan', 'relation_draft', 'relation_critique', 'relation_repair'])
def test_all_relation_contexts_derive_policy_only_from_trusted_manifest(phase):
    s = state(phase)
    s['reference_policy'] = LEGACY  # A loose state hint cannot select the policy.
    s['relation_critique'] = critique()
    envelope = workflow.context(SimpleNamespace(specification=specification()), s)
    assert envelope['state']['reference_policy'] == ANCHORED
    if phase == 'relation_critique':
        assert not {'relation_plan', 'relation_critique', 'relation_critique_receipt'} & envelope['state'].keys()
    s['manifest']['reference_policy'] = None
    with pytest.raises(ValueError, match='reference_policy_unsupported'):
        workflow.context(SimpleNamespace(specification=specification()), s)


def test_critic_to_repair_persists_original_anchor_and_invalidates_old_approvals():
    s = state()
    workflow.apply(s, critique_action(critique()), specification())
    original_receipt = copy.deepcopy(s['relation_critique_receipt'])
    assert s['phase'] == 'relation_repair'
    for key in ('plan', 'approval', 'acceptance_plan', 'acceptance', 'before', 'artifact'):
        s[key] = {'obsolete': True}
    result = workflow.apply(s, repair_action(s), specification())
    assert s['phase'] == 'relation_complete' and result['formal_acceptance'] is False
    assert s['requirements'][0]['relationships']
    assert s['relation_versions'][0]['critique_receipt'] == original_receipt
    assert s['relation_versions'][0]['critique_receipt']['findings'][0]['anchors'][0]['requirement']['relationships'] == []
    assert not {'plan', 'approval', 'acceptance_plan', 'acceptance', 'before', 'artifact'} & s.keys()


@pytest.mark.parametrize('fault', ['receipt_missing', 'receipt_content', 'receipt_hash', 'receipt_version',
    'receipt_policy', 'requirement_changed', 'critique_changed', 'accepted_without_change', 'disposition_missing'])
def test_repair_rechecks_frozen_anchor_and_full_business_contract_atomically(fault):
    s = state()
    workflow.apply(s, critique_action(critique()), specification())
    action = repair_action(s)
    if fault == 'receipt_missing': s.pop('relation_critique_receipt')
    elif fault == 'receipt_content': s['relation_critique_receipt']['findings'][0]['anchors'][0]['requirement']['description'] = 'changed'
    elif fault == 'receipt_hash': s['relation_critique_receipt']['findings'][0]['anchors'][0]['requirement_sha256'] = '0' * 64
    elif fault == 'receipt_version': s['relation_critique_receipt']['findings'][0]['anchors'][0]['requirement_version'] = '0' * 64
    elif fault == 'receipt_policy': s['relation_critique_receipt']['reference_policy'] = LEGACY
    elif fault == 'requirement_changed': s['requirements'][0]['description'] = 'changed'
    elif fault == 'critique_changed': s['relation_critique']['findings'][0]['requirement_anchors'] = []
    elif fault == 'accepted_without_change': action = repair_action(s, changed=False)
    else: action.parameters['dispositions'] = []
    before = canonical(s)
    with pytest.raises(ValueError):
        workflow.apply(s, action, specification())
    assert canonical(s) == before
