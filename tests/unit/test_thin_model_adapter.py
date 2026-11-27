"""Offline integration: actual temporary ledger, injected transport, no network."""
import copy
from dataclasses import asdict,replace
import hashlib
import json
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import canonical
from ada.adapters.cloud import ModelCallError
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.cli_gate_a import PLAN_V22
from ada.domain.readiness import DataRequirement
from ada.state import relation_reasoning as workflow
from ada.state.stage import StageLedger
from ada.state.relation_budget import configuration
from tests.unit.test_gate_a import config
from tests.unit.test_relation_contract_v2 import state, spec, req, plan


def envelope():
    return {'role':'ada','specification':{},'state':{'phase':'discovery'},'observations':[],'documents':{}}


class Transport:
    def __init__(self, raw, finish='stop'):
        self.raw,self.finish,self.calls=raw,finish,0

    def post(self,c,p):
        self.calls+=1
        return {'model':c.model_id,'choices':[{'finish_reason':self.finish,'message':{'content':self.raw}}],
                'usage':{'prompt_tokens':100,'completion_tokens':50}}


def setup(tmp_path,monkeypatch,raw,*,thin=True,finish='stop'):
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    ledger=StageLedger(tmp_path,PLAN_V22);ledger.register_run('run',{})
    transport=Transport(raw,finish)
    adapter=ReadinessModel(config(),transport)
    if thin:adapter.interface_version='thin-contract-v1'
    return ledger,transport,adapter,StageAccountedModel(adapter,ledger,'run',lambda:None)


def test_wire_settlement_and_expanded_action_are_separate_and_replayable(tmp_path,monkeypatch):
    raw='{ "reason": "Discover.", "parameters": {} }'
    ledger,t,adapter,model=setup(tmp_path,monkeypatch,raw)
    try:
        host,usage=model.propose(envelope(),'first','R')
        assert json.loads(host)=={'tool':'discover_sources','evidence_ids':[],'reason':'Discover.','parameters':{}}
        row=ledger.request('first')
        assert row['response']==raw and row['status']=='SETTLED' and row['error'] is None
        assert usage['raw_wire_sha256']==hashlib.sha256(raw.encode()).hexdigest()
        assert usage['host_action_sha256']==hashlib.sha256(host.encode()).hexdigest()
        assert usage['thin_binding']['request_id']=='first'
        fresh=ReadinessModel(config(),t);fresh.interface_version='thin-contract-v1'
        replay=StageAccountedModel(fresh,ledger,'run',lambda:None)
        repeated,u=replay.propose(envelope(),'first','R')
        assert repeated==host and u['replayed'] and t.calls==1
        assert u['thin_binding']==usage['thin_binding']
    finally:ledger.close()


def test_no_optin_preserves_original_action_and_usage(tmp_path,monkeypatch):
    raw=json.dumps({'tool':'discover_sources','parameters':{},'reason':'Legacy.','evidence_ids':[]})
    ledger,t,_,model=setup(tmp_path,monkeypatch,raw,thin=False)
    try:
        out,usage=model.propose(envelope(),'first','R')
        assert out==raw and ledger.request('first')['response']==raw
        assert 'thin_binding' not in usage and t.calls==1
    finally:ledger.close()


@pytest.mark.parametrize('raw,finish,error',[
    ('{','stop','invalid_proposal'),
    ('{}','stop','thin_wire_required'),
    ('{"reason":"r","parameters":{},"tool":"discover_sources"}','stop','thin_wire_extra_field'),
    ('{"reason":"r","parameters":{}}','length','incomplete_or_unsupported_finish'),
])
def test_rejected_wire_settles_once_without_legacy_format_retry(tmp_path,monkeypatch,raw,finish,error):
    ledger,t,_,model=setup(tmp_path,monkeypatch,raw,finish=finish)
    try:
        for _ in range(2):
            with pytest.raises(ModelCallError,match=error):model.propose(envelope(),'first','R')
        assert t.calls==1 and ledger.request('first')['status']=='SETTLED'
        assert ledger.request('first')['response']==raw and ledger.usage()[0]==1
    finally:ledger.close()


class Knowledge:
    identity='neutral-session'
    revoked=False
    checks=0
    def check_current(self):
        self.checks+=1
        if self.revoked:raise PermissionError('revoked')
    def validate_observation(self,o):self.check_current()


def test_settled_replay_rechecks_live_knowledge(tmp_path,monkeypatch):
    ledger,t,a,m=setup(tmp_path,monkeypatch,'{"reason":"r","parameters":{}}')
    k=Knowledge();a.bind_knowledge(k)
    try:
        m.propose(envelope(),'first','R')
        prior=k.checks;k.revoked=True
        with pytest.raises(ModelCallError,match='knowledge_projection_revoked_or_changed'):
            m.propose(envelope(),'first','R')
        assert k.checks>prior and t.calls==1 and ledger.request('first')['status']=='SETTLED'
    finally:ledger.close()


def test_post_response_revocation_preserves_known_settlement(tmp_path,monkeypatch):
    ledger,t,a,m=setup(tmp_path,monkeypatch,'{"reason":"r","parameters":{}}')
    k=Knowledge();a.bind_knowledge(k)
    original=t.post
    def revoke(c,p):
        response=original(c,p);k.revoked=True;return response
    t.post=revoke
    try:
        with pytest.raises(ModelCallError,match='knowledge_projection_revoked_or_changed'):
            m.propose(envelope(),'first','R')
        assert t.calls==1 and ledger.request('first')['status']=='SETTLED'
        assert ledger.request('first')['response']==t.raw
    finally:ledger.close()


@pytest.mark.parametrize('mode',['bad_version','unbound','bad_shape'])
def test_pre_send_invalid_mode_or_envelope_never_enters_transport(mode):
    t=Transport('{}');a=ReadinessModel(config(),t);a.interface_version='thin-contract-v1'
    if mode=='bad_version':a.interface_version='unapproved'
    if mode!='unbound':a.bind_thin_request('r')
    e=envelope()
    if mode=='bad_shape':e['unexpected']=True
    with pytest.raises(ModelCallError):a.project(e)
    assert t.calls==0


def test_thin_propose_projected_rejects_unbound_or_changed_payload_without_send():
    t=Transport('{}');a=ReadinessModel(config(),t);a.interface_version='thin-contract-v1'
    with pytest.raises(ModelCallError,match='thin_projected_payload_unbound'):a.propose_projected({})
    a.bind_thin_request('r');p=a.project(envelope());p['temperature']=0.1
    with pytest.raises(ModelCallError,match='thin_projected_payload_unbound'):a.propose_projected(p)
    assert t.calls==0


def test_owner_repeated_schema_matches_thin_wire_schema():
    a=ReadinessModel(config(),None);a.interface_version='thin-contract-v1';a.bind_thin_request('owner')
    e={'role':'planning_owner','specification':{},'observations':[],
       'state':{'requested_scope':'plan'},'documents':{'actor':{'id':'owner-A'},'facts':[{'id':'DOC-A'}]}}
    p=a.project(e);content=json.loads(p['messages'][1]['content'])
    assert content['response_schema']==p['response_format']['json_schema']['schema']
    assert 'tool' not in content['response_schema']['properties']
    assert a._thin_bindings['owner'].wire_payload_sha256==hashlib.sha256(canonical(p)).hexdigest()


def test_thin_context_string_interning_roundtrips_and_binding_survives_restart():
    from ada.adapters.relation_reasoning import unpack_repeated_text
    e=envelope();text='Neutral完整需求文本不能丢失。'*80
    e['state']['requirements']=[{'description':text,'information':[text],
        'source_conditions':[text],'literal_null':None} for _ in range(8)]
    e['state']['rejected_proposal']={'tool':'refine_requirements','parameters':{'requirements':copy.deepcopy(e['state']['requirements'])},
        'reason':'Neutral capacity fixture.','evidence_ids':[]}
    bindings=[];payloads=[]
    for _ in range(2):
        a=ReadinessModel(config(),None);a.interface_version='thin-contract-v1';a.bind_thin_request('interned')
        p=a.project(e);content=json.loads(p['messages'][1]['content'])
        assert 'text_dictionary' in content and 'text_locations' in content
        assert unpack_repeated_text(content)==e
        assert text in content['text_dictionary']
        assert 'Restore those literal strings' in content['encoding']
        payloads.append(p);bindings.append(a._thin_bindings['interned'])
    assert payloads[0]==payloads[1] and bindings[0]==bindings[1]


def test_historical_relation_delivery_uses_normal_tools_without_O_trace_instructions():
    a=ReadinessModel(config(),None);a.interface_version='thin-contract-v1';a.bind_thin_request('delivery')
    e=envelope();e['state'].update(phase='investigation',gate_a_delivery='gate-a-delivery-v1',
        historical_relation_lineage=True,requirement_traceability_required=True,
        requirements_review_required=True,known_evidence=[{'id':'E1','tool':'inspect_source'}],
        analysis_reference_mode='field_pointer_v2')
    p=a.project(e);content=json.loads(p['messages'][1]['content'])
    assert 'refine_requirements' in content['tools'] and 'plan_relations' not in content['tools']
    assert content['tools']['refine_requirements']['resolutions'].startswith('Empty array')
    assert 'The supplied analysis_items are earlier model candidates' not in p['messages'][0]['content']
    assert 'not current semantic approval' in p['messages'][0]['content']


def test_final_thin_capacity_not_legacy_dynamic_schema_controls_admission():
    s=state('relation_critique');s['relation_plan']=plan()
    bodies=[req(i) for i in range(40)]
    # Vary legal list lengths so the original decoder schema contains all its
    # per-object conditional pointer bounds instead of one deduplicated shape.
    for i,body in enumerate(bodies):
        body['information']=['x']*(1+i%20)
        body['relationships']=['y']*(i%20)
    s['requirements']=[DataRequirement.parse(body,['TASK-A']).record() for body in bodies]
    e=workflow.context(SimpleNamespace(specification=spec()),s)
    big=configuration(190000)
    old=ReadinessModel(big,None);full=old.project(e)
    a=ReadinessModel(big,None);a.interface_version='thin-contract-v1';a.bind_thin_request('r')
    thin=a.project(e)
    thin_bytes=len(json.dumps(thin,separators=(',',':')).encode())
    cap=(thin_bytes*10+8)//9+1
    assert cap<len(json.dumps(full,separators=(',',':')).encode())
    small=replace(big,max_input_bytes=cap)
    with pytest.raises(ModelCallError,match='input_projection_too_large'):ReadinessModel(small,None).project(e)
    a=ReadinessModel(small,None);a.interface_version='thin-contract-v1';a.bind_thin_request('r')
    assert a.project(e)['response_format']['json_schema']['name']=='ada_thin_action_v1'
    a.config=replace(small,max_input_bytes=100)
    with pytest.raises(ModelCallError,match='input_projection_too_large'):a.project(e)


@pytest.mark.parametrize('thin',[False,True])
@pytest.mark.parametrize('pricing',[False,True])
def test_original_reader_rebuilds_from_frozen_config_not_current(tmp_path,monkeypatch,thin,pricing):
    raw=json.dumps({'reason':'Original.','parameters':{},**({} if thin else {'tool':'discover_sources','evidence_ids':[]})})
    ledger,t,a,m=setup(tmp_path,monkeypatch,raw,thin=thin)
    frozen=asdict(config())
    ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',(json.dumps({'model_config':frozen}),m.run_id))
    try:
        host,usage=m.propose(envelope(),'first','R')
        if pricing:
            ledger.db.execute('INSERT INTO request_pricing VALUES(?,?,?)',('first',json.dumps(frozen),'offline-test'))
            ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',('{}',m.run_id))
        before=ledger.request('first');billing=ledger.usage()
        a.config=replace(config(),temperature=.2,max_input_bytes=10000)
        current=dict(a.__dict__)
        row=m.original_request_reader('first',envelope())
        assert row['response']==raw and row['host_interpretation']['raw']==host
        assert ('thin_binding' in row['host_interpretation'])==thin
        if thin:assert row['host_interpretation']['thin_binding']==usage['thin_binding']
        assert a.__dict__==current and ledger.request('first')==before
        assert ledger.usage()==billing and t.calls==1
    finally:ledger.close()


def test_original_reader_rejects_missing_fixed_config_and_forged_envelope_and_restores(tmp_path,monkeypatch):
    ledger,t,a,m=setup(tmp_path,monkeypatch,'{"reason":"r","parameters":{}}')
    try:
        m.propose(envelope(),'first','R')
        with pytest.raises(ModelCallError,match='fixed_config_missing'):
            m.original_request_reader('first',envelope())
        ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',
                          (json.dumps({'model_config':asdict(config())}),m.run_id))
        a.config=replace(config(),temperature=.2);before=dict(a.__dict__)
        fake=envelope();fake['specification']={'injected':'Extra business rule'}
        with pytest.raises(ModelCallError,match='projection_mismatch'):
            m.original_request_reader('first',fake)
        assert a.__dict__==before and t.calls==1
    finally:ledger.close()


def test_original_reader_checks_revocation_and_preserves_subclass_state_on_failure(tmp_path,monkeypatch):
    ledger,t,a,m=setup(tmp_path,monkeypatch,'{"reason":"r","parameters":{}}')
    ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',
                      (json.dumps({'model_config':asdict(config())}),m.run_id))
    k=Knowledge();a.bind_knowledge(k)
    try:
        m.propose(envelope(),'first','R');k.revoked=True
        before=dict(a.__dict__)
        with pytest.raises(ModelCallError,match='knowledge_projection_revoked'):
            m.original_request_reader('first',envelope())
        assert a.__dict__==before and t.calls==1
        k.revoked=False
        class Subclass(ReadinessModel):
            def bind_request(self,rid):
                self.index=rid;self.projections.append('temporary')
            def project(self,e):
                self.projections.append('also temporary')
                if self.index=='first':raise ModelCallError('deliberate_projection_failure')
                return super().project(e)
        other=Subclass(replace(config(),temperature=.2),t)
        other.interface_version='thin-contract-v1';other.index='current';other.projections=['existing']
        other._thin_bindings={'current':'retained'}
        wrapper=StageAccountedModel(other,ledger,m.run_id,lambda:None)
        before=copy.deepcopy(other.__dict__)
        with pytest.raises(ModelCallError,match='deliberate_projection_failure'):
            wrapper.original_request_reader('first',envelope())
        assert other.config==before['config'] and other.index=='current'
        assert other.projections==['existing'] and other._thin_bindings=={'current':'retained'}
        assert t.calls==1
    finally:ledger.close()
