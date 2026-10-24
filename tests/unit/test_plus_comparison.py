"""Offline protocol/permission/capacity checks, not semantic experiment results."""
import copy
import json

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.readiness_model import ReadinessModel
from ada.domain.contracts import Action
from ada.state import reference_delivery as delivery
from scripts.plus_comparison_preflight import configuration, probe
from tests.unit.test_knowledge import catalog, document


@pytest.mark.parametrize('query', ['怎样分析操作所需要的数据条件', '数据条件', 'ＤＡＴＡ 数据条件'])
def test_chinese_natural_keyword_and_normalized_mixed_search(tmp_path, query):
    k = catalog(tmp_path, [document(text='分析操作的数据条件，DATA dependencies and exceptions.')], search_mode='lexical-v2')
    assert k.search(query, audience='cloud')['matches']
    assert k.search('火星旅游 xyzunrelated', audience='cloud')['matches'] == []


def test_public_identifier_search_is_generic_versioned_and_permission_scoped(tmp_path):
    d=document('library-renewal',text='借阅期限由馆员确认。')
    d['title']='图书馆约定';d['sections'][0]['heading']='适用条件'
    d['sections'][0]['id']='eligibility-scope'
    old=catalog(tmp_path,[d],search_mode='lexical-v2')
    assert old.search('library renewal',audience='cloud')['matches']==[]
    new=catalog(tmp_path,[d],search_mode='lexical-v3')
    assert new.identity!=old.identity
    for query in ('library-renewal','library renewal','eligibility scope','如何确认借阅期限'):
        assert new.search(query,audience='cloud')['matches']
    assert not new.search('unrelated xyz',audience='cloud')['matches']
    restricted=catalog(tmp_path,[d],grants={d['id']:{'local_roles':['ada'],'cloud_roles':[]}},search_mode='lexical-v3')
    assert restricted.search('library renewal',audience='cloud')['matches']==[]
    assert restricted.search('library renewal',audience='local')['matches']


def test_legacy_search_and_identity_remain_distinct(tmp_path):
    k = catalog(tmp_path, [document(text='数据条件')])
    old_identity = k.identity
    assert not k.search('如何推导数据条件')['matches']
    new = catalog(tmp_path, [document(text='数据条件')], search_mode='lexical-v2')
    assert new.identity != old_identity and new.search('如何推导数据条件')['matches']
    new.search_mode = 'literal-v1'
    with pytest.raises(PermissionError, match='knowledge_session_changed'):
        new.check_current()


def test_whole_document_permissions_version_and_revocation(tmp_path):
    k = catalog(tmp_path, search_mode='lexical-v2')
    sha = digest(k.documents['policy'])
    observation = k.read_document('policy', sha, audience='cloud')
    assert observation['document']['sections'] == k.documents['policy']['sections']
    assert observation['document']['metadata_projection'] == 'conflict_document_ids_not_exposed'
    assert not observation['truncated'] and not observation['semantic_acceptance']
    k.validate_observation(observation)
    changed = copy.deepcopy(observation)
    changed['document']['sections'][0]['text'] += ' forged'
    with pytest.raises(PermissionError, match='knowledge_evidence_invalid'):
        k.validate_observation(changed)
    with pytest.raises(ValueError, match='knowledge_version_changed'):
        k.read_document('policy', 'old')
    with pytest.raises(PermissionError, match='knowledge_not_available'):
        k.read_document('../eval/truth.json', sha)
    grants = json.loads(k.grants_path.read_text())
    grants['documents']['policy']['cloud_roles'] = []
    k.grants_path.write_text(json.dumps(grants))
    with pytest.raises(PermissionError, match='knowledge_session_changed'):
        k.read_document('policy', sha, audience='cloud')
    replacement = catalog(tmp_path, grants=grants['documents'], search_mode='lexical-v2')
    assert replacement.search('policy', audience='cloud')['matches'] == []
    with pytest.raises(PermissionError, match='knowledge_not_available'):
        replacement.read_document('policy', sha, audience='cloud')


def test_whole_read_does_not_expose_restricted_conflict_identity(tmp_path):
    visible = document(); visible['conflicts_with'] = ['restricted-identity']
    hidden = document('restricted-identity', 'PRIVATE_CONTENT')
    k = catalog(tmp_path, [visible, hidden], grants={
        'policy': {'local_roles': ['ada'], 'cloud_roles': ['ada']},
        'restricted-identity': {'local_roles': ['ada'], 'cloud_roles': []}}, search_mode='lexical-v2')
    obs = k.read_document('policy', digest(visible), audience='cloud')
    assert obs['document']['conflict_declared'] and obs['applicability_result'] == 'unknown'
    assert 'restricted-identity' not in json.dumps(obs) and 'PRIVATE_CONTENT' not in json.dumps(obs)
    assert obs['document']['sections'] == visible['sections']
    k.validate_observation(obs)


def test_expired_material_is_labeled_and_whole_read_never_truncates(tmp_path):
    d = document(); d['effective_to'] = '2026-10-02'
    k = catalog(tmp_path, [d], search_mode='lexical-v2')
    assert k.read_document('policy', digest(d))['applicability_result'] == 'outside_effective_period'
    large = document(text='x' * 10000)
    large['sections'][1]['text'] = 'y' * 10000
    k = catalog(tmp_path, [large], search_mode='lexical-v2')
    with pytest.raises(ValueError, match='knowledge_document_too_large'):
        k.read_document('policy', digest(k.documents['policy']))


def preparation(tmp_path, arm='C'):
    d = document(text='数据条件与例外'); d.update(kind='method', status='design_convention')
    k = catalog(tmp_path, [d], search_mode='lexical-v2')
    state = {'manifest': {'clause_drafting': True, 'plan': {'max_proposals_per_run': 8},
        'knowledge': {'max_calls': 3},
        'reference_delivery': {'version': delivery.VERSION, 'arm': arm,
            'document_id': d['id'], 'document_sha256': digest(d)}},
        'phase': 'requirement_analysis', 'model_calls': 0, 'evidence': []}
    delivery.validate(state['manifest'], k)
    delivery.initialize(state, k)
    return k, state


def test_preparation_needs_real_hit_and_read_then_closes_tools(tmp_path):
    k, state = preparation(tmp_path)
    read = Action('read_knowledge_document', {'document_id': 'policy',
        'document_sha256': digest(k.documents['policy'])}, 'Read observed reference', ['E1'])
    assert not delivery.allowed(read, state)[0]
    assert not delivery.allowed(Action('analyze_requirements', {}, 'Too early', []), state)[0]
    state['evidence'].append({'id': 'E1', 'tool': 'search_knowledge',
                             'observation': k.search('数据条件', audience='cloud')})
    assert delivery.allowed(read, state)[0]
    state['reference_read_attempts'] = 1
    assert not delivery.allowed(read, state)[0]
    obs = k.read_document('policy', read.parameters['document_sha256'], audience='cloud')
    state['evidence'].append({'id': 'E2', 'tool': read.tool, 'parameters': read.parameters,
        'reference_search_evidence_ids': ['E1'], 'observation': obs})
    state['model_calls'] = 2
    delivery.completed(state, read.tool, obs)
    delivery.verify(state, k)
    assert state['phase'] == 'requirement_analysis'
    assert not delivery.allowed(read, state)[0]
    projected = delivery.projection_state(state)
    assert not projected['evidence'] and projected['model_calls'] == 0
    assert state['evidence'] and state['model_calls'] == 2
    state['evidence'][-1]['reference_search_evidence_ids'] = []
    with pytest.raises(ValueError, match='reference_search_receipt_required'):
        delivery.verify(state, k)


def test_two_search_misses_stop_without_inline_fallback(tmp_path):
    k, state = preparation(tmp_path)
    for i in range(2):
        obs = k.search('unrelatedxyz', audience='cloud')
        state['evidence'].append({'id': f'E{i}', 'tool': 'search_knowledge', 'observation': obs})
        delivery.completed(state, 'search_knowledge', obs)
    assert state['done'] and state['stop_reason'] == 'INCOMPLETE_REFERENCE_NOT_FOUND'
    assert 'method_reference' not in state
    assert not delivery.allowed(Action('search_knowledge', {}, 'Try again', []), state)[0]


def test_failed_search_attempts_still_consume_the_limit(tmp_path):
    _, state = preparation(tmp_path)
    state['reference_search_attempts'] = 2
    assert not state['evidence']
    assert not delivery.allowed(Action('search_knowledge', {}, 'Retry', []), state)[0]


@pytest.mark.parametrize('arm,prep_calls', [('A', 0), ('B', 0), ('C', 2), ('C', 3)])
def test_unused_preparation_capacity_cannot_become_extra_semantic_calls(arm, prep_calls):
    state = {'manifest': {'reference_delivery': {'arm': arm}},
        'phase': 'requirement_review', 'model_calls': prep_calls + 5,
        'reference_preparation_calls': prep_calls}
    assert delivery.derivation_budget_exhausted(state)
    state['phase'] = 'discovery'
    assert not delivery.derivation_budget_exhausted(state)
    state['phase'] = 'requirement_review'
    state['model_calls'] -= 1
    assert not delivery.derivation_budget_exhausted(state)


def test_baseline_rejects_methods_and_candidate_inheritance(tmp_path):
    k, state = preparation(tmp_path, 'B')
    state['manifest']['reference_delivery']['arm'] = 'A'
    with pytest.raises(ValueError, match='baseline_has_method_material'):
        delivery.validate(state['manifest'], k)
    with pytest.raises(ValueError, match='baseline_has_method_material'):
        delivery.verify(state, None)
    state['manifest']['candidate_lineage'] = {'parent': 'old'}
    with pytest.raises(ValueError, match='reference_delivery_config_invalid'):
        delivery.validate(state['manifest'], k)


@pytest.fixture(scope='module')
def environment(tmp_path_factory):
    from testbed.manufacturing.prepare import prepare
    path = tmp_path_factory.mktemp('comparison') / 'environment'
    prepare(path)
    return path


def test_all_five_semantic_payloads_equal_after_actual_local_retrieval(environment):
    b, c = [probe(environment, arm) for arm in ('B', 'C')]
    assert b['admitted'] and c['admitted'] and b['api_calls'] == c['api_calls'] == 0
    assert [v['tool'] for v in c['calls'][:2]] == ['search_knowledge', 'read_knowledge_document']
    assert len(b['calls']) == 5 and len(c['calls']) == 7
    assert [v['payload_sha256'] for v in b['calls']] == [v['payload_sha256'] for v in c['calls'][2:]]


def test_structural_error_does_not_give_c_an_extra_semantic_retry(environment, monkeypatch):
    from scripts.plus_comparison_preflight import FixtureTransport
    original = FixtureTransport.post
    def invalid_first_draft(self, cfg, payload):
        response = original(self, cfg, payload)
        if self.envelope['state']['phase'] == 'requirements' and not getattr(self, 'broken_once', False):
            self.broken_once = True
            value = json.loads(response['choices'][0]['message']['content'])
            value['parameters']['requirements'][0]['source_conditions'] = []
            response['choices'][0]['message']['content'] = json.dumps(value)
        return response
    monkeypatch.setattr(FixtureTransport, 'post', invalid_first_draft)
    for arm in ('A', 'B', 'C'):
        report = probe(environment, arm)
        assert not report['complete'] and report['stop_reason'] == 'INCOMPLETE_CALL_LIMIT'
        assert len([c for c in report['calls'] if c['phase'] != 'knowledge_preparation']) == 5


@pytest.mark.parametrize('count', [16, 20])
def test_legal_large_candidates_fail_capacity_admission(environment, count):
    report = probe(environment, 'C', count=count)
    assert report['fixture_requirements'] == count * 2
    assert not report['admitted'] and not report['ten_percent_margin']
    assert report['api_calls'] == 0 and report['semantic_quality'] == 'NOT_TESTED'
    if count == 20:
        assert not report['complete'] and report['failed_phase'] in {'requirements', 'requirement_review'}
        assert report['stop_reason'] == 'INCOMPLETE_MODEL_input_projection_too_large'


def test_truncated_output_is_not_accepted():
    class Truncated:
        def post(self, cfg, payload):
            return {'model': cfg.model_id, 'usage': {'prompt_tokens': 10, 'completion_tokens': 12288},
                'choices': [{'finish_reason': 'length', 'message': {'content': '{'}}]}
    adapter = ReadinessModel(configuration(), Truncated())
    _, metered = adapter.propose_projected({'messages': []})
    assert metered['error'] == 'incomplete_or_unsupported_finish'
    assert metered['output_tokens'] == 12288


def test_new_plan_cannot_create_an_empty_ledger(tmp_path):
    from ada.state.stage import StageLedger
    from scripts.plus_comparison_preflight import VERSION
    with pytest.raises(ValueError, match='requires_original_stage_history'):
        StageLedger(tmp_path, {'version': VERSION})
