"""Budget successor tests use synthetic temporary SQLite, never the paid ledger.

Bridge verification is isolated with an explicit host-bound synthetic verifier;
separate integration tests own the actual seven-interface compatibility proof.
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
from ada.state.control import Reservation
from tests.unit.test_bound_reference_budget import amended, RUNS
from tests.unit.test_priority_delivery_runtime import seeded, manifest, reserve, admit_qualification_fixture

QUAL=p.AUDIT_SUCCESSOR['retired_qualification_run_id']
REST=(('13195270882b45d1b5f8cfb8ee724710',1675,1013),
      ('5215379ce3794a42a0dd98b6c596e1cd',1580,938),
      ('1eb08e7ef375467c8a82730bc143e302',647,1462))
Q_USAGE=((2323,5496),(4401,6021),(6106,4819),(5824,3225))


@pytest.fixture
def successor_ready(amended,tmp_path,monkeypatch):
    from ada.adapters.contract_repair import ContractError,RepairTarget
    from ada.state.contract_repair_session import repair_once
    from ada.state.readiness_store import ReadinessStore
    ledger,payload,raw,_,_,_=amended
    store=ReadinessStore(tmp_path/'original-correction-journal');store.run_id=RUNS[3]
    store.save({'phase':'relation_repair','requirements':[],'fixture':'neutral'})
    r.bind_run_store(ledger,store)
    error=ContractError(('parameters','reference'),'unknown_ref','Choose an allowed reference.',
        'reference',RepairTarget(('parameters','reference'),'reference',('PUBLIC-A',)))
    def send(*,request_id,payload):
        reserve(ledger,RUNS[3],request_id,payload=payload)
        fixed=json.loads(raw);fixed['parameters']['reference']='PUBLIC-A'
        ledger.settle(request_id,{'input_tokens':2561,'output_tokens':2426},24530,json.dumps(fixed))
    repair_once(store=store,ledger=ledger,parent_request_id=p.BOUND_PARENT,
        envelope={'role':'ada','state':{'phase':'relation_repair'}},errors=[error],
        original_payload=payload,send_repair=send,full_validate=lambda value:[],live_check=lambda env:None,
        allow_send=True)
    for unit,(rid,inp,out) in zip(p.COMPATIBILITY[4:],REST):
        ledger.register_run(rid,dict(manifest(ledger,unit),priority_workflow_freeze='b'*64))
        owner=unit==p.COMPATIBILITY[-1];request=rid+(':owner:0' if owner else ':ada:0')
        reserve(ledger,rid,request,'planning_owner' if owner else 'ada')
        ledger.settle(request,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    ledger._test_admission_packets['interfaces']={'kind':'interfaces','test_only_budget_isolation':True}
    r.record_admission(ledger,'interfaces')
    ledger.register_run(QUAL,dict(manifest(ledger,p.QUALIFICATION),priority_workflow_freeze='b'*64))
    for i,(inp,out) in enumerate(Q_USAGE):
        request=QUAL+':ada:'+str(i);reserve(ledger,QUAL,request)
        ledger.settle(request,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    snapshot=r.snapshot(ledger);previous=copy.deepcopy(ledger.plan)
    assert ledger.usage()==(405,2193086,1213047,22478572)
    changed=dict(p.AUDIT_SUCCESSOR,prior_plan_sha256=snapshot['plan_sha256'],
        prior_ledger_fingerprint=snapshot['ledger_fingerprint'])
    monkeypatch.setattr(p,'AUDIT_SUCCESSOR',changed)
    auth={'version':'test-only-audit-successor-authorization','fixture':True}
    monkeypatch.setattr(r,'AUDIT_AUTHORIZATION',auth)
    preserved={rid:digest(json.loads(body)) for rid,body in ledger.db.execute('SELECT id,manifest FROM runs')
        if json.loads(body).get('budget_window') in p.UNITS}
    bridge={'version':'test-only-audit-bridge','audit_policy':'action-audit-v2',
        'current_workflow_freeze':'e'*64,'preserved_manifests':preserved}
    module=types.ModuleType('ada.state.audit_text_successor_bridge')
    def shape(value):
        if value!=bridge:raise ValueError('test_audit_bridge_changed')
    def verify(current,value):
        shape(value)
        if getattr(current,'_test_audit_bridge',None)!=value:raise ValueError('test_audit_host_binding_required')
    module.validate_bridge_shape=shape;module.verify_bridge=verify
    monkeypatch.setitem(sys.modules,'ada.state.audit_text_successor_bridge',module)
    ledger._test_audit_bridge=copy.deepcopy(bridge)
    try:yield ledger,previous,snapshot,bridge,auth
    finally:store.close()


def activate(ready):
    ledger,previous,snapshot,bridge,auth=ready
    proposed=r.upgrade_audit_successor_plan(previous,snapshot,bridge)
    ledger.amend_plan(proposed,auth)
    return ledger


def new_manifest(ledger,unit=p.QUALIFICATION):
    return dict(manifest(ledger,unit),priority_workflow_freeze='e'*64,audit_policy='action-audit-v2')


def test_exact_append_only_amendment_retirement_and_whole_route_budget(successor_ready):
    ledger,previous,snapshot,bridge,auth=successor_ready
    oldrows=list(ledger.db.execute('SELECT * FROM requests ORDER BY rowid'))
    oldmanifests=list(ledger.db.execute('SELECT * FROM runs ORDER BY rowid'))
    ledger=activate(successor_ready)
    assert ledger.plan['max_runs']==58 and ledger.plan['limits']['stage']==dict(previous['limits']['stage'],calls=449)
    assert ledger.usage()==(405,2193086,1213047,22478572)
    assert list(ledger.db.execute('SELECT * FROM requests ORDER BY rowid'))==oldrows
    assert list(ledger.db.execute('SELECT * FROM runs ORDER BY rowid'))==oldmanifests
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==3
    records=r.records(ledger);retired=[x for x in records if x['unit']==p.RETIRED_QUALIFICATION]
    assert len(retired)==1 and retired[0]['run_id']==QUAL and len(retired[0]['requests'])==4
    assert retired[0]['requests'][-1]['error']=='host_contract_rejected'
    assert retired[0]['requests'][-1]['repair_eligible'] is False
    assert len(r.active_records(ledger))==7
    plan,values,state=r._checked(ledger);future=p.future_reservation(plan,values)
    assert future=={'protected_micros':16888896,'protected_requests':44,
                    'protected_input_tokens':6280000,'protected_output_tokens':541112}
    assert state['accounted_micros']+future['protected_micros']==39367468
    assert state['input_tokens']+future['protected_input_tokens']==8473086
    assert state['output_tokens']+future['protected_output_tokens']==1754159
    assert set(r.retired_run_ids(ledger))==set(bridge['preserved_manifests'])


def test_new_qualification_is_unique_and_requires_new_policy_and_freeze(successor_ready):
    ledger=activate(successor_ready)
    for change in ({'audit_policy':None},{'audit_policy':'action-audit-v1'},
                   {'priority_workflow_freeze':'b'*64},{'budget_window':p.COMPATIBILITY[0]}):
        with pytest.raises(ValueError):ledger.register_run('bad',dict(new_manifest(ledger),**change))
    ledger.register_run('new-q',new_manifest(ledger))
    before=ledger.usage()
    reserve(ledger,'new-q','new-q:ada:0')
    assert ledger.request('new-q:ada:0')['reserve_cost']==138384
    ledger.settle('new-q:ada:0',{'input_tokens':100,'output_tokens':50},600,'{}')
    reserve(ledger,'new-q','new-q:ada:0')
    assert ledger.usage()[0]==before[0]+1
    with pytest.raises(ValueError,match='restart_forbidden'):
        ledger.register_run('another-q',new_manifest(ledger))
    with pytest.raises(ValueError,match='qualification_incomplete'):
        ledger.register_run('full',new_manifest(ledger,p.FULL))


def test_old_qualification_unused_ordinary_and_correction_and_old_interfaces_sealed(successor_ready):
    ledger=activate(successor_ready);before=ledger.usage()
    for run_id,request_id in ((QUAL,QUAL+':ada:4'),(QUAL,QUAL+':ada:3:contract:1'),
                             (RUNS[0],RUNS[0]+':ada:1'),(RUNS[3],RUNS[3]+':ada:1:contract:1')):
        with pytest.raises(ValueError,match='historical_run_sealed'):
            r.request_config(ledger,run_id,request_id)
    assert ledger.usage()==before
    assert r.request_config(ledger,QUAL,QUAL+':ada:3')['max_input_tokens']==100000
    assert r.request_config(ledger,RUNS[3],p.BOUND_PARENT+':contract:1')['max_input_tokens']==21000
    old=r._manifest(ledger,QUAL)
    with pytest.raises(ValueError):ledger.register_run('copy-of-old',old)


def test_same_window_cannot_be_reapplied_or_bootstrap_another_successor(successor_ready):
    ledger,previous,snapshot,bridge,auth=successor_ready
    proposed=r.upgrade_audit_successor_plan(previous,snapshot,bridge)
    ledger.amend_plan(proposed,auth);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError):ledger.amend_plan(proposed,auth)
    with pytest.raises(ValueError,match='predecessor_changed'):
        r.upgrade_audit_successor_plan(ledger.plan,r.snapshot(ledger),bridge)
    assert list(ledger.db.iterdump())==before


@pytest.mark.parametrize('target',['request','run','pricing','old_admission','new_amendment'])
def test_history_changes_reject_before_new_send(successor_ready,target):
    ledger=activate(successor_ready)
    if target=='request':ledger.db.execute("UPDATE requests SET response='changed' WHERE id=?",(QUAL+':ada:3',))
    elif target=='run':ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',('{}',QUAL))
    elif target=='pricing':ledger.db.execute("UPDATE request_pricing SET model_config='{}' WHERE request_id=?",(QUAL+':ada:3',))
    elif target=='old_admission':ledger.db.execute("UPDATE priority_admissions SET body='{}' WHERE kind='interfaces'")
    else:ledger.db.execute("UPDATE plan_amendments SET evidence='{}' WHERE id=3")
    before=ledger.usage()
    with pytest.raises((ValueError,PermissionError)):ledger.register_run('new-q',new_manifest(ledger))
    assert ledger.usage()==before


@pytest.mark.parametrize('change',['approval','binding','snapshot','stale_admission'])
def test_amendment_failure_is_atomic_without_authority_or_actual_bridge(successor_ready,monkeypatch,change):
    ledger,previous,snapshot,bridge,auth=successor_ready
    proposed=r.upgrade_audit_successor_plan(previous,snapshot,bridge)
    if change=='approval':auth={'approved':True}
    elif change=='binding':del ledger._test_audit_bridge
    elif change=='snapshot':ledger.db.execute("UPDATE requests SET response='changed' WHERE id=?",(QUAL+':ada:3',))
    else:ledger.db.execute("INSERT INTO priority_admissions VALUES('qualification','{}')")
    before=list(ledger.db.iterdump())
    with pytest.raises((ValueError,PermissionError)):ledger.amend_plan(proposed,auth)
    assert list(ledger.db.iterdump())==before and ledger.plan==previous


def test_future_reservation_counts_pending_once_and_new_unknown_stops(successor_ready):
    ledger=activate(successor_ready);ledger.register_run('new-q',new_manifest(ledger))
    reserve(ledger,'new-q','new-q:ada:0')
    plan,values,state=r._checked(ledger);future=p.future_reservation(plan,values)
    assert future['protected_requests']==43
    assert state['accounted_micros']+future['protected_micros']==39367468
    ledger.unknown('new-q:ada:0','timeout_unknown')
    with pytest.raises(ValueError,match='unknown'):
        ledger.register_run('full',new_manifest(ledger,p.FULL))


def test_new_qualification_semantic_admission_precedes_full_and_all_owner_slots_shared(successor_ready):
    ledger=activate(successor_ready);ledger.register_run('new-q',new_manifest(ledger))
    for i in range(5):
        rid=f'new-q:ada:{i}';reserve(ledger,'new-q',rid)
        ledger.settle(rid,{'input_tokens':100,'output_tokens':50},600,'{}')
    with pytest.raises(ValueError,match='independent_qualification_required'):
        ledger.register_run('full',new_manifest(ledger,p.FULL))
    admit_qualification_fixture(ledger)
    ledger.register_run('full',new_manifest(ledger,p.FULL))
    assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==58
    ada=owner=0
    for index in range(37):
        is_owner=index in {12,15,18,21};tag='owner' if is_owner else 'ada'
        rid=f'full:{tag}:{owner if is_owner else ada}'
        reserve(ledger,'full',rid,'planning_owner' if is_owner else 'ada')
        ledger.settle(rid,{'input_tokens':100,'output_tokens':50},600,'{}')
        if is_owner:owner+=1
        else:ada+=1
    assert ledger.usage()[0]==447 and owner==4
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):
        r.request_config(ledger,'full','full:ada:33')
    assert p.future_reservation(ledger.plan['priority_policy'],r.records(ledger))['protected_requests']==2
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)


def test_bound_terminal_checkpoint_stops_any_new_request(successor_ready,tmp_path):
    from ada.state.readiness_store import ReadinessStore
    ledger=activate(successor_ready);ledger.register_run('new-q',new_manifest(ledger))
    store=ReadinessStore(tmp_path/'new-qualification');store.run_id='new-q'
    try:
        store.save({'done':True,'stop_reason':'INCOMPLETE_MODEL_nonrepairable_contract_error'})
        r.bind_run_store(ledger,store)
        with pytest.raises(ValueError,match='terminal_run_sealed'):
            r.request_config(ledger,'new-q','new-q:ada:0')
        assert ledger.request('new-q:ada:0') is None
    finally:store.close()


def test_exact_human_approval_and_finite_window_live_constants():
    receipt=r.AUDIT_AUTHORIZATION
    assert receipt['human_confirmation']=='批准方案及审核条件，按门槛连续推进（建议）'
    assert receipt['version']=='priority-audit-text-authorization-v1'
    assert receipt['max_stage_requests']==449 and receipt['max_stage_runs']==58
    assert receipt['max_new_requests']==44 and receipt['max_new_runs']==2
    assert receipt['max_stage_cost_micros']==40000000 and receipt['extra_restarts']==0
    path=Path(r.__file__).resolve().parents[3]/receipt['proposal_path']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==receipt['proposal_sha256']
    review=Path(r.__file__).resolve().parents[3]/receipt['required_review_path']
    assert hashlib.sha256(review.read_bytes()).hexdigest()==receipt['required_review_sha256']
    r._audit_authorized(evidence=copy.deepcopy(receipt))
    with pytest.raises(PermissionError,match='authorization_changed'):
        r._audit_authorized(evidence=dict(receipt,max_new_requests=45))
