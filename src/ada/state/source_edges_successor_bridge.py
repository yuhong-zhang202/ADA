"""Bind the source-edges window to its sealed predecessor and host journals."""
from ada.adapters.catalog import digest
from ada.state import selection_successor_bridge as previous
from ada.state.reference_successor_bridge import _historical
from ada.state.source_edges_successor_budget import SOURCE_EDGES_SUCCESSOR

VERSION = 'priority-source-edges-successor-bridge-v1'
OLD_FREEZE = '1664b4078150d8a793714cb82c65977da0a614b5767e8e440a2946f4e6e44527'
FAILED_QUALIFICATION = SOURCE_EDGES_SUCCESSOR['retired_qualification_run_id']
PINS = {
    **previous.PINS,
    FAILED_QUALIFICATION: {
        'unit': 'priority-qualification',
        'manifest_sha256': '2fc50ac9138879f013c2410f139b5b8d4472284981081c43c42770f0c4436eeb',
        'requests_sha256': 'a1325d6fc7a2674f897a467112b7da563e6a371ba3c4992c63a6219ba95cad37',
        'journal_tables': {
            'checkpoint': 'd6312043d01485d8884a7a9552ac7fbf176be9545969e1fb8ac91239e46e8624',
            'events': 'ca4a86966cee61b3f41fc9558906106a55628bb54472d93c6a34cbbdd4642b81',
        },
    },
}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    hashes = {'current_workflow_freeze', 'old_freeze_sha256', 'code_sha256',
              'historical_pins_sha256', 'original_selection_bridge_sha256'}
    if (not isinstance(value, dict)
            or set(value) != hashes | {'version', 'preserved_manifests', 'compatibility'}
            or value['version'] != VERSION or value['old_freeze_sha256'] != OLD_FREEZE
            or value['historical_pins_sha256'] != digest(PINS)
            or value['preserved_manifests'] != {rid: pin['manifest_sha256'] for rid, pin in PINS.items()}
            or any(not policy._hash(value[k]) for k in hashes)
            or not isinstance(value['compatibility'], list)
            or [row.get('unit') for row in value['compatibility'] if isinstance(row, dict)]
                != list(policy.COMPATIBILITY)):
        raise ValueError('source_edges_successor_bridge_invalid')
    return value


def bind(ledger, freeze, contexts):
    old = freeze['source_edges_successor']['old_freeze']
    if digest(old) != OLD_FREEZE:
        raise ValueError('source_edges_successor_old_freeze_changed')
    preserved = _historical(ledger, contexts, PINS)
    original = previous.bind(ledger, old, contexts)
    value = validate_bridge_shape({
        'version': VERSION, 'current_workflow_freeze': digest(freeze),
        'old_freeze_sha256': OLD_FREEZE, 'code_sha256': digest(freeze['code']),
        'preserved_manifests': preserved, 'historical_pins_sha256': digest(PINS),
        'original_selection_bridge_sha256': digest(original),
        'compatibility': original['compatibility'],
    })
    if ('source_edges_successor' in ledger.plan
            and ledger.plan['source_edges_successor']['bridge'] != value):
        raise ValueError('source_edges_successor_continuation_changed')
    ledger._source_edges_successor_bridge = value
    ledger._source_edges_successor_contexts = contexts
    ledger._source_edges_successor_freeze = freeze
    return value


def verify_bridge(ledger, bridge):
    if (getattr(ledger, '_source_edges_successor_bridge', None) != bridge
            or digest(getattr(ledger, '_source_edges_successor_freeze', {})) != bridge['current_workflow_freeze']):
        raise ValueError('source_edges_successor_host_binding_required')
    original = ledger.plan['selection_successor']['bridge']
    if digest(original) != bridge['original_selection_bridge_sha256']:
        raise ValueError('source_edges_successor_original_evidence_changed')
    # The predecessor's full bridge is checked by the existing ledger path.
    _historical(ledger, ledger._source_edges_successor_contexts,
                {FAILED_QUALIFICATION: PINS[FAILED_QUALIFICATION]})
