"""CLI successor boundaries; no provider, secret, or original ledger writes."""
import copy
import json
from types import SimpleNamespace

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.state import priority_delivery_budget as policy
from ada.state import priority_delivery_runtime as runtime
from tests.unit.test_priority_entry import frozen, seeded


@pytest.mark.parametrize('unit', [policy.QUALIFICATION, policy.FULL])
def test_only_new_successor_manifest_selects_anchors(unit):
    knowledge = SimpleNamespace(documents={'analysis-method': {'body': 'neutral method'}}, identity={})
    source = SimpleNamespace(version='normal-business-input')
    ledger = SimpleNamespace(plan={'version': 'software-only'})
    old = {'code': {}, 'audit_successor': {}, 'mapping_successor': {}}
    new = dict(old, reference_successor={})
    legacy = entry.manifest_for(ledger, old, unit, source, knowledge)
    current = entry.manifest_for(ledger, new, unit, source, knowledge)
    assert 'reference_policy' not in legacy
    assert current['reference_policy'] == 'requirement-anchors-v1'
    assert current['audit_policy'] == legacy['audit_policy'] == 'action-audit-v2'
    assert current['priority_workflow_freeze'] == digest(new)
    assert legacy['priority_workflow_freeze'] == digest(old)


def test_historical_interface_manifest_not_relabelled():
    case = SimpleNamespace(manifest={'interface_only': True})
    result = entry.manifest_for(SimpleNamespace(plan={}),
        {'code': {}, 'audit_successor': {}, 'reference_successor': {}},
        policy.COMPATIBILITY[0], SimpleNamespace(version='normal'), None, case)
    assert 'reference_policy' not in result and 'audit_policy' not in result


def test_reference_approval_is_exact_reviewed_document(tmp_path, monkeypatch):
    from hashlib import sha256
    proposal = tmp_path / 'approved.md'; proposal.write_text('finite approved window')
    monkeypatch.setattr(runtime, '_reference_authorized', lambda: None)
    monkeypatch.setattr(runtime, 'REFERENCE_AUTHORIZATION', {
        'proposal_path': 'approved.md', 'proposal_sha256': sha256(proposal.read_bytes()).hexdigest()})
    entry.reference_approval(tmp_path)
    proposal.write_text('extra automatic retry')
    with pytest.raises(ValueError, match='approval_proposal_changed'):
        entry.reference_approval(tmp_path)


def test_reference_freeze_keeps_normal_materials_and_prior_policy(frozen, tmp_path, monkeypatch):
    from ada.state import reference_successor_bridge as bridge
    _, path, _, _ = frozen
    old = json.loads(path.read_bytes())
    current = copy.deepcopy(old)
    current['reference_successor'] = {'old_freeze': old, 'prior_snapshot': {'software_only': True}}
    current['proposed_policy']['reference_successor'] = copy.deepcopy(policy.REFERENCE_SUCCESSOR)
    monkeypatch.setattr(bridge, 'OLD_FREEZE', digest(old))
    monkeypatch.setattr(entry, 'reference_approval', lambda root: None)
    path.write_text(json.dumps(current))
    assert entry.load_freeze(tmp_path, path) == current
    current['unexpected_normal_material'] = 'changed'
    path.write_text(json.dumps(current))
    with pytest.raises(ValueError, match='materials_changed'):
        entry.load_freeze(tmp_path, path)


def test_reference_prepare_rejects_different_predecessor_before_opening_ledger(tmp_path, monkeypatch):
    old = tmp_path / 'old.json'; old.write_text('{}')
    def forbidden(*args, **kwargs):
        raise AssertionError('must reject before opening any ledger')
    monkeypatch.setattr(entry, 'ReadOnlyLedger', forbidden)
    with pytest.raises(ValueError, match='old_freeze_changed'):
        entry.prepare_reference_successor(tmp_path, tmp_path, tmp_path / 'freeze', old, tmp_path)
    assert not (tmp_path / 'freeze').exists()
