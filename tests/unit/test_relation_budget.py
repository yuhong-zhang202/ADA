"""Synthetic original history, no production ledger and no network."""
import copy
import json
from dataclasses import asdict,replace
import pytest
from ada.state import relation_budget as b
from ada.state.stage import StageLedger
from tests.unit.test_delivery_comparison_budget import amended as old_amended


def history(path):
    l=old_amended(path)
    for i in range(10):l.db.execute('INSERT INTO runs VALUES(?,?)',(f'old-comparison-{i}','{}'))
    diff=tuple(a-c for a,c in zip(b.BASELINE,l.usage()))
    for i in range(53):
        actual=(0,0,0) if i<52 else diff[1:]
        l.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'old-comp-{i}','old-comparison-0','R','ada','old','SETTLED',100000,12298,298384,*actual,'{}',None))
    assert l.usage()==b.BASELINE and b.sha(l.plan)==b.PRIOR_PLAN_SHA256
    return l


def amended(path):
    l=history(path);l.amend_plan(b.upgrade_plan(l.plan),b.AUTHORIZATION);return l


def manifest(l,unit,run_id=None):
    p=copy.deepcopy(l.plan);p['max_proposals_per_run']=len(b.SCHEDULES[unit])
    m={'plan':p,'model_config':b.expected_config(b.SCHEDULES[unit][0],b.seed(unit)),
        'budget_window':unit,'relation_run_id':run_id or unit,'relation_authorization':b.AUTHORIZATION,
        'relation_arm':b.arm(unit),'relation_workflow_freeze':'a'*64,'relation_experiment_freeze':'b'*64,
        'reference_delivery':{'version':'reference-delivery-v1','arm':'B'},
        'relation_clause_ids':['S'+str(i) for i in range(1,9)] if unit==b.FULL else ['S1','S2'],
        'validation_scope':{'deep_clause_ids':['S1','S2']},
        **{k:True for k in ('requirement_analysis','requirement_traceability','clause_drafting','clause_requirement_review')}}
    if b.arm(unit)=='N':m['relation_reasoning']='relation-reasoning-v1'
    if unit in b.DIAGNOSTIC:m['diagnostic_input_sha256']='c'*64
    return m


def finish(l,unit,*,expensive=False):
    l.register_run(unit,manifest(l,unit))
    for i,c in enumerate(b.SCHEDULES[unit]):
        rid=f'{unit}:ada:{i}';l.validate_model(unit,b.expected_config(c,b.seed(unit)),rid)
        l.reserve(rid,unit,'R','ada','p',b.amount(c))
        usage={'input_tokens':c if expensive else 1,'output_tokens':12298 if expensive else 1}
        l.settle(rid,usage,usage['input_tokens']*2+usage['output_tokens']*8,'{}')
    b.record_terminal(l,unit,True,'d'*64)


def test_approved_totals_and_history_preservation(tmp_path):
    l=history(tmp_path);rows=l.db.execute('SELECT * FROM requests').fetchall();p=b.upgrade_plan(l.plan)
    assert p['all_call_reservations_micros']==17169504
    assert b.BASELINE[3]+p['all_call_reservations_micros']==38918128
    assert b.cost(b.CAL)+b.amount(b.FORMAT_CAP).cost_micros+sum(b.cost(u) for u in b.PROTECTED)==12115360
    l.amend_plan(p,b.AUTHORIZATION)
    assert l.usage()==b.BASELINE and l.db.execute('SELECT * FROM requests').fetchall()==rows
    with pytest.raises(ValueError,match='requires_original_stage_history'):StageLedger(tmp_path/'reset',p)
    with pytest.raises(ValueError,match='invalid_cloud_config'):replace(b.configuration(),version='unapproved')
    assert asdict(b.configuration())['max_input_bytes']==262144
    l.close()


def test_position_caps_exact_order_and_no_fake_units(tmp_path):
    l=amended(tmp_path);l.register_run(b.CAL,manifest(l,b.CAL))
    with pytest.raises(ValueError,match='out_of_order'):
        l.reserve(f'{b.CAL}:ada:1',b.CAL,'R','ada','p',b.amount(100000))
    with pytest.raises(ValueError,match='request_model_config_changed'):
        l.validate_model(b.CAL,b.expected_config(160000),f'{b.CAL}:ada:0')
    with pytest.raises(ValueError,match='reservation_mismatch'):
        l.reserve(f'{b.CAL}:ada:0',b.CAL,'R','ada','p',b.amount(160000))
    with pytest.raises(ValueError,match='identity_invalid'):b.request_config(l,b.CAL,'anything')
    with pytest.raises(ValueError,match='unit_already_registered'):l.register_run('reset',manifest(l,b.CAL,'reset'))
    l.close()


def test_format_uses_190k_once_parent_settled_and_replay_stable(tmp_path):
    l=amended(tmp_path);l.register_run(b.CAL,manifest(l,b.CAL));rid=f'{b.CAL}:ada:0'
    with pytest.raises(ValueError,match='parent_required'):
        l.reserve(rid+':format:1',b.CAL,'R','ada','p',b.amount(190000))
    l.reserve(rid,b.CAL,'R','ada','p',b.amount(20000))
    l.settle(rid,{'input_tokens':1,'output_tokens':1,'error':'invalid_proposal'},10,'{}')
    l.reserve(rid+':format:1',b.CAL,'R','ada','fix',b.amount(190000))
    l.settle(rid+':format:1',{'input_tokens':1,'output_tokens':1},10,'{}')
    plan=l.plan;l.close();l=StageLedger(tmp_path,plan)
    assert b.request_config(l,b.CAL,rid)['max_input_tokens']==20000
    assert b.request_config(l,b.CAL,rid+':format:1')['max_input_tokens']==190000
    assert l.reserve(rid,b.CAL,'R','ada','p',b.amount(20000))['error']=='invalid_proposal'
    rid=f'{b.CAL}:ada:1';l.reserve(rid,b.CAL,'R','ada','p',b.amount(100000))
    l.settle(rid,{'input_tokens':1,'output_tokens':1,'error':'invalid_proposal'},10,'{}')
    with pytest.raises(ValueError,match='format_limit'):
        l.reserve(rid+':format:1',b.CAL,'R','ada','fix',b.amount(190000))
    l.close()


def test_new_unknown_stops_and_preserves_reservation(tmp_path):
    l=amended(tmp_path);l.register_run(b.CAL,manifest(l,b.CAL));rid=f'{b.CAL}:ada:0'
    l.reserve(rid,b.CAL,'R','ada','p',b.amount(20000));l.unknown(rid,'timeout_unknown')
    with pytest.raises(ValueError,match='pilot_new_or_changed_unknown'):
        l.reserve(f'{b.CAL}:ada:1',b.CAL,'R','ada','p',b.amount(100000))
    assert l.usage()[3]==b.BASELINE[3]+b.amount(20000).cost_micros;l.close()


def test_calibration_formal_diagnostic_freeze_and_failed_runs_remain(tmp_path):
    l=amended(tmp_path)
    with pytest.raises(ValueError,match='calibration_required'):l.register_run('early',manifest(l,b.FORMAL[0],'early'))
    l.register_run(b.CAL,manifest(l,b.CAL))
    with pytest.raises(ValueError,match='receipt_incomplete'):b.record_terminal(l,b.CAL,True,'d'*64)
    b.record_terminal(l,b.CAL,False,'d'*64)
    with pytest.raises(ValueError,match='requires_reviewed_mechanism_fix'):l.register_run(b.RETRY,manifest(l,b.RETRY))
    l.close()
    l=amended(tmp_path/'second');finish(l,b.CAL)
    with pytest.raises(ValueError,match='experiment_order'):l.register_run('early',manifest(l,b.FORMAL[1],'early'))
    l.register_run(b.FORMAL[0],manifest(l,b.FORMAL[0]));b.record_terminal(l,b.FORMAL[0],False,'e'*64)
    m=manifest(l,b.FORMAL[1]);m['relation_experiment_freeze']='f'*64
    with pytest.raises(ValueError,match='freeze_changed'):l.register_run(b.FORMAL[1],m)
    for u in b.PROTECTED[1:]:finish(l,u)
    with pytest.raises(ValueError,match='independent_qualification_required'):l.register_run(b.FULL,manifest(l,b.FULL))
    assert len(l.db.execute('SELECT * FROM relation_results').fetchall())==11;l.close()


def test_formal_no_correction_and_budget_protects_remaining_slots(tmp_path):
    l=amended(tmp_path);finish(l,b.CAL);u=b.FORMAL[0];l.register_run(u,manifest(l,u))
    with pytest.raises(ValueError,match='format_not_allowed'):b.request_config(l,u,f'{u}:ada:0:format:1')
    # Synthetic spend simulates external occupancy; request alone fits but the
    # remaining scheduled experiment does not. Do not release protected slots.
    l.db.execute("UPDATE requests SET actual_cost=actual_cost+10000000 WHERE id='old-comp-52'")
    with pytest.raises(ValueError,match='future_reserve_unfunded'):
        l.reserve(f'{u}:ada:0',u,'R','ada','p',b.amount(20000))
    l.close()


def test_terminal_cannot_restart_or_change_receipt(tmp_path):
    l=amended(tmp_path);finish(l,b.CAL)
    with pytest.raises(ValueError,match='receipt_changed'):b.record_terminal(l,b.CAL,False,'e'*64)
    with pytest.raises(ValueError,match='slot_exhausted'):b.request_config(l,b.CAL,f'{b.CAL}:ada:5')
    with pytest.raises(ValueError,match='unit_already_registered'):l.register_run('another',manifest(l,b.CAL,'another'))
    l.close()


def test_reviewed_retry_still_requires_funding_and_new_freeze(tmp_path):
    l=amended(tmp_path);l.register_run(b.CAL,manifest(l,b.CAL));b.record_terminal(l,b.CAL,False,'d'*64)
    receipt={'failed_receipt_sha256':'d'*64,'prior_freeze':'a'*64,'new_freeze':'e'*64,
        'classification':'verified_workflow_defect',**{k:'f'*64 for k in ('diagnosis_sha256','offline_test_sha256','dedicated_review_sha256')}}
    b.record_admission(l,'calibration_retry',receipt)
    m=manifest(l,b.RETRY);m['relation_workflow_freeze']='e'*64
    l.register_run(b.RETRY,m)
    with pytest.raises(ValueError,match='format_not_allowed'):b.request_config(l,b.RETRY,f'{b.RETRY}:ada:0:format:1')
    with pytest.raises(ValueError,match='admission_immutable'):b.record_admission(l,'calibration_retry',dict(receipt,new_freeze='f'*64))
    l.close()


def test_full_scope_requires_every_receipt_and_retains_future_buffer(tmp_path):
    l=amended(tmp_path);finish(l,b.CAL)
    for u in b.PROTECTED:finish(l,u)
    q={'qualified_arm':'N','experiment_freeze':'b'*64,'workflow_freeze':'a'*64,'unresolved':0,'material_errors':0,
        'key_conditions_complete':True,'diagnostics_passed':4,'both_arms_all_passed':False,
        'result_hashes':{u:'d'*64 for u in b.PROTECTED},
        'review_a_sha256':'1'*64,'review_b_sha256':'2'*64,'resolution_sha256':'3'*64}
    b.record_admission(l,'full_scope_qualification',q)
    # At baseline plus tiny fake settlements the conditional branch is affordable.
    l.register_run(b.FULL,manifest(l,b.FULL))
    # A later external occupancy increase must also be caught before each send.
    l.db.execute("UPDATE requests SET actual_cost=actual_cost+4000000 WHERE id='old-comp-52'")
    with pytest.raises(ValueError,match='future_reserve_unfunded'):
        l.reserve(f'{b.FULL}:ada:0',b.FULL,'R','ada','p',b.amount(20000))
    l.close()


def test_sender_lock_shared_across_process_connections(tmp_path):
    l=amended(tmp_path);other=StageLedger(tmp_path,l.plan)
    with l.sender_guard():
        with pytest.raises(ValueError,match='stage_sender_active'):
            with other.sender_guard():pass
    other.close();l.close()
