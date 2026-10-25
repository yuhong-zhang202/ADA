"""Host verification of the four exact historical neutral probes.

A current freeze plus full replay binds the bridge. Hashes or a model-provided
receipt alone never authorize continuation; old failures remain immutable.
"""
import copy
from dataclasses import asdict
import hashlib
import json
import re

from ada.adapters.catalog import digest
from ada.domain.contracts import Action

VERSION = 'gate-a-bound-reference-bridge-v1'
OLD_FREEZE = 'f0a4eed37e78313d4f827bdff847cf5c7da0f72fade9839f09e188c4cac03f57'
PINS = {
    "ab74755ff03b489b9892dacedc65c285": {
        "unit": "priority-interface-plan",
        "request_id": "ab74755ff03b489b9892dacedc65c285:ada:0",
        "request_record_sha256": "2bdd0d64306e26af4f0f18592dd5c8f84690f00247605dcd0c3eacda5cd8fb32",
        "config_sha256": "fb4196c675d06ca2cf6819e30e04ae86030410a877f3bc7aef0244b35586cdeb",
        "material_sha256": "f57bea384bd9f97cd5174ce95e9f246cbed8c51a9439ebe8d8ec5c739690acc9",
        "envelope_sha256": "e44736eb21b0ae7c5dfc2ec3ebbc2371da474cc041e5e29e5480043bd1a9bd6d",
        "provider_payload_sha256": "af7174ce7150fdff3574d10a262673a4e10e6746fdff8edcd02a6e72ce0e2561",
        "schema_sha256": "6351566bb1d014da448f531eee73669bd678b23688d79d694430c47459d50ef8",
        "binding_sha256": "8206694aaa3d38d1a9461d02a3def3a7b469a631addbfe261e91b07b1bb6bacf",
        "wire_response_sha256": "4e304ed1023b42f460d0236119661bc0186d681dd3410ed1c5413c44a5cc4936",
        "host_action_sha256": "463bdf90d7c4739bae1e920878794d5442d572fd9b5f00d38f94d59487e8933c",
        "event_sha256": "73e94a9b167a263c02c9ab6bcb5a61aeb20348d8f35b7363e1a0ee49d3825b6c",
        "host_check": {
            "validator_version": "priority-neutral-interfaces-v1",
            "checks": [
                "frozen neutral source and exact envelope",
                "actual native wire schema, fixed fields and thin expansion",
                "actual relation phase policy and detached full state transition"
            ],
            "errors": []
        },
        "event_row_sha256": "be9b7d8224896d731e983945fe9f270cd606125936a710be5da76076fee54da0"
    },
    "27e3e814458145a5aa93fd5dcec80e72": {
        "unit": "priority-interface-draft",
        "request_id": "27e3e814458145a5aa93fd5dcec80e72:ada:0",
        "request_record_sha256": "fc31463cb6d3bab71ffdccbb1f47aed48f2e14c8e0a70c2eeee80f0ebf6bd2e4",
        "config_sha256": "fb4196c675d06ca2cf6819e30e04ae86030410a877f3bc7aef0244b35586cdeb",
        "material_sha256": "02d7f4d38dfe1fbbf8007061560b80e229ef6793d1fe2849799d9d8ac53ef40d",
        "envelope_sha256": "513800eb438c74b4c33e022bf99b5005f91a221f56c7a20a029436039171c0b1",
        "provider_payload_sha256": "368e01c9b891a71b0da0d9caf054388d2071368881087dd0cecfa117184bbe33",
        "schema_sha256": "4e4632614ff16444f4230a0e35cf4c157876e8acd82df7c98ca16af5522ea139",
        "binding_sha256": "61aef92afb83c56f217ec28e8b09cdea2045b84a045df8a79983ec26223ddbe5",
        "wire_response_sha256": "8bcfbde0299eae31bc76b0f5b8f6435a03f95d99b3737d6861420e2ddf58eb17",
        "host_action_sha256": "d6a2d7a4f5b2d7b6ac501af51c7d03819003be52ef58601d26e512ed600e78e2",
        "event_sha256": "4e317bc349f9fbdecf3645de59b4c8c7ca129092b3391987bf64f1e8db7dd429",
        "host_check": {
            "validator_version": "priority-neutral-interfaces-v1",
            "checks": [
                "frozen neutral source and exact envelope",
                "actual native wire schema, fixed fields and thin expansion",
                "actual relation phase policy and detached full state transition"
            ],
            "errors": []
        },
        "event_row_sha256": "878bc12cf7864f8937d9d876e625c11d1f282ac7053b92b87163e41f2a409952"
    },
    "51389c611b6244f39ce078c9cea14c78": {
        "unit": "priority-interface-critique",
        "request_id": "51389c611b6244f39ce078c9cea14c78:ada:0",
        "request_record_sha256": "161e02e38c7ae5f8677e6bafcb4844d8c728a6a02dab8035042d4d4295e623c7",
        "config_sha256": "fb4196c675d06ca2cf6819e30e04ae86030410a877f3bc7aef0244b35586cdeb",
        "material_sha256": "b6f99bec8a6ddca32f838f27cf5c7f0cb22b975d2c39b753f636b53698a6fb1c",
        "envelope_sha256": "201d47919842843e25988efc0f7e43677485f05a8398291fae8bce5a277f1bd9",
        "provider_payload_sha256": "460c466b77601c9562bfce394a403271e5f25a8575ec327c8a75a1f78bde925e",
        "schema_sha256": "6752e74844c010ab6c19a6e59aa0979c5ec2a5088ffa43b08dabfe8bd24ac6ba",
        "binding_sha256": "7ea242210caebd0ce087a056a9af2f03dfc86dc35fb8689934cb808b9eb71f7b",
        "wire_response_sha256": "5ad40c92a84188a8b90f7a81fbd83b802607c5b31bdd5e02761b7f31a9d94d83",
        "host_action_sha256": "c18e5f220ca924c7ad8ad0b6b211e605b7198a84c52781863ca408d0ae5efb7f",
        "event_sha256": "2d1a260143579a3a50e08374d2813605f873dbe009b6e8b8d91dbad193c327eb",
        "host_check": {
            "validator_version": "priority-neutral-interfaces-v1",
            "checks": [
                "frozen neutral source and exact envelope",
                "actual native wire schema, fixed fields and thin expansion",
                "actual relation phase policy and detached full state transition"
            ],
            "errors": []
        },
        "event_row_sha256": "28b113801d322e689a7e807a98f73d5fce461b234de8c3d6ebb78caacce9fa46"
    },
    "6eaffff9b21d425383657d065fa81797": {
        "unit": "priority-interface-repair",
        "request_id": "6eaffff9b21d425383657d065fa81797:ada:0",
        "request_record_sha256": "bd2f00a00c90ab921d7c56d33ee13e705c82448ee69f98ecbb4cba2324d0e64c",
        "config_sha256": "fb4196c675d06ca2cf6819e30e04ae86030410a877f3bc7aef0244b35586cdeb",
        "material_sha256": "dd41612470736b82cab5e158fdaa941316ded9b78c06e195950de0438082c17e",
        "envelope_sha256": "c629e5763dcda3af6f19a323d1f9dca4a6e8d3dd385158630cb2c5c22f1512b6",
        "provider_payload_sha256": "38f0d2d47e67c1382230d9bccc0c9996a11a7655177d791e802bb493726e3f44",
        "schema_sha256": "25ca73ed467940b747d399816ceb81076027ea264e7125b7f3dcb078d2da4383",
        "binding_sha256": "18bb2b157db1f4456f3e86dd996d54b1461fa871e44959623b7f977bdef5fcad",
        "wire_response_sha256": "d9c5bbfab72b96e661879ecbf18aaa879ad00c6cb95157801dd15e9e3483316b",
        "host_action_sha256": "294499b535c33959c7980965067244b5335046b0937b8308e993e4a8ef02629c",
        "event_sha256": "3196a8f0c99454d90df96af2dbc24496e33bfdbf0a5a068f67bb6631b255c588",
        "host_check": {
            "validator_version": "priority-neutral-interfaces-v1",
            "checks": [
                "frozen neutral source and exact envelope",
                "actual native wire schema, fixed fields and thin expansion"
            ],
            "errors": [
                "relation_mapping_coverage"
            ]
        },
        "event_row_sha256": "2460e02167bc65a6fe19a11a9ba995c38e7e1a7b456fe32012f780588ebb93c8"
    }
}


def validate_bridge_shape(bridge):
    keys = {'version', 'current_workflow_freeze', 'old_freeze_sha256',
            'code_sha256', 'preserved_manifests', 'preserved_receipts'}
    if (not isinstance(bridge, dict) or set(bridge) != keys or bridge['version'] != VERSION
            or bridge['old_freeze_sha256'] != OLD_FREEZE
            or any(not isinstance(bridge[k], str) or not re.fullmatch('[a-f0-9]{64}', bridge[k])
                   for k in ('current_workflow_freeze', 'code_sha256'))
            or not isinstance(bridge['preserved_manifests'], dict)
            or set(bridge['preserved_manifests']) != set(PINS)
            or any(not isinstance(v, str) or not re.fullmatch('[a-f0-9]{64}', v)
                   for v in bridge['preserved_manifests'].values())
            or bridge['preserved_receipts'] != PINS):
        raise ValueError('priority_bound_bridge_invalid')
    return bridge


def preserved_manifest(ledger, freeze, run_id, case):
    from ada.state import priority_delivery_runtime as runtime
    from ada.state import priority_delivery_budget as policy
    saved = runtime._manifest(ledger, run_id)
    old = freeze['bound_recovery']['old_freeze']
    if digest(old) != OLD_FREEZE or run_id not in PINS:
        raise ValueError('priority_bound_old_freeze_changed')
    expected = copy.deepcopy(case.manifest)
    expected.update(plan=copy.deepcopy(saved['plan']), code=old['code'],
        source_version=case.source.version, budget_window=PINS[run_id]['unit'],
        model_config=runtime.expected_config(20000), priority_workflow_freeze=OLD_FREEZE)
    if (saved != expected or hashlib.sha256(json.dumps(saved['plan'], sort_keys=True).encode()).hexdigest()
            != policy.BOUND_RECOVERY['prior_plan_sha256']):
        raise ValueError('priority_bound_manifest_changed')
    return saved


def build(ledger, freeze, contexts):
    """Run exact original wire/config/action/full-check equivalence without writes."""
    from ada.cli_gate_a_priority import interface_material
    manifests = {}
    for run_id, pin in PINS.items():
        ctx = contexts.get(pin['unit'])
        if ctx is None or ctx['store'].run_id != run_id:
            raise ValueError('priority_bound_original_run_missing')
        case, model, store = ctx['case'], ctx['model'], ctx['store']
        manifest = preserved_manifest(ledger, freeze, run_id, case)
        case.source.check_unchanged()
        row = ledger.request(pin['request_id'])
        events = [e for e in store.events() if e['kind'] == 'priority_interface_checked']
        if len(events) != 1:
            raise ValueError('priority_bound_original_event_changed')
        adapter = model.model
        adapter.bind_thin_request(pin['request_id'])
        payload = adapter.project(copy.deepcopy(case.envelope))
        binding = adapter._thin_bindings[pin['request_id']]
        original = model.original_request_reader(pin['request_id'], copy.deepcopy(case.envelope))
        if original.get('offline_fixture') or any(original.get(k) != v for k, v in row.items()):
            raise ValueError('priority_bound_original_response_changed')
        action = Action.parse(json.loads(original['host_interpretation']['raw']))
        checked = case.check(action, copy.deepcopy(case.envelope))
        actual = {'unit':pin['unit'], 'request_id':pin['request_id'],
            'request_record_sha256':digest(row), 'event_sha256':digest(events[0]),
            'event_row_sha256':digest(store.connection.execute('SELECT * FROM events WHERE id=?', (events[0]['id'],)).fetchone()),
            'config_sha256':digest(asdict(adapter.config)),
            'material_sha256':digest(interface_material(case)), 'envelope_sha256':digest(case.envelope),
            'provider_payload_sha256':digest(payload), 'schema_sha256':digest(payload['response_format']),
            'binding_sha256':digest(asdict(binding)),
            'wire_response_sha256':hashlib.sha256(row['response'].encode()).hexdigest(),
            'host_action_sha256':digest(vars(action)), 'host_check':checked}
        if actual != pin:
            raise ValueError('priority_bound_original_equivalence_failed')
        manifests[run_id] = digest(manifest)
    return validate_bridge_shape({'version':VERSION, 'current_workflow_freeze':digest(freeze),
        'old_freeze_sha256':OLD_FREEZE, 'code_sha256':digest(freeze['code']),
        'preserved_manifests':manifests, 'preserved_receipts':copy.deepcopy(PINS)})


def bind(ledger, freeze, contexts):
    value = build(ledger, freeze, contexts)
    existing = ledger.plan.get('bound_reference_recovery')
    if existing and existing['bridge'] != value:
        raise ValueError('priority_bound_continuation_changed')
    ledger._bound_reference_bridge = copy.deepcopy(value)
    ledger._bound_reference_contexts = contexts
    verify_bridge(ledger, value)
    return value


def verify_bridge(ledger, bridge):
    validate_bridge_shape(bridge)
    if getattr(ledger, '_bound_reference_bridge', None) != bridge:
        raise ValueError('priority_bound_host_binding_required')
    from ada.state import priority_delivery_runtime as runtime
    contexts = getattr(ledger, '_bound_reference_contexts', {})
    for run_id, pin in PINS.items():
        ctx = contexts.get(pin['unit'])
        if ctx is None or ctx['store'].run_id != run_id:
            raise ValueError('priority_bound_host_binding_required')
        ctx['source'].check_unchanged()
        events = [e for e in ctx['store'].events() if e['kind'] == 'priority_interface_checked']
        if (len(events) != 1 or digest(events[0]) != pin['event_sha256']
                or digest(ctx['store'].connection.execute('SELECT * FROM events WHERE id=?', (events[0]['id'],)).fetchone()) != pin['event_row_sha256']
                or digest(ledger.request(pin['request_id'])) != pin['request_record_sha256']
                or digest(runtime._manifest(ledger, run_id)) != bridge['preserved_manifests'][run_id]):
            raise ValueError('priority_bound_original_records_changed')
    return bridge


def initialization_binding(ledger, case):
    from ada.state import priority_delivery_budget as policy
    from ada.state import priority_interface_recovery as recovery
    bridge = ledger.plan['bound_reference_recovery']['bridge']
    verify_bridge(ledger, bridge)
    parent = policy.BOUND_PARENT
    run_id = parent.split(':')[0]
    pin = PINS[run_id]
    return {'version':recovery.BINDING_VERSION, 'run_id':run_id, 'parent_request_id':parent,
        'parent_row_sha256':pin['request_record_sha256'], 'original_event_sha256':pin['event_sha256'],
        'original_manifest_sha256':bridge['preserved_manifests'][run_id],
        'old_freeze_sha256':OLD_FREEZE, 'new_freeze_sha256':bridge['current_workflow_freeze'],
        'code_sha256':bridge['code_sha256'], 'continuation_sha256':digest(bridge),
        'host_state_sha256':digest(case.host_state)}
