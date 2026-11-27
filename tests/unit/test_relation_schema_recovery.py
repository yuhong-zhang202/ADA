"""Exact synthetic prior history; never opens the real stage or calls a provider."""
import copy
import pytest
from ada.state import relation_budget as b
from ada.state import relation_schema_recovery as r
from tests.unit.test_relation_budget import amended,manifest


def failed_history(l):
    for unit,freeze,uses in ((b.CAL,'a'*64,[(1540,4045)]),
                            (b.RETRY,'e'*64,[(1,1),(4413,8657)])):
        run,_,receipt=r.FAILED[unit]
        if unit==b.RETRY:
            b.record_admission(l,'calibration_retry',{'failed_receipt_sha256':r.FAILED[b.CAL][2],
                'prior_freeze':'a'*64,'new_freeze':freeze,'classification':'verified_workflow_defect',
                **{k:'f'*64 for k in ('diagnosis_sha256','offline_test_sha256','dedicated_review_sha256')}})
        m=manifest(l,unit,run);m['relation_workflow_freeze']=freeze;l.register_run(run,m)
        for i,(inp,out) in enumerate(uses):
            rid=f'{run}:ada:{i}';l.reserve(rid,run,'R','ada','p',b.amount(b.SCHEDULES[unit][i]))
            l.settle(rid,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
        b.record_terminal(l,run,False,receipt)
    assert l.usage()==r.BASELINE and b.sha(l.plan)==r.PRIOR_PLAN_SHA256
    return l


def new_manifest(l,unit=b.RECOVERY,run=None):
    m=manifest(l,unit,run);m['relation_workflow_freeze']='f'*64
    m['schema_recovery_authorization']=r.AUTHORIZATION
    return m


def test_exact_amendment_keeps_history_limits_and_unknown(tmp_path):
    l=failed_history(amended(tmp_path))
    rows=l.db.execute('SELECT * FROM requests').fetchall()
    old=copy.deepcopy(l.plan);p=r.upgrade_plan(old)
    assert p['limits']==old['limits'] and p['max_runs']==57
    assert b.cost(b.RECOVERY)==1491920
    assert r.BASELINE[3]+b.cost(b.RECOVERY)+b.remaining_protected(l)==33499132
    assert r.BASELINE[3]+p['schema_recovery_remaining_reservations_micros']==37061356
    l.amend_plan(p,r.AUTHORIZATION)
    assert l.usage()==r.BASELINE and l.db.execute('SELECT * FROM requests').fetchall()==rows
    assert dict(l.db.execute('SELECT status,count(*) FROM requests GROUP BY status'))=={'SETTLED':384,'UNKNOWN':2}
    with pytest.raises(ValueError,match='prior_plan_changed'):l.amend_plan(p,r.AUTHORIZATION)
    l.close()


@pytest.mark.parametrize('change',['history','receipt','authorization','limits'])
def test_changed_history_receipt_or_limits_denied(tmp_path,change):
    l=failed_history(amended(tmp_path));p=r.upgrade_plan(l.plan);e=r.AUTHORIZATION
    if change=='history':l.db.execute("UPDATE requests SET actual_cost=actual_cost+1 WHERE id='old-comp-52'")
    if change=='receipt':l.db.execute("UPDATE relation_results SET receipt_sha256=? WHERE unit=?",('a'*64,b.RETRY))
    if change=='authorization':e={}
    if change=='limits':p['limits']['stage']['calls']+=1
    with pytest.raises(ValueError):l.amend_plan(p,e)
    assert 'schema_recovery_authorization' not in l.plan;l.close()


def test_requires_approval_new_freeze_and_success_before_formal(tmp_path):
    l=failed_history(amended(tmp_path))
    with pytest.raises(ValueError,match='not_authorized'):l.register_run(b.RECOVERY,new_manifest(l))
    l.amend_plan(r.upgrade_plan(l.plan),r.AUTHORIZATION)
    m=new_manifest(l);m['relation_workflow_freeze']='e'*64
    with pytest.raises(ValueError,match='new_freeze'):l.register_run(b.RECOVERY,m)
    with pytest.raises(ValueError,match='calibration_required'):l.register_run(b.FORMAL[0],new_manifest(l,b.FORMAL[0]))
    l.register_run(b.RECOVERY,new_manifest(l))
    with pytest.raises(ValueError,match='format_not_allowed'):b.request_config(l,b.RECOVERY,f'{b.RECOVERY}:ada:0:format:1')
    for i,c in enumerate(b.CAPS):
        rid=f'{b.RECOVERY}:ada:{i}';l.reserve(rid,b.RECOVERY,'R','ada','p',b.amount(c))
        l.settle(rid,{'input_tokens':1,'output_tokens':1},10,'{}')
    b.record_terminal(l,b.RECOVERY,True,'1'*64)
    with pytest.raises(ValueError,match='slot_exhausted'):b.request_config(l,b.RECOVERY,f'{b.RECOVERY}:ada:5')
    with pytest.raises(ValueError,match='already_registered'):l.register_run('reset',new_manifest(l,run='reset'))
    l.register_run(b.FORMAL[0],new_manifest(l,b.FORMAL[0]));l.close()


def test_failed_recovery_cannot_unlock_formal_or_repeat(tmp_path):
    l=failed_history(amended(tmp_path));l.amend_plan(r.upgrade_plan(l.plan),r.AUTHORIZATION)
    l.register_run(b.RECOVERY,new_manifest(l));b.record_terminal(l,b.RECOVERY,False,'1'*64)
    with pytest.raises(ValueError,match='calibration_required'):l.register_run(b.FORMAL[0],new_manifest(l,b.FORMAL[0]))
    with pytest.raises(ValueError,match='already_registered'):l.register_run('retry',new_manifest(l,run='retry'))
    l.close()


def test_recovery_protects_whole_remaining_run_and_experiment(tmp_path):
    l=failed_history(amended(tmp_path));l.amend_plan(r.upgrade_plan(l.plan),r.AUTHORIZATION)
    l.register_run(b.RECOVERY,new_manifest(l))
    l.db.execute("UPDATE requests SET actual_cost=actual_cost+7000000 WHERE id='old-comp-52'")
    with pytest.raises(ValueError,match='future_reserve_unfunded'):
        l.reserve(f'{b.RECOVERY}:ada:0',b.RECOVERY,'R','ada','p',b.amount(20000))
    l.close()
