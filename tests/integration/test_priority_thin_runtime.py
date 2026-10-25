"""V30 + real Graph/StageAccountedModel, isolated SQLite and fake transport.

Approval/hash substitutions belong to the existing test fixture only. This does
not create a real paid authorization or access any historical ledger or key.
"""
import copy
import json

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import CloudConfig
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.state import priority_delivery_budget as p
from ada.state import priority_delivery_runtime as runtime
from ada.state.contract_repair_session import SESSION_KEY
from tests.integration.test_gate_a_delivery import case
from tests.unit.test_priority_delivery_runtime import seeded, activate_fixture, register_interfaces, manifest


class Crash(BaseException):
    pass


@pytest.mark.parametrize('crash_after_child_settlement', [False, True])
def test_real_v30_parent_cap_child_claim_and_frozen_replay(case, seeded, monkeypatch, crash_after_child_settlement):
    ledger = activate_fixture(seeded)
    register_interfaces(ledger)
    case.manifest.update(manifest(ledger, p.QUALIFICATION))
    case.manifest['contract_repair'] = 'contract-repair-v1'
    ledger.register_run(case.store.run_id, case.manifest)
    cfg = runtime.expected_config(190000)
    cfg['provider_parameters'] = tuple(tuple(x) for x in cfg['provider_parameters'])
    cfg = CloudConfig(**cfg)
    monkeypatch.setenv(cfg.credential_ref[4:], 'FAKE-TEST-ONLY')
    neutral = case.model

    class Transport:
        def __init__(self): self.calls = []; self.valid = None
        def post(self, config, payload):
            rid = adapter._thin_request_id
            self.calls.append((rid, config.max_input_tokens, copy.deepcopy(payload)))
            if rid.endswith(':contract:1'):
                assert SESSION_KEY in case.store.load()
                assert ledger._priority_run_stores[case.store.run_id] is case.store
                value = copy.deepcopy(self.valid)
            else:
                raw, _ = neutral.propose(self.envelope, rid, 'requirements')
                value = json.loads(raw)
                bound = json.loads(adapter._thin_bindings[rid].fields_json)
                for key in bound['action']: value.pop(key)
                for key in bound['parameters']: value['parameters'].pop(key)
                self.valid = copy.deepcopy(value)
                refs = value['parameters']['plan']['operations'][0]['clause_refs']
                assert len(refs) == 1
                value['parameters']['plan']['operations'][0]['clause_refs'] = refs[0]
            return {'model':config.model_id, 'usage':{'prompt_tokens':100,'completion_tokens':50},
                'choices':[{'finish_reason':'stop','message':{'content':json.dumps(value)}}]}

    class Capturing(ReadinessModel):
        def project(self, envelope):
            self.transport.envelope = copy.deepcopy(envelope)
            return super().project(envelope)

    transport = Transport(); adapter = Capturing(cfg, transport)
    adapter.interface_version = 'thin-contract-v1'
    case.model = StageAccountedModel(adapter, ledger, case.store.run_id, lambda: None,
                                    allow_contract_repair_send=True)
    parent = case.store.run_id + ':ada:0'; child = parent + ':contract:1'
    # It is invalid to obtain the elevated child configuration before a claim.
    with pytest.raises(ValueError, match='correction_registry_required'):
        runtime.request_config(ledger, case.store.run_id, child)
    normal_settle = ledger.settle
    def crash_settle(rid, *args):
        result = normal_settle(rid, *args)
        if rid == child: raise Crash()
        return result
    if crash_after_child_settlement:
        monkeypatch.setattr(ledger, 'settle', crash_settle)
        with pytest.raises(Crash):run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=1)
        assert ledger.request(child)['status'] == 'SETTLED'
        monkeypatch.setattr(ledger, 'settle', normal_settle)
    result = run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=1)
    assert result['stop_reason'] == 'PAUSED_CHECKPOINT', result['stop_reason']
    assert [(rid,cap) for rid,cap,_ in transport.calls] == [(parent,20000),(child,190000)]
    assert ledger.request(parent)['reserve_input'] == 20000
    assert ledger.request(child)['reserve_input'] == 190000
    assert ledger.request(child)['reserve_cost'] == p.amount(190000)['cost_micros']
    assert ledger.request(parent)['actual_cost'] == ledger.request(child)['actual_cost'] == 600
    for rid,cap,payload in transport.calls:
        fixed,window = ledger.db.execute('SELECT model_config,budget_window FROM request_pricing WHERE request_id=?',(rid,)).fetchone()
        assert json.loads(fixed) == runtime.expected_config(cap)
        assert window == p.QUALIFICATION
        assert ledger.request(rid)['projection'] == digest(payload)
    # One correction does not advance the ordinary stage schedule.
    assert runtime.request_config(ledger,case.store.run_id,case.store.run_id+':ada:1')['max_input_tokens'] == 100000
    original_parent = ledger.request(parent)
    first = next(e['payload'] for e in case.store.events() if e['kind']=='model_response')
    assert first['request_id'] == child
    before = ledger.usage()
    rebuilt = case.model.original_request_reader(child, first['envelope'])
    assert rebuilt['response'] == ledger.request(child)['response']
    assert rebuilt['host_interpretation']['thin_binding'] == first['thin_binding']
    assert ledger.usage() == before and len(transport.calls) == 2
    assert ledger.request(parent) == original_parent


@pytest.mark.parametrize('target', ['parent', 'child'])
@pytest.mark.parametrize('mutation', ['input', 'output', 'output_reservation', 'input_price', 'output_price',
                                      'version', 'byte_capacity', 'frozen_window', 'coherent_wrong_cap'])
def test_historical_frozen_pricing_and_capacity_tamper_rejected(case, seeded, monkeypatch, target, mutation):
    test_real_v30_parent_cap_child_claim_and_frozen_replay(case, seeded, monkeypatch, False)
    ledger = seeded[0]
    first = next(e['payload'] for e in case.store.events() if e['kind']=='model_response')
    child = first['request_id']; rid = child if target == 'child' else child.removesuffix(':contract:1')
    config, window = ledger.db.execute('SELECT model_config,budget_window FROM request_pricing WHERE request_id=?', (rid,)).fetchone()
    value = json.loads(config)
    if mutation == 'input': value['max_input_tokens'] = 1
    elif mutation == 'output': value['max_output_tokens'] += 1
    elif mutation == 'output_reservation':
        ledger.db.execute('UPDATE requests SET reserve_output=reserve_output+1 WHERE id=?', (rid,))
    elif mutation == 'input_price': value['input_price_micros_per_million'] += 1
    elif mutation == 'output_price': value['output_price_micros_per_million'] += 1
    elif mutation == 'version': value['version'] = 'gate-a-stage-plan-v29-relation-reasoning'
    elif mutation == 'byte_capacity': value['max_input_bytes'] = 1
    elif mutation == 'frozen_window': window = p.COMPATIBILITY[0]
    elif mutation == 'coherent_wrong_cap':
        value['max_input_tokens'] = 160000
        cap = p.amount(160000)
        ledger.db.execute('UPDATE requests SET reserve_input=?,reserve_cost=? WHERE id=?',
                         (cap['input_tokens'], cap['cost_micros'], rid))
    ledger.db.execute('UPDATE request_pricing SET model_config=?,budget_window=? WHERE request_id=?',
                     (json.dumps(value), window, rid))
    before = list(ledger.db.iterdump())
    with pytest.raises(Exception): case.model.original_request_reader(child, first['envelope'])
    assert list(ledger.db.iterdump()) == before
    assert len(case.model.model.transport.calls) == 2


@pytest.mark.parametrize('kind', ['tokens', 'wire_bytes'])
def test_frozen_child_checks_complete_serialized_wire_with_margin(case, seeded, monkeypatch, kind):
    test_real_v30_parent_cap_child_claim_and_frozen_replay(case, seeded, monkeypatch, False)
    model = case.model; ledger = seeded[0]
    rid, _, payload = model.model.transport.calls[1]
    payload = copy.deepcopy(payload)
    cfg = model._frozen_config(rid)
    payload['messages'].append({'role':'user','content':'x'*190000 if kind=='tokens' else '数'*40000})
    # Parent configuration is still only 20k; the check must use saved child
    # limits and measure the whole wire, including the added correction message.
    assert model.model.config.max_input_tokens == 20000
    before = ledger.usage()
    with pytest.raises(Exception, match='original_request_wire_capacity_mismatch'):
        model._check_frozen_request(ledger.request(rid), cfg, payload)
    assert ledger.usage() == before and len(model.model.transport.calls) == 2
