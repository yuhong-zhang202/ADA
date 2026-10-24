"""Portable synthetic history; no original ledger or network access."""
import copy
import json
from dataclasses import asdict

import pytest

from ada.state import delivery_comparison_budget as budget, gate_a_recovery_budget as recovery
from ada.state.stage import StageLedger
from ada.state.control import Reservation
from tests.unit.test_gate_a_recovery_budget import ready


def history(path):
    ledger = ready(path)
    ledger.amend_plan(recovery.upgrade_plan(ledger.plan), recovery.AUTHORIZATION)
    ledger.db.execute('INSERT INTO runs VALUES(?,?)', ('historical-recovery','{}'))
    difference = tuple(a-b for a,b in zip(budget.BASELINE, ledger.usage()))
    for i in range(14):
        totals = (0,0,0) if i<13 else difference[1:]
        ledger.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'recovery-{i}','historical-recovery','R','ada','old','SETTLED',61440,8202,1032552,*totals,'{}',None))
    assert ledger.usage() == budget.BASELINE
    return ledger


def manifest(plan, unit):
    p = copy.deepcopy(plan); arm = 'C' if unit.startswith('calibration') else unit[-1]
    p['max_proposals_per_run'] = 8 if arm=='C' else 5
    return {'plan':p,'budget_window':unit,'model_config':budget.expected_config(1730 if unit.startswith('V1R-') else 1729),
        'comparison_authorization':budget.AUTHORIZATION,'comparison_freeze':'a'*64,
        'reference_delivery':{'version':'reference-delivery-v1','arm':arm},
        'validation_scope':{'deep_clause_ids':['S1','S2']},
        **{k:True for k in ('requirement_analysis','requirement_traceability','clause_drafting','clause_requirement_review')}}


def amended(path):
    ledger = history(path)
    ledger.amend_plan(budget.upgrade_plan(ledger.plan), budget.AUTHORIZATION)
    return ledger


def test_incremental_plan_preserves_history_and_forbids_reset(tmp_path):
    ledger = history(tmp_path); before=ledger.db.execute('SELECT * FROM requests').fetchall()
    p=budget.upgrade_plan(ledger.plan)
    with pytest.raises(ValueError,match='invalid_comparison_amendment'):
        ledger.amend_plan(dict(p,max_runs=44),budget.AUTHORIZATION)
    ledger.amend_plan(p,budget.AUTHORIZATION)
    assert ledger.usage()==budget.BASELINE and before==ledger.db.execute('SELECT * FROM requests').fetchall()
    assert budget.BASELINE[3]+62*budget.AMOUNT.cost_micros==38192978
    with pytest.raises(ValueError,match='requires_original_stage_history'):
        StageLedger(tmp_path/'reset',p)
    ledger.close()


def test_comparison_configuration_matches_reserved_tariff_and_only_opt_in_capacity():
    from scripts.delivery_comparison_preflight import configuration
    from ada.state.gate_a_budget import normalize
    from dataclasses import replace
    c=configuration(live=True)
    assert normalize(asdict(c))==budget.expected_config()
    assert c.estimated_cost_micros(c.max_input_tokens,c.output_reservation_tokens)==budget.AMOUNT.cost_micros
    with pytest.raises(ValueError,match='invalid_cloud_config'):
        replace(c,version='unapproved-capacity')


def test_calibration_and_formal_order_duplicate_and_configuration_gates(tmp_path):
    l=amended(tmp_path)
    with pytest.raises(ValueError,match='comparison_calibration_required'):
        l.register_run('premature',manifest(l.plan,'D-B'))
    l.register_run('cal',manifest(l.plan,'calibration'))
    with pytest.raises(ValueError,match='comparison_unit_already_registered'):
        l.register_run('duplicate',manifest(l.plan,'calibration'))
    l.reserve('cal:0','cal','R','ada','p',budget.AMOUNT)
    l.settle('cal:0',{'input_tokens':1,'output_tokens':1},10,'{}')
    budget.record_terminal(l,'cal',True,'b'*64)
    with pytest.raises(ValueError,match='comparison_formal_order'):
        l.register_run('wrong-order',manifest(l.plan,'V1-C'))
    l.register_run('B',manifest(l.plan,'D-B'))
    with pytest.raises(ValueError,match='request_model_config_changed'):
        l.validate_model('B',dict(budget.expected_config(),max_input_tokens=100001))
    with pytest.raises(ValueError,match='comparison_request_reservation_mismatch'):
        l.reserve('bad','B','R','ada','p',Reservation(1,1,1))
    l.close()


def test_calibration_cannot_consume_formal_full_reserve(tmp_path):
    l=amended(tmp_path); l.register_run('cal',manifest(l.plan,'calibration'))
    for i in range(8):
        l.reserve(f'cal:{i}','cal','R','ada','p',budget.AMOUNT)
        usage={'input_tokens':100000,'output_tokens':12298}
        if i<2:usage['error']='invalid_proposal'
        l.settle(f'cal:{i}',usage,298384,'{}')
        if i<2:
            l.reserve(f'cal:{i}:format:1','cal','R','ada','repair',budget.AMOUNT)
            l.settle(f'cal:{i}:format:1',{'input_tokens':100000,'output_tokens':12298},298384,'{}')
    budget.record_terminal(l,'cal',False,'b'*64)
    # Six requests would fit, but the whole eight-request retry must be funded.
    with pytest.raises(ValueError,match='comparison_retry_window_unfunded'):
        l.register_run('retry',manifest(l.plan,'calibration-retry'))
    assert l.usage()[3]+52*298384<=40000000
    l.close()


def test_new_unknown_blocks_without_releasing_original_reserves(tmp_path):
    l=amended(tmp_path);l.register_run('cal',manifest(l.plan,'calibration'))
    l.reserve('timeout','cal','R','ada','p',budget.AMOUNT);l.unknown('timeout','timeout_unknown')
    with pytest.raises(ValueError,match='pilot_new_or_changed_unknown'):
        l.reserve('another','cal','R','ada','p',budget.AMOUNT)
    assert l.usage()[3]==budget.BASELINE[3]+298384
    l.close()


def test_incomplete_calibration_never_implies_unreviewed_retry(tmp_path):
    l=amended(tmp_path);l.register_run('cal',manifest(l.plan,'calibration'))
    budget.record_terminal(l,'cal',False,'b'*64)
    for freeze in ('a'*64,'c'*64):
        candidate=manifest(l.plan,'calibration-retry');candidate['comparison_freeze']=freeze
        with pytest.raises(ValueError,match='comparison_retry_requires_reviewed_mechanism_fix'):
            l.register_run('retry',candidate)
    assert l.usage()==budget.BASELINE
    l.close()
