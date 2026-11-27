"""Finite-window accounting with synthetic history and explicit semantic stubs."""
import copy
import hashlib
import json
import sys
import types
from pathlib import Path
import pytest
from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as p, priority_delivery_runtime as r
from tests.unit.test_reference_successor_budget import reference_ready, activate as activate_reference, new_manifest as reference_manifest
from tests.unit.test_mapping_successor_budget import mapping_ready
from tests.unit.test_audit_successor_budget import successor_ready
from tests.unit.test_bound_reference_budget import amended
from tests.unit.test_priority_delivery_runtime import seeded, reserve, settle, admit_qualification_fixture

RETIRED=p.STAGING_SUCCESSOR['retired_qualification_run_id']

@pytest.fixture
def staging_ready(reference_ready,monkeypatch):
    ledger=activate_reference(reference_ready)
    ledger.register_run(RETIRED,reference_manifest(ledger))
    for i,(inp,out) in enumerate(((4000,4000),)*4+((7040,4729),)):
        rid=f'{RETIRED}:ada:{i}';reserve(ledger,RETIRED,rid)
        ledger.settle(rid,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    assert ledger.usage()==(416,2240410,1261452,22960460)
    prior=r.snapshot(ledger);old=copy.deepcopy(ledger.plan)
    monkeypatch.setattr(p,'STAGING_SUCCESSOR',dict(p.STAGING_SUCCESSOR,
        prior_plan_sha256=prior['plan_sha256'],prior_ledger_fingerprint=prior['ledger_fingerprint']))
    auth={'version':'test-only-staging-authorization'};monkeypatch.setattr(r,'STAGING_AUTHORIZATION',auth)
    bridge={'current_workflow_freeze':'e'*64,'preserved_manifests':{
        rid:digest(json.loads(body)) for rid,body in ledger.db.execute('SELECT id,manifest FROM runs')
        if json.loads(body).get('budget_window') in p.UNITS}}
    module=types.ModuleType('ada.state.staging_successor_bridge')
    def shape(value):
        if value!=bridge:raise ValueError('test_bridge_changed')
    module.validate_bridge_shape=shape;module.verify_bridge=lambda ledger,value:shape(value)
    monkeypatch.setitem(sys.modules,'ada.state.staging_successor_bridge',module)
    ledger.amend_plan(r.upgrade_staging_successor_plan(old,prior,bridge),auth)
    return ledger


def manifest(ledger,unit=p.QUALIFICATION):
    return dict(reference_manifest(ledger,unit),relation_reasoning='relation-reasoning-v3',priority_workflow_freeze='e'*64)


def test_approved_document_and_no_automatic_extra_runs():
    auth=r.STAGING_AUTHORIZATION;root=Path(r.__file__).resolve().parents[3]
    assert hashlib.sha256((root/auth['proposal_path']).read_bytes()).hexdigest()==auth['proposal_sha256']
    assert (auth['max_stage_cost_micros'],auth['max_stage_requests'],auth['max_stage_runs'])==(41000000,462,61)
    assert (auth['max_new_requests'],auth['max_new_runs'],auth['extra_restarts'],auth['transport_retries'])==(46,2,0,0)


def test_funding_and_history_do_not_reset(staging_ready):
    ledger=staging_ready
    plan,records,state=r._checked(ledger)
    assert len(records)==11 and len(r.active_records(ledger))==7
    assert state['accounted_micros']==22960460
    future=p.future_reservation(plan,records)
    assert future==dict(protected_requests=46,protected_micros=17525664,protected_input_tokens=6500000,protected_output_tokens=565708)
    assert p.check_affordability(state['accounted_micros'],0,future['protected_micros'],plan)==40486124
    with pytest.raises(ValueError,match='unfunded'):
        p.check_affordability(state['accounted_micros'],0,future['protected_micros'])
    assert sum(row['reserve_cost'] for row in r.unknowns(ledger))==303264
    assert ledger.plan['limits']['run']==dict(calls=39,input_tokens=5700000,output_tokens=479622,cost_micros=15236976)
    assert ledger.plan['max_proposals_per_run']==38
    before=list(ledger.db.iterdump())
    with pytest.raises(ValueError,match='historical_run_sealed'):reserve(ledger,RETIRED,RETIRED+':ada:5')
    with pytest.raises(ValueError):ledger.register_run('old-copy',r._manifest(ledger,RETIRED))
    assert before==list(ledger.db.iterdump())


def test_six_accepted_calls_and_two_reviews_required_then_shared_full_slots(staging_ready):
    ledger=staging_ready;ledger.register_run('q',manifest(ledger))
    for i in range(5):reserve(ledger,'q',f'q:ada:{i}');settle(ledger,f'q:ada:{i}')
    with pytest.raises(ValueError,match='qualification_incomplete'):ledger.register_run('f',manifest(ledger,p.FULL))
    assert r.request_config(ledger,'q','q:ada:5')['max_input_tokens']==100000
    reserve(ledger,'q','q:ada:5');settle(ledger,'q:ada:5')
    with pytest.raises(ValueError,match='independent_qualification_required'):ledger.register_run('f',manifest(ledger,p.FULL))
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):reserve(ledger,'q','q:ada:6')
    # Isolated budget test: real semantic acceptance is tested separately.
    admit_qualification_fixture(ledger);ledger.register_run('f',manifest(ledger,p.FULL))
    ada=owner=0
    for i in range(38):
        is_owner=i in {12,15,18,21};tag='owner' if is_owner else 'ada'
        rid=f'f:{tag}:{owner if is_owner else ada}'
        cfg=r.request_config(ledger,'f',rid)
        assert cfg['max_input_tokens']==p.STAGING_SCHEDULES[p.FULL][i]
        reserve(ledger,'f',rid,'planning_owner' if is_owner else 'ada');settle(ledger,rid)
        if is_owner:owner+=1
        else:ada+=1
    assert owner==4 and ledger.usage()[0]==460
    assert p.future_reservation(ledger.plan['priority_policy'],r.records(ledger))['protected_requests']==2
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):reserve(ledger,'f',f'f:ada:{ada}')
    with pytest.raises(ValueError,match='restart_forbidden|stage_run_limit'):ledger.register_run('f2',manifest(ledger,p.FULL))


def test_new_unknown_and_pending_block_without_refund(staging_ready):
    ledger=staging_ready;ledger.register_run('q',manifest(ledger))
    reserve(ledger,'q','q:ada:0')
    with pytest.raises(ValueError,match='pending'):reserve(ledger,'q','q:ada:1')
    ledger.unknown('q:ada:0','timeout_unknown');before=ledger.usage()
    with pytest.raises(ValueError,match='unknown'):reserve(ledger,'q','q:ada:1')
    assert ledger.usage()==before and len(r.unknowns(ledger))==3


def test_unique_correction_uses_existing_host_claim_and_atomic_ledger(staging_ready,tmp_path):
    from ada.adapters.contract_repair import ContractError,RepairTarget
    from ada.state.contract_repair_session import repair_once
    from ada.state.readiness_store import ReadinessStore
    ledger=staging_ready
    store=ReadinessStore(tmp_path/'run-journal');run_id=store.run_id
    try:
        ledger.register_run(run_id,manifest(ledger,p.QUALIFICATION));r.bind_run_store(ledger,store)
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
