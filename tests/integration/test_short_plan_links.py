"""A link-only provider reply round-trips through the ordinary durable repair path."""
import copy
import json
from dataclasses import asdict, replace
from hashlib import sha256
from types import SimpleNamespace

import pytest

from ada.adapters import plan_link_patch, relation_representation as wire
from ada.adapters.contract_repair import ContractRepairError
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_reasoning
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from tests.unit.test_source_obligations import setup, spec


@pytest.fixture
def trial(tmp_path, monkeypatch):
    state, action = setup()
    state['manifest'][wire.KEY] = plan_link_patch.REPRESENTATION
    state['evidence'] = []
    for op in action.parameters['plan']['operations']:
        op['basis']['source_ids'].sort()
    envelope = relation_reasoning.context(SimpleNamespace(specification=spec()), state)
    monkeypatch.setenv('ADA_SHORT_TEST', 'SOFTWARE-FIXTURE')
    cfg = replace(configuration(190000), credential_ref='env:ADA_SHORT_TEST')
    store = ReadinessStore(tmp_path/'runs')
    store.save(state)
    ledger = StageLedger(tmp_path/'stage', copy.deepcopy(PLAN_V22))
    ledger.register_run(store.run_id, dict(state['manifest'], model_config=asdict(cfg)))

    class Transport:
        calls = 0
        change = staticmethod(lambda links: links)

        def post(self, config, payload):
            self.calls += 1
            if self.calls == 1:
                value = copy.deepcopy(vars(action))
                bound = json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
                for key in bound['action']:
                    value.pop(key)
                for key in bound['parameters']:
                    value['parameters'].pop(key)
                value = wire.output_to_wire(value, envelope)
                self.links = {}
                for op in value['parameters']['plan']['operations']:
                    for source in list(op['basis']['sources']):
                        if op['basis']['sources'][source] and source in ('RULE-X', 'TASK-B'):
                            self.links.setdefault(source, []).append(op['id'])
                            del op['basis']['sources'][source]
                raw = json.dumps(value)
            else:
                schema = payload['response_format']['json_schema']['schema']
                assert set(schema['properties']) == {'links'}
                assert set(schema['properties']['links']['required']) == set(self.links)
                body = json.loads(payload['messages'][-1]['content'])
                assert set(body['missing_rule_ids']) == set(self.links)
                raw = json.dumps(self.change({'links': self.links}))
            return {'model': config.model_id, 'usage': {'prompt_tokens':100, 'completion_tokens':50},
                    'choices':[{'finish_reason':'stop', 'message':{'content':raw}}]}

    transport = Transport()
    adapter = ReadinessModel(cfg, transport)
    adapter.interface_version = 'thin-contract-v1'
    adapter.bind_reference_policy(ANCHORED)
    model = StageAccountedModel(adapter, ledger, store.run_id, lambda: None, allow_contract_repair_send=True)
    model.bind_repair_store(store)
    t = SimpleNamespace(model=model, transport=transport, store=store, ledger=ledger,
                        envelope=envelope, expected=vars(action), rid=store.run_id+':ada:0')
    t.checked = lambda: model.propose_checked(envelope, t.rid, 'requirements',
            host_validate=lambda v: validate_correction_candidate(v, state, spec()),
            live_check=lambda _: True, repair_tools={'plan_relations'})
    yield t
    t.store.close()
    ledger.close()


def test_original_response_is_short_but_replays_as_full_action(trial):
    t = trial
    host, usage = t.checked()
    assert json.loads(host) == t.expected and t.transport.calls == 2
    child = t.ledger.request(t.rid+':contract:1')
    assert set(json.loads(child['response'])) == {'links'}
    assert usage['raw_wire_sha256'] == sha256(child['response'].encode()).hexdigest()
    assert t.store.load()['contract_repair_once']['version'] == plan_link_patch.VERSION
    directory, run_id = t.store.directory.parent, t.store.run_id
    t.store.close()
    t.store = ReadinessStore(directory, run_id)
    t.model.bind_repair_store(t.store)
    rows = list(t.ledger.db.iterdump())
    reopened = t.model.original_request_reader(child['id'], t.envelope)
    assert reopened['host_interpretation']['raw'] == host and reopened['response'] == child['response']
    assert t.checked()[0] == host and t.transport.calls == 2
    assert list(t.ledger.db.iterdump()) == rows


@pytest.mark.parametrize('change', [
    lambda v: {'reason':'rewrite', **v},
    lambda v: {'links':{}},
    lambda v: {'links':{**v['links'], 'extra':['OP1']}},
    lambda v: {'links':dict.fromkeys(v['links'], [])},
    lambda v: {'links':dict.fromkeys(v['links'], ['other'])},
    lambda v: {'links':{k:ops+ops for k,ops in v['links'].items()}},
])
def test_invalid_short_reply_cannot_mutate_the_parent_or_resend(trial, change):
    t = trial
    t.transport.change = change
    for _ in range(2):
        with pytest.raises(ContractRepairError):
            t.checked()
        assert t.transport.calls == 2
    assert t.store.load()['phase'] == 'relation_plan'
