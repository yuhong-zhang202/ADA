"""Real entrypoint, original graph and temporary ledger for renewed window."""
import json
import pytest
from ada.adapters.catalog import digest
from ada.state import relation_budget as b
from ada.state import relation_v2_recalibration as r
from ada.state.stage import StageLedger
from scripts import run_relation_comparison as live
from tests.integration.test_relation_v2_runner import window
from tests.integration.test_relation_runner import setup,fake
from tests.unit.test_relation_v2_recalibration import history
from tests.unit.test_relation_v2_window import qualification


@pytest.fixture
def recalibrated(window):
    env,w,stage=window;l=StageLedger(stage,live.read_plan(stage));history(l)
    l.amend_plan(r.upgrade_plan(l.plan),r.AUTHORIZATION);l.close()
    return env,w,stage


def test_actual_new_window_all_fifty_slots_and_replay(recalibrated,monkeypatch):
    env,w,stage=recalibrated;captures=fake(monkeypatch)
    for unit in (b.V2_RECAL,*b.PROTECTED):assert live.execute(env,w,stage,unit)['complete']
    l=StageLedger(stage,live.read_plan(stage));f=json.loads((w/'freeze.json').read_bytes())
    q=qualification(l,f['workflow_sha256']);q['experiment_freeze']=digest(f)
    q['result_hashes']={u:digest(json.loads((w/'runs'/u/'result.json').read_bytes())) for u in b.PROTECTED}
    b.record_admission(l,'full_scope_qualification',q);l.close()
    assert live.execute(env,w,stage,b.FULL)['complete']
    assert len(captures)==50
    for unit in (b.V2_RECAL,b.FULL):assert live.execute(env,w,stage,unit,resume=True)['api_calls']==0
    l=StageLedger(stage,live.read_plan(stage));assert l.usage()[0]==441;l.close()


def test_new_failure_stays_terminal(recalibrated,monkeypatch):
    env,w,stage=recalibrated;captures=fake(monkeypatch,malformed=True)
    assert not live.execute(env,w,stage,b.V2_RECAL)['complete']
    assert live.execute(env,w,stage,b.V2_RECAL,resume=True)['api_calls']==0
    with pytest.raises(ValueError,match='calibration_required'):live.execute(env,w,stage,b.FORMAL[0])
    assert len(captures)==1
