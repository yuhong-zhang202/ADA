"""V2 audit policy through real graph/ledger/correction paths, fake transport only."""
import copy
from dataclasses import asdict
import json

import pytest

from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.cli_gate_a import PLAN_V22
from ada.domain.action_audit import SEPARATED
from ada.state import gate_a_delivery as delivery
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools
from tests.integration.test_gate_a_delivery import case, register
from tests.integration.test_thin_delivery_ledger import accounted
from tests.integration.test_thin_contract_runtime import setup as correction_setup
from tests.unit.test_gate_a import config, source
from tests.unit.test_thin_model_adapter import Transport

LONG_REASON='Neutral audit wording; no business fact or permission. '*20


def test_all_derivation_steps_persist_warnings_and_same_run_review_replays(case,monkeypatch):
    case.manifest['audit_policy']=SEPARATED
    ledger,t=accounted(case,monkeypatch)
    case.model.model.bind_audit_policy(SEPARATED)
    post=t.post
    def long(config,payload):
        result=post(config,payload)
        value=json.loads(result['choices'][0]['message']['content'])
        value['reason']=LONG_REASON
        result['choices'][0]['message']['content']=json.dumps(value)
        return result
    t.post=long
    try:
        result=run(case.source,case.model,case.tools,case.store,case.manifest)
        assert result['stop_reason']==delivery.WAITING,result['stop_reason']
        assert t.calls==11
        state=case.store.load()
        assert len(state['requirements'])==8
        for event in case.store.events():
            if event['kind'] in {'model_response','model_usage'}:
                assert event['payload']['audit_policy']==SEPARATED
                assert event['payload']['audit_warnings'][0]['characters']==len(LONG_REASON)
        before=list(ledger.db.iterdump())
        delivery.verify(case.source,state,case.store,case.knowledge,case.model.original_request_reader)
        assert list(ledger.db.iterdump())==before and t.calls==11
        # This is an explicit software-review fixture, never semantic evidence.
        register(case)
        result=run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=12)
        assert result['stop_reason']=='PAUSED_CHECKPOINT' and t.calls==12
        assert case.store.load()['phase']=='investigation'
    finally:ledger.close()


def test_long_parent_reason_remains_immutable_through_single_correction_and_replay(case,monkeypatch):
    case.manifest['audit_policy']=SEPARATED
    def parent(value):
        value['reason']=LONG_REASON
        refs=value['parameters']['plan']['operations'][0]['clause_refs']
        value['parameters']['plan']['operations'][0]['clause_refs']=refs[0]
    def child(value):value['reason']=LONG_REASON
    ledger,t=correction_setup(case,monkeypatch,mutate_parent=parent,mutate_child=child)
    case.model.model.bind_audit_policy(SEPARATED)
    try:
        result=run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=1)
        assert result['stop_reason']=='PAUSED_CHECKPOINT',result['stop_reason']
        parent_id=case.store.run_id+':ada:0';child_id=parent_id+':contract:1'
        assert t.calls==2
        old=ledger.request(parent_id);new=ledger.request(child_id)
        assert json.loads(old['response'])['reason']==json.loads(new['response'])['reason']==LONG_REASON
        assert isinstance(json.loads(old['response'])['parameters']['plan']['operations'][0]['clause_refs'],str)
        assert isinstance(json.loads(new['response'])['parameters']['plan']['operations'][0]['clause_refs'],list)
        event=next(e['payload'] for e in case.store.events() if e['kind']=='model_response')
        before=list(ledger.db.iterdump())
        replay=case.model.original_request_reader(child_id,event['envelope'])
        assert replay['host_interpretation']['audit_policy']==SEPARATED
        assert replay['host_interpretation']['audit_warnings'][0]['characters']==len(LONG_REASON)
        assert list(ledger.db.iterdump())==before and t.calls==2
        assert ledger.request(parent_id)==old and ledger.request(child_id)==new
        delivery._replay(case.source,case.store.load(),case.store.events(),
                         case.model.original_request_reader,require_complete=False)
        assert t.calls==2
    finally:ledger.close()


@pytest.mark.parametrize('scope',['approve_sandbox_identity_view','clarify_documented_rules'])
def test_real_owner_tool_keeps_long_audit_separate_from_authority(source,tmp_path,monkeypatch,scope):
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    cfg=config();ledger=StageLedger(tmp_path/'ledger',PLAN_V22)
    ledger.register_run('run',{'model_config':asdict(cfg),'audit_policy':SEPARATED})
    actor=source.rules['actor'];documents=source.rules['facts']
    parameters={'actor':actor['id'],'scope':scope,'document_ids':[documents[0]['id']],
                'decision':'unknown','explanation':'No permission asserted.'}
    raw=json.dumps({'reason':LONG_REASON,'parameters':parameters})
    t=Transport(raw);a=ReadinessModel(cfg,t);a.bind_audit_policy(SEPARATED);a.interface_version='thin-contract-v1'
    model=StageAccountedModel(a,ledger,'run',lambda:None)
    tools=ReadinessTools(source,None,model)
    try:
        if scope=='approve_sandbox_identity_view':
            p={'id':'neutral','transformation':'identity_view_v1','source_version':source.version,'requirement_versions':{}}
            observation,approval=tools.align({'questions':['Documented scope?']},p,'run:owner:0')
            assert approval is None
        else:observation=tools.clarify(['Documented scope?'],'run:owner:0')
        assert observation['decision']=='unknown'
        assert observation['usage']['audit_policy']==SEPARATED
        assert observation['usage']['audit_warnings'][0]['characters']==len(LONG_REASON)
        assert ledger.request('run:owner:0')['response']==raw and t.calls==1
    finally:ledger.close()


@pytest.mark.parametrize('scope',['approve_sandbox_identity_view','clarify_documented_rules'])
def test_owner_boundary_rejects_ambiguous_v2_json_even_without_stage_wrapper(source,scope):
    from types import SimpleNamespace
    actor=source.rules['actor'];documents=source.rules['facts']
    value={'tool':'owner_response','evidence_ids':[],'reason':'first',
           'parameters':{'actor':actor['id'],'scope':scope,'document_ids':[documents[0]['id']],
                         'decision':'unknown','explanation':'Uncertain.'}}
    raw=json.dumps(value)[:-1]+',"reason":"second"}'
    model=SimpleNamespace(audit_policy=SEPARATED,propose=lambda *args:(raw,{'offline_fixture':True}))
    tools=ReadinessTools(source,None,model)
    with pytest.raises(ValueError,match='action_duplicate_json_key'):
        if scope=='clarify_documented_rules':tools.clarify(['Documented scope?'],'owner-fixture')
        else:tools.align({'questions':['Documented scope?']},
            {'id':'fixture','transformation':'identity_view_v1','source_version':source.version,
             'requirement_versions':{}},'owner-fixture')


def test_graph_boundary_rejects_ambiguous_v2_json_without_stage_wrapper(case):
    case.manifest.pop('gate_a_delivery')
    case.manifest['audit_policy']=SEPARATED
    case.model.audit_policy=SEPARATED
    propose=case.model.propose
    def ambiguous(*args):
        raw,usage=propose(*args)
        return raw[:-1]+',"reason":"second reason"}',usage
    case.model.propose=ambiguous
    result=run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=1)
    assert result['stop_reason']=='INCOMPLETE_MODEL_ValueError'
    assert case.store.load()['model_calls']==case.store.load()['tool_calls']==0
    assert not any(e['kind']=='action' for e in case.store.events())
