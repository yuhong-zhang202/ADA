"""Temporary software history only: no original ledger, provider or rubric."""
import copy
from dataclasses import asdict
import json
import socket
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.readiness_model import StageAccountedModel
from ada.domain.action_audit import LEGACY, SEPARATED
from ada.domain.mapping_representation import GROUPED, STRICT
from ada.state import mapping_successor_bridge as bridge
from ada.state import priority_delivery_budget as policy
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from scripts import priority_interface_preflight as probe
from tests.integration.test_priority_interface_preflight import action_for


def forbidden(*args, **kwargs):
    raise AssertionError('history validation may not send or reserve')


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    ledger = StageLedger(tmp_path / 'ledger', {'version': 'mapping-bridge-software-test'})
    contexts, pins, items, stores = {}, {}, [], []
    for unit in policy.COMPATIBILITY:
        store = ReadinessStore(tmp_path / 'runs')
        stores.append(store)
        case = probe.build(unit)
        rid = store.run_id + ':ada:0'
        adapter = probe.configure_adapter(probe._offline_adapter(), unit)
        adapter.bind_thin_request(rid)
        payload = adapter.project(copy.deepcopy(case.envelope))
        action = action_for(unit)
        raw = canonical(probe._wire(action, adapter._thin_bindings[rid])).decode()
        manifest = dict(case.manifest, model_config=asdict(adapter.config), budget_window=unit)
        ledger.db.execute('INSERT INTO runs VALUES (?,?)', (store.run_id, json.dumps(manifest)))
        cap = policy.amount(20000)
        ledger.db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (rid, store.run_id, 'software-interface', 'ada', digest(payload), 'SETTLED',
             cap['input_tokens'], cap['output_tokens'], cap['cost_micros'], 100, 50, 600, raw, None))
        ledger.db.execute('INSERT INTO request_pricing VALUES (?,?,?)',
                          (rid, json.dumps(asdict(adapter.config)), unit))
        store.save({'software': 'immutable historical state'})
        store.append(SimpleNamespace(id='software', version='1'), 'historical', {'original': True})
        model = StageAccountedModel(adapter, ledger, store.run_id, forbidden)
        model.bind_repair_store(store)
        contexts[unit] = {'case': case, 'store': store, 'source': case.source,
                          'knowledge': None, 'model': model}
        tables = {name: digest(store.connection.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall())
                  for name, in store.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        pins[store.run_id] = {'unit': unit, 'manifest_sha256': digest(manifest),
            'requests_sha256': digest(ledger.db.execute(
                'SELECT * FROM requests WHERE run_id=? ORDER BY rowid', (store.run_id,)).fetchall()),
            'journal_tables': tables}
        items.append({'unit': unit, 'request_id': rid})
    monkeypatch.setattr(bridge, 'PINS', pins)
    monkeypatch.setattr(ledger, 'reserve', forbidden)
    monkeypatch.setattr(ledger, 'sender_guard', forbidden)
    yield SimpleNamespace(ledger=ledger, contexts=contexts, pins=pins, packet={'items': items})
    for store in stores:
        store.close()
    ledger.close()


def test_seven_actual_original_readers_grouped_projection_and_host_effects_are_equivalent(history):
    h = history
    before = list(h.ledger.db.iterdump())
    journals = {k: list(v['store'].connection.iterdump()) for k, v in h.contexts.items()}
    assert bridge._historical(h.ledger, h.contexts) == {r: p['manifest_sha256'] for r, p in h.pins.items()}
    rows = bridge._compatibility(h.ledger, h.contexts, h.packet)
    assert [row['unit'] for row in rows] == list(policy.COMPATIBILITY)
    assert all(row['business_and_authority_equivalent'] and row['new_provider_calls'] == 0
               and row['new_provider_compliance_established'] is False for row in rows)
    assert all(row['original_action_sha256'] == row['canonical_action_sha256'] for row in rows)
    assert list(h.ledger.db.iterdump()) == before
    assert {k: list(v['store'].connection.iterdump()) for k, v in h.contexts.items()} == journals


@pytest.mark.parametrize('change', ['request', 'response', 'manifest', 'checkpoint', 'event',
                                    'extra_table', 'missing_context', 'duplicate_context', 'source'])
def test_every_historical_table_and_source_is_pinned(history, change):
    h = history
    ctx = next(iter(h.contexts.values()))
    if change == 'request':
        h.ledger.db.execute("UPDATE requests SET role='changed' WHERE run_id=?", (ctx['store'].run_id,))
    elif change == 'response':
        h.ledger.db.execute("UPDATE requests SET response='{}' WHERE run_id=?", (ctx['store'].run_id,))
    elif change == 'manifest':
        h.ledger.db.execute("UPDATE runs SET manifest=? WHERE id=?",
                          (json.dumps({'budget_window': 'changed'}), ctx['store'].run_id))
    elif change == 'checkpoint':
        ctx['store'].save({'changed': True})
    elif change == 'event':
        ctx['store'].connection.execute("UPDATE events SET time='changed'")
    elif change == 'extra_table':
        ctx['store'].connection.execute('CREATE TABLE changed (value TEXT)')
    elif change == 'missing_context':
        h.contexts.pop(next(iter(h.contexts)))
    elif change == 'duplicate_context':
        h.contexts['second-alias'] = ctx
    else:
        ctx['source'].rules['facts'][0]['text'] += ' changed'
    with pytest.raises(ValueError):
        bridge._historical(h.ledger, h.contexts)


@pytest.mark.parametrize('change', ['envelope', 'wrong_case_action', 'projection', 'unsettled', 'missing_unit'])
def test_original_and_detached_contract_fail_closed(history, change):
    h = history
    ctx = h.contexts[policy.COMPATIBILITY[0]]
    if change == 'envelope':
        ctx['case'].envelope['state']['unexpected'] = True
    elif change == 'wrong_case_action':
        ctx['case'].host_state['phase'] = 'investigation'
    elif change == 'projection':
        h.ledger.db.execute("UPDATE requests SET projection='changed' WHERE run_id=?", (ctx['store'].run_id,))
    elif change == 'unsettled':
        h.ledger.db.execute("UPDATE requests SET status='UNKNOWN' WHERE run_id=?", (ctx['store'].run_id,))
    else:
        h.packet['items'].pop()
    with pytest.raises((ValueError, ModelCallError)):
        bridge._compatibility(h.ledger, h.contexts, h.packet)


@pytest.mark.parametrize('unit', policy.COMPATIBILITY)
def test_detached_production_business_and_permissions_ignore_only_policy_selectors(unit):
    case = probe.build(unit)
    action = action_for(unit)
    before = canonical({'state': case.host_state, 'envelope': case.envelope, 'action': vars(action)})
    old = bridge._business_effect(case, action, audit_policy=LEGACY, mapping_policy=STRICT)
    new = bridge._business_effect(case, action, audit_policy=SEPARATED, mapping_policy=GROUPED)
    assert old == new
    assert canonical({'state': case.host_state, 'envelope': case.envelope, 'action': vars(action)}) == before


def test_legacy_subset_selects_run_identity_not_reused_qualification_key():
    contexts = {run: {'store': SimpleNamespace(run_id=run)} for run in bridge.PINS}
    contexts[policy.QUALIFICATION] = {'store': SimpleNamespace(run_id='new-active-qualification')}
    old = bridge._old_contexts(contexts)
    assert len(old) == 8
    assert {ctx['store'].run_id for ctx in old.values()} == set(bridge.audit_bridge.PINS)
    assert old[policy.QUALIFICATION]['store'].run_id == bridge.audit_bridge.FAILED_QUALIFICATION
    assert bridge.FAILED_QUALIFICATION not in {ctx['store'].run_id for ctx in old.values()}


def test_production_pin_set_contains_both_failed_qualifications_without_mutating_audit_pins():
    assert len(bridge.PINS) == 9 and len(bridge.audit_bridge.PINS) == 8
    assert bridge.FAILED_QUALIFICATION not in bridge.audit_bridge.PINS
    assert all(bridge.PINS[k] == v for k, v in bridge.audit_bridge.PINS.items())
    assert bridge.PINS[bridge.FAILED_QUALIFICATION]['requests_sha256'] == (
        'a8f6a25f097026154d1dcec2cd78e2880b5d3aefd9ce2aa34636ae19ca292c55')


def test_runtime_module_has_no_evaluation_or_script_dependency():
    from pathlib import Path
    source = Path(bridge.__file__).read_text()
    assert 'from scripts' not in source and 'from eval' not in source
    with pytest.raises(AssertionError, match='cannot_send'):
        bridge._NoTransport().post(None, None)


def shape_receipt():
    """Shape-only fixture is deliberately not trusted host evidence."""
    rows = []
    for unit in policy.COMPATIBILITY:
        run = next(k for k, v in bridge.PINS.items() if v['unit'] == unit)
        row = {key: 'a' * 64 for key in ('raw_response_sha256', 'original_request_sha256',
            'original_projection_sha256', 'original_binding_sha256', 'original_action_sha256',
            'canonical_action_sha256', 'normalization_receipt_sha256', 'detached_schema_sha256',
            'detached_payload_sha256', 'detached_binding_sha256', 'business_effect_sha256')}
        row.update(unit=unit, request_id=run + ':ada:0', historical_audit_policy=LEGACY,
            historical_mapping_policy=STRICT, detached_audit_policy=SEPARATED,
            detached_mapping_policy=GROUPED, business_and_authority_equivalent=True,
            grouping_changed_representation=False, new_provider_calls=0,
            new_provider_compliance_established=False, corrected_parent_child_verified=False)
        rows.append(row)
    return {'version': bridge.VERSION, 'current_workflow_freeze': 'b' * 64,
        'old_freeze_sha256': bridge.OLD_FREEZE, 'code_sha256': 'c' * 64,
        'audit_policy': SEPARATED, 'mapping_policy': GROUPED,
        'preserved_manifests': {k: v['manifest_sha256'] for k, v in bridge.PINS.items()},
        'historical_pins_sha256': digest(bridge.PINS), 'original_audit_bridge_sha256': 'd' * 64,
        'interface_packet_sha256': 'e' * 64, 'compatibility': rows,
        'failed_qualification': {'run_id': bridge.FAILED_QUALIFICATION,
            'request_id': bridge.FAILED_QUALIFICATION + ':ada:1',
            'terminal': 'INCOMPLETE_MODEL_nonrepairable_contract_error', 'mapping_policy': STRICT,
            'raw_response_sha256': 'a' * 64, 'projection_sha256': 'a' * 64,
            'schema_sha256': 'a' * 64, 'diagnostic_sha256': 'a' * 64,
            'original_failure_preserved': True, 'counterfactual_grouping_is_acceptance': False,
            'retired_ordinary_slots': 3, 'retired_correction_slots': 1}}


def test_shape_correct_or_copied_receipt_without_freeze_binding_never_authorizes():
    value = shape_receipt()
    assert bridge.validate_bridge_shape(value) == value
    for ledger in (SimpleNamespace(), SimpleNamespace(_mapping_successor_bridge=value)):
        with pytest.raises(ValueError, match='host_binding_required'):
            bridge.verify_bridge(ledger, value)


@pytest.mark.parametrize('change', ['missing_pin', 'new_policy', 'old_policy', 'hash', 'version',
    'promoted_failure', 'new_provider_claim', 'unsealed_slots', 'wrong_failure', 'wrong_interface',
    'wrong_request_run', 'missing_interface', 'extra_field', 'unbound_parent', 'bool_request_count'])
def test_receipt_shape_cannot_change_historical_or_new_authority(change):
    value = shape_receipt()
    if change == 'missing_pin':
        value['preserved_manifests'].pop(bridge.FAILED_QUALIFICATION)
    elif change == 'new_policy':
        value['mapping_policy'] = STRICT
    elif change == 'old_policy':
        value['failed_qualification']['mapping_policy'] = GROUPED
    elif change == 'hash':
        value['historical_pins_sha256'] = '0' * 64
    elif change == 'version':
        value['version'] = 'unknown'
    elif change == 'promoted_failure':
        value['failed_qualification']['counterfactual_grouping_is_acceptance'] = True
    elif change == 'new_provider_claim':
        value['compatibility'][0]['new_provider_compliance_established'] = True
    elif change == 'unsealed_slots':
        value['failed_qualification']['retired_ordinary_slots'] = 2
    elif change == 'wrong_failure':
        value['failed_qualification']['run_id'] = bridge.audit_bridge.FAILED_QUALIFICATION
    elif change == 'wrong_interface':
        value['compatibility'][0]['unit'] = policy.FULL
    elif change == 'wrong_request_run':
        value['compatibility'][0]['request_id'] = 'different:ada:0'
    elif change == 'missing_interface':
        value['compatibility'].pop()
    elif change == 'extra_field':
        value['override'] = True
    elif change == 'unbound_parent':
        value['compatibility'][0]['corrected_parent_child_verified'] = True
    else:
        value['compatibility'][0]['new_provider_calls'] = False
    with pytest.raises(ValueError):
        bridge.validate_bridge_shape(value)
