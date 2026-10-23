"""Deterministic change bookkeeping is host-owned, not semantic acceptance."""
import copy
import json

import pytest

from ada.adapters.readiness_schema import action_format, validate_native_schema
from ada.domain.readiness import COUNTEREXAMPLE_CHECKS, HOST_DISPOSITION_REVIEW_MODE, tool_contract
from ada.domain.requirement_review import validate_condition_reviews
from tests.unit.test_counterexample_review import EVIDENCE, envelope, model, note, requirement


MODE = HOST_DISPOSITION_REVIEW_MODE


def host_note(rid='R-X1'):
    result = note(rid)
    result.pop('disposition')
    return result


def validate(notes, previous=None, updates=None, **kwargs):
    previous = [requirement()] if previous is None else previous
    updates = previous if updates is None else updates
    return validate_condition_reviews(notes, previous, updates, EVIDENCE, ['E1'],
                                      review_mode=MODE, **kwargs)


def test_host_records_added_retained_revised_without_mutating_candidate_or_records():
    previous = [requirement(), requirement('X2')]
    updates = [copy.deepcopy(previous[0]), requirement('X2', description='The input value and its declared origin are readable.'),
               requirement('X3')]
    notes = [host_note(r['id']) for r in updates]
    original = copy.deepcopy((notes, previous, updates, EVIDENCE))
    result = validate(notes, previous, updates)
    assert [r['disposition'] for r in result['reviews']] == ['retained', 'revised', 'added']
    assert all(r['disposition_origin'] == 'host' for r in result['reviews'])
    assert result['candidate_self_review'] is True
    assert result['semantic_acceptance'] is False
    assert 'status' not in result
    assert result['previous_versions'] == {r['id']: r['version'] for r in previous}
    assert result['reviewed_versions'] == {r['id']: r['version'] for r in updates}
    assert (notes, previous, updates, EVIDENCE) == original
    result['reviews'][0]['evidence_ids'].append('not-an-input-change')
    assert (notes, previous, updates, EVIDENCE) == original


@pytest.mark.parametrize('change,expected', [('key_order', 'retained'), ('text_space', 'revised'),
                                             ('field_only', 'revised'), ('version_only', 'revised')])
def test_host_compares_complete_canonical_records_not_claimed_version_alone(change, expected):
    previous = [requirement()]
    updated = copy.deepcopy(previous[0])
    if change == 'key_order':
        updated = dict(reversed(list(updated.items())))
    elif change == 'text_space':
        updated = requirement(description=updated['description'] + ' ')
    elif change == 'field_only':
        updated['description'] += ' The value is readable.'
        assert updated['version'] == previous[0]['version']
    else:
        updated['version'] += '-different'
    result = validate([host_note()], previous, [updated])
    assert result['reviews'][0]['disposition'] == expected
    assert result['semantic_acceptance'] is False


@pytest.mark.parametrize('old_value,new_value', [(True, 1), (1, 1.0)])
def test_record_comparison_does_not_collapse_json_types(old_value, new_value):
    # Direct structural-helper test; upstream requirement parsing remains separate.
    previous = [dict(requirement(), version=old_value)]
    updates = [dict(requirement(), version=new_value)]
    assert previous == updates
    result = validate([host_note()], previous, updates)
    assert result['reviews'][0]['disposition'] == 'revised'


@pytest.mark.parametrize('field,value', [('disposition', 'retained'), ('disposition', 'revised'),
                                        ('disposition_origin', 'host'), ('semantic_acceptance', True),
                                        ('challenge', 'legacy field')])
def test_model_cannot_supply_host_bookkeeping_or_acceptance_fields(field, value):
    notes = [host_note()]
    notes[0][field] = value
    before = copy.deepcopy(notes)
    with pytest.raises(ValueError, match='^condition_review_contract$'):
        validate(notes)
    assert notes == before


@pytest.mark.parametrize('field', COUNTEREXAMPLE_CHECKS)
@pytest.mark.parametrize('value', ['', ' \n\t', 'x' * 251, 1, None])
def test_host_mode_preserves_nonblank_250_character_check_bounds(field, value):
    notes = [host_note()]
    notes[0][field] = value
    with pytest.raises(ValueError, match='^condition_review_text$'):
        validate(notes)


@pytest.mark.parametrize('length', [1, 250])
def test_valid_check_lengths_do_not_sign_semantic_quality(length):
    candidate = host_note()
    candidate.update({field: 'x' * length for field in COUNTEREXAMPLE_CHECKS})
    result = validate([dict(reversed(list(candidate.items())))])
    assert result['reviews'][0]['disposition'] == 'retained'
    assert result['semantic_acceptance'] is False


@pytest.mark.parametrize('value', ['', 'x' * 801, None])
def test_rationale_bounds_are_unchanged(value):
    notes = [host_note()]
    notes[0]['rationale'] = value
    with pytest.raises(ValueError, match='^condition_review_text$'):
        validate(notes)


@pytest.mark.parametrize('attack', ['missing_note', 'duplicate_note', 'outside_id', 'missing_check'])
def test_host_mode_still_requires_all_submitted_requirements_and_checks(attack):
    previous = [requirement(), requirement(rid='R-extra')]
    notes = [host_note(), host_note('R-extra')]
    if attack == 'missing_note':
        notes.pop()
    elif attack == 'duplicate_note':
        notes[1] = host_note()
    elif attack == 'outside_id':
        notes[1]['requirement_id'] = 'R-X2'
    else:
        notes[1].pop('necessity_check')
    before = copy.deepcopy((notes, previous))
    with pytest.raises(ValueError, match='^condition_review_'):
        validate(notes, previous, previous)
    assert (notes, previous) == before


@pytest.mark.parametrize('attack', ['uncited', 'unknown', 'duplicate', 'retrieval_only', 'no_reference', 'nontext'])
def test_host_mode_preserves_investigation_reference_gate(attack):
    notes = [host_note()]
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
    elif attack == 'no_reference':
        notes[0]['evidence_ids'] = []
    else:
        notes[0]['evidence_ids'] = [1]
    previous = [requirement()]
    with pytest.raises(ValueError, match='^condition_review_'):
        validate_condition_reviews(notes, previous, previous, evidence, cited, investigated=True, review_mode=MODE)
    assert validate([host_note()], investigated=True)['semantic_acceptance'] is False


@pytest.mark.parametrize('count', [20, 21])
def test_host_mode_keeps_twenty_distinct_cited_references_limit(count):
    evidence = [{'id': f'E{i}', 'tool': 'inspect_source'} for i in range(count)]
    refs = [item['id'] for item in evidence]
    candidate = dict(host_note(), evidence_ids=refs)
    previous = [requirement()]
    if count == 21:
        with pytest.raises(ValueError, match='^condition_review_evidence$'):
            validate_condition_reviews([candidate], previous, previous, evidence, refs,
                                       investigated=True, review_mode=MODE)
    else:
        result = validate_condition_reviews([candidate], previous, previous, evidence, refs,
                                            investigated=True, review_mode=MODE)
        assert result['reviews'][0]['evidence_ids'] == refs
        assert result['semantic_acceptance'] is False


@pytest.mark.parametrize('old_mode', ['legacy', 'counterexample_v1'])
def test_existing_modes_keep_model_disposition_strict_and_do_not_gain_host_origin(old_mode):
    previous = [requirement()]
    candidate = note(mode=old_mode)
    result = validate_condition_reviews([candidate], previous, previous, EVIDENCE, ['E1'], review_mode=old_mode)
    assert result['reviews'] == [candidate]
    assert 'disposition_origin' not in result['reviews'][0]
    with pytest.raises(ValueError, match='^condition_review_disposition$'):
        validate_condition_reviews([candidate], previous, [requirement(description='A changed field.')],
                                   EVIDENCE, ['E1'], review_mode=old_mode)
    with pytest.raises(ValueError, match='^condition_review_contract$'):
        validate_condition_reviews([host_note()], previous, previous, EVIDENCE, ['E1'], review_mode=old_mode)


@pytest.mark.parametrize('phase,tool', [('requirement_review', 'review_requirements'), ('investigation', 'refine_requirements')])
def test_new_schema_omits_model_disposition_and_prompt_explains_host_boundary(phase, tool):
    context = envelope(MODE, phase)
    schema = action_format(context)['json_schema']['schema']
    validate_native_schema(schema)
    parameters = schema['properties']['parameters'] if phase == 'requirement_review' else next(
        item['then']['properties']['parameters'] for item in schema['allOf']
        if item['if']['properties']['tool']['const'] == tool)
    assert list(parameters['properties'])[0] == 'condition_reviews'
    review = parameters['properties']['condition_reviews']['items']
    assert list(review['properties'])[:3] == list(COUNTEREXAMPLE_CHECKS)
    assert set(review['required']) == set(host_note())
    assert set(review['properties']) == set(host_note())
    assert review['additionalProperties'] is False
    payload = model().project(context)
    system = payload['messages'][0]['content']
    assert 'Do not supply disposition or disposition_origin' in system
    assert 'counterexample/disposition notes' not in system
    assert 'complete old/new versioned records' in system
    assert 'never a judgment of semantic improvement or acceptance' in system
    contract = json.loads(payload['messages'][1]['content'])['tools'][tool]['condition_reviews']
    assert 'requirement_id, rationale, evidence_ids}' in contract
    assert 'requirement_id, disposition, rationale, evidence_ids}' not in contract
    assert 'disposition_origin=host' in contract
    assert 'Use disposition retained' not in contract
    assert 'before updating its definition' in system


def test_new_mode_does_not_enable_review_when_workflow_did_not_request_it():
    for tool in ('review_requirements', 'refine_requirements'):
        assert 'condition_reviews' not in tool_contract(tool, review_mode=MODE)
    context = envelope(MODE)
    context['state']['condition_review_required'] = False
    payload = model().project(context)
    assert 'Do not supply disposition or disposition_origin' not in payload['messages'][0]['content']
    assert 'condition_reviews' not in payload['response_format']['json_schema']['schema']['properties']['parameters']['properties']
