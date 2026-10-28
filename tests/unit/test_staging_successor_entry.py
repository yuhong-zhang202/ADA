"""New contract is selected by the approved frozen host plan only."""
import copy
import json
from types import SimpleNamespace
import pytest
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as policy
from tests.unit.test_priority_entry import frozen, seeded

@pytest.mark.parametrize('unit',[policy.QUALIFICATION,policy.FULL])
def test_staged_manifest_keeps_all_existing_safety_policies(unit):
    source=SimpleNamespace(version='neutral');knowledge=SimpleNamespace(documents={'analysis-method':{}},identity={})
    ledger=SimpleNamespace(plan={})
    old={'code':{},'audit_successor':{},'mapping_successor':{},'reference_successor':{}}
    prior=entry.manifest_for(ledger,old,unit,source,knowledge)
    current=entry.manifest_for(ledger,dict(old,staging_successor={}),unit,source,knowledge)
    assert prior['relation_reasoning']=='relation-reasoning-v2'
    assert current['relation_reasoning']=='relation-reasoning-v3'
    for key in ('audit_policy','mapping_policy','reference_policy','validation_scope','contract_repair'):
        assert current[key]==prior[key]
    if unit==policy.FULL:assert current['independent_acceptance_required'] is True


def test_staging_freeze_binds_materials_and_new_token_caps(frozen,tmp_path,monkeypatch):
    from ada.state import staging_successor_bridge as bridge
    ledger,path,*_=frozen
    old=json.loads(path.read_bytes());current=copy.deepcopy(old)
    current['staging_successor']={'old_freeze':old,'prior_snapshot':{}}
    current['proposed_policy']['staging_successor']=copy.deepcopy(policy.STAGING_SUCCESSOR)
    for key in ('max_stage_input_tokens','max_stage_output_tokens'):
        current['proposed_policy'][key]=policy.STAGING_SUCCESSOR[key]
    monkeypatch.setattr(bridge,'OLD_FREEZE',digest(old))
    monkeypatch.setattr(entry,'staging_approval',lambda root:None)
    path.write_text(json.dumps(current))
    assert entry.load_freeze(tmp_path,path)==current
    current['proposed_policy']['max_stage_input_tokens']+=1
    path.write_text(json.dumps(current))
    with pytest.raises(ValueError,match='policy_changed'):entry.load_freeze(tmp_path,path)


def test_different_predecessor_rejected_before_reading_ledger(tmp_path,monkeypatch):
    old=tmp_path/'old.json';old.write_text('{}')
    def forbidden(*a,**k):raise AssertionError('unexpected ledger access')
    monkeypatch.setattr(entry,'ReadOnlyLedger',forbidden)
    with pytest.raises(ValueError,match='old_freeze_changed'):
        entry.prepare_staging_successor(tmp_path,tmp_path,tmp_path/'new.json',old,tmp_path)


def test_authorization_is_required_before_preparing(monkeypatch,tmp_path):
    from ada.state import priority_delivery_runtime as runtime
    monkeypatch.setattr(runtime,'STAGING_AUTHORIZATION',None)
    with pytest.raises(PermissionError,match='not_authorized'):entry.staging_approval(tmp_path)
