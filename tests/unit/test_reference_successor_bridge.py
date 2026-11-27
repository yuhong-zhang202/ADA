"""History pins and host binding; synthetic records, no provider or answers."""
import copy
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import digest
from ada.state import reference_successor_bridge as bridge
from tests.unit.test_mapping_successor_bridge import history, shape_receipt


def receipt():
    return {'version': bridge.VERSION, 'current_workflow_freeze': 'b' * 64,
        'old_freeze_sha256': bridge.OLD_FREEZE, 'code_sha256': 'c' * 64,
        'reference_policy': 'requirement-anchors-v1', 'mapping_policy': 'mapping-groups-v1',
        'audit_policy': 'action-audit-v2', 'historical_pins_sha256': digest(bridge.PINS),
        'preserved_manifests': {k: v['manifest_sha256'] for k, v in bridge.PINS.items()},
        'original_mapping_bridge_sha256': 'd' * 64,
        'compatibility': shape_receipt()['compatibility'],
        'failed_qualification': copy.deepcopy(bridge.EXPECTED_FAILURE)}


def test_pin_set_appends_latest_failure_without_relabeling_history():
    assert len(bridge.PINS) == 10 and len(bridge.mapping_bridge.PINS) == 9
    assert all(bridge.PINS[k] == v for k, v in bridge.mapping_bridge.PINS.items())
    assert bridge.EXPECTED_FAILURE['new_policy_reinterpretation'] is False
    assert bridge.EXPECTED_FAILURE['original_failure_preserved'] is True
    assert bridge.EXPECTED_FAILURE['reference_policy'] == 'content-references-v1'


def test_copied_receipt_alone_cannot_bind_or_authorize():
    value = receipt()
    assert bridge.validate_bridge_shape(value) == value
    for ledger in (SimpleNamespace(), SimpleNamespace(_reference_successor_bridge=value)):
        with pytest.raises(ValueError, match='host_binding_required'):
            bridge.verify_bridge(ledger, value)


@pytest.mark.parametrize('field', ['version', 'reference_policy', 'mapping_policy',
    'audit_policy', 'historical_pins_sha256', 'preserved_manifests', 'failed_qualification',
    'old_freeze_sha256', 'compatibility'])
def test_receipt_rejects_changed_version_pins_or_promoted_failure(field):
    value = receipt()
    value[field] = {} if isinstance(value[field], dict) else [] if isinstance(value[field], list) else 'changed'
    with pytest.raises(ValueError):
        bridge.validate_bridge_shape(value)


@pytest.mark.parametrize('change', ['response', 'checkpoint', 'event', 'missing_context', 'source'])
def test_immutable_history_checks_real_readers_before_replay(history, monkeypatch, change):
    h = history
    monkeypatch.setattr(bridge, 'PINS', h.pins)
    assert bridge._historical(h.ledger, h.contexts) == {r: p['manifest_sha256'] for r, p in h.pins.items()}
    ctx = next(iter(h.contexts.values()))
    if change == 'response':
        h.ledger.db.execute("UPDATE requests SET response='changed' WHERE run_id=?", (ctx['store'].run_id,))
    elif change == 'checkpoint':
        ctx['store'].save({'changed': True})
    elif change == 'event':
        ctx['store'].connection.execute("UPDATE events SET time='changed'")
    elif change == 'missing_context':
        h.contexts.pop(next(iter(h.contexts)))
    else:
        ctx['source'].rules['facts'][0]['text'] += ' changed'
    with pytest.raises(ValueError):
        bridge._historical(h.ledger, h.contexts)
