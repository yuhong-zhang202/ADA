"""All records below are synthetic; never construct or open a StageLedger."""
import copy

import pytest

from ada.state import priority_delivery_budget as p


def snapshot():
    return dict(p.BASELINE,plan_sha256=p.PRIOR_PLAN_SHA256,
        ledger_fingerprint=p.PRIOR_LEDGER_FINGERPRINT,unknowns=copy.deepcopy(list(p.OLD_UNKNOWNS)))


def row(unit,run_id,index,*,role='ada',kind='ordinary',error=None,target=None,owners=0,full_cost=False):
    cap=p.request_caps(unit,index,kind=kind,role=role,owner_requests=owners)
    inp=cap['input_tokens'] if full_cost else 1
    out=cap['output_tokens'] if full_cost else 1
    return {'id':f'{run_id}:{role}:{index}:{kind}','kind':kind,'role':role,'reservation':cap,
            'status':'SETTLED','actual_input':inp,'actual_output':out,'actual_cost':inp*2+out*8,
            'error':error,'repair_eligible':bool(error),'target_request_id':target,
            'correction_receipt_sha256':'c'*64 if kind=='correction' else None}


def interfaces(*,full_cost=False):
    return [{'unit':u,'run_id':f'fixture-{i}','requests':[row(u,f'fixture-{i}',0,
        role='owner' if u==p.COMPATIBILITY[-1] else 'ada',full_cost=full_cost)]}
        for i,u in enumerate(p.COMPATIBILITY)]


def qualification(*,full_cost=False):
    return {'unit':p.QUALIFICATION,'run_id':'qualification','requests':[
        row(p.QUALIFICATION,'qualification',i,full_cost=full_cost) for i in range(5)]}


def receipts():
    return {'interfaces':'a'*64,'qualification':{'decision':'PASS','unresolved':0,'material_findings':0,
        'candidate_sha256':'d'*64,'independent_reviews':['b'*64,'c'*64]}}


def test_exact_whole_window_cost_and_disabled_authority():
    plan=p.proposal(snapshot())
    assert plan['new_request_cap']==51 and plan['max_stage_requests']==444 and plan['max_runs']==57
    assert plan['new_cost_reservation_micros']==17857584
    assert plan['max_cumulative_cost_micros']==39976830
    assert plan['new_input_reservation']==6420000 and plan['new_output_reservation']==627198
    assert plan['paid_authorization_receipt'] is None and plan['paid_enabled'] is False
    decision=p.assess_admission(plan,[],unit=p.COMPATIBILITY[0],run_id='fresh',request_id='fresh:ada:0')
    assert decision['can_send'] is False and decision['projected_cumulative_micros']==39976830
    assert decision['protected_requests']==50
    assert decision['accounted_micros']+decision['request_reservation']['cost_micros']+decision['protected_micros']==39976830
    with pytest.raises(PermissionError,match='not_authorized'):
        p.require_send(plan,[],unit=p.COMPATIBILITY[0],run_id='fresh',request_id='fresh:ada:0')


@pytest.mark.parametrize('field,value',[('plan_sha256','0'*64),('ledger_fingerprint','0'*64),
    ('runs',0),('requests',0),('occupied_micros',0),('input_tokens',0),('output_tokens',0)])
def test_cannot_reset_or_replace_historical_budget(field,value):
    value_snapshot=snapshot();value_snapshot[field]=value
    with pytest.raises(ValueError,match='historical_baseline_changed'):p.proposal(value_snapshot)


@pytest.mark.parametrize('field,value',[('paid_enabled',True),('paid_authorization_receipt',{'approved':True}),
    ('input_price_micros_per_token',1),('max_stage_cost_micros',41000000),('max_runs',58)])
def test_plan_flags_prices_or_receipt_do_not_grant_authority(field,value):
    plan=p.proposal(snapshot());plan[field]=value
    with pytest.raises(ValueError,match='unapproved'):p.validate_sequence(plan,[])


def test_request_cap_schedule_and_price_are_exact():
    for index,cap in enumerate((20000,100000,120000,100000,160000)):
        assert p.request_caps(p.QUALIFICATION,index)=={'input_tokens':cap,'output_tokens':12298,'cost_micros':cap*2+98384}
    assert [p.request_caps(p.FULL,i)['input_tokens'] for i in range(37)]==[20000]+[120000]*8+[100000,160000]+[160000]*26
    assert p.request_caps(p.FULL,37,kind='correction')['cost_micros']==478384
    with pytest.raises(ValueError):p.request_caps(p.FULL,37)
    with pytest.raises(ValueError):p.request_caps(p.COMPATIBILITY[0],1,kind='correction')
    with pytest.raises(ValueError):p.request_caps(p.FULL,10,role='owner')


@pytest.mark.parametrize('change',['new','changed','released'])
def test_old_unknown_hashes_preserved_new_unknown_stops(change):
    rows=copy.deepcopy(list(p.OLD_UNKNOWNS))
    if change=='new':rows.append(dict(rows[0],id='new'))
    elif change=='changed':rows[0]['reserve_cost']=0
    else:rows.pop()
    with pytest.raises(ValueError,match='new_or_changed_unknown'):
        p.validate_sequence(p.proposal(snapshot()),[],unknowns=rows)


def test_pending_reservation_is_accounted_once_and_blocks_concurrent_send():
    plan=p.proposal(snapshot());run=interfaces()[0];pending=run['requests'][0]
    pending.update(status='PENDING',actual_input=None,actual_output=None,actual_cost=None)
    state=p.validate_sequence(plan,[run]);future=p.future_reservation(plan,[run])
    assert state['accounted_micros']+future['protected_micros']==39976830
    with pytest.raises(ValueError,match='pending_request_blocks_send'):
        p.assess_admission(plan,[run],unit=p.COMPATIBILITY[1],run_id='next',request_id='next:ada:0')
    pending['status']='UNKNOWN'
    with pytest.raises(ValueError,match='unknown'):p.validate_sequence(plan,[run])


def test_settlement_releases_only_price_difference_not_new_run_slots():
    plan=p.proposal(snapshot());runs=interfaces()
    summary=p.validate_sequence(plan,runs);future=p.future_reservation(plan,runs)
    assert summary['accounted_micros']==22119246+70
    assert summary['accounted_micros']+future['protected_micros']==39976830-968688+70
    with pytest.raises(ValueError,match='restart_forbidden'):
        p.assess_admission(plan,runs,unit=p.COMPATIBILITY[0],run_id='replacement',request_id='replacement:ada:0')
    with pytest.raises(ValueError,match='duplicate_or_unknown_unit'):
        p.validate_sequence(plan,runs+[dict(runs[0],run_id='replacement')])


def test_full_qualification_and_independent_review_are_prerequisites():
    plan=p.proposal(snapshot())
    with pytest.raises(ValueError,match='interfaces_incomplete'):
        p.assess_admission(plan,[],unit=p.QUALIFICATION,run_id='q',request_id='q:ada:0')
    runs=interfaces()
    with pytest.raises(ValueError,match='interface_review_required'):
        p.assess_admission(plan,runs,unit=p.QUALIFICATION,run_id='q',request_id='q:ada:0')
    with pytest.raises(ValueError,match='qualification_incomplete'):
        p.assess_admission(plan,runs,unit=p.FULL,run_id='full',request_id='full:ada:0',admissions=receipts())
    runs.append(qualification());invalid=receipts();invalid['qualification']['unresolved']=1
    with pytest.raises(ValueError,match='independent_qualification_required'):
        p.assess_admission(plan,runs,unit=p.FULL,run_id='full',request_id='full:ada:0',admissions=invalid)
    result=p.assess_admission(plan,runs,unit=p.FULL,run_id='full',request_id='full:ada:0',admissions=receipts())
    assert result['can_send'] is False and result['protected_requests']==38  # 37 full remaining + unused qualification correction


def test_correction_is_unique_across_ada_stages_and_preserves_failed_request():
    plan=p.proposal(snapshot());run={'unit':p.FULL,'run_id':'full','requests':[]}
    for i in range(11):run['requests'].append(row(p.FULL,'full',i))
    failed=row(p.FULL,'full',11,error='public_contract_error')
    run['requests'].append(failed)
    corrected=row(p.FULL,'full',12,kind='correction',target=failed['id'])
    run['requests'].append(corrected)
    summary=p.validate_sequence(plan,[run])['units'][p.FULL]
    assert summary['owner_requests']==0 and summary['ordinary']==12 and summary['corrections']==1
    assert failed['error']=='public_contract_error' and not summary['failed']
    for i in range(12,16):run['requests'].append(row(p.FULL,'full',i,role='owner',owners=i-12))
    assert p.validate_sequence(plan,[run])['units'][p.FULL]['owner_requests']==4
    with pytest.raises(ValueError,match='owner_slot_unavailable'):
        p.request_caps(p.FULL,16,role='owner',owner_requests=4)
    # The derivation/investigation phases cannot each claim a correction.
    failure=row(p.FULL,'full',16,error='another_contract_error');run['requests'].append(failure)
    run['requests'].append(row(p.FULL,'full',17,kind='correction',target=failure['id']))
    with pytest.raises(ValueError,match='correction_not_bound_or_exhausted'):
        p.validate_sequence(plan,[run])


def test_owner_failure_cannot_use_correction_or_be_retried_as_ordinary():
    plan=p.proposal(snapshot());run={'unit':p.FULL,'run_id':'full','requests':[]}
    for i in range(11):run['requests'].append(row(p.FULL,'full',i))
    failed=row(p.FULL,'full',11,role='owner',error='owner_authority_contract')
    run['requests'].append(failed)
    before=copy.deepcopy(run)
    with pytest.raises(ValueError,match='owner_correction_unavailable'):
        p.request_caps(p.FULL,12,role='owner',kind='correction',owner_requests=1)
    forged=row(p.FULL,'full',12,kind='correction',target=failed['id'])
    forged['role']='owner'
    with pytest.raises(ValueError,match='owner_correction_unavailable'):
        p.validate_sequence(plan,[dict(run,requests=run['requests']+[forged])])
    with pytest.raises(ValueError,match='failed_request_blocks_progress'):
        p.validate_sequence(plan,[dict(run,requests=run['requests']+[
            row(p.FULL,'full',12,role='owner',owners=1)])])
    assert run==before
    summary=p.validate_sequence(plan,[run])['units'][p.FULL]
    assert summary['failed']==[failed['id']] and summary['corrections']==0


@pytest.mark.parametrize('change',['id','reservation','actual','status','reuse'])
def test_malformed_or_repriced_request_records_fail_closed(change):
    plan=p.proposal(snapshot());run=interfaces()[0];request=run['requests'][0]
    if change=='id':request['id']='another-run:ada:0'
    elif change=='reservation':request['reservation']['cost_micros']=0
    elif change=='actual':request['actual_cost']=0
    elif change=='status':request['status']='RECONCILED'
    else:run['requests'].append(copy.deepcopy(request))
    with pytest.raises(ValueError):p.validate_sequence(plan,[run])


def test_full_shared_pool_has_no_role_split_and_finite_end():
    plan=p.proposal(snapshot());run={'unit':p.FULL,'run_id':'full','requests':[]}
    for index in range(37):run['requests'].append(row(p.FULL,'full',index,full_cost=True))
    summary=p.validate_sequence(plan,[run])
    assert summary['new_requests']==37 and summary['units'][p.FULL]['owner_requests']==0
    assert summary['accounted_micros']+p.future_reservation(plan,[run])['protected_micros']==39976830
    with pytest.raises(ValueError,match='ordinary_slot_exhausted'):
        p.request_caps(p.FULL,37)


def test_complete_future_reservation_must_fit_not_just_next_request():
    assert p.check_affordability(22119246,138384,17719200)==39976830
    with pytest.raises(ValueError,match='complete_future_route_unfunded'):
        p.check_affordability(39900000,50000,50001)
    with pytest.raises(ValueError):p.check_affordability(1,1,-1)


def test_live_totals_catch_omitted_requests_and_new_database_reset():
    plan=p.proposal(snapshot());runs=interfaces();state=p.validate_sequence(plan,runs)
    totals={'runs':55,'requests':400,'occupied_micros':22119316,
        'input_tokens':state['input_tokens'],'output_tokens':state['output_tokens'],
        'historical_plan_sha256':p.PRIOR_PLAN_SHA256,'historical_ledger_fingerprint':p.PRIOR_LEDGER_FINGERPRINT}
    assert p.validate_ledger_totals(plan,runs,totals)==totals
    for change in ({'requests':401},{'occupied_micros':0},{'runs':0},
                   {'historical_ledger_fingerprint':'0'*64}):
        with pytest.raises(ValueError,match='live_ledger_totals_changed'):
            p.validate_ledger_totals(plan,runs,dict(totals,**change))
    decision=p.assess_admission(plan,runs,unit=p.QUALIFICATION,run_id='q',request_id='q:ada:0',
        admissions=receipts(),current_totals=totals)
    assert decision['live_ledger_totals_checked'] and not decision['can_send']
