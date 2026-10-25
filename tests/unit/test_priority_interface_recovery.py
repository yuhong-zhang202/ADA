"""Bound neutral checkpoint initialization, temporary SQLite and no API calls."""
import copy
import json
import socket
import sqlite3
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import CLAIM_KEY
from ada.domain.contracts import Action
from ada.state import priority_interface_recovery as recovery
from ada.state.contract_repair_session import OUTCOME_KEY, SESSION_KEY
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from scripts import priority_interface_preflight as probe


def _candidate(case):
    return Action('repair_relations', {
        **{key: case.envelope['state'][key]
           for key in ('requirements_sha256', 'plan_sha256', 'critique_sha256')},
        'plan_updates': {'operations': [], 'relations': []}, 'updates': [],
        'mappings': [{'item_id': 'UNKNOWN-ITEM', 'targets': [
            {'requirement_id': 'REQ-A', 'field': 'freshness', 'index': None}]}],
        'dispositions': [{'issue_id': 'ISSUE-A', 'decision': 'unresolved',
            'basis': {'source_ids': ['TASK-A']}, 'rationale': 'Uncertain software wording.',
            'affected_requirement_ids': ['REQ-A']}],
    }, 'Check the documented snapshot association.', [])


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', lambda *args, **kwargs:
                        (_ for _ in ()).throw(AssertionError('network forbidden')))
    ledger = StageLedger(tmp_path / 'ledger', {'version': 'neutral-test-only'})
    store = ReadinessStore(tmp_path / 'runs')
    case = probe.build(recovery.UNIT)
    parent_id = store.run_id + ':ada:0'
    payload, wire_binding = probe.project(recovery.UNIT, request_id=parent_id)
    action = _candidate(case)
    old_freeze = '1' * 64
    manifest = dict(case.manifest, budget_window=recovery.UNIT,
                    priority_workflow_freeze=old_freeze)
    ledger.db.execute('INSERT INTO runs VALUES (?,?)', (store.run_id, json.dumps(manifest)))
    raw = canonical(probe._wire(action, wire_binding)).decode()
    ledger.db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (parent_id, store.run_id, 'neutral-test', 'ada', digest(payload),
                       'SETTLED', 20000, 12298, 138384, 100, 50, 600, raw, None))
    parent = ledger.request(parent_id)
    result = case.check(action, case.envelope)
    assert result['errors'] == ['relation_mapping_coverage']
    evidence = {
        'unit': recovery.UNIT, 'request_id': parent_id, 'request_sha256': digest(parent),
        'envelope': copy.deepcopy(case.envelope), 'action_sha256': digest(vars(action)),
        'checks': result, 'materials': {'source_version': case.source.version,
            'specification': copy.deepcopy(case.source.specification),
            'rules': copy.deepcopy(case.source.rules), 'conditions': copy.deepcopy(case.source.conditions)},
    }
    store.append(SimpleNamespace(id='neutral-test', version='v1'), 'priority_interface_checked', evidence)
    binding = {'version': recovery.BINDING_VERSION, 'run_id': store.run_id,
        'parent_request_id': parent_id, 'parent_row_sha256': digest(parent),
        'original_event_sha256': digest(store.events()[0]), 'original_manifest_sha256': digest(manifest),
        'old_freeze_sha256': old_freeze, 'new_freeze_sha256': '2' * 64,
        'code_sha256': '3' * 64, 'continuation_sha256': '4' * 64,
        'host_state_sha256': digest(case.host_state)}
    yield SimpleNamespace(ledger=ledger, store=store, case=case, payload=payload,
                          action=action, binding=binding, manifest=manifest)
    store.close()
    ledger.close()


def _initialize(p):
    return recovery.initialize(p.store, p.case, p.binding, ledger=p.ledger,
                               original_payload=p.payload, original_action=p.action)


def test_empty_checkpoint_initializes_once_and_preserves_every_original(prepared):
    p = prepared
    assert p.store.load() is None
    ledger_before = list(p.ledger.db.iterdump())
    original_event = p.store.events()[0]
    state_before = copy.deepcopy(p.case.host_state)
    receipt = _initialize(p)
    assert receipt['original_checkpoint_empty'] is True and receipt['formal_acceptance'] is False
    assert receipt['replayed'] is False
    assert p.store.load() == state_before
    assert p.case.host_state == state_before
    assert p.store.events()[0] == original_event
    assert list(p.ledger.db.iterdump()) == ledger_before
    assert len(p.store.events()) == 2
    before = list(p.store.connection.iterdump())
    repeated = _initialize(p)
    assert repeated == dict(receipt, replayed=True)
    assert list(p.store.connection.iterdump()) == before


@pytest.mark.parametrize('key', [CLAIM_KEY, SESSION_KEY, OUTCOME_KEY])
def test_resume_allows_only_existing_coordinator_owned_keys(prepared, key):
    p = prepared
    _initialize(p)
    state = p.store.load()
    state[key] = {'test': 'coordinator validates its own claim separately'}
    p.store.save(state)
    before = list(p.store.connection.iterdump())
    assert _initialize(p)['replayed'] is True
    assert list(p.store.connection.iterdump()) == before


@pytest.mark.parametrize('field,value', [('phase', 'investigation'), ('model_calls', 1),
                                       ('unexpected', 'foreign'), ('requirements', [])])
def test_resume_rejects_any_other_checkpoint_change(prepared, field, value):
    p = prepared
    _initialize(p)
    state = p.store.load()
    state[field] = value
    p.store.save(state)
    before = list(p.store.connection.iterdump())
    with pytest.raises(ValueError, match='checkpoint_missing_or_changed'):
        _initialize(p)
    assert list(p.store.connection.iterdump()) == before


def test_existing_unbound_state_cannot_be_replaced_even_if_equal_to_seed(prepared):
    p = prepared
    p.store.save(copy.deepcopy(p.case.host_state))
    before = list(p.store.connection.iterdump())
    with pytest.raises(ValueError, match='foreign_checkpoint'):
        _initialize(p)
    assert list(p.store.connection.iterdump()) == before


@pytest.mark.parametrize('field', ['new_freeze_sha256', 'code_sha256', 'continuation_sha256'])
def test_resume_rejects_a_different_continuation_or_implementation(prepared, field):
    p = prepared
    _initialize(p)
    p.binding[field] = 'e' * 64
    before = list(p.store.connection.iterdump())
    with pytest.raises(ValueError, match='initialization_event_changed'):
        _initialize(p)
    assert list(p.store.connection.iterdump()) == before


@pytest.mark.parametrize('change', ['missing_checkpoint', 'duplicate_event', 'changed_event',
                                   'missing_event', 'foreign_init_run', 'changed_original_metadata'])
def test_torn_or_forged_initialization_is_rejected(prepared, change):
    p = prepared
    _initialize(p)
    db = p.store.connection
    if change == 'missing_checkpoint':
        db.execute('DELETE FROM checkpoint')
    elif change == 'duplicate_event':
        db.execute("INSERT INTO events SELECT 'duplicate',run_id,requirement_id,version,kind,time,payload "
                   'FROM events WHERE kind=?', (recovery.EVENT_KIND,))
    elif change == 'changed_event':
        db.execute('UPDATE events SET payload=? WHERE kind=?', ('{}', recovery.EVENT_KIND))
    elif change == 'foreign_init_run':
        db.execute('UPDATE events SET run_id=? WHERE kind=?', ('foreign', recovery.EVENT_KIND))
    elif change == 'changed_original_metadata':
        db.execute("UPDATE events SET time='changed' WHERE kind='priority_interface_checked'")
    else:
        db.execute('DELETE FROM events WHERE kind=?', (recovery.EVENT_KIND,))
    db.commit()
    before = list(db.iterdump())
    with pytest.raises(ValueError, match='checkpoint_missing_or_changed|initialization_event_changed|foreign_checkpoint'):
        _initialize(p)
    assert list(db.iterdump()) == before


@pytest.mark.parametrize('field', ['parent_row_sha256', 'original_event_sha256', 'original_manifest_sha256',
                                  'host_state_sha256', 'old_freeze_sha256'])
def test_rebuilt_material_must_match_trusted_binding(prepared, field):
    p = prepared
    p.binding[field] = 'f' * 64
    before = list(p.store.connection.iterdump())
    with pytest.raises(ValueError):
        _initialize(p)
    assert p.store.load() is None and list(p.store.connection.iterdump()) == before


@pytest.mark.parametrize('change', ['foreign_run', 'business_manifest', 'passed_action', 'payload',
                                   'duplicate_failure', 'unbound_event', 'wrong_event_run'])
def test_exception_cannot_initialize_other_or_changed_runs(prepared, change):
    p = prepared
    if change == 'foreign_run':
        p.binding['run_id'] = '0' * 32
    elif change == 'business_manifest':
        manifest = dict(p.manifest, budget_window='priority-full-eight')
        p.ledger.db.execute('UPDATE runs SET manifest=?', (json.dumps(manifest),))
        p.binding['original_manifest_sha256'] = digest(manifest)
    elif change == 'passed_action':
        p.action.parameters['mappings'][0]['item_id'] = 'OP-A'
    elif change == 'payload':
        p.payload['messages'][0]['content'] += ' Changed.'
    elif change == 'duplicate_failure':
        p.store.append(SimpleNamespace(id='extra', version='v1'), 'priority_interface_checked',
                       copy.deepcopy(p.store.events()[0]['payload']))
    elif change == 'unbound_event':
        p.store.append(SimpleNamespace(id='extra', version='v1'), 'model_response', {})
    else:
        p.store.connection.execute('UPDATE events SET run_id=?', ('foreign-run',))
        p.store.connection.commit()
    before = list(p.store.connection.iterdump())
    with pytest.raises(ValueError):
        _initialize(p)
    assert p.store.load() is None and list(p.store.connection.iterdump()) == before


def test_raw_parent_change_is_not_replaced_by_a_supplied_action(prepared):
    p = prepared
    p.ledger.db.execute('UPDATE requests SET response=?', ('{}',))
    with pytest.raises(ValueError, match='parent_changed'):
        _initialize(p)
    assert p.store.load() is None and len(p.store.events()) == 1


def test_checkpoint_insert_failure_rolls_back_provenance_event(prepared):
    p = prepared
    p.store.connection.execute("CREATE TRIGGER abort_initialization BEFORE INSERT ON checkpoint "
        "BEGIN SELECT RAISE(ABORT, 'software interruption'); END")
    p.store.connection.commit()
    before = list(p.store.connection.iterdump())
    with pytest.raises(sqlite3.IntegrityError, match='software interruption'):
        _initialize(p)
    assert p.store.load() is None and list(p.store.connection.iterdump()) == before
    p.store.connection.execute('DROP TRIGGER abort_initialization')
    p.store.connection.commit()
    assert _initialize(p)['replayed'] is False


def test_nested_transaction_is_rejected_without_partial_work(prepared):
    p = prepared
    p.store.connection.execute('BEGIN')
    with pytest.raises(ValueError, match='store_transaction_active'):
        _initialize(p)
    assert p.store.load() is None
    p.store.connection.rollback()


@pytest.mark.parametrize('initialized', [False, True])
def test_verification_only_never_begins_a_write_transaction(prepared, initialized):
    p = prepared
    if initialized:
        receipt = _initialize(p)
    p.store.connection.execute('PRAGMA query_only=ON')
    before = list(p.store.connection.iterdump())
    calls = []
    p.store.connection.set_trace_callback(calls.append)
    kwargs = dict(ledger=p.ledger, original_payload=p.payload, original_action=p.action, verify_only=True)
    if initialized:
        assert recovery.initialize(p.store, p.case, p.binding, **kwargs) == dict(receipt, replayed=True)
    else:
        with pytest.raises(ValueError, match='initialization_required'):
            recovery.initialize(p.store, p.case, p.binding, **kwargs)
    p.store.connection.set_trace_callback(None)
    assert not any(query.startswith(('BEGIN', 'INSERT', 'UPDATE', 'DELETE')) for query in calls)
    assert list(p.store.connection.iterdump()) == before


@pytest.mark.parametrize('field', ['run_id', 'requirement_id', 'version', 'time'])
def test_verification_only_checks_complete_initialization_row(prepared, field):
    p = prepared
    _initialize(p)
    p.store.connection.execute(f'UPDATE events SET {field}=? WHERE kind=?', ('changed', recovery.EVENT_KIND))
    p.store.connection.commit()
    p.store.connection.execute('PRAGMA query_only=ON')
    with pytest.raises(ValueError, match='initialization_event_changed'):
        recovery.initialize(p.store, p.case, p.binding, ledger=p.ledger,
                            original_payload=p.payload, original_action=p.action, verify_only=True)


def test_full_callback_exposes_reference_error_and_rechecks_original_contract(prepared):
    p = prepared
    callback = recovery.full_host_validator(p.case)
    before = canonical({'state': p.case.host_state, 'envelope': p.case.envelope, 'action': vars(p.action)})
    diagnostic = callback(vars(p.action))
    assert len(diagnostic.errors) == 1
    assert diagnostic.errors[0].target.values == ('OP-A',)
    assert canonical({'state': p.case.host_state, 'envelope': p.case.envelope, 'action': vars(p.action)}) == before
    candidate = copy.deepcopy(vars(p.action))
    candidate['parameters']['mappings'][0]['item_id'] = 'OP-A'
    assert callback(candidate) == []
    candidate['parameters']['dispositions'][0]['decision'] = 'accept'
    assert callback(candidate).errors
    assert p.store.load() is None


def test_factory_state_is_detached_and_checker_unchanged(prepared):
    p = prepared
    original_result = p.case.check(p.action, p.case.envelope)
    callback = recovery.full_host_validator(p.case)
    p.case.host_state['model_calls'] = 1
    assert p.case.check(p.action, p.case.envelope) == original_result
    with pytest.raises(ValueError, match='factory_changed|factory_envelope_changed'):
        callback(vars(p.action))
    with pytest.raises(ValueError, match='factory_state_changed|factory_envelope_changed'):
        _initialize(p)


@pytest.mark.parametrize('unit', [unit for unit in probe.UNITS if unit != recovery.UNIT])
def test_callback_cannot_be_used_for_other_probe_families(unit):
    with pytest.raises(ValueError, match='neutral_repair_only'):
        recovery.full_host_validator(probe.build(unit))


def test_seven_original_payload_envelope_and_source_projections_unchanged():
    # Captured from ce9d9a5 before adding the explicit detached host_state field.
    # This freezes all seven original envelopes, native wire payloads, source
    # versions and original capacity measurements; no provider request occurs.
    assert digest(probe.offline_report()) == '4141e87fdd04d275feaeeef49d7d858423222b8eaf25c15554017ee3eb4f9c26'
