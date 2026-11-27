"""Bind the selection window to its sealed predecessor and host journals."""
from ada.adapters.catalog import digest
from ada.state import representation_successor_bridge as previous
from ada.state.reference_successor_bridge import _historical
from ada.state.selection_successor_budget import SELECTION_SUCCESSOR

VERSION = 'priority-selection-successor-bridge-v1'
OLD_FREEZE = 'f91f5f873fd533ee7b43e3bb298a036884023e899adc8c42f0b50f0aab910494'
FAILED_QUALIFICATION = SELECTION_SUCCESSOR['retired_qualification_run_id']
PINS = {
    **previous.PINS,
    FAILED_QUALIFICATION: {
        'unit': 'priority-qualification',
        'manifest_sha256': 'd947fc2564bc43502a55e422254b264e71875ad6ad542ccfcda8528f6843689f',
        'requests_sha256': 'a259b2d4692769bc5963725362a6d1af915aa8639c0c6a003b308f2691f4b3d9',
        'journal_tables': {
            'checkpoint': '9c3f89ed53fcd40473562314fb79fed78aca56b6614099afc7fe0ccdf552edcc',
            'events': 'f4e6592b78680ac3addca16a50f39f1d324c6a526a420c2a46fc522a7751b9d9',
        },
    },
}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    hashes = {'current_workflow_freeze', 'old_freeze_sha256', 'code_sha256',
              'historical_pins_sha256', 'original_representation_bridge_sha256'}
    if (not isinstance(value, dict)
            or set(value) != hashes | {'version', 'preserved_manifests', 'compatibility'}
            or value['version'] != VERSION or value['old_freeze_sha256'] != OLD_FREEZE
            or value['historical_pins_sha256'] != digest(PINS)
            or value['preserved_manifests'] != {rid: pin['manifest_sha256'] for rid, pin in PINS.items()}
            or any(not policy._hash(value[k]) for k in hashes)
            or not isinstance(value['compatibility'], list)
            or [row.get('unit') for row in value['compatibility'] if isinstance(row, dict)]
                != list(policy.COMPATIBILITY)):
        raise ValueError('selection_successor_bridge_invalid')
    return value


def bind(ledger, freeze, contexts):
    old = freeze['selection_successor']['old_freeze']
    if digest(old) != OLD_FREEZE:
        raise ValueError('selection_successor_old_freeze_changed')
    preserved = _historical(ledger, contexts, PINS)
    original = previous.bind(ledger, old, contexts)
    value = validate_bridge_shape({
        'version': VERSION, 'current_workflow_freeze': digest(freeze),
        'old_freeze_sha256': OLD_FREEZE, 'code_sha256': digest(freeze['code']),
        'preserved_manifests': preserved, 'historical_pins_sha256': digest(PINS),
        'original_representation_bridge_sha256': digest(original),
        'compatibility': original['compatibility'],
    })
    if ('selection_successor' in ledger.plan
            and ledger.plan['selection_successor']['bridge'] != value):
        raise ValueError('selection_successor_continuation_changed')
    ledger._selection_successor_bridge = value
    ledger._selection_successor_contexts = contexts
    ledger._selection_successor_freeze = freeze
    return value


def verify_bridge(ledger, bridge):
    if (getattr(ledger, '_selection_successor_bridge', None) != bridge
            or digest(getattr(ledger, '_selection_successor_freeze', {})) != bridge['current_workflow_freeze']):
        raise ValueError('selection_successor_host_binding_required')
    original = ledger.plan['representation_successor']['bridge']
    if digest(original) != bridge['original_representation_bridge_sha256']:
        raise ValueError('selection_successor_original_evidence_changed')
    # The predecessor's full bridge is checked by the existing ledger path.
    _historical(ledger, ledger._selection_successor_contexts,
                {FAILED_QUALIFICATION: PINS[FAILED_QUALIFICATION]})
