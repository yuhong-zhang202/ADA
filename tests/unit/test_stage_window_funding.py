"""New finite windows do not weaken full request reservation or global accounting."""
import copy
from dataclasses import replace

import pytest

from ada.cli_gate_a import PLAN_V18 as PLAN, PLAN_V17, existing_plan
from ada.state.control import Reservation
from ada.state.stage import StageLedger

EVIDENCE={'url':'https://github.com/example/issue#bounded-window','body_sha256':'b'*64}


def history(tmp_path,cost=29200):
    ledger=StageLedger(tmp_path,PLAN_V17)
    for n in range(232):
        run=f'old-{n*21//232}'
        ledger.register_run(run,{})
        amount=Reservation(24576,8202,114768) if n==0 else Reservation(61440,8202,188496)
        ledger.reserve(f'history-{n}',run,'R','ada',str(n),amount)
        if n==0:
            ledger.unknown(f'history-{n}','timeout_unknown')
        else:
            assert ledger.settle(f'history-{n}',{'input_tokens':100,'output_tokens':(cost-200)//8},cost,'{}')
    return ledger


def test_new_finite_window_preserves_history_and_can_reuse_settled_reservation_difference(tmp_path):
    ledger=history(tmp_path)
    stale=StageLedger(tmp_path,PLAN_V17)
    rows=ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()
    usage=ledger.usage()
    assert existing_plan(tmp_path)==PLAN_V17
    assert usage[3]+32*188496>PLAN['limits']['stage']['cost_micros']
    ledger.amend_plan(PLAN,EVIDENCE)
    assert ledger.usage()==usage
    assert ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()==rows
    with pytest.raises(ValueError,match='stage_plan_changed'):
        stale.reserve('stale','old-0','R','ada','stale',Reservation(1,1,10))
    stale.close()
    ledger.register_run('new',{})
    with pytest.raises(ValueError,match='stage_run_limit'):
        ledger.register_run('extra',{})
    for n in range(32):
        ledger.reserve(f'new-{n}','new','R','planning_owner' if n%3==0 else 'ada',str(n),Reservation(61440,8202,188496))
        assert ledger.usage()[3]<=10000000
        assert ledger.settle(f'new-{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        ledger.reserve('too-many','new','R','ada','end',Reservation(1,1,10))
    assert ledger.usage()[0]==264 and ledger.request('history-0')['reserve_cost']==114768
    assert ledger.request('history-0')['status']=='UNKNOWN'
    ledger.close()


def test_full_cost_calls_stop_before_transport_even_with_unused_slots(tmp_path,monkeypatch):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    from tests.unit.test_gate_a import config
    ledger=history(tmp_path);ledger.amend_plan(PLAN,EVIDENCE);ledger.register_run('new',{})
    for n in range(16):
        ledger.reserve(f'new-{n}','new','R','ada',str(n),Reservation(61440,8202,188496))
        assert ledger.settle(f'new-{n}',{'input_tokens':61440,'output_tokens':8202},188496,'{}')
    before=ledger.usage()
    assert before[0]<264 and 0<10000000-before[3]<188496
    class NeverSend:
        def post(self,*args):
            pytest.fail('A request without full reservation reached transport')
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    cfg=replace(config(),max_input_tokens=61440,max_input_bytes=60000)
    model=StageAccountedModel(ReadinessModel(cfg,NeverSend()),ledger,'new',lambda:None)
    with pytest.raises((ValueError,ModelCallError),match='stage_budget_exhausted'):
        model.propose({'role':'ada','specification':{},'documents':{},'observations':[],'state':{}},'blocked','R')
    assert ledger.request('blocked') is None and ledger.usage()==before
    ledger.close()


def test_window_cannot_replace_history_or_ignore_pending_request(tmp_path):
    empty=StageLedger(tmp_path/'empty',PLAN_V17)
    with pytest.raises(ValueError,match='amendment_finite_window_required'):
        empty.amend_plan(PLAN,EVIDENCE)
    assert empty.plan==PLAN_V17
    empty.close()
    ledger=history(tmp_path/'actual')
    ledger.reserve('pending','old-20','R','ada','pending',Reservation(61440,8202,188496))
    with pytest.raises(ValueError,match='stage_pending_request'):
        ledger.amend_plan(PLAN,EVIDENCE)
    assert ledger.plan==PLAN_V17 and ledger.request('pending')['status']=='PENDING'
    ledger.close()


@pytest.mark.parametrize('change',['currency','output','price','retries','model','policy','count','runs','per_run_cost'])
def test_new_funding_policy_does_not_allow_other_limits_to_expand(tmp_path,change):
    ledger=StageLedger(tmp_path,PLAN_V17);altered=copy.deepcopy(PLAN)
    if change=='currency':altered['limits']['stage']['cost_micros']=11000000
    elif change=='output':altered['max_completion_tokens']=16384
    elif change=='price':altered['input_price_cny_per_million']='1.00'
    elif change=='retries':altered['transport_retries']=1
    elif change=='model':altered['model']='unapproved'
    elif change=='policy':altered['reservation_policy']='skip-reservation'
    elif change=='count':altered['limits']['stage']['calls']=294
    elif change=='runs':altered['max_runs']=27
    elif change=='per_run_cost':altered['limits']['run']['cost_micros']=10000000
    with pytest.raises(ValueError,match='invalid_plan_amendment'):
        ledger.amend_plan(altered,EVIDENCE)
    assert ledger.plan==PLAN_V17
    ledger.close()


def test_window_refused_when_even_one_full_request_cannot_be_reserved(tmp_path):
    ledger=history(tmp_path,cost=42000)
    before=ledger.usage()
    assert 0<10000000-before[3]<188496
    with pytest.raises(ValueError,match='amendment_remaining_budget_insufficient'):
        ledger.amend_plan(PLAN,EVIDENCE)
    assert ledger.usage()==before and ledger.plan==PLAN_V17
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==0
    ledger.close()


def test_v19_adds_only_one_window_without_releasing_either_unknown(tmp_path):
    from ada.cli_gate_a import PLAN_V19 as v19
    ledger=history(tmp_path);ledger.amend_plan(PLAN,EVIDENCE);ledger.register_run('run22',{})
    for n in range(10):
        ledger.reserve(f'run22-{n}','run22','R','ada',str(n),Reservation(61440,8202,188496))
        if n==9:ledger.unknown(f'run22-{n}','http_failure')
        else:assert ledger.settle(f'run22-{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    before=ledger.usage();rows=ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()
    assert before[0]==242 and existing_plan(tmp_path)==PLAN
    ledger.amend_plan(v19,EVIDENCE)
    assert ledger.usage()==before and ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()==rows
    assert v19['limits']['stage']['calls']-before[0]==32
    assert ledger.request('history-0')['reserve_cost']==114768
    assert ledger.request('run22-9')['reserve_cost']==188496
    ledger.register_run('run23',{})
    with pytest.raises(ValueError,match='stage_run_limit'):ledger.register_run('extra',{})
    for n in range(32):
        ledger.reserve(f'run23-{n}','run23','R','ada',str(n),Reservation(61440,8202,188496))
        assert ledger.settle(f'run23-{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        ledger.reserve('beyond-window','run23','R','ada','extra',Reservation(1,1,10))
    assert ledger.request('run22-9')['status']=='UNKNOWN'
    ledger.close()


def test_v20_preserves_two_settled_failed_analysis_requests_and_unknown_history(tmp_path):
    from ada.cli_gate_a import PLAN_V19,PLAN_V20 as v20
    ledger=history(tmp_path);ledger.amend_plan(PLAN,EVIDENCE);ledger.register_run('run22',{})
    for n in range(10):
        ledger.reserve(f'r22-{n}','run22','R','ada',str(n),Reservation(61440,8202,188496))
        if n==9:ledger.unknown(f'r22-{n}','http_failure')
        else:ledger.settle(f'r22-{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    ledger.amend_plan(PLAN_V19,EVIDENCE);ledger.register_run('run23',{})
    for n in range(2):
        ledger.reserve(f'r23-{n}','run23','R','ada',str(n),Reservation(61440,8202,188496))
        ledger.settle(f'r23-{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    rows=ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall();before=ledger.usage()
    ledger.amend_plan(v20,EVIDENCE)
    assert before[0]==244 and ledger.usage()==before and existing_plan(tmp_path)==v20
    assert ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()==rows
    assert v20['limits']['stage']['calls']-before[0]==32
    assert ledger.request('history-0')['reserve_cost']==114768 and ledger.request('r22-9')['reserve_cost']==188496
    ledger.register_run('run24',{})
    with pytest.raises(ValueError,match='stage_run_limit'):ledger.register_run('extra',{})
    ledger.close()


def test_v21_adds_one_candidate_run_and_seventeen_shared_requests_without_reset(tmp_path):
    from ada.cli_gate_a import PLAN_V19,PLAN_V20,PLAN_V21 as v21
    ledger=history(tmp_path)
    for plan,run,count in ((PLAN,'run22',10),(PLAN_V19,'run23',2),(PLAN_V20,'run24',25)):
        ledger.amend_plan(plan,EVIDENCE);ledger.register_run(run,{})
        for n in range(count):
            request=f'{run}-{n}'
            ledger.reserve(request,run,'R','ada',request,Reservation(61440,8202,188496))
            if run=='run22' and n==9:ledger.unknown(request,'http_failure')
            else:ledger.settle(request,{'input_tokens':1,'output_tokens':1},10,'{}')
    rows=ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall();before=ledger.usage()
    assert before[0]==269 and ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==24
    ledger.amend_plan(v21,EVIDENCE)
    assert ledger.usage()==before and existing_plan(tmp_path)==v21
    assert ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()==rows
    assert v21['max_proposals_per_run']==14 and v21['limits']['stage']['calls']-before[0]==17
    assert v21['limits']['stage']['cost_micros']==10000000
    assert ledger.request('history-0')['reserve_cost']==114768 and ledger.request('run22-9')['reserve_cost']==188496
    ledger.register_run('child25',{'candidate_lineage':{'parent_run_id':'run24'}})
    with pytest.raises(ValueError,match='stage_run_limit'):ledger.register_run('extra',{})
    for n in range(17):
        role='planning_owner' if 14<=n<16 else 'ada'  # Shape repair uses the originating role.
        ledger.reserve(f'child-{n}','child25','R',role,str(n),Reservation(61440,8202,188496))
        ledger.settle(f'child-{n}',{'input_tokens':1,'output_tokens':1},10,'{}')
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        ledger.reserve('extra-request','child25','R','ada','extra',Reservation(1,1,10))
    assert ledger.request('history-0')['status']==ledger.request('run22-9')['status']=='UNKNOWN'
    ledger.close()


def v21_history(tmp_path):
    """Entirely invented requests matching the finite-window starting totals."""
    from ada.cli_gate_a import PLAN_V19,PLAN_V20,PLAN_V21
    ledger=history(tmp_path,cost=36504)
    for plan,run,count in ((PLAN,'run22',10),(PLAN_V19,'run23',2),(PLAN_V20,'run24',25),(PLAN_V21,'run25',7)):
        ledger.amend_plan(plan,EVIDENCE);ledger.register_run(run,{})
        for n in range(count):
            request=f'{run}-{n}'
            ledger.reserve(request,run,'R','ada',request,Reservation(61440,8202,188496))
            if run=='run22' and n==9:
                ledger.unknown(request,'http_failure')
            else:
                cost=7634 if run=='run25' and n==6 else 10
                assert ledger.settle(request,{'input_tokens':1,'output_tokens':(cost-2)//8},cost,'{}')
    assert ledger.db.execute('SELECT count(*) FROM runs').fetchone()[0]==25
    assert ledger.usage()[0]==276 and 10000000-ledger.usage()[3]==1256258
    return ledger


def test_v22_preserves_v21_history_and_adds_only_one_seventeen_request_window(tmp_path):
    from ada.cli_gate_a import PLAN_V21,PLAN_V22 as v22
    ledger=v21_history(tmp_path)
    stale=StageLedger(tmp_path,PLAN_V21)
    rows=ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall();before=ledger.usage()
    assert existing_plan(tmp_path)==PLAN_V21
    ledger.amend_plan(v22,EVIDENCE)
    assert existing_plan(tmp_path)==v22 and ledger.usage()==before
    assert ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall()==rows
    assert v22['limits']['stage']['calls']-before[0]==17
    assert v22['max_proposals_per_run']==14 and v22['max_owner_calls_per_run']==2 and v22['format_repairs']==1
    assert v22['limits']['run']==PLAN_V21['limits']['run']
    assert v22['limits']['requirement']==PLAN_V21['limits']['requirement']
    assert v22['limits']['stage']['cost_micros']==PLAN_V21['limits']['stage']['cost_micros']==10000000
    unchanged=copy.deepcopy(v22)
    for field in ('version','max_runs','limits','all_call_reservations_micros'):
        unchanged[field]=PLAN_V21[field]
    assert unchanged==PLAN_V21
    with pytest.raises(ValueError,match='stage_plan_changed'):
        stale.reserve('stale','run25','R','ada','stale',Reservation(1,1,10))
    stale.close()
    ledger.register_run('child26',{'candidate_lineage':{'parent_run_id':'run24'}})
    with pytest.raises(ValueError,match='stage_run_limit'):ledger.register_run('child27',{})
    # A second application cannot grant another run or erase the first window.
    with pytest.raises(ValueError,match='amendment_finite_window_required'):
        ledger.amend_plan(v22,EVIDENCE)
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==5
    for n in range(17):
        role='planning_owner' if 14<=n<16 else 'ada'
        request=f'child26-{n}' if n<16 else 'child26-0:format:1'
        ledger.reserve(request,'child26','R',role,str(n),Reservation(61440,8202,188496))
        assert ledger.usage()[3]<=10000000
        assert ledger.settle(request,{'input_tokens':1,'output_tokens':1},10,'{}')
    with pytest.raises(ValueError,match='stage_budget_exhausted'):
        ledger.reserve('eighteenth','child26','R','ada','extra',Reservation(1,1,10))
    assert ledger.usage()[0]==293 and ledger.usage()[3]==before[3]+170
    assert ledger.request('history-0')['status']==ledger.request('run22-9')['status']=='UNKNOWN'
    assert ledger.request('history-0')['reserve_cost']==114768 and ledger.request('run22-9')['reserve_cost']==188496
    ledger.close()


def test_v22_unused_call_slots_cannot_spend_unreserved_remaining_currency(tmp_path,monkeypatch):
    from ada.cli_gate_a import PLAN_V22 as v22
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.adapters.cloud import ModelCallError
    from tests.unit.test_gate_a import config
    ledger=v21_history(tmp_path);ledger.amend_plan(v22,EVIDENCE);ledger.register_run('child26',{})
    for n in range(6):
        request=f'expensive-{n}'
        ledger.reserve(request,'child26','R','ada',request,Reservation(61440,8202,188496))
        assert ledger.settle(request,{'input_tokens':61440,'output_tokens':8202},188496,'{}')
    before=ledger.usage()
    assert before[0]==282<293 and 10000000-before[3]==125282<188496
    class NeverSend:
        def post(self,*args):pytest.fail('An unfunded v22 request reached transport')
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    cfg=replace(config(),max_input_tokens=61440,max_input_bytes=60000)
    model=StageAccountedModel(ReadinessModel(cfg,NeverSend()),ledger,'child26',lambda:None)
    with pytest.raises((ValueError,ModelCallError),match='stage_budget_exhausted'):
        model.propose({'role':'ada','specification':{},'documents':{},'observations':[],'state':{}},'unfunded','R')
    assert ledger.request('unfunded') is None and ledger.usage()==before
    assert ledger.request('history-0')['status']==ledger.request('run22-9')['status']=='UNKNOWN'
    ledger.close()


@pytest.mark.parametrize('field',['runs','calls'])
def test_v22_hard_upper_bounds_refuse_an_additional_window(tmp_path,field):
    from ada.cli_gate_a import PLAN_V22 as v22
    ledger=v21_history(tmp_path);before=ledger.usage();altered=copy.deepcopy(v22)
    if field=='runs':altered['max_runs']=27
    else:
        altered['limits']['stage'].update(calls=294,input_tokens=294*61440,output_tokens=294*8202)
        altered['all_call_reservations_micros']=294*188496
    with pytest.raises(ValueError,match='invalid_plan_amendment'):
        ledger.amend_plan(altered,EVIDENCE)
    assert ledger.usage()==before
    assert ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0]==4
    ledger.close()
