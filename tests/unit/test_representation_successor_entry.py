"""Entry selection and frozen material boundaries; real copy audit is separate."""
import copy
import json
from types import SimpleNamespace
import pytest
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as policy,priority_delivery_runtime as runtime
from tests.unit.test_priority_entry import frozen,seeded


@pytest.mark.parametrize('unit',[policy.QUALIFICATION,policy.FULL])
def test_representation_manifest_retains_route_safety(unit):
    source=SimpleNamespace(version='neutral');knowledge=SimpleNamespace(documents={'analysis-method':{}},identity={})
    ledger=SimpleNamespace(plan={})
    old={'code':{},'audit_successor':{},'mapping_successor':{},'reference_successor':{},'staging_successor':{}}
    prior=entry.manifest_for(ledger,old,unit,source,knowledge)
    new=entry.manifest_for(ledger,dict(old,representation_successor={}),unit,source,knowledge)
    assert new['normal_source_review']=='normal-source-review-v1'
    assert new['relation_representation']=='shared-context-fields-v1'
    for key in ('relation_reasoning','audit_policy','mapping_policy','reference_policy','validation_scope','contract_repair'):
        assert new[key]==prior[key]
    if unit==policy.FULL:assert new['independent_acceptance_required'] is True


def test_freeze_binds_new_policy_and_unchanged_full_materials(frozen,tmp_path,monkeypatch):
    from ada.state import representation_successor_bridge as bridge
    ledger,path,*_=frozen;old=json.loads(path.read_bytes());current=copy.deepcopy(old)
    current['representation_successor']={'old_freeze':old,'prior_snapshot':{}}
    current['proposed_policy']['representation_successor']=copy.deepcopy(policy.REPRESENTATION_SUCCESSOR)
    for key in ('max_stage_input_tokens','max_stage_output_tokens'):
        current['proposed_policy'][key]=policy.REPRESENTATION_SUCCESSOR[key]
    monkeypatch.setattr(bridge,'OLD_FREEZE',digest(old))
    monkeypatch.setattr(entry,'representation_approval',lambda root:None)
    monkeypatch.setattr(entry,'representation_qualification',lambda record:None)
    path.write_text(json.dumps(current));assert entry.load_freeze(tmp_path,path)==current
    current['proposed_policy']['max_stage_input_tokens']+=1
    path.write_text(json.dumps(current))
    with pytest.raises(ValueError,match='policy_changed'):entry.load_freeze(tmp_path,path)
    current['proposed_policy']['max_stage_input_tokens']-=1
    current['extra_run']=True;path.write_text(json.dumps(current))
    with pytest.raises(ValueError,match='materials_changed'):entry.load_freeze(tmp_path,path)


def test_wrong_predecessor_denied_before_ledger(tmp_path,monkeypatch):
    old=tmp_path/'old.json';old.write_text('{}')
    def forbidden(*a,**k):raise AssertionError('unexpected ledger access')
    monkeypatch.setattr(entry,'ReadOnlyLedger',forbidden)
    with pytest.raises(ValueError,match='old_freeze_changed'):
        entry.prepare_representation_successor(tmp_path,tmp_path,tmp_path/'new.json',old,tmp_path,
            case=old,corpus=old,grants=old)


def test_no_authority_denied_before_material_access(monkeypatch,tmp_path):
    monkeypatch.setattr(runtime,'REPRESENTATION_AUTHORIZATION',None)
    with pytest.raises(PermissionError,match='not_authorized'):entry.representation_approval(tmp_path)
