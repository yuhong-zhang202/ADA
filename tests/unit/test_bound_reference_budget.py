"""Temporary synthetic ledgers only; never touches paid stage files or transport."""
import copy
import hashlib
import json
import sys
import types

import pytest

from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as p
from ada.state import priority_delivery_runtime as r
from ada.state.control import Reservation
from tests.unit.test_priority_delivery_budget import snapshot
from tests.unit.test_priority_delivery_runtime import seeded, activate_fixture, manifest, reserve

RUNS=('ab74755ff03b489b9892dacedc65c285','27e3e814458145a5aa93fd5dcec80e72',
      '51389c611b6244f39ce078c9cea14c78','6eaffff9b21d425383657d065fa81797')
USAGE=((1304,3288),(1480,3239),(1497,2503),(1945,2650))


def bounded_plan():
    plan=p.proposal(snapshot());plan['bound_reference_recovery']=copy.deepcopy(p.BOUND_RECOVERY)
    return plan


def paid_four():
    values=[]
    for unit,run_id,(inp,out) in zip(p.COMPATIBILITY,RUNS,USAGE):
        values.append({'unit':unit,'run_id':run_id,'requests':[{
            'id':run_id+':ada:0','kind':'ordinary','role':'ada','reservation':p.amount(20000),
            'status':'SETTLED','actual_input':inp,'actual_output':out,'actual_cost':inp*2+out*8,
            'error':'host_contract_rejected' if unit==p.COMPATIBILITY[3] else None,
            'repair_eligible':unit==p.COMPATIBILITY[3]}]})
    return values


def add_child(values,*,error=None,pending=False):
    values=copy.deepcopy(values)
    values[3]['requests'].append({'id':p.BOUND_PARENT+':contract:1','kind':'correction','role':'ada',
        'reservation':p.amount(21000),'status':'PENDING' if pending else 'SETTLED',
        'actual_input':None if pending else 50,'actual_output':None if pending else 10,
        'actual_cost':None if pending else 180,'error':error,'target_request_id':p.BOUND_PARENT,
        'correction_receipt_sha256':'c'*64})
    return values


def test_whole_remaining_route_budget_and_unchanged_total_token_limits():
    plan=bounded_plan();values=paid_four();state=p.validate_sequence(plan,values)
    future=p.future_reservation(plan,values)
    assert state['accounted_micros']==22225138
    assert future=={'protected_micros':17444432,'protected_requests':48,
                    'protected_input_tokens':6361000,'protected_output_tokens':590304}
    assert state['accounted_micros']+future['protected_micros']==39669570
    assert state['input_tokens']+future['protected_input_tokens']==8528969<=plan['max_stage_input_tokens']
    assert state['output_tokens']+future['protected_output_tokens']==1777951<=plan['max_stage_output_tokens']
    result=p.assess_admission(plan,values,unit=p.COMPATIBILITY[3],run_id=RUNS[3],
        request_id=p.BOUND_PARENT+':contract:1',kind='correction',target_request_id=p.BOUND_PARENT,
        correction_receipt_sha256='c'*64)
    assert result['can_send'] is False
    assert result['projected_cumulative_micros']==39669570 and result['protected_requests']==47
    assert result['request_reservation']==p.amount(21000)


def test_old_unapproved_policy_does_not_grant_bound_child():
    with pytest.raises(ValueError,match='correction_not_available'):
        p.request_caps(p.COMPATIBILITY[3],1,kind='correction',plan=p.proposal(snapshot()))
    with pytest.raises(ValueError,match='correction_not_available'):
        p.validate_sequence(p.proposal(snapshot()),add_child(paid_four()))


@pytest.mark.parametrize('unit',p.COMPATIBILITY[:3]+p.COMPATIBILITY[4:])
def test_only_repair_interface_can_have_a_child(unit):
    with pytest.raises(ValueError,match='correction|role'):
        p.request_caps(unit,1,kind='correction',plan=bounded_plan())


def test_frozen_parent_and_business_correction_caps_stay_unchanged():
    plan=bounded_plan()
    assert p.request_caps(p.COMPATIBILITY[3],0,plan=plan)==p.amount(20000)
    for unit in (p.QUALIFICATION,p.FULL):
        assert p.request_caps(unit,1,kind='correction',plan=plan)==p.amount(190000)
    old=r.expected_config(20000);new=r.expected_config(21000)
    assert dict(new,max_input_tokens=20000)==old


@pytest.mark.parametrize('change',['parent','child','reservation','second_child','owner'])
def test_no_other_parent_child_or_borrowed_capacity(change):
    values=add_child(paid_four());child=values[3]['requests'][-1]
    if change=='parent':child['target_request_id']=RUNS[0]+':ada:0'
    elif change=='child':child['id']=RUNS[3]+':ada:1:contract:1'
    elif change=='reservation':child['reservation']=p.amount(190000)
    elif change=='second_child':values[3]['requests'].append(dict(child,id=child['id']+'x'))
    elif change=='owner':child['role']='owner'
    with pytest.raises(ValueError):p.validate_sequence(bounded_plan(),values)


@pytest.mark.parametrize('mode',['missing','failed','pending'])
def test_later_route_blocked_until_unique_child_validated(mode):
    values=paid_four() if mode=='missing' else add_child(paid_four(),
        error='host_correction_not_validated' if mode=='failed' else None,pending=mode=='pending')
    with pytest.raises(ValueError,match='bound_correction_required'):
        p.assess_admission(bounded_plan(),values,unit=p.COMPATIBILITY[4],
            run_id='remaining',request_id='remaining:ada:0')


def test_settled_child_protects_remaining_three_interfaces_and_business_corrections():
    values=add_child(paid_four());future=p.future_reservation(bounded_plan(),values)
    assert future['protected_requests']==47
    assert future['protected_micros']==17444432-140384
    result=p.assess_admission(bounded_plan(),values,unit=p.COMPATIBILITY[4],
        run_id='remaining',request_id='remaining:ada:0')
    assert result['protected_requests']==46
    with pytest.raises(ValueError,match='interfaces_incomplete'):
        p.assess_admission(bounded_plan(),values,unit=p.QUALIFICATION,run_id='q',request_id='q:ada:0')


def test_tampering_subpolicy_is_rejected():
    plan=bounded_plan();plan['bound_reference_recovery']['correction_input_cap']=190000
    with pytest.raises(ValueError,match='changed_or_unapproved'):p.validate_sequence(plan,paid_four())


@pytest.fixture
def amended(seeded,monkeypatch):
    ledger=activate_fixture(seeded)
    payload={'model':'offline-fixed','messages':[{'role':'user','content':'neutral'}],
             'response_format':{'type':'json_schema','json_schema':{'schema':{'type':'object'}}}}
    raw=json.dumps({'reason':'neutral','parameters':{'reference':'BAD','definition':'Keep all business text'}})
    old_manifests={}
    for unit,run_id,(inp,out) in zip(p.COMPATIBILITY,RUNS,USAGE):
        saved=manifest(ledger,unit);ledger.register_run(run_id,saved);old_manifests[run_id]=digest(saved)
        reserve(ledger,run_id,run_id+':ada:0',payload=payload)
        ledger.settle(run_id+':ada:0',{'input_tokens':inp,'output_tokens':out},inp*2+out*8,raw)
    snap=r.snapshot(ledger);before=copy.deepcopy(ledger.plan)
    recovery=dict(p.BOUND_RECOVERY,prior_plan_sha256=snap['plan_sha256'],
        prior_ledger_fingerprint=snap['ledger_fingerprint'],
        parent_response_sha256=hashlib.sha256(raw.encode()).hexdigest())
    monkeypatch.setattr(p,'BOUND_RECOVERY',recovery)
    auth={'version':'test-only-bound-authorization','fixture':True}
    monkeypatch.setattr(r,'BOUND_AUTHORIZATION',auth)
    # Budget tests isolate the bridge verifier; root integration tests exercise
    # its real source/request/event validation. No reusable receipt is written.
    bridge={'current_workflow_freeze':'b'*64,'preserved_manifests':old_manifests,'test_only':True}
    module=types.ModuleType('ada.state.bound_reference_bridge')
    def shape(value):
        if value!=bridge:raise ValueError('fixture_bridge_changed')
    module.validate_bridge_shape=shape
    module.verify_bridge=lambda current,value:shape(value)
    monkeypatch.setitem(sys.modules,'ada.state.bound_reference_bridge',module)
    proposed=r.upgrade_bound_recovery_plan(before,snap,bridge)
    ledger.amend_plan(proposed,auth)
    yield ledger,payload,raw,before,snap,bridge


def test_amendment_preserves_old_393_plus_four_rows_and_pricing(amended):
    ledger,_,_,before,snap,_=amended
    assert ledger.usage()==(397,2167969,1187647,22225138)
    assert ledger.plan['limits']['stage']==dict(before['limits']['stage'],calls=445)
    assert ledger.plan['max_runs']==57 and ledger.plan['priority_authorization']==before['priority_authorization']
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
    assert r.records(ledger)[3]['requests'][0]['error']=='host_contract_rejected'
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==2
    assert r.expected_config(20000)==json.loads(ledger.db.execute('SELECT model_config FROM request_pricing WHERE request_id=?',
        (p.BOUND_PARENT,)).fetchone()[0])
    assert ledger.plan['bound_reference_recovery']['baseline']==snap


@pytest.mark.parametrize('target',['original','fourth','manifest','price','amendment'])
def test_preserved_history_tamper_fails_before_send(amended,target):
    ledger,*_=amended
    if target=='original':ledger.db.execute("UPDATE requests SET response='changed' WHERE id='old-0'")
    elif target=='fourth':ledger.db.execute('UPDATE requests SET response=? WHERE id=?',('changed',p.BOUND_PARENT))
    elif target=='manifest':ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',('{}',RUNS[0]))
    elif target=='price':ledger.db.execute('UPDATE request_pricing SET model_config=? WHERE request_id=?',('{}',p.BOUND_PARENT))
    else:ledger.db.execute("UPDATE plan_amendments SET evidence='{}' WHERE id=2")
    with pytest.raises((ValueError,PermissionError)):r.verify_history(ledger)


def test_amended_route_still_checks_exact_approval_and_cannot_reopen(amended,monkeypatch):
    ledger,_,_,before,snap,bridge=amended
    with pytest.raises(ValueError,match='predecessor_changed'):
        r.upgrade_bound_recovery_plan(ledger.plan,snap,bridge)
    monkeypatch.setattr(r,'BOUND_AUTHORIZATION',None)
    with pytest.raises(PermissionError,match='not_authorized'):
        ledger.register_run('unrun',dict(manifest(ledger,p.COMPATIBILITY[4]),priority_workflow_freeze='b'*64))


def test_same_run_one_shot_child_config_and_replay_through_existing_coordinator(amended,tmp_path):
    from ada.adapters.contract_repair import ContractError,RepairTarget
    from ada.state.contract_repair_session import repair_once
    from ada.state.readiness_store import ReadinessStore
    ledger,payload,raw,_,_,_=amended
    store=ReadinessStore(tmp_path/'synthetic-journal');store.run_id=RUNS[3]
    store.save({'phase':'relation_repair','requirements':[],'fixture':'neutral-software-state'})
    r.bind_run_store(ledger,store);parent_before=ledger.request(p.BOUND_PARENT);sends=[]
    error=ContractError(('parameters','reference'),'unknown_ref','Choose an allowed reference.',
        'reference',RepairTarget(('parameters','reference'),'reference',('PUBLIC-A',)))
    def send(*,request_id,payload):
        sends.append(request_id)
        assert r.request_config(ledger,RUNS[3],request_id)==r.expected_config(21000)
        reserve(ledger,RUNS[3],request_id,payload=payload)
        fixed=json.loads(raw);fixed['parameters']['reference']='PUBLIC-A'
        ledger.settle(request_id,{'input_tokens':50,'output_tokens':10},180,json.dumps(fixed))
    args=dict(store=store,ledger=ledger,parent_request_id=p.BOUND_PARENT,
        envelope={'role':'ada','state':{'phase':'relation_repair'}},errors=[error],
        original_payload=payload,send_repair=send,full_validate=lambda value:[],live_check=lambda env:None)
    try:
        result,_=repair_once(**args,allow_send=True)
        assert result['parameters']['reference']=='PUBLIC-A'
        assert ledger.request(p.BOUND_PARENT)==parent_before
        child=ledger.request(p.BOUND_PARENT+':contract:1')
        assert (child['reserve_input'],child['reserve_cost'])==(21000,140384)
        assert r.records(ledger)[3]['requests'][-1]['error'] is None
        before=ledger.usage();repair_once(**args,allow_send=False)
        assert sends==[p.BOUND_PARENT+':contract:1'] and ledger.usage()==before
        saved=manifest(ledger,p.COMPATIBILITY[4]);saved['priority_workflow_freeze']='b'*64
        ledger.register_run('remaining',saved)
        assert r.request_config(ledger,'remaining','remaining:ada:0')['max_input_tokens']==20000
        with pytest.raises(ValueError):r.request_config(ledger,RUNS[3],p.BOUND_PARENT+':contract:2')
    finally:store.close()


def test_live_bound_receipt_binds_the_exact_approved_proposal():
    from pathlib import Path
    receipt=r.BOUND_AUTHORIZATION
    assert receipt['human_confirmation']=='确认批准'
    assert receipt['version']=='priority-bound-reference-authorization-v1'
    assert receipt['max_stage_requests']==445 and receipt['max_stage_runs']==57
    assert receipt['max_new_requests']==48 and receipt['max_new_runs']==5
    assert receipt['max_stage_cost_micros']==40000000 and receipt['extra_restarts']==0
    path=Path(r.__file__).resolve().parents[3]/receipt['proposal_path']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==receipt['proposal_sha256']
    r._bound_authorized(evidence=copy.deepcopy(receipt))
    with pytest.raises(PermissionError,match='authorization_changed'):
        r._bound_authorized(evidence=dict(receipt,max_new_requests=49))


def test_no_claim_cannot_request_child_or_extra_ordinary_parent(amended):
    ledger,*_=amended
    with pytest.raises(ValueError,match='correction_registry_required'):
        r.request_config(ledger,RUNS[3],p.BOUND_PARENT+':contract:1')
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):
        r.request_config(ledger,RUNS[3],RUNS[3]+':ada:1')
    with pytest.raises(ValueError,match='bound_correction_required'):
        ledger.register_run('remaining',dict(manifest(ledger,p.COMPATIBILITY[4]),priority_workflow_freeze='b'*64))


@pytest.mark.parametrize('field,value',[('occupied_micros',0),('requests',393),('runs',48),
    ('input_tokens',1),('output_tokens',1),('ledger_fingerprint','0'*64),('plan_sha256','0'*64)])
def test_current_snapshot_cannot_reset_newly_paid_history(amended,field,value):
    _,_,_,previous,snap,bridge=amended
    changed=dict(snap);changed[field]=value
    with pytest.raises(ValueError,match='baseline_changed'):
        r.upgrade_bound_recovery_plan(previous,changed,bridge)


def test_pending_child_reserved_once_without_losing_protected_route():
    values=add_child(paid_four(),pending=True);plan=bounded_plan()
    state=p.validate_sequence(plan,values);future=p.future_reservation(plan,values)
    assert state['accounted_micros']==22225138+140384
    assert future['protected_requests']==47
    assert state['accounted_micros']+future['protected_micros']==39669570
    values[3]['requests'][-1]['status']='UNKNOWN'
    with pytest.raises(ValueError,match='unknown'):p.validate_sequence(plan,values)


def test_full_remaining_route_shortfall_blocks_before_any_send(monkeypatch):
    plan=bounded_plan();values=paid_four()
    # An expensive valid settlement cannot be ignored to squeeze the next call.
    for record in values[:3]:
        record['requests'][0].update(actual_input=20000,actual_output=12298,actual_cost=138384)
    with pytest.raises(ValueError,match='complete_future_route_unfunded'):
        p.assess_admission(plan,values,unit=p.COMPATIBILITY[3],run_id=RUNS[3],
            request_id=p.BOUND_PARENT+':contract:1',kind='correction',target_request_id=p.BOUND_PARENT,
            correction_receipt_sha256='c'*64)
