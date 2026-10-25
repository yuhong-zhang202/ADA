"""New temporary SQLite only; authorization/hash substitutions exist ONLY in tests.

No real approval receipt or reusable authorization artifact is created. No model
transport is invoked. Positive tests exercise the original atomic StageLedger.
"""
import copy
import json
import socket

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import CloudConfig
from ada.state import priority_delivery_budget as p
from ada.state import priority_delivery_runtime as r
from ada.state.control import Reservation
from ada.state.stage import StageLedger


@pytest.fixture
def seeded(tmp_path,monkeypatch):
    # Denied-path fixtures explicitly revoke the live, narrowly approved window.
    monkeypatch.setattr(r,'AUTHORIZATION',None)
    monkeypatch.setattr(socket.socket,'connect',lambda *a,**k:(_ for _ in ()).throw(AssertionError('network forbidden')))
    limits={'calls':500,'input_tokens':10000000,'output_tokens':3000000,'cost_micros':40000000}
    prior={'version':'offline-history-fixture','max_runs':59,'limits':{s:dict(limits) for s in ('stage','run','requirement')}}
    ledger=StageLedger(tmp_path/'temporary-only',prior)
    for i in range(48):ledger.db.execute('INSERT INTO runs VALUES(?,?)',(f'history-{i}','{}'))
    for i in range(391):
        inp,out,cost=(2075727,1159563,21815982) if i==0 else (0,0,0)
        ledger.db.execute("INSERT INTO requests VALUES(?,?,?,?,?,'SETTLED',?,?,?,?,?,?,?,NULL)",
            (f'old-{i}','history-0','fixture','ada','0'*64,inp,out,cost,inp,out,cost,'{}'))
    for item in p.OLD_UNKNOWNS:
        first=item['reserve_cost']==114768
        ledger.db.execute("INSERT INTO requests VALUES(?,?,?,?,?,'UNKNOWN',?,?,?,NULL,NULL,NULL,NULL,?)",
            (item['id'],'history-1','fixture','ada','0'*64,43008,8202,item['reserve_cost'],item['error']))
    # The known old UNKNOWN token amounts are 86016/16404; no original rows read.
    snap=r.snapshot(ledger)
    monkeypatch.setattr(p,'PRIOR_PLAN_SHA256',snap['plan_sha256'])
    monkeypatch.setattr(p,'PRIOR_LEDGER_FINGERPRINT',snap['ledger_fingerprint'])
    # Budget-unit tests isolate semantic admission; dedicated admission tests use
    # the real verifier unless a test explicitly installs a synthetic packet.
    from ada.state import priority_admission as admission
    original_evidence=admission.evidence
    ledger._test_admission_packets={}
    monkeypatch.setattr(admission,'evidence',lambda current,kind:
        copy.deepcopy(current._test_admission_packets[kind])
        if kind in getattr(current,'_test_admission_packets',{}) else original_evidence(current,kind))
    yield ledger,snap,monkeypatch
    ledger.close()


def activate_fixture(seeded):
    ledger,snap,monkeypatch=seeded
    fake={'url':'test-only:no-human-approval','body_sha256':'f'*64}
    monkeypatch.setattr(r,'AUTHORIZATION',fake)
    plan=r.upgrade_plan(ledger.plan,snap);ledger.amend_plan(plan,fake)
    return ledger


def manifest(ledger,unit):
    result={'budget_window':unit,'plan':copy.deepcopy(ledger.plan),
        'model_config':r.expected_config(p.SCHEDULES[unit][0]),'priority_workflow_freeze':'a'*64}
    if unit==p.FULL:result.update(gate_a_delivery='gate-a-delivery-v1',relation_reasoning='relation-reasoning-v2',
        validation_scope={'deep_clause_ids':['S1','S2']},reference_delivery={'arm':'B'},
        execute_approved_plan=True,independent_acceptance_required=True)
    return result


def reserve(ledger,run_id,rid,role='ada',payload=None):
    cfg=r.request_config(ledger,run_id,rid);cap=p.amount(cfg['max_input_tokens'])
    with ledger.sender_guard():return ledger.reserve(rid,run_id,'fixture',role,digest(payload or {}),Reservation(**cap))


def settle(ledger,rid,error=None):
    ledger.settle(rid,{'input_tokens':100,'output_tokens':50,**({'error':error} if error else {})},600,'{}')


def register_interfaces(ledger):
    for i,unit in enumerate(p.COMPATIBILITY):
        run_id=f'interface-{i}';ledger.register_run(run_id,manifest(ledger,unit))
        who='owner' if unit==p.COMPATIBILITY[-1] else 'ada'
        rid=f'{run_id}:{who}:0';reserve(ledger,run_id,rid,'planning_owner' if who=='owner' else 'ada');settle(ledger,rid)
    ledger._test_admission_packets['interfaces']={'kind':'interfaces','test_only_budget_isolation':True}
    r.record_admission(ledger,'interfaces')


def admit_qualification_fixture(ledger):
    # This is only pure-budget isolation, never qualification evidence.
    ledger._test_admission_packets['qualification']={'kind':'qualification',
        'packet':{'candidate_sha256':'2'*64},'selected_review_sha256':['3'*64,'4'*64],
        'reviews':[{'report_sha256':'3'*64},{'report_sha256':'4'*64}]}
    r.record_admission(ledger,'qualification')


def test_real_authorization_absent_rejects_amend_without_writes(seeded):
    ledger,snap,_=seeded
    assert r.AUTHORIZATION is None
    before=list(ledger.db.iterdump());plan=r.upgrade_plan(ledger.plan,snap)
    with pytest.raises(PermissionError,match='not_authorized'):ledger.amend_plan(plan,{'approved':True})
    assert list(ledger.db.iterdump())==before


def test_live_authorization_binds_exact_approved_proposal_and_finite_window():
    import hashlib
    from pathlib import Path
    receipt=r.AUTHORIZATION
    root=Path(r.__file__).resolve().parents[3]
    assert receipt['human_confirmation']=='确认，请继续'
    assert receipt['proposal_commit']=='361dbae9afd178bb77bd9d6ddb715025450534e2'
    assert hashlib.sha256((root/receipt['proposal_path']).read_bytes()).hexdigest()==receipt['proposal_sha256']
    assert receipt['policy_version']==p.VERSION
    assert receipt['prior_plan_sha256']==p.PRIOR_PLAN_SHA256
    assert receipt['prior_ledger_fingerprint']==p.PRIOR_LEDGER_FINGERPRINT
    assert (receipt['max_stage_cost_micros'],receipt['max_stage_requests'],receipt['max_stage_runs'])==(40000000,444,57)
    assert (receipt['max_new_requests'],receipt['max_new_runs'],receipt['extra_restarts'])==(51,9,0)
    r._authorized(evidence=copy.deepcopy(receipt))
    changed=dict(receipt,max_stage_requests=445)
    with pytest.raises(PermissionError,match='authorization_changed'):
        r._authorized(evidence=changed)


def test_fresh_v30_cannot_reset_original_history(tmp_path):
    with pytest.raises(ValueError,match='original_stage_history'):
        StageLedger(tmp_path,{'version':p.VERSION})


def test_positive_sqlite_reservation_config_and_idempotent_replay(seeded):
    ledger=activate_fixture(seeded);unit=p.COMPATIBILITY[0]
    ledger.register_run('interface',manifest(ledger,unit))
    config=r.request_config(ledger,'interface','interface:ada:0')
    assert config['max_input_tokens']==20000 and config['version']==p.VERSION
    CloudConfig(**dict(config,provider_parameters=tuple(tuple(x) for x in config['provider_parameters'])))
    ledger.validate_model('interface',config,'interface:ada:0')
    assert reserve(ledger,'interface','interface:ada:0') is None
    assert ledger.request('interface:ada:0')['status']=='PENDING'
    settle(ledger,'interface:ada:0');usage=ledger.usage()
    assert reserve(ledger,'interface','interface:ada:0')['status']=='SETTLED'
    assert ledger.usage()==usage and usage[0]==394
    assert ledger.db.execute('SELECT count(*) FROM request_pricing').fetchone()[0]==1
    with pytest.raises(ValueError,match='restart_forbidden'):
        ledger.register_run('again',manifest(ledger,unit))


def test_default_disabled_on_prepared_v30_register_and_reserve(seeded):
    ledger=activate_fixture(seeded);ledger.register_run('interface',manifest(ledger,p.COMPATIBILITY[0]))
    seeded[2].setattr(r,'AUTHORIZATION',None)
    before=ledger.usage()
    with pytest.raises(PermissionError,match='not_authorized'):reserve(ledger,'interface','interface:ada:0')
    with pytest.raises(PermissionError,match='not_authorized'):
        ledger.register_run('second',manifest(ledger,p.COMPATIBILITY[1]))
    assert ledger.usage()==before


def test_prerequisites_and_funding_protect_entire_remaining_route(seeded):
    ledger=activate_fixture(seeded)
    with pytest.raises(ValueError,match='interfaces_incomplete'):
        ledger.register_run('q',manifest(ledger,p.QUALIFICATION))
    register_interfaces(ledger);ledger.register_run('q',manifest(ledger,p.QUALIFICATION))
    for index,cap in enumerate(p.SCHEDULES[p.QUALIFICATION]):
        rid=f'q:ada:{index}'
        assert r.request_config(ledger,'q',rid)['max_input_tokens']==cap
        _,decision=r.preview_pricing(ledger,'q',manifest(ledger,p.QUALIFICATION),rid,'ada',Reservation(**p.amount(cap)))
        assert decision['can_send'] is False and decision['protected_micros']>14000000
        reserve(ledger,'q',rid);settle(ledger,rid)
    with pytest.raises(ValueError,match='independent_qualification_required'):
        ledger.register_run('full',manifest(ledger,p.FULL))
    admit_qualification_fixture(ledger)
    ledger.register_run('full',manifest(ledger,p.FULL))
    assert r.request_config(ledger,'full','full:ada:0')['max_input_tokens']==20000


def test_new_unknown_or_untracked_request_blocks_future_send(seeded):
    ledger=activate_fixture(seeded);ledger.register_run('interface',manifest(ledger,p.COMPATIBILITY[0]))
    reserve(ledger,'interface','interface:ada:0');ledger.unknown('interface:ada:0','timeout_unknown')
    with pytest.raises(ValueError,match='unknown'):
        ledger.register_run('second',manifest(ledger,p.COMPATIBILITY[1]))


def test_role_position_and_wrong_reservation_cannot_borrow_other_slot(seeded):
    ledger=activate_fixture(seeded);ledger.register_run('interface',manifest(ledger,p.COMPATIBILITY[0]))
    with pytest.raises(ValueError,match='out_of_order'):r.request_config(ledger,'interface','interface:ada:1')
    with pytest.raises(ValueError,match='role_changed'):reserve(ledger,'interface','interface:ada:0','planning_owner')
    with ledger.sender_guard(),pytest.raises(ValueError,match='reservation_mismatch'):
        ledger.reserve('interface:ada:0','interface','fixture','ada',digest({}),Reservation(**p.amount(160000)))
    assert ledger.usage()[0]==393


def test_unique_correction_uses_existing_host_claim_and_atomic_ledger(seeded,tmp_path):
    from ada.adapters.contract_repair import ContractError,RepairTarget
    from ada.state.contract_repair_session import repair_once
    from ada.state.readiness_store import ReadinessStore
    ledger=activate_fixture(seeded);register_interfaces(ledger)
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
            assert r.request_config(ledger,run_id,request_id)['max_input_tokens']==190000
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
        assert ledger.request(parent+':contract:1')['reserve_cost']==478384
        before=ledger.usage();repair_once(**args,allow_send=False)
        assert sends==[parent+':contract:1'] and ledger.usage()==before
        reserve(ledger,run_id,run_id+':ada:1');settle(ledger,run_id+':ada:1')
        assert r.request_config(ledger,run_id,run_id+':ada:2')['max_input_tokens']==120000
        # A second correction has no independent program claim or run reset.
        with pytest.raises(ValueError,match='correction_registry_required'):
            r.request_config(ledger,run_id,run_id+':ada:1:contract:1')
    finally:store.close()


def test_full_shared_pool_owner_limit_and_all_future_funding(seeded):
    ledger=activate_fixture(seeded);register_interfaces(ledger)
    ledger.register_run('q',manifest(ledger,p.QUALIFICATION))
    for index in range(5):reserve(ledger,'q',f'q:ada:{index}');settle(ledger,f'q:ada:{index}')
    admit_qualification_fixture(ledger)
    ledger.register_run('full',manifest(ledger,p.FULL))
    ada=0;owner=0
    for shared in range(37):
        owner_turn=shared in {12,15,18,21}
        role='planning_owner' if owner_turn else 'ada';tag='owner' if owner_turn else 'ada'
        rid=f'full:{tag}:{owner if owner_turn else ada}'
        cfg=r.request_config(ledger,'full',rid)
        assert cfg['max_input_tokens']==p.SCHEDULES[p.FULL][shared]
        reserve(ledger,'full',rid,role);settle(ledger,rid)
        if owner_turn:owner+=1
        else:ada+=1
        if owner==4:
            with pytest.raises(ValueError):r.request_config(ledger,'full','full:owner:4')
    assert ledger.usage()[0]==442 and owner==4 and ada==33
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):r.request_config(ledger,'full','full:ada:33')
    state=r._checked(ledger)[2]
    assert p.future_reservation(ledger.plan['priority_policy'],r.records(ledger))['protected_micros']==2*478384
    assert state['accounted_micros']==22119246+49*600


def test_changed_pricing_cannot_be_replayed(seeded):
    ledger=activate_fixture(seeded);ledger.register_run('interface',manifest(ledger,p.COMPATIBILITY[0]))
    reserve(ledger,'interface','interface:ada:0');settle(ledger,'interface:ada:0')
    ledger.db.execute('UPDATE request_pricing SET model_config=?',(json.dumps(r.expected_config(160000)),))
    with pytest.raises(ValueError,match='pricing_missing_or_changed'):
        ledger.validate_model('interface',r.expected_config(160000),'interface:ada:0')


@pytest.mark.parametrize('field,value',[
    ('model_id','changed-model'),('max_input_tokens',1),('max_output_tokens',1),
    ('input_price_micros_per_million',1),('output_price_micros_per_million',1),
    ('version','changed-version'),('max_input_bytes',1)])
def test_settled_pricing_tamper_blocks_later_registration_and_reservation(seeded,field,value):
    ledger=activate_fixture(seeded)
    ledger.register_run('first',manifest(ledger,p.COMPATIBILITY[0]))
    reserve(ledger,'first','first:ada:0');settle(ledger,'first:ada:0')
    ledger.register_run('second',manifest(ledger,p.COMPATIBILITY[1]))
    config=r.expected_config(20000);config[field]=value
    ledger.db.execute('UPDATE request_pricing SET model_config=? WHERE request_id=?',
        (json.dumps(config),'first:ada:0'))
    before=ledger.usage()
    with pytest.raises(ValueError,match='pricing_missing_or_changed'):
        ledger.register_run('third',manifest(ledger,p.COMPATIBILITY[2]))
    with pytest.raises(ValueError,match='pricing_missing_or_changed'):
        reserve(ledger,'second','second:ada:0')
    assert ledger.usage()==before and ledger.request('second:ada:0') is None


def test_cloud_config_v30_limits_are_bounded():
    from dataclasses import replace
    config=r.expected_config(190000)
    config['provider_parameters']=tuple(tuple(x) for x in config['provider_parameters'])
    value=CloudConfig(**config)
    assert value.max_input_bytes==262144 and value.timeout_seconds==360
    for change in ({'max_input_bytes':262145},{'timeout_seconds':361}):
        with pytest.raises(ValueError,match='invalid_cloud_config'):replace(value,**change)


@pytest.mark.parametrize('field,value',[('response','tampered-history'),('error','tampered-history-error')])
def test_historical_equal_cost_content_change_blocks_registration_and_reserve(seeded,field,value):
    ledger=activate_fixture(seeded)
    ledger.register_run('first',manifest(ledger,p.COMPATIBILITY[0]))
    before=ledger.usage()
    ledger.db.execute('UPDATE requests SET '+field+'=? WHERE id=?',(value,'old-0'))
    assert ledger.usage()==before
    with pytest.raises(ValueError,match='histor'):
        ledger.register_run('second',manifest(ledger,p.COMPATIBILITY[1]))
    with pytest.raises(ValueError,match='histor'):
        reserve(ledger,'first','first:ada:0')
    assert ledger.request('first:ada:0') is None


@pytest.mark.parametrize('variant',['terminal_invalid_content','missing_outcome','missing_validation_event','changed_outcome','terminal_after_valid'])
def test_settled_correction_without_host_success_blocks_next_request(seeded,tmp_path,variant):
    from ada.adapters.contract_repair import ContractError,ContractRepairError,RepairTarget
    from ada.state.contract_repair_session import repair_once,OUTCOME_KEY
    from ada.state.readiness_store import ReadinessStore
    ledger=activate_fixture(seeded);register_interfaces(ledger)
    store=ReadinessStore(tmp_path/'repair-journal');run_id=store.run_id
    try:
        ledger.register_run(run_id,manifest(ledger,p.QUALIFICATION));r.bind_run_store(ledger,store)
        store.save({'phase':'relation_plan','model_calls':0,'requirements':[]})
        parent=run_id+':ada:0'
        payload={'model':'offline-fixed','messages':[{'role':'user','content':'neutral'}],
            'response_format':{'type':'json_schema','json_schema':{'schema':{'type':'object'}}}}
        raw=json.dumps({'reason':'neutral','parameters':{'reference':'BAD','definition':'Keep this text'}})
        reserve(ledger,run_id,parent,payload=payload)
        ledger.settle(parent,{'input_tokens':100,'output_tokens':50},600,raw)
        error=ContractError(('parameters','reference'),'public_reference','Select public reference.',
            'reference',RepairTarget(('parameters','reference'),'reference',('PUBLIC-A',)))
        def send(*,request_id,payload):
            reserve(ledger,run_id,request_id,payload=payload)
            fixed=json.loads(raw);fixed['parameters']['reference']='PUBLIC-A'
            if variant=='terminal_invalid_content':fixed['parameters']['definition']='Changed frozen text'
            ledger.settle(request_id,{'input_tokens':100,'output_tokens':50},600,json.dumps(fixed))
        args=dict(store=store,ledger=ledger,parent_request_id=parent,
            envelope={'role':'ada','state':{'phase':'relation_plan'},'specification':{'version':'neutral'}},
            errors=[error],original_payload=payload,send_repair=send,full_validate=lambda value:[],live_check=lambda e:None)
        if variant=='terminal_invalid_content':
            with pytest.raises(ContractRepairError,match='replacement_changed_frozen_content'):
                repair_once(**args,allow_send=True)
        else:
            repair_once(**args,allow_send=True)
            state=store.load()
            if variant=='missing_outcome':state.pop(OUTCOME_KEY)
            elif variant=='changed_outcome':state[OUTCOME_KEY]['repair_raw_sha256']='0'*64
            elif variant=='missing_validation_event':
                store.connection.execute("DELETE FROM events WHERE kind='contract_repair_validated'")
                store.connection.commit()
            elif variant=='terminal_after_valid':
                store.append(type('Identity',(),{'id':'test','version':'test'})(),
                    'contract_repair_stopped',{'terminal':True,'repair_request_id':parent+':contract:1'})
            store.save(state)
        child=ledger.request(parent+':contract:1')
        assert child['status']=='SETTLED' and child['error'] is None
        before=ledger.usage()
        # Existing requests remain readable for host validation; this never sends.
        assert r.request_config(ledger,run_id,parent)['max_input_tokens']==20000
        assert r.request_config(ledger,run_id,parent+':contract:1')['max_input_tokens']==190000
        with pytest.raises(ValueError,match='priority_.*(repair|correction)'):
            reserve(ledger,run_id,run_id+':ada:1')
        assert ledger.usage()==before and ledger.request(run_id+':ada:1') is None
    finally:store.close()


def test_history_seal_survives_process_reopen_and_preserves_original_rows(seeded):
    ledger=activate_fixture(seeded);ledger.register_run('first',manifest(ledger,p.COMPATIBILITY[0]))
    directory=ledger.directory;plan=copy.deepcopy(ledger.plan)
    ledger.close();reopened=StageLedger(directory,plan)
    try:
        assert r.verify_history(reopened)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
        reopened.db.execute('UPDATE runs SET manifest=? WHERE id=?',('{"changed":"same counts"}','history-0'))
        with pytest.raises(ValueError,match='historical_content_changed'):
            reserve(reopened,'first','first:ada:0')
        assert reopened.request('first:ada:0') is None
    finally:reopened.close()
