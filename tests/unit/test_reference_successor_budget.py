"""Synthetic SQLite budget tests; no paid-ledger data or model transport.

Bridge and semantic evidence are explicitly isolated here. Production bridge,
candidate review and original-ledger-copy tests independently cover that proof.
"""
import copy
import hashlib
import json
import sys
import types
from pathlib import Path

import pytest

from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as p
from ada.state import priority_delivery_runtime as r
from tests.unit.test_audit_successor_budget import successor_ready
from tests.unit.test_mapping_successor_budget import (
    mapping_ready, activate as activate_mapping, new_manifest as mapping_manifest,
)
from tests.unit.test_bound_reference_budget import amended, RUNS
from tests.unit.test_priority_delivery_runtime import (
    seeded, manifest, reserve, settle, admit_qualification_fixture,
)

RETIRED=p.REFERENCE_SUCCESSOR['retired_qualification_run_id']


@pytest.fixture
def reference_ready(mapping_ready,monkeypatch):
    ledger=activate_mapping(mapping_ready)
    ledger.register_run(RETIRED,mapping_manifest(ledger))
    for index,(inp,out) in enumerate(((3000,4000),(4000,4000),(5000,4000),(5278,4837))):
        rid=f'{RETIRED}:ada:{index}';reserve(ledger,RETIRED,rid)
        ledger.settle(rid,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    prior=r.snapshot(ledger);previous=copy.deepcopy(ledger.plan)
    assert ledger.usage()==(411,2217370,1240723,22748548)
    monkeypatch.setattr(p,'REFERENCE_SUCCESSOR',dict(p.REFERENCE_SUCCESSOR,
        prior_plan_sha256=prior['plan_sha256'],prior_ledger_fingerprint=prior['ledger_fingerprint']))
    auth={'version':'test-only-reference-authorization','fixture':True}
    monkeypatch.setattr(r,'REFERENCE_AUTHORIZATION',auth)
    preserved={rid:digest(json.loads(body)) for rid,body in ledger.db.execute('SELECT id,manifest FROM runs')
               if json.loads(body).get('budget_window') in p.UNITS}
    bridge={'version':'test-only-reference-bridge','mapping_policy':'mapping-groups-v1',
            'audit_policy':'action-audit-v2','reference_policy':'requirement-anchors-v1','current_workflow_freeze':'f'*64,
            'preserved_manifests':preserved}
    module=types.ModuleType('ada.state.reference_successor_bridge')
    def shape(value):
        if value!=bridge:raise ValueError('test_reference_bridge_changed')
    def verify(current,value):
        shape(value)
        if getattr(current,'_test_reference_bridge',None)!=value:
            raise ValueError('test_reference_host_binding_required')
    module.validate_bridge_shape=shape;module.verify_bridge=verify
    monkeypatch.setitem(sys.modules,'ada.state.reference_successor_bridge',module)
    ledger._test_reference_bridge=copy.deepcopy(bridge)
    return ledger,previous,prior,bridge,auth


def activate(ready):
    ledger,previous,prior,bridge,auth=ready
    ledger.amend_plan(r.upgrade_reference_successor_plan(previous,prior,bridge),auth)
    return ledger


def new_manifest(ledger,unit=p.QUALIFICATION):
    return dict(manifest(ledger,unit),priority_workflow_freeze='f'*64,
                audit_policy='action-audit-v2',mapping_policy='mapping-groups-v1',reference_policy='requirement-anchors-v1')


def test_live_authorization_binds_approved_document_and_exact_finite_limits():
    auth=r.REFERENCE_AUTHORIZATION
    root=Path(r.__file__).resolve().parents[3]
    assert hashlib.sha256((root/auth['proposal_path']).read_bytes()).hexdigest()==auth['proposal_sha256']
    assert auth['proposal_commit']=='cafe30cf722c456979356ea4c451b1d7dceaad5b'
    assert auth['human_confirmation']=='批准调整及有限窗口，按门槛连续推进（建议）'
    assert (auth['max_stage_cost_micros'],auth['max_stage_requests'],auth['max_stage_runs'])==(40000000,455,60)
    assert (auth['max_new_requests'],auth['max_new_runs'],auth['extra_restarts'],auth['transport_retries'])==(44,2,0,0)
    r._reference_authorized(evidence=copy.deepcopy(auth))
    with pytest.raises(PermissionError):r._reference_authorized(evidence=dict(auth,max_stage_requests=456))


def test_amendment_preserves_all_history_and_protects_only_new_complete_route(reference_ready):
    ledger,previous,prior,bridge,_=reference_ready
    old_requests=list(ledger.db.execute('SELECT * FROM requests ORDER BY rowid'))
    old_runs=list(ledger.db.execute('SELECT * FROM runs ORDER BY rowid'))
    old_unknowns=r.unknowns(ledger)
    activate(reference_ready)
    assert list(ledger.db.execute('SELECT * FROM requests ORDER BY rowid'))==old_requests
    assert list(ledger.db.execute('SELECT * FROM runs ORDER BY rowid'))==old_runs
    assert r.unknowns(ledger)==old_unknowns and sum(x['reserve_cost'] for x in old_unknowns)==303264
    assert ledger.usage()==(411,2217370,1240723,22748548)
    assert ledger.plan['limits']['stage']==dict(previous['limits']['stage'],calls=455)
    assert ledger.plan['max_input_tokens']==200000
    assert ledger.plan['limits']['run']['input_tokens']==previous['limits']['run']['input_tokens']+10000
    assert ledger.plan['limits']['run']['cost_micros']==previous['limits']['run']['cost_micros']+20000
    assert ledger.plan['max_runs']==60
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==5
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
    plan,records,state=r._checked(ledger)
    assert len(records)==10 and len(r.active_records(ledger))==7
    retired={row['unit']:row for row in records if row['unit'] not in p.UNITS}
    assert set(retired)=={p.RETIRED_QUALIFICATION,p.MAPPING_RETIRED_QUALIFICATION,p.REFERENCE_RETIRED_QUALIFICATION}
    assert len(retired[p.RETIRED_QUALIFICATION]['requests'])==4
    assert len(retired[p.REFERENCE_RETIRED_QUALIFICATION]['requests'])==4
    assert all(row['requests'][-1]['repair_eligible'] is False for row in retired.values())
    assert r.retired_run_ids(ledger)==frozenset(bridge['preserved_manifests'])
    future=p.future_reservation(plan,records)
    assert future=={'protected_requests':44,'protected_micros':16928896,
                    'protected_input_tokens':6300000,'protected_output_tokens':541112}
    assert state['accounted_micros']+future['protected_micros']==39677444
    assert state['input_tokens']+future['protected_input_tokens']==8517370<=plan['max_stage_input_tokens']
    assert state['output_tokens']+future['protected_output_tokens']==1781835<=plan['max_stage_output_tokens']


@pytest.mark.parametrize('change',[
    {'reference_policy':None},{'reference_policy':'content-references-v1'},{'reference_policy':'unknown'},{'mapping_policy':None},{'mapping_policy':'mapping-rows-v1'},
    {'mapping_policy':'unknown'},{'audit_policy':None},{'audit_policy':'action-audit-v1'},
    {'priority_workflow_freeze':'e'*64},{'priority_workflow_freeze':'b'*64},
    {'budget_window':p.COMPATIBILITY[0]},
])
def test_new_qualification_requires_new_mapping_audit_and_freeze(reference_ready,change):
    ledger=activate(reference_ready);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError):ledger.register_run('invalid',dict(new_manifest(ledger),**change))
    assert list(ledger.db.iterdump())==before


@pytest.mark.parametrize('run_id,suffix',[
    (p.AUDIT_SUCCESSOR['retired_qualification_run_id'],':ada:4'),
    (p.AUDIT_SUCCESSOR['retired_qualification_run_id'],':ada:3:contract:1'),
    (RETIRED,':ada:4'),(RETIRED,':ada:3:contract:1'),
    (RUNS[0],':ada:1'),(RUNS[3],':ada:1:contract:1'),
])
def test_all_unused_historical_slots_sealed_before_reservation(reference_ready,run_id,suffix):
    ledger=activate(reference_ready);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError,match='historical_run_sealed'):
        reserve(ledger,run_id,run_id+suffix)
    assert list(ledger.db.iterdump())==before
    old=r._manifest(ledger,run_id)
    with pytest.raises(ValueError):ledger.register_run('copy-of-old',old)
    assert list(ledger.db.iterdump())==before


def test_unique_active_qualification_and_settled_replay_do_not_spend_twice(reference_ready):
    ledger=activate(reference_ready)
    ledger.register_run('new-q',new_manifest(ledger))
    with pytest.raises(ValueError,match='restart_forbidden'):ledger.register_run('q-again',new_manifest(ledger))
    reserve(ledger,'new-q','new-q:ada:0')
    plan,records,state=r._checked(ledger);future=p.future_reservation(plan,records)
    assert future['protected_requests']==43
    assert state['accounted_micros']+future['protected_micros']==39677444
    ledger.settle('new-q:ada:0',{'input_tokens':100,'output_tokens':50},600,'{}')
    before=list(ledger.db.iterdump());reserve(ledger,'new-q','new-q:ada:0')
    assert list(ledger.db.iterdump())==before


def test_exact_window_cannot_be_reapplied(reference_ready):
    ledger,previous,prior,bridge,auth=reference_ready
    proposed=r.upgrade_reference_successor_plan(previous,prior,bridge)
    ledger.amend_plan(proposed,auth);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError):ledger.amend_plan(proposed,auth)
    with pytest.raises(ValueError,match='predecessor_changed'):
        r.upgrade_reference_successor_plan(ledger.plan,r.snapshot(ledger),bridge)
    assert list(ledger.db.iterdump())==before


@pytest.mark.parametrize('change',['approval','binding','snapshot','stale_admission'])
def test_amendment_atomic_when_approval_or_bridge_or_snapshot_invalid(reference_ready,change):
    ledger,previous,prior,bridge,auth=reference_ready
    proposed=r.upgrade_reference_successor_plan(previous,prior,bridge)
    if change=='approval':auth={'approved':True}
    elif change=='binding':del ledger._test_reference_bridge
    elif change=='snapshot':ledger.db.execute("UPDATE requests SET response='changed' WHERE id=?",(RETIRED+':ada:1',))
    else:ledger.db.execute("INSERT INTO priority_admissions VALUES('qualification','{}')")
    before=list(ledger.db.iterdump())
    with pytest.raises((ValueError,PermissionError)):ledger.amend_plan(proposed,auth)
    assert list(ledger.db.iterdump())==before and ledger.plan==previous


@pytest.mark.parametrize('target',['request','run','pricing','old_admission','original_amendment',
                                    'bound_amendment','audit_amendment','mapping_amendment','reference_amendment'])
def test_every_historical_layer_remains_immutable(reference_ready,target):
    ledger=activate(reference_ready)
    if target=='request':ledger.db.execute("UPDATE requests SET response='changed' WHERE id=?",(RETIRED+':ada:1',))
    elif target=='run':ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',('{}',RETIRED))
    elif target=='pricing':ledger.db.execute("UPDATE request_pricing SET model_config='{}' WHERE request_id=?",(RETIRED+':ada:1',))
    elif target=='old_admission':ledger.db.execute("UPDATE priority_admissions SET body='{}' WHERE kind='interfaces'")
    else:
        index=['original_amendment','bound_amendment','audit_amendment','mapping_amendment','reference_amendment'].index(target)+1
        ledger.db.execute("UPDATE plan_amendments SET evidence='{}' WHERE id=?",(index,))
    before=ledger.usage()
    with pytest.raises((ValueError,PermissionError)):ledger.register_run('new-q',new_manifest(ledger))
    assert ledger.usage()==before


def test_new_unknown_blocks_remainder_without_releasing_old_unknowns(reference_ready):
    ledger=activate(reference_ready);ledger.register_run('new-q',new_manifest(ledger))
    reserve(ledger,'new-q','new-q:ada:0');ledger.unknown('new-q:ada:0','timeout_unknown')
    before=ledger.usage()
    with pytest.raises(ValueError,match='unknown'):reserve(ledger,'new-q','new-q:ada:1')
    assert ledger.usage()==before and len(r.unknowns(ledger))==3


@pytest.mark.parametrize('owner_positions',[{12},{12,15,18,21}])
def test_only_new_qualified_candidate_can_admit_shared_full_run_slots(reference_ready,owner_positions):
    ledger=activate(reference_ready)
    with pytest.raises(ValueError,match='qualification_incomplete'):ledger.register_run('full',new_manifest(ledger,p.FULL))
    ledger.register_run('new-q',new_manifest(ledger))
    for i in range(5):
        rid=f'new-q:ada:{i}';reserve(ledger,'new-q',rid)
        ledger.settle(rid,{'input_tokens':100,'output_tokens':50},600,'{}')
    with pytest.raises(ValueError,match='independent_qualification_required'):
        ledger.register_run('full',new_manifest(ledger,p.FULL))
    # Explicit budget-isolation packet; not actual qualification evidence.
    admit_qualification_fixture(ledger)
    ledger.register_run('full',new_manifest(ledger,p.FULL))
    with pytest.raises(ValueError,match='restart_forbidden|stage_run_limit'):
        ledger.register_run('full-again',new_manifest(ledger,p.FULL))
    ada=owner=0
    for index in range(37):
        is_owner=index in owner_positions;tag='owner' if is_owner else 'ada'
        rid=f'full:{tag}:{owner if is_owner else ada}'
        reserve(ledger,'full',rid,'planning_owner' if is_owner else 'ada')
        ledger.settle(rid,{'input_tokens':100,'output_tokens':50},600,'{}')
        if is_owner:owner+=1
        else:ada+=1
    assert ledger.usage()[0]==453 and owner==len(owner_positions) and ada==37-owner
    assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==60
    before=list(ledger.db.iterdump())
    for tag,index,role in (('ada',ada,'ada'),('owner',owner,'planning_owner')):
        with pytest.raises(ValueError,match='ordinary_slot_exhausted'):
            reserve(ledger,'full',f'full:{tag}:{index}',role)
    assert list(ledger.db.iterdump())==before
    assert p.future_reservation(ledger.plan['priority_policy'],r.records(ledger))['protected_requests']==2
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)


def test_unique_correction_uses_existing_host_claim_and_atomic_ledger(reference_ready,tmp_path):
    from ada.adapters.contract_repair import ContractError,RepairTarget
    from ada.state.contract_repair_session import repair_once
    from ada.state.readiness_store import ReadinessStore
    ledger=activate(reference_ready)
    store=ReadinessStore(tmp_path/'run-journal');run_id=store.run_id
    try:
        ledger.register_run(run_id,new_manifest(ledger,p.QUALIFICATION));r.bind_run_store(ledger,store)
        store.save({'phase':'relation_plan','model_calls':0,'requirements':[]})
        parent=run_id+':ada:0'
        payload={'model':'offline-fixed','messages':[{'role':'user','content':'neutral'}],
            'response_format':{'type':'json_schema','json_schema':{'schema':{'type':'object'}}}}
        raw=json.dumps({'reason':'neutral','parameters':{'reference':'BAD','definition':'Keep this text'}})
        reserve(ledger,run_id,parent,payload=payload)
        ledger.settle(parent,{'input_tokens':100,'output_tokens':50},600,raw)
        original=ledger.request(parent)
        error=ContractError(('parameters','reference'),'public_reference','Select public reference.',
            'reference',RepairTarget(('parameters','reference'),'reference',('PUBLIC-A',)))
        env={'role':'ada','state':{'phase':'relation_plan'},'specification':{'version':'neutral'}}
        sends=[]
        def send(*,request_id,payload):
            sends.append(request_id)
            assert r.request_config(ledger,run_id,request_id)['max_input_tokens']==200000
            with pytest.raises(ValueError,match='correction_payload_changed'):
                reserve(ledger,run_id,request_id,payload={'tampered':True})
            assert ledger.request(request_id) is None
            reserve(ledger,run_id,request_id,payload=payload)
            fixed=json.loads(raw);fixed['parameters']['reference']='PUBLIC-A'
            ledger.settle(request_id,{'input_tokens':100,'output_tokens':50},600,json.dumps(fixed))
        args=dict(store=store,ledger=ledger,parent_request_id=parent,envelope=env,errors=[error],
            original_payload=payload,send_repair=send,full_validate=lambda value:[],live_check=lambda e:None)
        result,_=repair_once(**args,allow_send=True)
        assert result['parameters']['reference']=='PUBLIC-A' and ledger.request(parent)==original
        assert ledger.request(parent+':contract:1')['reserve_cost']==498384
        before=ledger.usage();repair_once(**args,allow_send=False)
        assert sends==[parent+':contract:1'] and ledger.usage()==before
        reserve(ledger,run_id,run_id+':ada:1');settle(ledger,run_id+':ada:1')
        assert r.request_config(ledger,run_id,run_id+':ada:2')['max_input_tokens']==120000
        # A second correction has no independent program claim or run reset.
        with pytest.raises(ValueError,match='correction_registry_required'):
            r.request_config(ledger,run_id,run_id+':ada:1:contract:1')
    finally:store.close()
