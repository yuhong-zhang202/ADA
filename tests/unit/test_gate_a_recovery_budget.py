"""Synthetic isolated historical ledger; never touches the business ledger."""
import copy
import json
import pytest
from ada.state.stage import StageLedger
from ada.state.control import Reservation
from ada.state import gate_a_pilot_budget as pilot,gate_a_pilot_resume_budget as resume,gate_a_recovery_budget as recovery
from tests.unit.test_gate_a_pilot_budget import history


def ready(path):
    ledger=history(path)
    old=resume.upgrade_plan(pilot.upgrade_plan(ledger.plan))
    diff=tuple(a-b for a,b in zip(recovery.BASELINE,ledger.usage()))
    for i in range(4):ledger.db.execute('INSERT INTO runs VALUES(?,?)',(f'pilot-{i}','{}'))
    for i in range(6):
        totals=(0,0,0) if i<5 else diff[1:]
        ledger.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'pilot-request-{i}','pilot-0','R','ada','old','SETTLED',70000,12298,1282728,*totals,'{}',None))
    ledger.db.execute('UPDATE plan SET body=?',(json.dumps(old,sort_keys=True),));ledger.plan=old
    assert ledger.usage()==recovery.BASELINE
    return ledger


def manifest(plan):
    return {'plan':copy.deepcopy(plan),'model_config':recovery.expected_config(),
        'budget_window':recovery.WINDOW,'recovery_authorization':recovery.AUTHORIZATION,
        'candidate_lineage':{'parent_run_id':recovery.PARENT,'candidate_snapshot_sha256':recovery.SNAPSHOT},
        'recovery_review':'requirement-recovery-v1',**{k:True for k in ('independent_acceptance_required',
            'execute_approved_plan','candidate_revalidate_before_review','clause_requirement_review',
            'requirement_analysis','requirement_traceability','clause_drafting')}}


def amended(path):
    ledger=ready(path);ledger.amend_plan(recovery.upgrade_plan(ledger.plan),recovery.AUTHORIZATION)
    ledger.register_run('recovery-test',manifest(ledger.plan));return ledger


def test_one_window_preserves_entire_history_and_unknowns(tmp_path):
    ledger=ready(tmp_path);before=ledger.db.execute('SELECT * FROM requests').fetchall()
    plan=recovery.upgrade_plan(ledger.plan)
    with pytest.raises(ValueError,match='invalid_recovery_amendment'):
        ledger.amend_plan(dict(plan,budget_cny='23.00'),recovery.AUTHORIZATION)
    ledger.amend_plan(plan,recovery.AUTHORIZATION)
    assert ledger.usage()==recovery.BASELINE
    assert ledger.db.execute('SELECT * FROM requests').fetchall()==before
    ledger.register_run('recovery-test',manifest(plan))
    with pytest.raises(ValueError,match='stage_run_limit'):ledger.register_run('extra',manifest(plan))
    with pytest.raises(ValueError,match='requires_original_stage_history'):StageLedger(tmp_path/'reset',plan)
    ledger.close()


def test_sixteen_requests_shared_by_ada_and_owner(tmp_path):
    ledger=amended(tmp_path)
    for i,role in enumerate(['ada']*14+['planning_owner']*2):
        ledger.reserve(f'call-{i}','recovery-test','R',role,'p',recovery.AMOUNT)
        ledger.settle(f'call-{i}',{'input_tokens':0,'output_tokens':0},0,'{}')
    assert ledger.usage()[0]==332
    with pytest.raises(ValueError,match='recovery_role_limit'):
        ledger.reserve('extra','recovery-test','R','ada','p',recovery.AMOUNT)
    ledger.close()


def test_unknown_or_insufficient_full_reservation_stops_new_sends(tmp_path):
    ledger=amended(tmp_path)
    # Five expensive calls fit; next full reservation cannot fit although some money remains.
    for i in range(5):
        ledger.reserve(str(i),'recovery-test','R','ada','p',recovery.AMOUNT)
        ledger.settle(str(i),{'input_tokens':61440,'output_tokens':8202},1032552,'{}')
    with pytest.raises(ValueError,match='budget_exhausted'):
        ledger.reserve('unfunded','recovery-test','R','ada','p',recovery.AMOUNT)
    ledger.close()
    ledger=amended(tmp_path/'unknown')
    ledger.reserve('unknown','recovery-test','R','ada','p',recovery.AMOUNT);ledger.unknown('unknown','timeout_unknown')
    with pytest.raises(ValueError,match='pilot_new_or_changed_unknown'):
        ledger.reserve('retry','recovery-test','R','ada','p',recovery.AMOUNT)
    assert ledger.usage()[3]==recovery.BASELINE[3]+1032552
    ledger.close()


@pytest.mark.parametrize('field,value',[('max_input_tokens',70000),('max_output_tokens',12288),('model_id','qwen-plus')])
def test_model_or_token_changes_rejected(tmp_path,field,value):
    ledger=amended(tmp_path)
    with pytest.raises(ValueError,match='request_model_config_changed'):
        ledger.validate_model('recovery-test',dict(recovery.expected_config(),**{field:value}))
    with pytest.raises(ValueError,match='recovery_request_reservation_mismatch'):
        ledger.reserve('cheap','recovery-test','R','ada','p',Reservation(1,1,1))
    ledger.close()


def test_format_repair_must_follow_one_settled_same_run_invalid_proposal(tmp_path):
    ledger=amended(tmp_path)
    with pytest.raises(ValueError,match='recovery_format_parent_required'):
        ledger.reserve('missing:format:1','recovery-test','R','ada','p',recovery.AMOUNT)
    ledger.reserve('bad','recovery-test','R','ada','p',recovery.AMOUNT)
    ledger.settle('bad',{'input_tokens':0,'output_tokens':0,'error':'invalid_proposal'},0,'{}')
    ledger.reserve('bad:format:1','recovery-test','R','ada','fix',recovery.AMOUNT)
    ledger.settle('bad:format:1',{'input_tokens':0,'output_tokens':0},0,'{}')
    with pytest.raises(ValueError,match='recovery_format_limit'):
        ledger.reserve('bad2:format:1','recovery-test','R','ada','p',recovery.AMOUNT)
    ledger.close()


def test_cli_reads_only_original_exact_v25_or_v26_plan(tmp_path):
    from ada.cli_gate_a_recovery_run import read_plan
    ledger=ready(tmp_path)
    assert read_plan(tmp_path)==ledger.plan
    ledger.amend_plan(recovery.upgrade_plan(ledger.plan),recovery.AUTHORIZATION)
    assert read_plan(tmp_path)==ledger.plan
    changed=dict(ledger.plan,max_runs=34)
    ledger.db.execute('UPDATE plan SET body=?',(json.dumps(changed,sort_keys=True),))
    with pytest.raises(ValueError,match='recovery_plan_changed'):read_plan(tmp_path)
    with pytest.raises(ValueError,match='original_stage_ledger_required'):read_plan(tmp_path/'missing')
    ledger.close()


@pytest.mark.parametrize('role,count',[('ada',14),('planning_owner',2)])
def test_format_requests_count_against_the_role_cap(tmp_path,role,count):
    ledger=amended(tmp_path)
    for i in range(count):
        ledger.reserve(f'call-{i}','recovery-test','R',role,'p',recovery.AMOUNT)
        ledger.settle(f'call-{i}',{'input_tokens':0,'output_tokens':0,'error':'invalid_proposal'},0,'{}')
    with pytest.raises(ValueError,match='recovery_role_limit'):
        ledger.reserve(f'call-{count-1}:format:1','recovery-test','R',role,'fix',recovery.AMOUNT)
    ledger.close()
