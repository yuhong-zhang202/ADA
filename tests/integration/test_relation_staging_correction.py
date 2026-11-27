"""Each new step uses the existing single correction claim and actual SQLite."""
import copy
from dataclasses import asdict, replace
import json
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractRepairError
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.domain.reference_policy import ANCHORED
from ada.state import relation_staging as workflow
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from tests.unit.test_relation_reference_checks import fixture
from tests.unit.test_relation_staging import staged


@pytest.fixture(params=[(phase, version) for version in (None, 'shared-context-fields-v1',
    'shared-context-selections-v2','shared-context-source-edges-v3') for phase in ('content', 'mapping')])
def staged_run(staged,request,tmp_path,monkeypatch):
    before,content,state,selection,spec=staged
    phase,representation=request.param
    if representation:
        from docs.audits.gate_a_source_review_capacity import enrich
        enrich(before,spec)
        before['manifest']['relation_representation']=representation
        state=copy.deepcopy(before);workflow.apply(state,content,spec)
        selection.parameters['staged_sha256']=state['relation_staging']['sha256']
    s=before if phase=='content' else state
    s['evidence']=[]
    valid=vars(content if phase=='content' else selection)
    invalid=copy.deepcopy(valid)
    if phase=='content':invalid['parameters']['dispositions'][0]['basis']['source_ids']=['ABSENT']
    else:
        target=invalid['parameters']['selections'][0][0];target['index']=[target['index']]
    monkeypatch.setenv('ADA_STAGING_TEST_KEY','SOFTWARE-FAKE-NOT-A-PROVIDER-KEY')
    cfg=replace(configuration(190000),credential_ref='env:ADA_STAGING_TEST_KEY')
    store=ReadinessStore(tmp_path/'runs');store.save(s)
    ledger=StageLedger(tmp_path/'ledger',copy.deepcopy(PLAN_V22))
    ledger.register_run(store.run_id,dict(s['manifest'],model_config=asdict(cfg)))
    class Transport:
        calls=0;alter=False
        def post(self,config,payload):
            self.calls+=1
            child=adapter._thin_request_id.endswith(':contract:1')
            selections=representation in ('shared-context-selections-v2','shared-context-source-edges-v3')
            action=copy.deepcopy(valid if child or selections else invalid)
            if child and self.alter:action['reason']+=' Unexpected rewrite.'
            bound=json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
            for key in bound['action']:action.pop(key)
            for key in bound['parameters']:action['parameters'].pop(key)
            if representation:
                from ada.adapters.relation_representation import output_to_wire
                action=output_to_wire(action,workflow.context(SimpleNamespace(specification=spec),s))
            if selections and not child:
                if phase=='content':action['parameters']['dispositions'][0]['basis']['sources']={'ABSENT':True}
                else:
                    target=action['parameters']['selections'][0][0];target['index']=[target['index']]
            return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}]}
    transport=Transport();adapter=ReadinessModel(cfg,transport)
    adapter.interface_version='thin-contract-v1';adapter.bind_reference_policy(ANCHORED)
    adapter.bind_audit_policy(s['manifest'].get('audit_policy','action-audit-v1'))
    model=StageAccountedModel(adapter,ledger,store.run_id,lambda:None,allow_contract_repair_send=True)
    model.bind_repair_store(store)
    value=SimpleNamespace(state=s,spec=spec,valid=valid,invalid=invalid,store=store,ledger=ledger,
        transport=transport,model=model,envelope=workflow.context(SimpleNamespace(specification=spec),s),
        rid=store.run_id+':ada:0')
    yield value
    store.close();ledger.close()


def checked(c):
    return c.model.propose_checked(c.envelope,c.rid,'requirements',
        host_validate=lambda value:validate_correction_candidate(value,c.state,c.spec),
        live_check=lambda _:True,repair_tools={c.valid['tool']})


def test_new_steps_correct_one_local_field_and_replay_without_send(staged_run):
    c=staged_run;before=copy.deepcopy(c.store.load())
    raw,usage=checked(c)
    assert json.loads(raw)==c.valid and c.transport.calls==2
    assert json.loads(c.ledger.request(c.rid)['response'])!=json.loads(raw)
    assert c.store.load()['requirements']==before['requirements']
    assert c.store.load()['phase']==before['phase']
    assert checked(c)[0]==raw and c.transport.calls==2
    tables=list(c.ledger.db.iterdump())
    assert c.model.original_request_reader(usage['request_id'],c.envelope)['host_interpretation']['raw']==raw
    assert list(c.ledger.db.iterdump())==tables


def test_new_steps_never_retry_a_bad_correction(staged_run):
    c=staged_run;c.transport.alter=True
    for _ in range(2):
        with pytest.raises((ModelCallError,ContractRepairError)):checked(c)
        assert c.transport.calls==2
    assert c.store.load()['phase']==c.state['phase']
