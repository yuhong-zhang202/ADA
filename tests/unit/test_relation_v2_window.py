"""Exact synthetic predecessor history; no real ledger or provider."""
import copy
import pytest
from ada.state import relation_budget as b
from ada.state import relation_schema_recovery as recovery
from ada.state import relation_v2_window as v2
from tests.unit.test_relation_budget import amended, manifest
from tests.unit.test_relation_schema_recovery import failed_history, new_manifest as recovery_manifest


def v2_history(ledger):
    failed_history(ledger)
    ledger.amend_plan(recovery.upgrade_plan(ledger.plan), recovery.AUTHORIZATION)
    run, _, receipt = v2.FAILED[b.RECOVERY]
    ledger.register_run(run, recovery_manifest(ledger, run=run))
    rid = run + ':ada:0'
    ledger.reserve(rid, run, 'R', 'ada', 'p', b.amount(20000))
    ledger.settle(rid, {'input_tokens': 1540, 'output_tokens': 4332}, 37736, '{}')
    b.record_terminal(ledger, run, False, receipt)
    assert ledger.usage() == v2.BASELINE and b.sha(ledger.plan) == v2.PRIOR_PLAN_SHA256
    return ledger


def v2_ledger(path):
    ledger = v2_history(amended(path))
    ledger.amend_plan(v2.upgrade_plan(ledger.plan), v2.AUTHORIZATION)
    return ledger


def v2_manifest(ledger, unit=b.V2_CAL, run=None):
    m = manifest(ledger, unit, run)
    m.update(schema_recovery_authorization=recovery.AUTHORIZATION,
             relation_v2_authorization=v2.AUTHORIZATION, relation_workflow_freeze='2' * 64)
    if b.arm(unit) == 'N': m['relation_reasoning'] = 'relation-reasoning-v2'
    return m


def finish(ledger, unit, expensive=False):
    ledger.register_run(unit, v2_manifest(ledger, unit))
    for index, cap in enumerate(b.SCHEDULES[unit]):
        rid = f'{unit}:ada:{index}'
        ledger.validate_model(unit, b.expected_config(cap, b.seed(unit)), rid)
        ledger.reserve(rid, unit, 'R', 'ada', 'p', b.amount(cap))
        inp, out = (cap, 12298) if expensive else (1, 1)
        ledger.settle(rid, {'input_tokens': inp, 'output_tokens': out}, inp * 2 + out * 8, '{}')
    b.record_terminal(ledger, unit, True, 'd' * 64)


def test_increment_preserves_rows_unknown_and_limits(tmp_path):
    l = v2_history(amended(tmp_path)); old = copy.deepcopy(l.plan)
    rows = {table:l.db.execute('SELECT * FROM ' + table).fetchall()
            for table in ('runs', 'requests', 'request_pricing', 'relation_results')}
    p = v2.upgrade_plan(old)
    assert p['limits'] == old['limits'] and p['max_runs'] == 58 and p['format_repairs'] == 0
    assert v2.BASELINE[3] + p['relation_v2_remaining_reservations_micros'] == 37099092
    assert sum(len(b.SCHEDULES[u]) for u in v2.UNITS) == 50
    l.amend_plan(p, v2.AUTHORIZATION)
    assert l.usage() == v2.BASELINE
    for table, before in rows.items(): assert l.db.execute('SELECT * FROM ' + table).fetchall() == before
    assert dict(l.db.execute('SELECT status,count(*) FROM requests GROUP BY status')) == {'SETTLED':385,'UNKNOWN':2}
    with pytest.raises(ValueError, match='prior_plan_changed'): l.amend_plan(p, v2.AUTHORIZATION)
    l.close()


@pytest.mark.parametrize('fault', ['history', 'receipt', 'limits', 'authority'])
def test_amendment_requires_exact_approved_baseline(tmp_path, fault):
    l=v2_history(amended(tmp_path)); p=v2.upgrade_plan(l.plan); authority=v2.AUTHORIZATION
    if fault=='history': l.db.execute("UPDATE requests SET actual_cost=actual_cost+1 WHERE id='old-comp-52'")
    elif fault=='receipt': l.db.execute('UPDATE relation_results SET receipt_sha256=? WHERE unit=?', ('a'*64,b.RECOVERY))
    elif fault=='limits': p['limits']['stage']['calls']+=1
    else: authority={}
    with pytest.raises(ValueError): l.amend_plan(p,authority)
    assert 'relation_v2_authorization' not in l.plan
    l.close()


@pytest.mark.parametrize('fault', ['v1', 'missing_authority', 'old_freeze', 'old_cal', 'old_retry', 'old_recovery'])
def test_no_mixed_contract_or_old_run_revival(tmp_path, fault):
    l=v2_ledger(tmp_path); m=v2_manifest(l)
    if fault=='v1': m['relation_reasoning']='relation-reasoning-v1'
    elif fault=='missing_authority': m.pop('relation_v2_authorization')
    elif fault=='old_freeze': m['relation_workflow_freeze']='f'*64
    else: m=v2_manifest(l, {'old_cal':b.CAL,'old_retry':b.RETRY,'old_recovery':b.RECOVERY}[fault])
    with pytest.raises(ValueError): l.register_run(m['relation_run_id'],m)
    l.close()


def test_unapproved_v2_and_failed_calibration_never_unlock_formal(tmp_path):
    l=v2_history(amended(tmp_path))
    with pytest.raises(ValueError,match='not_authorized'): l.register_run('new',v2_manifest(l,run='new'))
    l.amend_plan(v2.upgrade_plan(l.plan),v2.AUTHORIZATION)
    with pytest.raises(ValueError,match='calibration_required'): l.register_run(b.FORMAL[0],v2_manifest(l,b.FORMAL[0]))
    l.register_run(b.V2_CAL,v2_manifest(l)); b.record_terminal(l,b.V2_CAL,False,'1'*64)
    with pytest.raises(ValueError,match='calibration_required'): l.register_run(b.FORMAL[0],v2_manifest(l,b.FORMAL[0]))
    with pytest.raises(ValueError,match='already_registered'): l.register_run('again',v2_manifest(l,run='again'))
    l.close()


def test_calibration_slots_and_own_remaining_funds_protected(tmp_path):
    l=v2_ledger(tmp_path);l.register_run(b.V2_CAL,v2_manifest(l))
    with pytest.raises(ValueError,match='format_not_allowed'): b.request_config(l,b.V2_CAL,b.V2_CAL+':ada:0:format:1')
    with pytest.raises(ValueError,match='slot_exhausted'): b.request_config(l,b.V2_CAL,b.V2_CAL+':ada:5')
    l.db.execute("UPDATE requests SET actual_cost=actual_cost+7000000 WHERE id='old-comp-52'")
    with pytest.raises(ValueError,match='future_reserve_unfunded'):
        l.reserve(b.V2_CAL+':ada:0',b.V2_CAL,'R','ada','p',b.amount(20000))
    l.close()


def qualification(l, freeze='2'*64):
    return {'qualified_arm':'N','experiment_freeze':'b'*64,'workflow_freeze':freeze,
        'unresolved':0,'material_errors':0,'key_conditions_complete':True,'diagnostics_passed':4,
        'both_arms_all_passed':False,'result_hashes':{u:'d'*64 for u in b.PROTECTED},
        'review_a_sha256':'1'*64,'review_b_sha256':'2'*64,'resolution_sha256':'3'*64}


@pytest.mark.parametrize('expensive', [False, True])
def test_full_scope_is_quality_and_funding_conditional(tmp_path, expensive):
    l=v2_ledger(tmp_path); finish(l,b.V2_CAL,expensive)
    for unit in b.PROTECTED: finish(l,unit,expensive)
    with pytest.raises(ValueError,match='qualification_required'): l.register_run(b.FULL,v2_manifest(l,b.FULL))
    b.record_admission(l,'full_scope_qualification',qualification(l))
    if expensive:
        with pytest.raises(ValueError,match='buffer_unfunded'): l.register_run(b.FULL,v2_manifest(l,b.FULL))
    else:
        finish(l,b.FULL)
        assert l.usage()[0]==437
    l.close()
