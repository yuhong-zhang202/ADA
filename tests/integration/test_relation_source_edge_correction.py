"""Role-key correction through the real adapter, ledger and durable replay."""
import copy
from dataclasses import asdict, replace
import json
from types import SimpleNamespace

import pytest

from ada.adapters import relation_representation as wire
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractRepairError, SOURCE_ROLES_VERSION
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_reasoning as workflow
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from tests.unit.test_source_obligations import setup, drafted, critique, spec


@pytest.fixture(params=['plan', 'critique'])
def role_run(request, tmp_path, monkeypatch):
    if request.param == 'plan':
        state, action = setup()
        action.parameters['source_obligations'][0].update(applicability='uncertain', operation_ids=[])
        container, members = 'plan', 'operations'
    else:
        state = drafted(); action = critique(state)
        action.parameters['critique']['findings'] = [{'id': 'FIND-A', 'kind': 'uncertain',
            'basis': {'source_ids': ['RULE-X', 'TASK-A', 'TASK-B']}, 'requirement_anchors': ['R0'],
            'requirement_targets': [], 'missing_or_unsupported': 'A neutral unresolved condition.',
            'admissible_situation': 'The condition is unknown.', 'affected_scope': 'TASK-A'}]
        action.parameters['source_reviews'][0].update(verdict='uncertain', finding_ids=['FIND-A'])
        container, members = 'critique', 'findings'
    for item in action.parameters[container][members]: item['basis']['source_ids'].sort()
    state['manifest'][wire.KEY] = wire.SOURCE_EDGES_VERSION
    state['evidence'] = []
    envelope = workflow.context(SimpleNamespace(specification=spec()), state)
    valid = vars(action)
    monkeypatch.setenv('ADA_EDGE_TEST_KEY', 'SOFTWARE-FAKE-NOT-A-PROVIDER-KEY')
    cfg = replace(configuration(190000), credential_ref='env:ADA_EDGE_TEST_KEY')
    store = ReadinessStore(tmp_path/'runs'); store.save(state)
    ledger = StageLedger(tmp_path/'ledger', copy.deepcopy(PLAN_V22))
    ledger.register_run(store.run_id, dict(state['manifest'], model_config=asdict(cfg)))
    class Transport:
        calls = 0
        change_role = False
        def post(self, config, payload):
            self.calls += 1
            child = adapter._thin_request_id.endswith(':contract:1')
            value = copy.deepcopy(valid)
            bound = json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
            for key in bound['action']: value.pop(key)
            for key in bound['parameters']: value['parameters'].pop(key)
            value = wire.output_to_wire(value, envelope)
            sources = value['parameters'][container][members][0]['basis']['sources']
            zero = next(k for k, v in sources.items() if v == 0)
            one = next(k for k, v in sources.items() if v == 1)
            if not child:
                sources['BAD-ZERO'] = sources.pop(zero)
                sources['BAD-ONE'] = sources.pop(one)
            elif self.change_role:
                sources[zero] = 1
            return {'model': config.model_id, 'usage': {'prompt_tokens': 100, 'completion_tokens': 50},
                'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(value)}}]}
    transport = Transport(); adapter = ReadinessModel(cfg, transport)
    adapter.interface_version = 'thin-contract-v1'; adapter.bind_reference_policy(ANCHORED)
    model = StageAccountedModel(adapter, ledger, store.run_id, lambda: None, allow_contract_repair_send=True)
    model.bind_repair_store(store)
    c = SimpleNamespace(state=state, envelope=envelope, valid=valid, store=store, ledger=ledger,
        model=model, transport=transport, rid=store.run_id+':ada:0')
    yield c
    c.store.close(); ledger.close()


def checked(c):
    return c.model.propose_checked(c.envelope, c.rid, 'requirements',
        host_validate=lambda value: validate_correction_candidate(value, c.state, spec()),
        live_check=lambda _: True, repair_tools={c.valid['tool']})


def test_role_correction_reopens_and_replays_without_third_send(role_run):
    c = role_run; before = copy.deepcopy(c.store.load())
    raw, usage = checked(c)
    assert json.loads(raw) == c.valid and c.transport.calls == 2
    assert c.store.load()['contract_repair_once']['version'] == SOURCE_ROLES_VERSION
    assert c.store.load()['requirements'] == before['requirements']
    parent = c.ledger.request(c.rid)['response']
    assert 'BAD-ZERO' in parent and 'BAD-ONE' in parent
    directory, run_id = c.store.directory.parent, c.store.run_id
    c.store.close(); c.store = ReadinessStore(directory, run_id); c.model.bind_repair_store(c.store)
    tables = list(c.ledger.db.iterdump())
    assert c.model.original_request_reader(usage['request_id'], c.envelope)['host_interpretation']['raw'] == raw
    assert checked(c)[0] == raw and c.transport.calls == 2
    assert list(c.ledger.db.iterdump()) == tables
    assert c.ledger.request(c.rid)['response'] == parent


def test_changed_role_consumes_unique_correction_and_cannot_retry(role_run):
    c = role_run; c.transport.change_role = True
    for _ in range(2):
        with pytest.raises((ContractRepairError, ModelCallError)): checked(c)
        assert c.transport.calls == 2
    assert c.store.load()['phase'] == c.state['phase']
