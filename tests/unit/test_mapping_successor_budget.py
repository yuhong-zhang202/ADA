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
from tests.unit.test_audit_successor_budget import (
    successor_ready, activate as activate_audit, new_manifest as audit_manifest,
)
from tests.unit.test_bound_reference_budget import amended, RUNS
from tests.unit.test_priority_delivery_runtime import (
    seeded, manifest, reserve, admit_qualification_fixture,
)

RETIRED=p.MAPPING_SUCCESSOR['retired_qualification_run_id']


@pytest.fixture
def mapping_ready(successor_ready,monkeypatch):
    ledger=activate_audit(successor_ready)
    ledger.register_run(RETIRED,audit_manifest(ledger))
    for index,(inp,out) in enumerate(((3000,5000),(4006,5839))):
        rid=f'{RETIRED}:ada:{index}';reserve(ledger,RETIRED,rid)
        ledger.settle(rid,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    prior=r.snapshot(ledger);previous=copy.deepcopy(ledger.plan)
    assert ledger.usage()==(407,2200092,1223886,22579296)
    monkeypatch.setattr(p,'MAPPING_SUCCESSOR',dict(p.MAPPING_SUCCESSOR,
        prior_plan_sha256=prior['plan_sha256'],prior_ledger_fingerprint=prior['ledger_fingerprint']))
    auth={'version':'test-only-mapping-authorization','fixture':True}
    monkeypatch.setattr(r,'MAPPING_AUTHORIZATION',auth)
    preserved={rid:digest(json.loads(body)) for rid,body in ledger.db.execute('SELECT id,manifest FROM runs')
               if json.loads(body).get('budget_window') in p.UNITS}
    bridge={'version':'test-only-mapping-bridge','mapping_policy':'mapping-groups-v1',
            'audit_policy':'action-audit-v2','current_workflow_freeze':'f'*64,
            'preserved_manifests':preserved}
    module=types.ModuleType('ada.state.mapping_successor_bridge')
    def shape(value):
        if value!=bridge:raise ValueError('test_mapping_bridge_changed')
    def verify(current,value):
        shape(value)
        if getattr(current,'_test_mapping_bridge',None)!=value:
            raise ValueError('test_mapping_host_binding_required')
    module.validate_bridge_shape=shape;module.verify_bridge=verify
    monkeypatch.setitem(sys.modules,'ada.state.mapping_successor_bridge',module)
    ledger._test_mapping_bridge=copy.deepcopy(bridge)
    return ledger,previous,prior,bridge,auth


def activate(ready):
    ledger,previous,prior,bridge,auth=ready
    ledger.amend_plan(r.upgrade_mapping_successor_plan(previous,prior,bridge),auth)
    return ledger


def new_manifest(ledger,unit=p.QUALIFICATION):
    return dict(manifest(ledger,unit),priority_workflow_freeze='f'*64,
                audit_policy='action-audit-v2',mapping_policy='mapping-groups-v1')


def test_live_authorization_binds_approved_document_and_exact_finite_limits():
    auth=r.MAPPING_AUTHORIZATION
    root=Path(r.__file__).resolve().parents[3]
    assert hashlib.sha256((root/auth['proposal_path']).read_bytes()).hexdigest()==auth['proposal_sha256']
    assert auth['proposal_commit']=='2171dcd3bc5cc6e1922cdb48207bb8f909ff84d5'
    assert auth['human_confirmation']=='批准有限窗口，按门槛连续推进（建议）'
    assert (auth['max_stage_cost_micros'],auth['max_stage_requests'],auth['max_stage_runs'])==(40000000,451,59)
    assert (auth['max_new_requests'],auth['max_new_runs'],auth['extra_restarts'],auth['transport_retries'])==(44,2,0,0)
    r._mapping_authorized(evidence=copy.deepcopy(auth))
    with pytest.raises(PermissionError):r._mapping_authorized(evidence=dict(auth,max_stage_requests=452))


def test_amendment_preserves_all_history_and_protects_only_new_complete_route(mapping_ready):
    ledger,previous,prior,bridge,_=mapping_ready
    old_requests=list(ledger.db.execute('SELECT * FROM requests ORDER BY rowid'))
    old_runs=list(ledger.db.execute('SELECT * FROM runs ORDER BY rowid'))
    old_unknowns=r.unknowns(ledger)
    activate(mapping_ready)
    assert list(ledger.db.execute('SELECT * FROM requests ORDER BY rowid'))==old_requests
    assert list(ledger.db.execute('SELECT * FROM runs ORDER BY rowid'))==old_runs
    assert r.unknowns(ledger)==old_unknowns and sum(x['reserve_cost'] for x in old_unknowns)==303264
    assert ledger.usage()==(407,2200092,1223886,22579296)
    assert ledger.plan['limits']['stage']==dict(previous['limits']['stage'],calls=451)
    assert ledger.plan['max_runs']==59
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==4
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
    plan,records,state=r._checked(ledger)
    assert len(records)==9 and len(r.active_records(ledger))==7
    retired={row['unit']:row for row in records if row['unit'] not in p.UNITS}
    assert set(retired)=={p.RETIRED_QUALIFICATION,p.MAPPING_RETIRED_QUALIFICATION}
    assert len(retired[p.RETIRED_QUALIFICATION]['requests'])==4
    assert len(retired[p.MAPPING_RETIRED_QUALIFICATION]['requests'])==2
    assert all(row['requests'][-1]['repair_eligible'] is False for row in retired.values())
    assert r.retired_run_ids(ledger)==frozenset(bridge['preserved_manifests'])
    future=p.future_reservation(plan,records)
    assert future=={'protected_requests':44,'protected_micros':16888896,
                    'protected_input_tokens':6280000,'protected_output_tokens':541112}
    assert state['accounted_micros']+future['protected_micros']==39468192
    assert state['input_tokens']+future['protected_input_tokens']==8480092<=plan['max_stage_input_tokens']
    assert state['output_tokens']+future['protected_output_tokens']==1764998<=plan['max_stage_output_tokens']


@pytest.mark.parametrize('change',[
    {'mapping_policy':None},{'mapping_policy':'mapping-rows-v1'},
    {'mapping_policy':'unknown'},{'audit_policy':None},{'audit_policy':'action-audit-v1'},
    {'priority_workflow_freeze':'e'*64},{'priority_workflow_freeze':'b'*64},
    {'budget_window':p.COMPATIBILITY[0]},
])
def test_new_qualification_requires_new_mapping_audit_and_freeze(mapping_ready,change):
    ledger=activate(mapping_ready);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError):ledger.register_run('invalid',dict(new_manifest(ledger),**change))
    assert list(ledger.db.iterdump())==before


@pytest.mark.parametrize('run_id,suffix',[
    (p.AUDIT_SUCCESSOR['retired_qualification_run_id'],':ada:4'),
    (p.AUDIT_SUCCESSOR['retired_qualification_run_id'],':ada:3:contract:1'),
    (RETIRED,':ada:2'),(RETIRED,':ada:1:contract:1'),
    (RUNS[0],':ada:1'),(RUNS[3],':ada:1:contract:1'),
])
def test_all_unused_historical_slots_sealed_before_reservation(mapping_ready,run_id,suffix):
    ledger=activate(mapping_ready);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError,match='historical_run_sealed'):
        reserve(ledger,run_id,run_id+suffix)
    assert list(ledger.db.iterdump())==before
    old=r._manifest(ledger,run_id)
    with pytest.raises(ValueError):ledger.register_run('copy-of-old',old)
    assert list(ledger.db.iterdump())==before


def test_unique_active_qualification_and_settled_replay_do_not_spend_twice(mapping_ready):
    ledger=activate(mapping_ready)
    ledger.register_run('new-q',new_manifest(ledger))
    with pytest.raises(ValueError,match='restart_forbidden'):ledger.register_run('q-again',new_manifest(ledger))
    reserve(ledger,'new-q','new-q:ada:0')
    plan,records,state=r._checked(ledger);future=p.future_reservation(plan,records)
    assert future['protected_requests']==43
    assert state['accounted_micros']+future['protected_micros']==39468192
    ledger.settle('new-q:ada:0',{'input_tokens':100,'output_tokens':50},600,'{}')
    before=list(ledger.db.iterdump());reserve(ledger,'new-q','new-q:ada:0')
    assert list(ledger.db.iterdump())==before


def test_exact_window_cannot_be_reapplied(mapping_ready):
    ledger,previous,prior,bridge,auth=mapping_ready
    proposed=r.upgrade_mapping_successor_plan(previous,prior,bridge)
    ledger.amend_plan(proposed,auth);before=list(ledger.db.iterdump())
    with pytest.raises(ValueError):ledger.amend_plan(proposed,auth)
    with pytest.raises(ValueError,match='predecessor_changed'):
        r.upgrade_mapping_successor_plan(ledger.plan,r.snapshot(ledger),bridge)
    assert list(ledger.db.iterdump())==before


@pytest.mark.parametrize('change',['approval','binding','snapshot','stale_admission'])
def test_amendment_atomic_when_approval_or_bridge_or_snapshot_invalid(mapping_ready,change):
    ledger,previous,prior,bridge,auth=mapping_ready
    proposed=r.upgrade_mapping_successor_plan(previous,prior,bridge)
    if change=='approval':auth={'approved':True}
    elif change=='binding':del ledger._test_mapping_bridge
    elif change=='snapshot':ledger.db.execute("UPDATE requests SET response='changed' WHERE id=?",(RETIRED+':ada:1',))
    else:ledger.db.execute("INSERT INTO priority_admissions VALUES('qualification','{}')")
    before=list(ledger.db.iterdump())
    with pytest.raises((ValueError,PermissionError)):ledger.amend_plan(proposed,auth)
    assert list(ledger.db.iterdump())==before and ledger.plan==previous


@pytest.mark.parametrize('target',['request','run','pricing','old_admission','original_amendment',
                                    'bound_amendment','audit_amendment','mapping_amendment'])
def test_every_historical_layer_remains_immutable(mapping_ready,target):
    ledger=activate(mapping_ready)
    if target=='request':ledger.db.execute("UPDATE requests SET response='changed' WHERE id=?",(RETIRED+':ada:1',))
    elif target=='run':ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',('{}',RETIRED))
    elif target=='pricing':ledger.db.execute("UPDATE request_pricing SET model_config='{}' WHERE request_id=?",(RETIRED+':ada:1',))
    elif target=='old_admission':ledger.db.execute("UPDATE priority_admissions SET body='{}' WHERE kind='interfaces'")
    else:
        index=['original_amendment','bound_amendment','audit_amendment','mapping_amendment'].index(target)+1
        ledger.db.execute("UPDATE plan_amendments SET evidence='{}' WHERE id=?",(index,))
    before=ledger.usage()
    with pytest.raises((ValueError,PermissionError)):ledger.register_run('new-q',new_manifest(ledger))
    assert ledger.usage()==before


def test_new_unknown_blocks_remainder_without_releasing_old_unknowns(mapping_ready):
    ledger=activate(mapping_ready);ledger.register_run('new-q',new_manifest(ledger))
    reserve(ledger,'new-q','new-q:ada:0');ledger.unknown('new-q:ada:0','timeout_unknown')
    before=ledger.usage()
    with pytest.raises(ValueError,match='unknown'):reserve(ledger,'new-q','new-q:ada:1')
    assert ledger.usage()==before and len(r.unknowns(ledger))==3


@pytest.mark.parametrize('owner_positions',[{12},{12,15,18,21}])
def test_only_new_qualified_candidate_can_admit_shared_full_run_slots(mapping_ready,owner_positions):
    ledger=activate(mapping_ready)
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
    assert ledger.usage()[0]==449 and owner==len(owner_positions) and ada==37-owner
    assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==59
    before=list(ledger.db.iterdump())
    for tag,index,role in (('ada',ada,'ada'),('owner',owner,'planning_owner')):
        with pytest.raises(ValueError,match='ordinary_slot_exhausted'):
            reserve(ledger,'full',f'full:{tag}:{index}',role)
    assert list(ledger.db.iterdump())==before
    assert p.future_reservation(ledger.plan['priority_policy'],r.records(ledger))['protected_requests']==2
    assert r.verify_history(ledger)==(p.PRIOR_PLAN_SHA256,p.PRIOR_LEDGER_FINGERPRINT)
