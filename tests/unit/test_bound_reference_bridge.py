"""Exact historical replay in temporary SQLite; synthetic pins stay in tests."""
import copy
from dataclasses import asdict, replace
import hashlib
import json
import socket
from types import SimpleNamespace

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import CloudConfig, ModelCallError
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.state import bound_reference_bridge as bridge
from ada.state import priority_delivery_budget as policy
from ada.state import priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from scripts import priority_interface_preflight as probe
from tests.integration.test_priority_interface_preflight import action_for


def forbidden(*args, **kwargs):
    raise AssertionError('historical bridge must not send or reserve')


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    ledger = StageLedger(tmp_path / 'ledger', {'version': 'bridge-offline-fixture'})
    old = {'code': {'synthetic-original.py': 'a' * 64}, 'fixture': 'software only'}
    old_hash = digest(old)
    freeze = {'bound_recovery': {'old_freeze': copy.deepcopy(old)},
              'code': {'synthetic-reviewed.py': 'b' * 64}, 'fixture': 'software only'}
    prior_hash = hashlib.sha256(json.dumps(ledger.plan, sort_keys=True).encode()).hexdigest()
    monkeypatch.setattr(bridge, 'OLD_FREEZE', old_hash)
    monkeypatch.setattr(policy, 'BOUND_RECOVERY', dict(policy.BOUND_RECOVERY, prior_plan_sha256=prior_hash))
    contexts, pins, stores = {}, {}, []
    for unit in policy.COMPATIBILITY[:4]:
        store = ReadinessStore(tmp_path / 'runs'); stores.append(store)
        case = probe.build(unit); rid = store.run_id + ':ada:0'
        config = runtime.expected_config(20000)
        config['provider_parameters'] = tuple(tuple(value) for value in config['provider_parameters'])
        config = CloudConfig(**config)
        monkeypatch.setenv(config.credential_ref[4:], 'SYNTHETIC-BRIDGE-TEST-ONLY')
        adapter = ReadinessModel(config, SimpleNamespace(post=forbidden))
        adapter.interface_version = 'thin-contract-v1'
        probe.configure_adapter(adapter, unit)
        adapter.bind_thin_request(rid)
        payload = adapter.project(copy.deepcopy(case.envelope))
        binding = adapter._thin_bindings[rid]
        action = action_for(unit)
        if unit == policy.COMPATIBILITY[3]:
            action.parameters['mappings'][0]['item_id'] = 'UNKNOWN-PLAN-REFERENCE'
        raw = canonical(probe._wire(action, binding)).decode()
        manifest = dict(case.manifest, plan=copy.deepcopy(ledger.plan), code=old['code'],
            source_version=case.source.version, budget_window=unit,
            model_config=runtime.expected_config(20000), priority_workflow_freeze=old_hash)
        ledger.db.execute('INSERT INTO runs VALUES (?,?)', (store.run_id, json.dumps(manifest)))
        cap = policy.amount(20000)
        ledger.db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (rid, store.run_id, 'software-interface', 'ada', digest(payload), 'SETTLED',
             cap['input_tokens'], cap['output_tokens'], cap['cost_micros'], 100, 50, 600, raw, None))
        ledger.db.execute('INSERT INTO request_pricing VALUES (?,?,?)',
            (rid, json.dumps(asdict(config)), unit))
        row = ledger.request(rid)
        result = case.check(action, copy.deepcopy(case.envelope))
        expected_errors = ['relation_mapping_coverage'] if unit == policy.COMPATIBILITY[3] else []
        assert result['errors'] == expected_errors
        event_payload = {'unit': unit, 'request_id': rid, 'request_sha256': digest(row),
            'envelope': copy.deepcopy(case.envelope), 'materials': {
                'source_version': case.source.version, 'specification': copy.deepcopy(case.source.specification),
                'rules': copy.deepcopy(case.source.rules), 'conditions': copy.deepcopy(case.source.conditions)},
            'action_sha256': digest(vars(action)), 'checks': result}
        store.append(SimpleNamespace(id='software-interface', version='v1'),
                     'priority_interface_checked', event_payload)
        event = store.events()[0]
        pin = {'unit': unit, 'request_id': rid, 'request_record_sha256': digest(row),
            'config_sha256': digest(asdict(config)), 'material_sha256': digest(entry.interface_material(case)),
            'envelope_sha256': digest(case.envelope), 'provider_payload_sha256': digest(payload),
            'schema_sha256': digest(payload['response_format']), 'binding_sha256': digest(asdict(binding)),
            'wire_response_sha256': hashlib.sha256(raw.encode()).hexdigest(),
            'host_action_sha256': digest(vars(action)), 'event_sha256': digest(event), 'host_check': result}
        # The production bridge pins complete original SQL rows as well as the
        # public event view; do not let tests turn altered metadata into history.
        pin['event_row_sha256'] = digest(store.connection.execute('SELECT * FROM events').fetchone())
        pins[store.run_id] = pin
        model = StageAccountedModel(adapter, ledger, store.run_id, forbidden)
        model.bind_repair_store(store)
        contexts[unit] = {'case': case, 'source': case.source, 'model': model, 'store': store,
                          'manifest': manifest}
    monkeypatch.setattr(bridge, 'PINS', pins)
    monkeypatch.setattr(policy, 'BOUND_PARENT', pins[stores[-1].run_id]['request_id'])
    monkeypatch.setattr(ledger, 'reserve', forbidden)
    monkeypatch.setattr(ledger, 'sender_guard', forbidden)
    yield SimpleNamespace(ledger=ledger, freeze=freeze, contexts=contexts, pins=pins,
                          stores=stores, old=old)
    for store in stores:
        store.close()
    ledger.close()


def test_production_receipt_pins_cover_only_four_approved_originals():
    assert len(bridge.PINS) == 4
    assert [value['unit'] for value in bridge.PINS.values()] == list(policy.COMPATIBILITY[:4])
    assert bridge.PINS[policy.BOUND_PARENT.split(':')[0]]['request_id'] == policy.BOUND_PARENT
    assert bridge.PINS[policy.BOUND_PARENT.split(':')[0]]['wire_response_sha256'] == (
        'd9c5bbfab72b96e661879ecbf18aaa879ad00c6cb95157801dd15e9e3483316b')


def test_exact_replay_binds_without_mutating_originals_or_sending(history):
    h = history
    before_ledger = list(h.ledger.db.iterdump())
    before_stores = [list(store.connection.iterdump()) for store in h.stores]
    value = bridge.bind(h.ledger, h.freeze, h.contexts)
    assert value == bridge.build(h.ledger, h.freeze, h.contexts)
    assert bridge.verify_bridge(h.ledger, value) == value
    assert value['preserved_receipts'] == h.pins
    assert value['current_workflow_freeze'] == digest(h.freeze)
    assert value['code_sha256'] == digest(h.freeze['code'])
    assert list(h.ledger.db.iterdump()) == before_ledger
    assert [list(store.connection.iterdump()) for store in h.stores] == before_stores
    assert all(store.load() is None for store in h.stores)
    assert value['preserved_receipts'][h.stores[-1].run_id]['host_check']['errors'] == ['relation_mapping_coverage']


def test_shape_correct_receipt_without_host_binding_cannot_authorize(history):
    value = bridge.build(history.ledger, history.freeze, history.contexts)
    with pytest.raises(ValueError, match='host_binding_required'):
        bridge.verify_bridge(history.ledger, value)


@pytest.mark.parametrize('field', ['version', 'old_freeze_sha256', 'current_workflow_freeze',
                                 'code_sha256', 'preserved_manifests', 'preserved_receipts'])
def test_changed_or_incomplete_receipt_is_rejected(history, field):
    value = bridge.bind(history.ledger, history.freeze, history.contexts)
    value[field] = {} if isinstance(value[field], dict) else 'not-the-frozen-value'
    with pytest.raises(ValueError):
        bridge.verify_bridge(history.ledger, value)


@pytest.mark.parametrize('change', ['request', 'response', 'manifest', 'event_payload', 'event_id',
                                  'duplicate_event', 'source', 'envelope', 'old_freeze', 'config'])
def test_original_equivalence_rejects_changed_material(history, change):
    h = history; store = h.stores[0]; ctx = h.contexts[policy.COMPATIBILITY[0]]
    rid = h.pins[store.run_id]['request_id']
    if change == 'request':
        h.ledger.db.execute('UPDATE requests SET requirement_id=? WHERE id=?', ('changed', rid))
    elif change == 'response':
        row = h.ledger.request(rid); raw = json.loads(row['response']); raw['reason'] += ' changed'
        h.ledger.db.execute('UPDATE requests SET response=? WHERE id=?', (json.dumps(raw), rid))
    elif change == 'manifest':
        value = copy.deepcopy(ctx['manifest']); value['unexpected'] = True
        h.ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?', (json.dumps(value), store.run_id))
    elif change == 'event_payload':
        store.connection.execute("UPDATE events SET payload='{}'"); store.connection.commit()
    elif change == 'event_id':
        store.connection.execute("UPDATE events SET id='changed'"); store.connection.commit()
    elif change == 'duplicate_event':
        store.append(SimpleNamespace(id='duplicate', version='v1'), 'priority_interface_checked', {})
    elif change == 'source':
        ctx['source'].rules['facts'][0]['text'] += ' Changed.'
    elif change == 'envelope':
        ctx['case'].envelope['state']['unapproved'] = True
    elif change == 'old_freeze':
        h.freeze['bound_recovery']['old_freeze']['fixture'] = 'changed'
    else:
        ctx['model'].model.config = replace(ctx['model'].model.config, temperature=0.1)
    with pytest.raises((ValueError, ModelCallError)):
        bridge.build(h.ledger, h.freeze, h.contexts)


@pytest.mark.parametrize('column', ['run_id', 'requirement_id', 'version', 'time'])
@pytest.mark.parametrize('after_bind', [False, True])
def test_full_original_event_row_metadata_is_immutable(history, column, after_bind):
    h = history
    value = bridge.bind(h.ledger, h.freeze, h.contexts) if after_bind else None
    store = h.stores[0]
    store.connection.execute('UPDATE events SET ' + column + '=?', ('changed-metadata',))
    store.connection.commit()
    with pytest.raises(ValueError):
        if after_bind:
            bridge.verify_bridge(h.ledger, value)
        else:
            bridge.build(h.ledger, h.freeze, h.contexts)


@pytest.mark.parametrize('change', ['missing_context', 'wrong_store', 'wrong_host_binding'])
def test_missing_or_different_host_context_rejected(history, change):
    h = history; value = bridge.bind(h.ledger, h.freeze, h.contexts)
    if change == 'missing_context':
        h.contexts.pop(policy.COMPATIBILITY[0])
    elif change == 'wrong_store':
        h.contexts[policy.COMPATIBILITY[0]]['store'] = h.stores[1]
    else:
        h.ledger._bound_reference_bridge = dict(value, code_sha256='f' * 64)
    with pytest.raises(ValueError, match='host_binding_required'):
        bridge.verify_bridge(h.ledger, value)


def test_initialization_binding_uses_exact_failure_parent_and_explicit_host_state(history):
    h = history; value = bridge.bind(h.ledger, h.freeze, h.contexts)
    h.ledger.plan['bound_reference_recovery'] = {'bridge': copy.deepcopy(value)}
    case = h.contexts[policy.COMPATIBILITY[3]]['case']
    binding = bridge.initialization_binding(h.ledger, case)
    assert binding['parent_request_id'] == policy.BOUND_PARENT
    assert binding['run_id'] == h.stores[-1].run_id
    assert binding['host_state_sha256'] == digest(case.host_state)
    assert binding['continuation_sha256'] == digest(value)
    assert binding['original_manifest_sha256'] == value['preserved_manifests'][binding['run_id']]


def test_existing_continuation_receipt_cannot_be_rebound_to_new_freeze(history):
    h = history; value = bridge.bind(h.ledger, h.freeze, h.contexts)
    h.ledger.plan['bound_reference_recovery'] = {'bridge': copy.deepcopy(value)}
    h.freeze['code']['synthetic-reviewed.py'] = 'c' * 64
    with pytest.raises(ValueError, match='continuation_changed'):
        bridge.bind(h.ledger, h.freeze, h.contexts)
