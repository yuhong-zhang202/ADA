import copy
import json

import pytest

from ada.cli_gate_a import PLAN, PLAN_V21
from ada.state.control import Reservation
from ada.state.stage import StageLedger
from ada.state import gate_a_pilot_budget as pilot


def history(path):
    ledger=StageLedger(path,PLAN_V21)
    for i in range(28):ledger.db.execute('INSERT INTO runs VALUES(?,?)',(f'old-{i}','{}'))
    for i,(key,(cost,actual,error)) in enumerate(pilot.OLD_UNKNOWNS.items()):
        ledger.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (key,'old-0','R','ada','old','UNKNOWN',24576 if i==0 else 61440,8202,cost,
             None,None,actual,None,error))
    for i in range(308):
        inp=5300 if i<307 else 1658751-307*5300
        out=2700 if i<307 else 835126-307*2700
        cost=46000 if i<307 else 14373486-307*46000
        ledger.db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (f'old-request-{i}',f'old-{i%28}','R','ada','old','SETTLED',61440,8202,1032552,
             inp,out,cost,'{}',None))
    ledger.db.execute('UPDATE plan SET body=?',(json.dumps(PLAN,sort_keys=True),))
    ledger.plan=copy.deepcopy(PLAN)
    assert ledger.usage()==pilot.BASELINE
    return ledger


def manifest(plan,arm):
    p=copy.deepcopy(plan);p['max_proposals_per_run']=pilot.ARMS[arm]
    return {'plan':p,'model_config':pilot.expected_config(),'budget_window':arm,
            'pilot_authorization':pilot.AUTHORIZATION}


def test_exact_amendment_preserves_history_and_full_window_funding(tmp_path):
    ledger=history(tmp_path)
    before=ledger.db.execute('SELECT * FROM requests').fetchall()
    new=pilot.upgrade_plan(ledger.plan)
    with pytest.raises(ValueError,match='invalid_pilot_amendment'):
        ledger.amend_plan(dict(new,budget_cny='23.00'),pilot.AUTHORIZATION)
    ledger.amend_plan(new,pilot.AUTHORIZATION)
    assert ledger.usage()==pilot.BASELINE
    assert ledger.db.execute('SELECT * FROM requests').fetchall()==before
    assert new['limits']['stage']['calls']==319 and new['max_runs']==30
    assert 22000000-ledger.usage()[3]-9*pilot.AMOUNT.cost_micros==20938
    ledger.close()
    with pytest.raises(ValueError,match='requires_original_stage_history'):
        StageLedger(tmp_path/'new',new)


def test_both_arm_caps_exact_tariff_and_old_config_denied(tmp_path):
    ledger=history(tmp_path);ledger.amend_plan(pilot.upgrade_plan(ledger.plan),pilot.AUTHORIZATION)
    for arm,limit in pilot.ARMS.items():
        m=manifest(ledger.plan,arm);ledger.register_run(arm,m)
        ledger.validate_model(arm,pilot.expected_config())
        with pytest.raises(ValueError,match='request_model_config_changed'):
            ledger.validate_model(arm,dict(pilot.expected_config(),max_input_tokens=61440))
        with pytest.raises(ValueError,match='pilot_request_reservation_mismatch'):
            ledger.reserve(arm+'cheap',arm,'R','ada','p',Reservation(1,1,1))
        with pytest.raises(ValueError,match='pilot_request_reservation_mismatch'):
            ledger.reserve(arm+'owner',arm,'R','planning_owner','p',pilot.AMOUNT)
        for i in range(limit):
            request=f'{arm}-{i}'
            ledger.reserve(request,arm,'R','ada','p',pilot.AMOUNT)
            assert ledger.settle(request,{'input_tokens':43008,'output_tokens':8202},811368,'{}')
        with pytest.raises(ValueError,match='pilot_arm_exhausted'):
            ledger.reserve(arm+'extra',arm,'R','ada','p',pilot.AMOUNT)
    assert ledger.usage()[0]==319 and ledger.usage()[3]==21979062
    assert ledger.db.execute('SELECT count(*) FROM request_pricing').fetchone()[0]==9
    ledger.close()


def test_new_unknown_blocks_both_arms_but_retains_old_unknowns(tmp_path):
    ledger=history(tmp_path);ledger.amend_plan(pilot.upgrade_plan(ledger.plan),pilot.AUTHORIZATION)
    ledger.register_run('control',manifest(ledger.plan,'control'))
    with pytest.raises(ValueError,match='pilot_arm_already_registered'):
        ledger.register_run('duplicate',manifest(ledger.plan,'control'))
    ledger.reserve('timeout','control','R','ada','p',pilot.AMOUNT)
    ledger.unknown('timeout','timeout_unknown')
    with pytest.raises(ValueError,match='pilot_new_or_changed_unknown'):
        ledger.register_run('enhanced',manifest(ledger.plan,'enhanced'))
    with pytest.raises(ValueError,match='pilot_new_or_changed_unknown'):
        ledger.reserve('retry','control','R','ada','p',pilot.AMOUNT)
    assert ledger.usage()[3]==pilot.BASELINE[3]+811368
    ledger.close()


def test_known_failed_response_is_charged_without_retry(tmp_path):
    ledger=history(tmp_path);ledger.amend_plan(pilot.upgrade_plan(ledger.plan),pilot.AUTHORIZATION)
    ledger.register_run('control',manifest(ledger.plan,'control'))
    ledger.reserve('bad','control','R','ada','p',pilot.AMOUNT)
    ledger.settle('bad',{'input_tokens':100,'output_tokens':100,'error':'invalid_proposal'},4800,'bad')
    with pytest.raises(ValueError,match='pilot_failed_arm_no_retry'):
        ledger.reserve('retry','control','R','ada','p',pilot.AMOUNT)
    ledger.register_run('enhanced',manifest(ledger.plan,'enhanced'))
    assert ledger.usage()[3]==pilot.BASELINE[3]+4800
    ledger.close()
