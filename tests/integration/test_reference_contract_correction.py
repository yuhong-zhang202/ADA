"""One bounded anchor correction with actual SQLite and a counted fake transport."""
import copy
from dataclasses import asdict, replace
import json
from types import SimpleNamespace

import pytest

from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractRepairError
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_contract_v2 as workflow
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from tests.unit.test_reference_anchor_domain import state, specification, critique, critique_action


@pytest.fixture
def anchor_run(tmp_path,monkeypatch):
    monkeypatch.setenv('ADA_REFERENCE_TEST_KEY','SOFTWARE-FAKE-NO-PROVIDER')
    s=state();s['evidence']=[];spec=specification()
    envelope=workflow.context(SimpleNamespace(specification=spec),s)
    cfg=replace(configuration(190000),credential_ref='env:ADA_REFERENCE_TEST_KEY')
    store=ReadinessStore(tmp_path/'runs');store.save(s)
    ledger=StageLedger(tmp_path/'ledger',copy.deepcopy(PLAN_V22))
    ledger.register_run(store.run_id,dict(s['manifest'],model_config=asdict(cfg)))
    class Transport:
        calls=0
        parent=vars(critique_action(critique(kind='uncertain',anchors=['ABSENT'])))
        child=vars(critique_action(critique(kind='uncertain')))
        def post(self,cfg,payload):
            self.calls+=1
            action=copy.deepcopy(self.child if adapter._thin_request_id.endswith(':contract:1') else self.parent)
            bound=json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
            for key in bound['action']:action.pop(key)
            for key in bound['parameters']:action['parameters'].pop(key)
            return {'model':cfg.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}]}
    transport=Transport();adapter=ReadinessModel(cfg,transport)
    adapter.interface_version='thin-contract-v1';adapter.bind_reference_policy(ANCHORED)
    model=StageAccountedModel(adapter,ledger,store.run_id,lambda:None,allow_contract_repair_send=True)
    model.bind_repair_store(store)
    c=SimpleNamespace(state=s,spec=spec,envelope=envelope,ledger=ledger,store=store,
                      adapter=adapter,model=model,transport=transport,rid=store.run_id+':ada:0')
    yield c
    store.close();ledger.close()


def checked(c):
    return c.model.propose_checked(c.envelope,c.rid,'requirements',
        host_validate=lambda action:validate_correction_candidate(action,c.state,c.spec),
        live_check=lambda _:True,repair_tools={'critique_relations'})


def test_anchor_reference_corrects_only_selected_leaf_and_replays_without_send(anchor_run):
    c=anchor_run;raw,usage=checked(c)
    assert c.transport.calls==2 and usage['reference_policy']==ANCHORED
    assert json.loads(raw)['parameters']['critique']['findings'][0]['requirement_anchors']==['R-A']
    assert json.loads(c.ledger.request(c.rid)['response'])['parameters']['critique']['findings'][0]['requirement_anchors']==['ABSENT']
    assert c.store.load()['phase']=='relation_critique'  # correction is not a committed transition
    diag=next(e['payload'] for e in c.store.events() if e['kind']=='contract_diagnostics')
    assert diag['reference_policy']==ANCHORED
    before=(list(c.ledger.db.iterdump()),list(c.store.connection.iterdump()))
    replay=c.model.original_request_reader(usage['request_id'],c.envelope)
    assert replay['host_interpretation']['raw']==raw
    assert before==(list(c.ledger.db.iterdump()),list(c.store.connection.iterdump()))
    assert checked(c)[0]==raw and c.transport.calls==2


def test_missing_relation_disjunction_remains_ambiguous_and_does_not_spend_correction(anchor_run):
    c=anchor_run
    for action in (c.transport.parent,c.transport.child):
        action['parameters']['critique']['findings'][0]['kind']='missing_relation'
    with pytest.raises((ModelCallError,ContractRepairError)):
        checked(c)
    assert c.transport.calls==1
    diag=next(e['payload'] for e in c.store.events() if e['kind']=='contract_diagnostics')
    assert 'ambiguous_schema_branch' in json.dumps(diag)
    assert c.ledger.request(c.rid+':contract:1') is None


def test_reference_diagnostics_are_versioned():
    schema={'type':'object','properties':{'requirement_anchors':{'type':'array','items':{'enum':['R-A','R-B']}}}}
    value={'requirement_anchors':['ABSENT']}
    old=diagnose(value,schema);new=diagnose(value,schema,reference_policy=ANCHORED)
    assert old.errors[0].target is None
    assert new.errors[0].target.values==('R-A','R-B')


@pytest.mark.parametrize('envelope',[None,[],False,{},'invalid'])
def test_policy_projection_preserves_legacy_malformed_envelope_rejection(envelope):
    adapter=ReadinessModel(configuration(190000),None)
    with pytest.raises(ModelCallError,match='readiness_projection_contract'):
        adapter.project(envelope)
