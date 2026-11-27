"""Mode contract tests use invented generic clauses, never evaluator answers."""
import copy
import json
from contextlib import nullcontext
from types import SimpleNamespace
from ada.domain.mapping_representation import STRICT

import pytest

from ada.adapters.cloud import CloudConfig, ModelCallError
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.adapters.readiness_schema import action_format, validate_native_schema
from ada.domain.readiness import COUNTEREXAMPLE_CHECKS, DataRequirement, tool_contract
from ada.domain.requirement_review import merge_clause_review, review_clause, validate_condition_reviews


MODE = 'counterexample_v1'
EVIDENCE = [{'id': 'E1', 'tool': 'inspect_source'}]


def requirement(clause='X1', rid=None, description='Input records are available.'):
    body = {'id': rid or 'R-'+clause, 'capability': 'Read the stated input',
            'description': description, 'entities': ['input record'],
            'information': ['the input value'], 'relationships': [],
            'freshness': 'Unknown until an authorized rule is supplied.',
            'source_conditions': ['authorized read access'], 'dependencies': [],
            'acceptance': ['Check that the specified input is readable.'],
            'criticality': 'normal', 'alternative': 'Unknown; no alternative is stated.',
            'specification_refs': [clause], 'coverage': 'deep' if clause == 'X1' else 'not_evaluated'}
    return DataRequirement.parse(body, {f'X{i}' for i in range(1, 9)}).record()


def note(rid='R-X1', disposition='retained', mode=MODE):
    result = {'requirement_id': rid, 'disposition': disposition,
              'rationale': 'Retain or change only as supported by the stated operation.',
              'evidence_ids': ['E1']}
    if mode == 'legacy':
        result['challenge'] = 'Could the operation lack an input?'
    else:
        result.update(necessity_check='Without this input the stated reading operation lacks its object.',
                      sufficiency_check='No further input is stated for this isolated reading operation.',
                      outcome_independence_check='An unfavorable input value is still readable input data.')
    return result


def envelope(mode=None, phase='requirement_review'):
    state = {'phase': phase, 'condition_review_required': True,
             'review_clause': {'id': 'X1'}, 'known_evidence': copy.deepcopy(EVIDENCE),
             'validation_scope': {'deep_clause_ids': ['X1']}}
    if mode is not None:
        state['condition_review_mode'] = mode
    return {'role': 'ada', 'specification': {'clauses': [{'id': f'X{i}', 'text': 'Read the stated input.'} for i in range(1, 9)]},
            'state': state, 'observations': [], 'documents': {}}


def model():
    config = CloudConfig('test-v1', 'test', 'test-model', 'https://example.test/chat/completions',
                         'env:ADA_COUNTEREXAMPLE_TEST_KEY', 'readiness_projection_v1',
                         30, 65536, 65536, 8192, 0, 0, 0, 0)
    return ReadinessModel(config, None)


def validate(notes, previous=None, updates=None, **kwargs):
    previous = [requirement()] if previous is None else previous
    updates = previous if updates is None else updates
    return validate_condition_reviews(notes, previous, updates, EVIDENCE, ['E1'],
                                      review_mode=MODE, **kwargs)


def test_legacy_default_contract_schema_prompt_and_validation_are_unchanged():
    old = [requirement()]
    notes = [note(mode='legacy')]
    implicit = validate_condition_reviews(notes, old, old, EVIDENCE, ['E1'])
    explicit = validate_condition_reviews(notes, old, old, EVIDENCE, ['E1'], review_mode='legacy')
    assert implicit == explicit
    assert tool_contract('review_requirements', condition_review=True) == tool_contract(
        'review_requirements', condition_review=True, review_mode='legacy')
    assert action_format(envelope()) == action_format(envelope('legacy'))
    assert model().project(envelope())['messages'][0] == model().project(envelope('legacy'))['messages'][0]
    # Preserve the historical shape and its former bounds, including whitespace.
    notes[0]['challenge'] = ' ' * 800
    validate_condition_reviews(notes, old, old, EVIDENCE, ['E1'])


@pytest.mark.parametrize('field', COUNTEREXAMPLE_CHECKS)
@pytest.mark.parametrize('value', ['', ' \n\t', 'x' * 251, 1, None])
def test_new_checks_require_bounded_nonblank_text(field, value):
    notes = [note()]
    notes[0][field] = value
    with pytest.raises(ValueError, match='^condition_review_text$'):
        validate(notes)


def test_new_check_boundary_and_json_key_order_are_not_semantic_acceptance():
    candidate = note()
    for field in COUNTEREXAMPLE_CHECKS:
        candidate[field] = 'x' * 250  # Structurally valid, with no claim of semantic adequacy.
    candidate = dict(reversed(list(candidate.items())))
    result = validate([candidate])
    assert result['candidate_self_review'] is True
    assert result['semantic_acceptance'] is False
    assert result['reviewed_versions'] == {'R-X1': requirement()['version']}
    assert 'status' not in result


@pytest.mark.parametrize('attack', ['legacy_shape', 'missing_check', 'extra_challenge', 'extra_acceptance'])
def test_new_mode_requires_exact_note_shape(attack):
    candidate = note(mode='legacy') if attack == 'legacy_shape' else note()
    if attack == 'missing_check':
        candidate.pop('sufficiency_check')
    elif attack == 'extra_challenge':
        candidate['challenge'] = 'old shape'
    elif attack == 'extra_acceptance':
        candidate['semantic_acceptance'] = True
    with pytest.raises(ValueError, match='^condition_review_contract$'):
        validate([candidate])


def test_new_note_is_not_silently_accepted_by_legacy_validator():
    old = [requirement()]
    with pytest.raises(ValueError, match='^condition_review_contract$'):
        validate_condition_reviews([note()], old, old, EVIDENCE, ['E1'])


@pytest.mark.parametrize('attack', ['missing', 'duplicate', 'outside', 'wrong_disposition'])
def test_every_submitted_requirement_needs_one_correctly_linked_disposition(attack):
    old = [requirement(), requirement(rid='R-extra')]
    notes = [note(), note('R-extra')]
    if attack == 'missing':
        notes.pop()
    elif attack == 'duplicate':
        notes[1] = note()
    elif attack == 'outside':
        notes[1]['requirement_id'] = 'R-X2'
    else:
        notes[0]['disposition'] = 'revised'
    before = copy.deepcopy(old)
    with pytest.raises(ValueError, match='^condition_review_'):
        validate(notes, old, old)
    assert old == before


def test_revised_and_added_definitions_are_reviewed_without_dropping_other_clauses():
    old = [requirement(), requirement('X2')]
    updates = [requirement(description='The specified input and its recorded value are readable.'),
               requirement(rid='R-added')]
    merged, cursor = merge_clause_review(envelope()['specification'], [], old, updates)
    result = validate([note(disposition='revised'), note('R-added', 'added')], old, updates)
    assert cursor == ['X1']
    assert merged[1] == old[1]
    assert result['previous_versions'] == {'R-X1': old[0]['version']}
    assert result['reviewed_versions'] == {r['id']: r['version'] for r in updates}
    assert result['semantic_acceptance'] is False


def test_all_eight_clauses_are_still_reviewed_in_order_including_untested_ones():
    specification = envelope()['specification']
    previous = [requirement(f'X{i}') for i in range(1, 9)]
    original = copy.deepcopy(previous)
    reviewed = []
    for i in range(1, 9):
        clause = review_clause(specification, reviewed)['id']
        assert clause == f'X{i}'
        updates = [r for r in previous if r['specification_refs'] == [clause]]
        result = validate([note(r['id']) for r in updates], previous, updates)
        assert result['semantic_acceptance'] is False
        previous, reviewed = merge_clause_review(specification, reviewed, previous, updates)
    assert reviewed == [f'X{i}' for i in range(1, 9)]
    assert previous == original
    with pytest.raises(ValueError, match='^requirement_review_cursor$'):
        review_clause(specification, reviewed)


@pytest.mark.parametrize('attack', ['skip_clause', 'remove_current', 'alter_other_clause'])
def test_counterexample_notes_do_not_relax_clause_review_scope(attack):
    previous = [requirement(), requirement('X2')]
    reviewed = ['X2'] if attack == 'skip_clause' else []
    updates = [] if attack == 'remove_current' else previous if attack == 'alter_other_clause' else previous[:1]
    before = copy.deepcopy(previous)
    with pytest.raises(ValueError, match='^requirement_review_'):
        merge_clause_review(envelope()['specification'], reviewed, previous, updates)
    assert previous == before


@pytest.mark.parametrize('attack', ['uncited', 'unknown', 'duplicate', 'retrieval_only', 'no_reference'])
def test_refinement_keeps_original_investigation_evidence_gate(attack):
    notes = [note()]
    evidence = copy.deepcopy(EVIDENCE)
    cited = ['E1']
    if attack == 'uncited':
        cited = []
    elif attack == 'unknown':
        evidence = []
    elif attack == 'duplicate':
        notes[0]['evidence_ids'] *= 2
    elif attack == 'retrieval_only':
        evidence[0]['tool'] = 'retrieve_evidence'
    else:
        notes[0]['evidence_ids'] = []
    old = [requirement()]
    with pytest.raises(ValueError, match='^condition_review_'):
        validate_condition_reviews(notes, old, old, evidence, cited, investigated=True, review_mode=MODE)
    assert validate([note()], investigated=True)['semantic_acceptance'] is False


@pytest.mark.parametrize('phase,tool', [('requirement_review', 'review_requirements'), ('investigation', 'refine_requirements')])
def test_native_schema_and_prompt_present_three_checks_before_definition_updates(phase, tool):
    context = envelope(MODE, phase)
    schema = action_format(context)['json_schema']['schema']
    validate_native_schema(schema)
    parameters = schema['properties']['parameters'] if phase == 'requirement_review' else next(
        item['then']['properties']['parameters'] for item in schema['allOf']
        if item['if']['properties']['tool']['const'] == tool)
    assert list(parameters['properties'])[0] == 'condition_reviews'
    review = parameters['properties']['condition_reviews']['items']
    assert list(review['properties'])[:3] == list(COUNTEREXAMPLE_CHECKS)
    assert set(review['required']) == set(note())
    assert review['additionalProperties'] is False
    for field in COUNTEREXAMPLE_CHECKS:
        assert review['properties'][field] == {'type': 'string', 'minLength': 1, 'maxLength': 250}
    payload = model().project(context)
    system = payload['messages'][0]['content']
    assert 'before updating its definition' in system
    assert 'never sign independent semantic acceptance' in system
    assert 'JSON key order' in system
    content = json.loads(payload['messages'][1]['content'])
    assert content['context']['state']['condition_review_mode'] == MODE
    assert 'challenge,' not in content['tools'][tool]['condition_reviews']
    assert 'outcome_independence_check' in content['tools'][tool]['condition_reviews']
    if phase == 'requirement_review':
        assert parameters['properties']['requirements']['items']['properties']['specification_refs']['items'] == {'const': 'X1'}


@pytest.mark.parametrize('mode', ['future_mode', None, ['counterexample_v1']])
def test_unknown_modes_fail_closed_in_host_and_projection(mode):
    old = [requirement()]
    with pytest.raises(ValueError, match='^condition_review_mode_unknown$'):
        validate_condition_reviews([note()], old, old, EVIDENCE, ['E1'], review_mode=mode)
    with pytest.raises(ValueError, match='^condition_review_mode_unknown$'):
        tool_contract('review_requirements', condition_review=True, review_mode=mode)
    context = envelope()
    context['state']['condition_review_mode'] = mode
    with pytest.raises(ValueError, match='^condition_review_mode_unknown$'):
        model().project(context)


def test_format_only_repair_preserves_mode_and_action_without_real_calls():
    action = {'tool': 'review_requirements', 'parameters': {'condition_reviews': [note()]}}
    complete = dict(action, reason='Repair the envelope shape only.', evidence_ids=['E1'])

    class Ledger:
        plan = {'format_repairs': 1}

        def sender_guard(self):
            return nullcontext()

        def request(self, request_id):
            if request_id.endswith(':format:1'):
                return {'status': 'SETTLED'}
            return {'status': 'SETTLED', 'error': 'invalid_proposal', 'response': json.dumps(action),
                    'actual_input': 10, 'actual_output': 20}

    class RepairModel(StageAccountedModel):
        repaired_context = None

        def _propose_guarded(self, context, request_id, requirement_id):
            if not request_id.endswith(':format:1'):
                raise ModelCallError('invalid_proposal')
            self.repaired_context = context
            return json.dumps(complete), {'input_tokens': 11, 'output_tokens': 21}

    wrapped = RepairModel(SimpleNamespace(mapping_policy=STRICT), Ledger(), 'run-test', None)
    context = envelope(MODE)
    context['state']['discarded_context'] = 'must not broaden shape repair'
    before = copy.deepcopy(context)
    raw, usage = wrapped.propose(context, 'request-test', 'R-X1')
    assert json.loads(raw)['parameters'] == action['parameters']
    assert wrapped.repaired_context['state']['condition_review_mode'] == MODE
    assert 'discarded_context' not in wrapped.repaired_context['state']
    assert wrapped.repaired_context['observations'] == []
    assert usage['format_repair']['failed_request_id'] == 'request-test'
    assert context == before
