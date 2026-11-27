"""Settled owner receipts, matching altered journal/checkpoint, no network.

These are focused replay-boundary fixtures, not semantic or Gate A acceptance.
The owner adapter, ledger, tool and journal are real; transport is a test double.
"""
import copy
from dataclasses import asdict, replace
import json
import socket
from types import SimpleNamespace

import pytest

from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.cli_gate_a import PLAN_V22
from ada.domain.action_audit import LEGACY, SEPARATED
from ada.domain.contracts import Action
from ada.state.gate_a_delivery import _replay
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools
from tests.unit.test_gate_a import config, source
from tests.unit.test_thin_model_adapter import Transport


@pytest.fixture(params=['align_plan','clarify_rules'])
def owner_record(request,source,tmp_path,monkeypatch):
    monkeypatch.setattr(socket.socket,'connect',lambda *a,**k:
                        (_ for _ in ()).throw(AssertionError('network forbidden')))
    monkeypatch.setenv('ADA_OWNER_REPLAY_TEST_KEY','FAKE-TEST-ONLY')
    cfg=replace(config(),credential_ref='env:ADA_OWNER_REPLAY_TEST_KEY')
    store=ReadinessStore(tmp_path/'runs');ledger=StageLedger(tmp_path/'ledger',PLAN_V22)
    manifest={'audit_policy':SEPARATED}
    ledger.register_run(store.run_id,dict(manifest,model_config=asdict(cfg)))
    tool=request.param;scope=('approve_sandbox_identity_view' if tool=='align_plan' else 'clarify_documented_rules')
    params={'actor':source.rules['actor']['id'],'scope':scope,
            'document_ids':[source.rules['facts'][0]['id']],
            'decision':'unknown','explanation':'No permission or new business rule.'}
    raw=json.dumps({'reason':'Audit text only; no business decision. '*30,'parameters':params})
    transport=Transport(raw);adapter=ReadinessModel(cfg,transport)
    adapter.bind_audit_policy(SEPARATED);adapter.interface_version='thin-contract-v1'
    model=StageAccountedModel(adapter,ledger,store.run_id,lambda:None)
    tools=ReadinessTools(source,None,model)
    questions=['Which normal documented rule applies?'];rid=store.run_id+':owner:0'
    plan={'id':'software-plan','transformation':'identity_view_v1','source_version':source.version,
          'requirement_versions':{}}
    if tool=='align_plan':
        observation,approval=tools.align({'questions':questions},plan,rid)
        assert approval is None
        observation=dict(observation,plan_id=plan['id'],approved=False,before={})
    else:observation=tools.clarify(questions,rid)
    identity=SimpleNamespace(id='software-replay-fixture',version='v1')
    action=Action(tool,{'questions':questions},'Neutral replay fixture.',[])
    aid=store.append(identity,'action',dict(vars(action),origin='harness',call=None))
    gid=store.append(identity,'gate',{'action_id':aid,'allowed':True,'reason':'fixture'})
    if tool=='align_plan':store.append(identity,'plan',plan)
    xid=store.append(identity,'execution',{'action_id':aid,'gate_id':gid,'tool':tool,'success':True})
    entry={'tool':tool,'observation':observation}
    eid=store.append(identity,'evidence',dict(entry,execution_id=xid,source_version=source.version))
    state={'manifest':manifest,'source_version':source.version,'phase':'resolution' if tool=='align_plan' else 'relation_plan',
           'requirements':[],'evidence':[dict(entry,id=eid)],'model_calls':0,'tool_calls':1,
           'alignments':1,'contract_errors':0,'gate_denials':0,'discovered':False}
    store.save(state);reads=[]
    def reader(request_id,envelope):
        reads.append((request_id,copy.deepcopy(envelope)))
        return model.original_request_reader(request_id,envelope)
    value=SimpleNamespace(source=source,store=store,ledger=ledger,model=model,transport=transport,
                          reader=reader,reads=reads,evidence_id=eid,request_id=rid,plan=plan)
    yield value
    store.close();ledger.close()


def verify(record):
    return _replay(record.source,record.store.load(),record.store.events(),record.reader,require_complete=False)


def alter_both(record,change):
    event=next(e for e in record.store.events() if e['id']==record.evidence_id)
    state=record.store.load()
    change(event['payload']['observation'])
    state['evidence'][0]['observation']=copy.deepcopy(event['payload']['observation'])
    record.store.connection.execute('UPDATE events SET payload=? WHERE id=?',
        (json.dumps(event['payload']),record.evidence_id))
    record.store.save(state)


def test_long_owner_audit_reconstructs_the_original_settled_request_readonly(owner_record):
    c=owner_record;before=list(c.ledger.db.iterdump()),list(c.store.connection.iterdump())
    assert verify(c)=='stage_ledger_settled'
    assert [x[0] for x in c.reads]==[c.request_id]
    assert c.reads[0][1]['role']=='planning_owner'
    assert c.transport.calls==1
    assert before==(list(c.ledger.db.iterdump()),list(c.store.connection.iterdump()))
    assert verify(c)=='stage_ledger_settled' and c.transport.calls==1


@pytest.mark.parametrize('mutation',['missing_warning','changed_warning','missing_policy','changed_policy'])
def test_matching_owner_warning_tampering_in_event_and_checkpoint_is_rejected(owner_record,mutation):
    c=owner_record
    def change(observation):
        usage=observation['usage']
        if mutation=='missing_warning':usage.pop('audit_warnings')
        elif mutation=='changed_warning':usage['audit_warnings'][0]['characters']+=1
        elif mutation=='missing_policy':usage.pop('audit_policy')
        else:usage['audit_policy']=LEGACY
    alter_both(c,change);before=list(c.ledger.db.iterdump())
    with pytest.raises(ValueError,match='delivery_owner_'):verify(c)
    assert c.transport.calls==1 and list(c.ledger.db.iterdump())==before


@pytest.mark.parametrize('mutation',['request_id','questions','fake_pause'])
def test_owner_receipt_uses_original_request_and_this_action_plan(owner_record,mutation):
    c=owner_record;events=copy.deepcopy(c.store.events());state=c.store.load()
    action=next(e['payload'] for e in events if e['kind']=='action')
    observation=next(e['payload']['observation'] for e in events if e['kind']=='evidence')
    if mutation=='request_id':observation['usage']['thin_binding']['request_id']=c.store.run_id+':owner:99'
    elif mutation=='questions':action['parameters']['questions']=['A different question.']
    elif action['tool']=='align_plan':observation['independent_recovery_review_required']=True
    else:observation.pop('usage')
    state['evidence'][0]['observation']=copy.deepcopy(observation)
    with pytest.raises(ValueError,match='delivery_owner_'):
        _replay(c.source,state,events,c.reader,require_complete=False)
    assert c.transport.calls==1


@pytest.mark.parametrize('owner_record',['align_plan'],indirect=True)
def test_owner_uses_this_action_plan_not_the_checkpoint_plan(owner_record):
    c=owner_record;events=copy.deepcopy(c.store.events());state=c.store.load()
    state['plan']={'id':'unrelated-later-plan'}
    assert _replay(c.source,state,events,c.reader,require_complete=False)=='stage_ledger_settled'
    next(e['payload'] for e in events if e['kind']=='plan')['transformation']='changed'
    with pytest.raises(ValueError,match='delivery_owner_original_request_invalid'):
        _replay(c.source,state,events,c.reader,require_complete=False)
    assert c.transport.calls==1


def recovery_pause(source,parameters):
    action={'tool':'align_plan','parameters':copy.deepcopy(parameters),'reason':'Software replay fixture.',
            'evidence_ids':[],'origin':'harness','call':None}
    observation={'independent_recovery_review_required':True,'uncertainties':parameters['unresolved'],
                 'status':'INVESTIGATING','approval':False}
    entry={'tool':'align_plan','observation':observation}
    return [
        {'id':'pause-action','kind':'action','payload':action},
        {'id':'pause-gate','kind':'gate','payload':{'action_id':'pause-action','allowed':True}},
        {'id':'pause-execution','kind':'execution','payload':{'action_id':'pause-action',
            'gate_id':'pause-gate','tool':'align_plan','success':True}},
        {'id':'pause-evidence','kind':'evidence','payload':dict(entry,
            execution_id='pause-execution',source_version=source.version)}],dict(entry,id='pause-evidence')


@pytest.mark.parametrize('owner_record',['align_plan'],indirect=True)
def test_owner_recovery_pause_and_resumed_alignment_keep_the_real_counter(owner_record):
    c=owner_record;events=copy.deepcopy(c.store.events());state=c.store.load()
    action=next(e['payload'] for e in events if e['kind']=='action')
    action['parameters']['unresolved']=['Neutral unresolved software condition.']
    action['origin']='harness_recovery'
    pause,entry=recovery_pause(c.source,action['parameters'])
    state['manifest']['recovery_review']='requirement-recovery-v1'
    paused=copy.deepcopy(state);paused.update(evidence=[entry],tool_calls=1,alignments=0)
    assert _replay(c.source,paused,pause,c.reader,require_complete=False)=='stage_ledger_settled'
    assert c.reads==[]
    state['evidence'].insert(0,entry);state['tool_calls']+=1
    assert _replay(c.source,state,pause+events,c.reader,require_complete=False)=='stage_ledger_settled'
    assert [x[0] for x in c.reads]==[c.request_id] and c.transport.calls==1
    action['parameters']['unresolved']=['Changed after recovery review.']
    with pytest.raises(ValueError,match='delivery_owner_recovery_proposal_changed'):
        _replay(c.source,state,pause+events,c.reader,require_complete=False)


def test_failed_after_owner_response_needs_no_success_observation(owner_record):
    c=owner_record;events=copy.deepcopy(c.store.events());state=c.store.load()
    events=[e for e in events if e['kind'] not in {'plan','evidence'}]
    execution=next(e['payload'] for e in events if e['kind']=='execution')
    execution.update(success=False,owner_calls_completed=1,phase_after=state['phase'])
    state.update(evidence=[],contract_errors=1)
    assert _replay(c.source,state,events,c.reader,require_complete=False)=='stage_ledger_settled'
    assert c.reads==[] and c.transport.calls==1


def test_v2_long_owner_reason_full_graph_and_completed_resume_need_no_extra_send(tmp_path,monkeypatch):
    from scripts import priority_delivery_offline_probe as probe
    original_run=probe.run;original_post=probe.ProbeTransport.post
    class AuditedAdapter(probe.ProbeAdapter):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs);self.bind_audit_policy(SEPARATED)
    class AuditedLedger(StageLedger):
        def register_run(self,run_id,manifest):
            return super().register_run(run_id,dict(manifest,audit_policy=SEPARATED))
    def audited_run(source,model,tools,store,manifest,**kwargs):
        return original_run(source,model,tools,store,dict(manifest,audit_policy=SEPARATED),**kwargs)
    def post(self,cfg,payload):
        result=original_post(self,cfg,payload)
        if self.adapter.probe_envelope['role']=='planning_owner':
            value=json.loads(result['choices'][0]['message']['content'])
            value['reason']='Software-only retained owner audit text. '*30
            result['choices'][0]['message']['content']=json.dumps(value)
        return result
    monkeypatch.setattr(probe,'ProbeAdapter',AuditedAdapter)
    monkeypatch.setattr(probe,'StageLedger',AuditedLedger)
    monkeypatch.setattr(probe,'run',audited_run)
    monkeypatch.setattr(probe.ProbeTransport,'post',post)
    receipt=probe.probe(tmp_path/'v2-route')
    assert receipt['real_business_acceptance'] is False and receipt['api_calls']==0
    assert receipt['owner_responses']==1 and receipt['external_data_checks']['passed']
