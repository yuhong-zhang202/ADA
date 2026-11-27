"""New finite authority with synthetic ledger history, never business acceptance."""
import copy
import hashlib
import json
import sys
import types
from pathlib import Path
import pytest
from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as p, priority_delivery_runtime as r
from tests.unit.test_staging_successor_budget import (
    staging_ready, manifest as staging_manifest,
    test_unique_correction_uses_existing_host_claim_and_atomic_ledger as correction_check,
)
from tests.unit.test_reference_successor_budget import reference_ready
from tests.unit.test_mapping_successor_budget import mapping_ready
from tests.unit.test_audit_successor_budget import successor_ready
from tests.unit.test_bound_reference_budget import amended
from tests.unit.test_priority_delivery_runtime import seeded, reserve, settle, admit_qualification_fixture

RETIRED=p.REPRESENTATION_SUCCESSOR['retired_qualification_run_id']

@pytest.fixture
def representation_ready(staging_ready,monkeypatch):
    ledger=staging_ready
    ledger.register_run(RETIRED,staging_manifest(ledger))
    for i,(inp,out) in enumerate(((4000,3000),)*5+((6760,5842),)):
        rid=f'{RETIRED}:ada:{i}';reserve(ledger,RETIRED,rid)
        ledger.settle(rid,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    assert ledger.usage()==(422,2267170,1282294,23180716)
    prior=r.snapshot(ledger);old=copy.deepcopy(ledger.plan)
    monkeypatch.setattr(p,'REPRESENTATION_SUCCESSOR',dict(p.REPRESENTATION_SUCCESSOR,
        prior_plan_sha256=prior['plan_sha256'],prior_ledger_fingerprint=prior['ledger_fingerprint']))
    auth={'version':'test-only-representation-authorization'}
    monkeypatch.setattr(r,'REPRESENTATION_AUTHORIZATION',auth)
    bridge={'current_workflow_freeze':'f'*64,'preserved_manifests':{
        rid:digest(json.loads(body)) for rid,body in ledger.db.execute('SELECT id,manifest FROM runs')
        if json.loads(body).get('budget_window') in p.UNITS}}
    module=types.ModuleType('ada.state.representation_successor_bridge')
    def shape(value):
        if value!=bridge:raise ValueError('test_bridge_changed')
    module.validate_bridge_shape=shape;module.verify_bridge=lambda ledger,value:shape(value)
    monkeypatch.setitem(sys.modules,'ada.state.representation_successor_bridge',module)
    ledger.amend_plan(r.upgrade_representation_successor_plan(old,prior,bridge),auth)
    return ledger


def manifest(ledger,unit=p.QUALIFICATION):
    return dict(staging_manifest(ledger,unit),priority_workflow_freeze='f'*64,
        normal_source_review='normal-source-review-v1',relation_representation='shared-context-fields-v1')


def test_approval_matches_exact_proposal():
    auth=r.REPRESENTATION_AUTHORIZATION;root=Path(r.__file__).resolve().parents[3]
    assert hashlib.sha256((root/auth['proposal_path']).read_bytes()).hexdigest()==auth['proposal_sha256']
    assert (auth['max_stage_cost_micros'],auth['max_stage_requests'],auth['max_stage_runs'])==(41000000,468,62)
    assert (auth['max_new_requests'],auth['max_new_runs'],auth['extra_restarts'],auth['transport_retries'])==(46,2,0,0)


def test_original_expense_failures_and_future_remain_protected(representation_ready):
    ledger=representation_ready;plan,records,state=r._checked(ledger)
    assert len(records)==12 and len(r.active_records(ledger))==7
    assert state['accounted_micros']==23180716
    retired=state['units'][p.REPRESENTATION_RETIRED_QUALIFICATION]
    assert retired['ordinary']==6 and not retired['failed']
    future=p.future_reservation(plan,records)
    assert future==dict(protected_requests=46,protected_micros=17525664,protected_input_tokens=6500000,protected_output_tokens=565708)
    assert p.check_affordability(state['accounted_micros'],0,future['protected_micros'],plan)==40706380
    assert (plan['max_stage_input_tokens'],plan['max_stage_output_tokens'])==(8767170,1848002)
    assert sum(row['reserve_cost'] for row in r.unknowns(ledger))==303264
    before=list(ledger.db.iterdump())
    with pytest.raises(ValueError,match='historical_run_sealed'):reserve(ledger,RETIRED,RETIRED+':ada:6')
    with pytest.raises(ValueError):ledger.register_run('old-copy',r._manifest(ledger,RETIRED))
    assert before==list(ledger.db.iterdump())


@pytest.mark.parametrize('key', ['relation_representation','normal_source_review','relation_reasoning'])
@pytest.mark.parametrize('value',[None,'unsupported',False])
def test_new_configuration_is_exact_and_mandatory(representation_ready,key,value):
    ledger=representation_ready;m=manifest(ledger);m[key]=value
    with pytest.raises(ValueError,match='representation_manifest_changed'):ledger.register_run('q',m)
    del m[key]
    with pytest.raises(ValueError,match='representation_manifest_changed'):ledger.register_run('q',m)


def test_new_qualification_must_finish_then_pass_two_reviews(representation_ready):
    ledger=representation_ready
    with pytest.raises(ValueError,match='qualification_incomplete'):ledger.register_run('f',manifest(ledger,p.FULL))
    ledger.register_run('q',manifest(ledger))
    for i in range(6):reserve(ledger,'q',f'q:ada:{i}');settle(ledger,f'q:ada:{i}')
    with pytest.raises(ValueError,match='independent_qualification_required'):ledger.register_run('f',manifest(ledger,p.FULL))
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):reserve(ledger,'q','q:ada:6')
    # Only this isolated accounting fixture substitutes semantic acceptance.
    admit_qualification_fixture(ledger);ledger.register_run('f',manifest(ledger,p.FULL))
    ada=owner=0
    for i in range(38):
        is_owner=i in {12,15,18,21};tag='owner' if is_owner else 'ada'
        rid=f'f:{tag}:{owner if is_owner else ada}'
        assert r.request_config(ledger,'f',rid)['max_input_tokens']==p.STAGING_SCHEDULES[p.FULL][i]
        reserve(ledger,'f',rid,'planning_owner' if is_owner else 'ada');settle(ledger,rid)
        if is_owner:owner+=1
        else:ada+=1
    assert owner==4 and ledger.usage()[0]==466
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):reserve(ledger,'f',f'f:ada:{ada}')
    with pytest.raises(ValueError,match='restart_forbidden|stage_run_limit'):ledger.register_run('f2',manifest(ledger,p.FULL))


def test_new_unknown_and_pending_stop(representation_ready):
    ledger=representation_ready;ledger.register_run('q',manifest(ledger));reserve(ledger,'q','q:ada:0')
    with pytest.raises(ValueError,match='pending'):reserve(ledger,'q','q:ada:1')
    ledger.unknown('q:ada:0','timeout_unknown');before=ledger.usage()
    with pytest.raises(ValueError,match='unknown'):reserve(ledger,'q','q:ada:1')
    assert ledger.usage()==before


def test_same_one_correction_claim_and_recovery(representation_ready,tmp_path,monkeypatch):
    # Exercise the real existing correction coordinator under the new policy.
    import tests.unit.test_staging_successor_budget as earlier
    monkeypatch.setattr(earlier,'manifest',manifest)
    correction_check(representation_ready,tmp_path)
