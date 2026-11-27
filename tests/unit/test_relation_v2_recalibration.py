"""Finite comprehensive recalibration, exact cumulative predecessor and no reset."""
import copy
import pytest
from ada.state import relation_budget as b
from ada.state import relation_v2_recalibration as r
from tests.unit.test_relation_v2_window import v2_ledger,v2_manifest,qualification


def history(l):
    run,_,receipt=r.FAILED[b.V2_CAL]
    l.register_run(run,v2_manifest(l,run=run))
    for i,(inp,out) in enumerate(zip((3000,3000,3000,4411),(4000,4000,4000,4311))):
        rid=f'{run}:ada:{i}';l.reserve(rid,run,'R','ada','p',b.amount(b.CAPS[i]))
        l.settle(rid,{'input_tokens':inp,'output_tokens':out},inp*2+out*8,'{}')
    b.record_terminal(l,run,False,receipt)
    assert l.usage()==r.BASELINE and b.sha(l.plan)==r.PRIOR_PLAN_SHA256
    return l


def manifest(l,unit=b.V2_RECAL):
    m=v2_manifest(l,unit);m.update(relation_v2_recalibration_authorization=r.AUTHORIZATION,relation_workflow_freeze='3'*64)
    return m


def finish(l,unit):
    l.register_run(unit,manifest(l,unit))
    for i,cap in enumerate(b.SCHEDULES[unit]):
        rid=f'{unit}:ada:{i}';l.reserve(rid,unit,'R','ada','p',b.amount(cap))
        l.settle(rid,{'input_tokens':1,'output_tokens':1},10,'{}')
    b.record_terminal(l,unit,True,'d'*64)


def test_complete_conditional_sequence_fits_finite_totals(tmp_path):
    l=history(v2_ledger(tmp_path));rows={t:l.db.execute('SELECT * FROM '+t).fetchall() for t in ('runs','requests','request_pricing','relation_results')}
    p=r.upgrade_plan(l.plan)
    assert p['max_runs']==59 and p['limits']['stage']['calls']==441
    assert r.BASELINE[3]+p['relation_v2_recalibration_reservations_micros']==37256402
    l.amend_plan(p,r.AUTHORIZATION)
    for t,old in rows.items():assert l.db.execute('SELECT * FROM '+t).fetchall()==old
    for u in (b.V2_RECAL,*b.PROTECTED):finish(l,u)
    q=qualification(l,'3'*64);b.record_admission(l,'full_scope_qualification',q);finish(l,b.FULL)
    assert l.usage()[0]==441 and l.db.execute('SELECT count(*) FROM runs').fetchone()[0]==59
    assert dict(l.db.execute('SELECT status,count(*) FROM requests GROUP BY status'))=={'UNKNOWN':2,'SETTLED':439}
    l.close()


@pytest.mark.parametrize('fault',['history','receipt','authority','overspend','unapproved','old_unit','old_freeze','failure','slots','own_reserve'])
def test_limits_and_historical_failure_cannot_be_bypassed(tmp_path,fault):
    l=history(v2_ledger(tmp_path));p=r.upgrade_plan(l.plan)
    if fault in ('history','receipt','authority','overspend'):
        auth=r.AUTHORIZATION
        if fault=='history':l.db.execute("UPDATE requests SET actual_cost=actual_cost+1 WHERE id='old-comp-52'")
        if fault=='receipt':l.db.execute('UPDATE relation_results SET receipt_sha256=? WHERE unit=?',('1'*64,b.V2_CAL))
        if fault=='authority':auth={}
        if fault=='overspend':p['limits']['stage']['cost_micros']+=1
        with pytest.raises(ValueError):l.amend_plan(p,auth)
    elif fault=='unapproved':
        with pytest.raises(ValueError):l.register_run(b.V2_RECAL,manifest(l))
    else:
        l.amend_plan(p,r.AUTHORIZATION)
        if fault=='old_unit':
            with pytest.raises(ValueError):l.register_run(b.V2_CAL,manifest(l,b.V2_CAL))
        elif fault=='old_freeze':
            m=manifest(l);m['relation_workflow_freeze']='2'*64
            with pytest.raises(ValueError):l.register_run(b.V2_RECAL,m)
        else:
            l.register_run(b.V2_RECAL,manifest(l))
            if fault=='failure':
                b.record_terminal(l,b.V2_RECAL,False,'a'*64)
                with pytest.raises(ValueError,match='calibration_required'):l.register_run(b.FORMAL[0],manifest(l,b.FORMAL[0]))
            elif fault=='slots':
                for suffix in (':ada:5',':ada:0:format:1'):
                    with pytest.raises(ValueError):b.request_config(l,b.V2_RECAL,b.V2_RECAL+suffix)
            else:
                l.db.execute("UPDATE requests SET actual_cost=actual_cost+7000000 WHERE id='old-comp-52'")
                with pytest.raises(ValueError,match='future_reserve'):l.reserve(b.V2_RECAL+':ada:0',b.V2_RECAL,'R','ada','p',b.amount(20000))
    l.close()
