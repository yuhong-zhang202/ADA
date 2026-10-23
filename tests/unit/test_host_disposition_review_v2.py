"""Versioned review text envelope; no semantic or data-acceptance changes."""
import copy
import json

import pytest

from ada.adapters.readiness_schema import action_format, validate_native_schema
from ada.domain.readiness import (COUNTEREXAMPLE_CHECKS, HOST_DISPOSITION_REVIEW_MODE,
                                 HOST_DISPOSITION_REVIEW_MODE_V2, VERSION, tool_contract)
from ada.domain.requirement_review import validate_condition_reviews
from tests.unit.test_counterexample_review import EVIDENCE, envelope, model, note, requirement
from tests.unit.test_host_disposition_review import host_note


MODE = HOST_DISPOSITION_REVIEW_MODE_V2


def validate(notes, previous=None, updates=None, **kwargs):
    previous = [requirement()] if previous is None else previous
    updates = previous if updates is None else updates
    return validate_condition_reviews(notes, previous, updates, EVIDENCE, ['E1'],
                                      review_mode=MODE, **kwargs)


@pytest.mark.parametrize('field', COUNTEREXAMPLE_CHECKS)
@pytest.mark.parametrize('length', [1, 250, 251, 334, 800])
def test_v2_accepts_bounded_nonblank_text_without_claiming_semantic_acceptance(field, length):
    candidate = host_note()
    candidate[field] = 'x'*length
    original = copy.deepcopy(candidate)
    result = validate([candidate])
    assert result['reviews'][0][field] == original[field]
    assert result['reviews'][0]['disposition'] == 'retained'
    assert result['reviews'][0]['disposition_origin'] == 'host'
    assert result['candidate_self_review'] is True
    assert result['semantic_acceptance'] is False
    assert candidate == original


@pytest.mark.parametrize('field', COUNTEREXAMPLE_CHECKS)
@pytest.mark.parametrize('value', ['', ' \n\t', 'x'*801, 1, None])
def test_v2_still_rejects_blank_nontext_and_over_limit_check(field, value):
    candidate = host_note()
    candidate[field] = value
    with pytest.raises(ValueError, match='^condition_review_text$'):
        validate([candidate])


@pytest.mark.parametrize('mode', ['counterexample_v1', HOST_DISPOSITION_REVIEW_MODE])
@pytest.mark.parametrize('field', COUNTEREXAMPLE_CHECKS)
def test_prior_modes_keep_250_character_hard_limit(mode, field):
    candidate = note() if mode == 'counterexample_v1' else host_note()
    candidate[field] = 'x'*251
    previous = [requirement()]
    with pytest.raises(ValueError, match='^condition_review_text$'):
        validate_condition_reviews([candidate], previous, previous, EVIDENCE, ['E1'], review_mode=mode)
    candidate[field] = 'x'*250
    assert validate_condition_reviews([candidate], previous, previous, EVIDENCE, ['E1'], review_mode=mode)['semantic_acceptance'] is False


def test_v2_host_dispositions_and_all_other_bounds_remain_strict():
    previous = [requirement(), requirement('X2')]
    updates = [previous[0], requirement('X2', description='Readable value and declared origin.'), requirement('X3')]
    notes = [host_note(r['id']) for r in updates]
    for candidate in notes:
        candidate['sufficiency_check'] = 'x'*800
    result = validate(notes, previous, updates)
    assert [r['disposition'] for r in result['reviews']] == ['retained', 'revised', 'added']
    assert all(r['disposition_origin'] == 'host' for r in result['reviews'])
    assert result['semantic_acceptance'] is False
    for field, value, error in [('rationale', 'x'*801, 'condition_review_text'),
                                 ('disposition', 'retained', 'condition_review_contract'),
                                 ('semantic_acceptance', True, 'condition_review_contract'),
                                 ('evidence_ids', ['unknown'], 'condition_review_evidence')]:
        candidate = host_note(); candidate[field] = value
        with pytest.raises(ValueError, match='^'+error+'$'):
            validate([candidate], investigated=True)


@pytest.mark.parametrize('phase,tool', [('requirement_review','review_requirements'), ('investigation','refine_requirements')])
@pytest.mark.parametrize('mode,limit', [(HOST_DISPOSITION_REVIEW_MODE,250), (MODE,800)])
def test_mode_contract_native_schema_prompt_and_runtime_limits_agree(phase, tool, mode, limit):
    context = envelope(mode, phase)
    payload = model().project(context)
    schema = payload['response_format']['json_schema']['schema']
    validate_native_schema(schema)
    parameters = schema['properties']['parameters'] if phase == 'requirement_review' else next(
        branch['then']['properties']['parameters'] for branch in schema['allOf']
        if branch['if']['properties']['tool']['const'] == tool)
    review = parameters['properties']['condition_reviews']['items']
    assert set(review['required']) == set(host_note())
    assert review['additionalProperties'] is False
    for field in COUNTEREXAMPLE_CHECKS:
        assert review['properties'][field] == {'type':'string','minLength':1,'maxLength':limit}
    content = json.loads(payload['messages'][1]['content'])
    assert content['contract'] == VERSION == 'readiness-action-v14'
    assert f'1..{limit} nonblank characters' in payload['messages'][0]['content']
    assert f'1..{limit} characters' in content['tools'][tool]['condition_reviews']
    assert 'Do not supply disposition or disposition_origin' in payload['messages'][0]['content']
    if mode == MODE:
        assert 'one or two short sentences per check' in payload['messages'][0]['content']
        assert 'ceiling, not a target' in content['tools'][tool]['condition_reviews']
    else:
        assert 'one or two short sentences per check' not in payload['messages'][0]['content']
    candidate = host_note()
    candidate['necessity_check'] = 'x'*(limit+1)
    with pytest.raises(ValueError, match='^condition_review_text$'):
        validate_condition_reviews([candidate], [requirement()], [requirement()], EVIDENCE, ['E1'], review_mode=mode)


def test_v2_does_not_enable_unscheduled_review_or_mutate_v1_contract():
    for tool in ('review_requirements','refine_requirements'):
        assert 'condition_reviews' not in tool_contract(tool, review_mode=MODE)
        old = tool_contract(tool, condition_review=True, review_mode=HOST_DISPOSITION_REVIEW_MODE)
        assert '1..250 characters' in old['condition_reviews']
        new = tool_contract(tool, condition_review=True, review_mode=MODE)
        assert '1..800 characters' in new['condition_reviews']
        assert old == tool_contract(tool, condition_review=True, review_mode=HOST_DISPOSITION_REVIEW_MODE)
