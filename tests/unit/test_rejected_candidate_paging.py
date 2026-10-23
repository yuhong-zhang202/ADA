"""Retained rejected candidates are readable data, never accepted proposals."""
import copy
import json

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.readiness_projection import (
    compact_repeated_context, expand_repeated_context, rejected_candidate_access,
    rejected_candidate_page, summarize_rejected_candidate,
)
from tests.unit.test_readiness_projection import envelope, model, message_content


def candidate():
    value = envelope()
    action = value['state']['rejected_proposal']
    action['parameters']['condition_reviews'] = [
        {'requirement_id': r['id'], 'evidence_ids': [],
         'necessity_check': 'A retained candidate check. ' * 30,
         'sufficiency_check': 'A retained dependency check. ' * 30,
         'outcome_independence_check': 'A retained distinction. ' * 30,
         'rationale': 'No authority is conferred.'}
        for r in action['parameters']['requirements']]
    action['parameters']['condition_reviews'][1]['misspelled_key'] = [True, 1, 1.0, None]
    action['parameters']['resolutions'] = [
        {'analysis_id': 'A1', 'targets': [{'requirement_id': 'R0', 'field': 'information', 'index': 0},
                                         {'requirement_id': 'R2', 'field': 'freshness', 'index': None}]},
        {'analysis_id': 'A2', 'targets': [{'requirement_id': ['invalid'], 'index': False}]},
        'malformed trace entry',
    ]
    action['parameters']['exclusions'] = [{'analysis_id': 'A3', 'reason': 'Unconfirmed'}, None]
    value['state']['rejected_proposal_access'] = rejected_candidate_access(action, value['state']['requirements'])
    return value


def reconstruct(pages, access):
    """Independent reconstruction from indexed read-tool pages, not encoder code."""
    headers = [page['action_header'] for page in pages if 'action_header' in page]
    assert len(headers) == 1
    action = copy.deepcopy(headers[0])
    action['parameters'] = {}
    for field, count in access['list_counts'].items():
        entries = {}
        for page in pages:
            for item in page['parameters'][field]:
                if item['index'] in entries:
                    assert canonical(entries[item['index']]) == canonical(item['value'])
                entries[item['index']] = item['value']
        assert set(entries) == set(range(count))
        action['parameters'][field] = [entries[i] for i in range(count)]
    assert digest(action) == access['candidate_sha256']
    return action


def test_all_indexed_pages_reconstruct_exact_rejected_bytes_without_repair():
    value = candidate(); saved = copy.deepcopy(value)
    state = value['state']; action = state['rejected_proposal']; access = state['rejected_proposal_access']
    pages = [rejected_candidate_page(action, state['requirements'], rid) for rid in access['requirement_ids']]
    assert canonical(reconstruct(pages, access)) == canonical(action)
    assert all(not page['accepted'] and page['candidate_id'] == 'rejected:' + digest(action) for page in pages)
    pages[0]['parameters']['requirements'][0]['value']['id'] = 'changed-copy'
    assert value == saved


@pytest.mark.parametrize('attack', ['new_id', 'duplicate_id', 'unknown_parameter', 'malformed_requirements'])
def test_unretrievable_outer_shape_is_never_hidden(attack):
    value = candidate(); state = value['state']; action = state['rejected_proposal']
    if attack == 'new_id': action['parameters']['requirements'][0]['id'] = 'NotAccepted'
    elif attack == 'duplicate_id': action['parameters']['requirements'][1]['id'] = 'R0'
    elif attack == 'unknown_parameter': action['parameters']['unexpected'] = 'must remain visible'
    else: action['parameters']['requirements'] = None
    state['rejected_proposal_access'] = rejected_candidate_access(action, state['requirements'])
    assert state['rejected_proposal_access'] is None
    assert summarize_rejected_candidate(value) == value


def test_read_pages_and_current_definitions_roundtrip_through_lossless_references():
    value = candidate(); state = value['state']
    for row in state['requirements']:
        accepted = dict(row, version='record-version')
        value['observations'].append({'id': 'read-' + row['id'], 'tool': 'read_requirement',
            'observation': {'requirement': accepted, 'read_only': True,
                'rejected_candidate': rejected_candidate_page(state['rejected_proposal'], state['requirements'], row['id'])}})
    saved = copy.deepcopy(value)
    compact = compact_repeated_context(value, include_trace_quotes=True)
    assert canonical(expand_repeated_context(compact)) == canonical(saved)
    assert value == saved


@pytest.mark.parametrize('checks', [[{'observations': ['keep']}], [17, None]])
def test_actual_over_limit_projection_preserves_malformed_page_contents(checks):
    value = candidate(); state = value['state']; action = state['rejected_proposal']
    action['parameters']['condition_reviews'][0]['unexpected'] = {'checks': checks}
    state['rejected_proposal_access'] = rejected_candidate_access(action, state['requirements'])
    page = rejected_candidate_page(action, state['requirements'], 'R0')
    value['observations'] = [{'id': 'E2', 'tool': 'read_requirement',
                             'observation': {'rejected_candidate': page}}]
    baseline = model().project(value)
    content = message_content(baseline)
    content['context'] = compact_repeated_context(content['context'], include_trace_quotes=True)
    lossless = copy.deepcopy(baseline['messages'])
    lossless[1]['content'] = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    content['context'] = summarize_rejected_candidate(content['context'])
    paged = copy.deepcopy(lossless)
    paged[1]['content'] = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    limit = len(canonical(paged)) + 1
    assert limit < len(canonical(lossless))
    projected = message_content(model(limit).project(value))['context']
    assert projected['state']['rejected_proposal']['full_candidate_in_checkpoint']
    expanded = expand_repeated_context(projected)
    assert canonical(expanded['observations'][0]['observation']['rejected_candidate']) == canonical(page)


def test_review_phase_never_offers_an_unavailable_candidate_read(monkeypatch):
    from ada.adapters.cloud import ModelCallError
    import ada.adapters.readiness_projection as projection
    value = candidate(); state = value['state']
    state['rejected_proposal']['tool'] = 'review_requirements'
    assert rejected_candidate_access(state['rejected_proposal'], state['requirements']) is None
    # Even an erroneously offered refinement in review phase must not page:
    # the actual native tool set, rather than the rejected tool name, governs.
    state['rejected_proposal']['tool'] = 'refine_requirements'
    state['phase'] = 'requirement_review'
    def unavailable(*args):
        raise AssertionError('read_requirement is not permitted in this phase')
    monkeypatch.setattr(projection, 'summarize_rejected_candidate', unavailable)
    with pytest.raises(ModelCallError, match='input_projection_too_large'):
        model(1).project(value)


def test_paging_fallback_preserves_contract_rules_and_current_requirements():
    value = candidate(); saved = copy.deepcopy(value)
    state = value['state']
    state['discovery'] = {'rules': {'documented': 'unchanged'}, 'sources': ['source'], 'acceptance_catalog': {'checks': []}}
    baseline = model().project(value)
    content = message_content(baseline)
    content['context'] = compact_repeated_context(content['context'], include_trace_quotes=True)
    lossless = copy.deepcopy(baseline['messages'])
    lossless[1]['content'] = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    content['context'] = summarize_rejected_candidate(content['context'])
    paged = copy.deepcopy(lossless)
    paged[1]['content'] = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    limit = len(canonical(paged)) + 1
    assert limit < len(canonical(lossless))
    payload = model(limit).project(value)
    output = message_content(payload)
    assert output['context']['state']['rejected_proposal']['full_candidate_in_checkpoint']
    assert output['context']['state']['rejected_proposal']['candidate_sha256'] == digest(state['rejected_proposal'])
    assert payload['response_format'] == baseline['response_format']
    assert output['tools'] == message_content(baseline)['tools']
    assert output['requirement_item_contract'] == message_content(baseline)['requirement_item_contract']
    assert output['context']['state']['requirements'] == state['requirements']
    assert output['context']['state']['discovery'] == state['discovery']
    assert len(canonical(payload['messages'])) <= limit
    assert state['rejected_proposal'] == saved['state']['rejected_proposal']


def test_read_pages_preserve_rejection_and_bound_observations(tmp_path):
    from ada.agent.readiness import context, run
    from tests.integration.test_gate_a_route import setup
    source, runner, tools, store, scripted = setup(tmp_path)
    run(source, scripted, tools, store, {}, offline_owner=True, pause_after=8)
    state = store.load()
    rows = [{k: v for k, v in r.items() if k != 'version'} for r in state['requirements']]
    rejected = {'tool': 'refine_requirements', 'reason': 'Unaccepted candidate', 'evidence_ids': [],
                'parameters': {'requirements': rows, 'condition_reviews': [], 'resolutions': [], 'exclusions': []}}
    state['rejected_proposal'] = rejected
    state['last_error'] = {'tool': 'refine_requirements', 'reason': 'candidate error'}
    store.save(state)
    class Reader:
        def propose(self, envelope, request_id, requirement_id):
            rid = 'R1' if int(request_id.rsplit(':', 1)[1]) == 8 else 'R2'
            return json.dumps({'tool': 'read_requirement', 'parameters': {'requirement_id': rid},
                               'reason': 'Read the retained candidate',
                               'evidence_ids': [envelope['state']['known_evidence'][-1]['id']]}), {'offline': True}
    run(source, Reader(), tools, store, {}, offline_owner=True, pause_after=9)
    assert store.load()['rejected_proposal'] == rejected
    run(source, Reader(), tools, store, {}, offline_owner=True, pause_after=10)
    final = store.load(); projected = context(source, final)
    assert final['rejected_proposal'] == rejected and final['last_error']['reason'] == 'candidate error'
    reads = [e for e in final['evidence'] if e['tool'] == 'read_requirement']
    assert len(reads) == 2 and all(e['observation']['requirement'] for e in reads)
    assert len([e for e in projected['observations'] if e['tool'] == 'read_requirement']) == 1
    assert projected['state']['rejected_page_projection']['older_pages'] == 1
    from ada.domain.readiness import validate_revision_access
    updated = dict(next(r for r in final['requirements'] if r['id'] == 'R2'), version='changed')
    validate_revision_access(final['requirements'], [updated], final['evidence'], [e['id'] for e in reads])
    assert len([e for e in projected['state']['known_evidence'] if e['tool'] == 'read_requirement']) == 2
    assert runner.calls == 0 and not final.get('requirements_refined')
    store.close()
