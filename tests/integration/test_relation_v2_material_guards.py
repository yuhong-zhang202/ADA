"""Real source/catalog guards around v2 projection; no provider or stage ledger."""
import copy
import json
import socket

import pytest

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.domain.relation_contract_v2 import VERSION
from ada.state.relation_contract_v2 import context
from scripts import run_relation_comparison as runner
from scripts.build_requirement_knowledge import build_from_source
from scripts.run_delivery_comparison import CaseSource
from testbed.manufacturing.prepare import prepare


class NeverSend:
    def __init__(self):
        self.calls = 0

    def post(self, *_):
        self.calls += 1
        raise AssertionError('transport must not be entered')


@pytest.fixture
def materials(tmp_path, monkeypatch):
    def deny_network(*_, **__):
        raise AssertionError('network forbidden')
    monkeypatch.setattr(socket.socket, 'connect', deny_network)
    environment = tmp_path / 'environment'
    prepare(environment)
    original = CatalogSource(environment)
    case = {'version': 'case-v1', 'classification': 'synthetic_business_input', 'case_id': 'D',
            'base_source_version': original.version,
            'clauses': [c for c in original.specification['clauses'] if c['id'] in {'S1', 'S2'}],
            'rules': copy.deepcopy(original.rules)}
    case_path = tmp_path / 'case.json'
    case_path.write_bytes(canonical(case))
    source = CaseSource(environment, case_path)
    build_from_source(source, tmp_path / 'knowledge', 'gate-a-synthetic')
    grants_path = tmp_path / 'knowledge/grants.json'
    grants = json.loads(grants_path.read_bytes())
    for grant in grants['documents'].values():
        grant['cloud_roles'] = ['ada']
    grants_path.write_bytes(canonical(grants))
    knowledge = runner.knowledge(source, tmp_path)
    transport = NeverSend()
    model = runner.RelationModel(source, knowledge, runner.budget.CAL, 'offline', transport)
    model.bind_request('offline:ada:0')
    method = knowledge.read_document('analysis-method', digest(knowledge.documents['analysis-method']),
                                     audience='cloud')['document']
    state = {'phase': 'relation_plan', 'method_reference': method, 'requirements': [], 'model_calls': 0,
             'manifest': {'relation_reasoning': VERSION, 'plan': {'max_proposals_per_run': 5},
                          'validation_scope': {'deep_clause_ids': ['S1', 'S2']},
                          'knowledge': {'session': knowledge.identity, 'max_calls': 3}}}
    return source, knowledge, model, transport, context(source, state)


@pytest.mark.parametrize('boundary', ['projection', 'send_cached_payload'])
@pytest.mark.parametrize('change', ['case_file', 'rules_memory', 'spec_memory', 'source_file',
                                   'grants_file', 'grants_memory', 'corpus_file'])
def test_material_change_denied_before_transport(materials, boundary, change):
    source, knowledge, model, transport, envelope = materials
    # A positive projection first proves these are valid v2 inputs, not an
    # unrelated malformed-request rejection. Reuse it to test the send boundary.
    payload = model.project(envelope)
    assert payload['response_format']['json_schema']['name'] == 'ada_relation_action_v2'
    if change == 'case_file':
        value = json.loads(source.case_path.read_bytes())
        value['rules']['facts'][0]['text'] += ' changed'
        source.case_path.write_bytes(canonical(value))
    elif change == 'rules_memory':
        source.rules['facts'][0]['text'] += ' changed'
    elif change == 'spec_memory':
        source.specification['clauses'][0]['text'] += ' changed'
    elif change == 'source_file':
        # This is the generated tmp_path fixture, never the real source. Simulate
        # an external writer after proving the normal read-only setup exists.
        path = source.original.root / 'rules.json'
        assert path.stat().st_mode & 0o222 == 0
        path.chmod(0o600)
        path.write_text('{}')
    elif change == 'grants_file':
        value = json.loads(knowledge.grants_path.read_bytes())
        value['documents']['enterprise-rules']['cloud_roles'] = []
        knowledge.grants_path.write_bytes(canonical(value))
    elif change == 'grants_memory':
        knowledge.grants['documents']['analysis-method']['cloud_roles'] = []
    else:
        value = json.loads(knowledge.corpus_path.read_bytes())
        value['documents'][0]['version'] += '-changed'
        knowledge.corpus_path.write_bytes(canonical(value))
    with pytest.raises(ModelCallError, match='relation_material_changed|knowledge_projection_revoked_or_changed'):
        if boundary == 'projection':
            model.project(envelope)
        else:
            model.propose_projected(payload)
    assert transport.calls == 0


@pytest.mark.parametrize('document_id', ['analysis-method', 'enterprise-rules'])
def test_initial_cloud_denial_is_not_just_a_snapshot_check(materials, document_id):
    source, old_knowledge, _, transport, _ = materials
    value = json.loads(old_knowledge.grants_path.read_bytes())
    value['documents'][document_id]['cloud_roles'] = []
    old_knowledge.grants_path.write_bytes(canonical(value))
    # Construct a fresh, internally consistent snapshot with cloud access denied.
    knowledge = runner.knowledge(source, old_knowledge.grants_path.parent.parent)
    knowledge.check_current()
    model = runner.RelationModel(source, knowledge, runner.budget.CAL, 'offline', transport)
    with pytest.raises(ModelCallError, match='relation_material_changed'):
        model.propose_projected({})
    assert transport.calls == 0
