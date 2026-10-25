"""Atomic setup of the one bound historical neutral-interface checkpoint.

The caller must validate the human continuation and its reviewed code/freeze
binding before using this helper. This module grants no spend authority, sends
no requests, advances no business state, and never accepts a supplied PASS.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import re
from uuid import uuid4

from ada.adapters.catalog import digest
from ada.adapters.contract_repair import CLAIM_KEY
from ada.domain.contracts import Action
from ada.state.contract_repair_session import OUTCOME_KEY, SESSION_KEY
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger


VERSION = 'priority-neutral-recovery-initialization-v1'
BINDING_VERSION = 'priority-neutral-recovery-binding-v1'
EVENT_KIND = 'priority_neutral_recovery_initialized'
UNIT = 'priority-interface-repair'
_NEUTRAL_VERSION = 'priority-neutral-interfaces-v1'
_OWNED_KEYS = {CLAIM_KEY, SESSION_KEY, OUTCOME_KEY}
_HASH_KEYS = {
    'parent_row_sha256', 'original_event_sha256', 'original_manifest_sha256',
    'old_freeze_sha256', 'new_freeze_sha256', 'code_sha256',
    'continuation_sha256', 'host_state_sha256',
}


def _require(condition, code):
    if not condition:
        raise ValueError('priority_neutral_recovery_' + code)


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value) is not None


def _state_fingerprint(state):
    _require(isinstance(state, dict), 'checkpoint_missing_or_changed')
    return digest({key: value for key, value in state.items() if key not in _OWNED_KEYS})


def _check_case(case):
    """Accept only explicit software factory state, never a business run."""
    from ada.state.relation_contract_v2 import context

    state = copy.deepcopy(case.host_state)
    _require(isinstance(state, dict) and not (_OWNED_KEYS & set(state)), 'factory_state_required')
    _require(state.get('manifest') == case.manifest
             and case.manifest.get('neutral_interface') == _NEUTRAL_VERSION
             and case.manifest.get('relation_reasoning') == 'relation-reasoning-v2'
             and state.get('phase') == 'relation_repair'
             and case.source.specification.get('classification') == 'neutral_software_probe'
             and case.envelope.get('role') == 'ada', 'neutral_repair_only')
    case.source.check_unchanged()
    _require(context(case.source, copy.deepcopy(state)) == case.envelope,
             'factory_envelope_changed')
    return state


def full_host_validator(case):
    """Return the pure full callback used by StageAccountedModel.propose_checked.

    Local cross-reference diagnostics are exposed first. A diagnostic-free
    candidate must still pass the original complete neutral interface checker.
    The checker neither commits the candidate nor marks any business condition.
    """
    from ada.agent.readiness import validate_correction_candidate

    state = _check_case(case)
    state_sha256, envelope_sha256 = digest(state), digest(case.envelope)

    def validate(value):
        _require(digest(_check_case(case)) == state_sha256
                 and digest(case.envelope) == envelope_sha256, 'factory_changed')
        diagnostic = validate_correction_candidate(
            copy.deepcopy(value), copy.deepcopy(state), copy.deepcopy(case.source.specification))
        if getattr(diagnostic, 'errors', None) or getattr(diagnostic, 'skipped_checks', None):
            return diagnostic
        result = case.check(Action.parse(copy.deepcopy(value)), copy.deepcopy(case.envelope))
        _require(isinstance(result, dict) and result.get('errors') == [], 'full_host_check_failed')
        return []

    return validate


def initialize(store, case, binding, *, ledger, original_payload, original_action, verify_only=False):
    """Create one checkpoint atomically, or verify an identical existing setup.

    ``binding`` is supplied by the trusted host continuation verifier, never by
    a model or run manifest. The actual parent and manifest are read from the
    original ledger, and the actual failed event is read from the run journal.
    No historical row is updated. The root caller owns spend/continuation
    admission and must revalidate these exact bindings before transport.
    """
    _require(type(verify_only) is bool, 'verification_mode_required')
    _require(isinstance(store, ReadinessStore) and isinstance(ledger, StageLedger)
             and not store._lock.closed, 'authoritative_stores_required')
    _require(isinstance(binding, dict)
             and set(binding) == _HASH_KEYS | {'version', 'run_id', 'parent_request_id'}
             and binding.get('version') == BINDING_VERSION
             and all(_hash(binding.get(key)) for key in _HASH_KEYS), 'binding_required')
    _require(binding['run_id'] == store.run_id
             and binding['parent_request_id'] == store.run_id + ':ada:0', 'bound_run_required')
    state = _check_case(case)
    _require(digest(state) == binding['host_state_sha256'], 'factory_state_changed')
    parent = ledger.request(binding['parent_request_id'])
    _require(parent and parent['run_id'] == store.run_id and parent['role'] == 'ada'
             and parent['status'] == 'SETTLED' and parent.get('error') is None
             and isinstance(parent.get('response'), str)
             and digest(parent) == binding['parent_row_sha256'], 'parent_changed')
    _require(parent['projection'] == digest(original_payload), 'original_payload_changed')
    manifest_row = ledger.db.execute('SELECT manifest FROM runs WHERE id=?', (store.run_id,)).fetchone()
    _require(manifest_row is not None, 'original_manifest_required')
    manifest = json.loads(manifest_row[0])
    _require(digest(manifest) == binding['original_manifest_sha256']
             and manifest.get('budget_window') == UNIT
             and manifest.get('neutral_interface') == _NEUTRAL_VERSION
             and manifest.get('priority_workflow_freeze') == binding['old_freeze_sha256']
             and not manifest.get('candidate_lineage')
             and not manifest.get('gate_a_delivery'), 'original_manifest_changed')
    _require(isinstance(original_action, Action), 'original_action_required')
    result = case.check(copy.deepcopy(original_action), copy.deepcopy(case.envelope))
    _require(isinstance(result, dict) and set(result) == {'validator_version', 'checks', 'errors'}
             and result['validator_version'] == _NEUTRAL_VERSION
             and result['errors'] == ['relation_mapping_coverage'], 'original_failure_changed')
    expected_evidence = {
        'unit': UNIT, 'request_id': parent['id'], 'request_sha256': digest(parent),
        'envelope': copy.deepcopy(case.envelope),
        'materials': {'source_version': case.source.version,
                      'specification': copy.deepcopy(case.source.specification),
                      'rules': copy.deepcopy(case.source.rules),
                      'conditions': copy.deepcopy(case.source.conditions)},
        'action_sha256': digest(vars(original_action)), 'checks': copy.deepcopy(result),
    }
    events = store.events()
    failures = [event for event in events if event['kind'] == 'priority_interface_checked']
    _require(len(failures) == 1 and failures[0]['payload'] == expected_evidence
             and digest(failures[0]) == binding['original_event_sha256'], 'original_event_changed')
    event_rows = store.connection.execute('SELECT * FROM events WHERE id=?',
                                         (failures[0]['id'],)).fetchall()
    _require(len(event_rows) == 1 and event_rows[0][1] == store.run_id,
             'original_event_run_changed')
    initialized = [event for event in events if event['kind'] == EVENT_KIND]
    _require(len(initialized) <= 1, 'initialization_event_changed')
    initialized_at = (initialized[0]['payload'].get('initialized_at_utc') if initialized
                      else datetime.now(timezone.utc).isoformat())
    _require(isinstance(initialized_at, str) and bool(initialized_at), 'initialization_event_changed')
    payload = {
        'origin': 'host.priority_neutral_recovery.v1', 'version': VERSION,
        'binding': copy.deepcopy(binding), 'original_checkpoint_empty': True,
        'original_event_id': failures[0]['id'], 'original_failure': copy.deepcopy(result),
        'original_event_row_sha256': digest(event_rows[0]),
        'source_version': case.source.version, 'envelope_sha256': digest(case.envelope),
        'original_payload_sha256': digest(original_payload),
        'original_action_sha256': digest(vars(original_action)),
        'host_state_sha256': digest(state), 'formal_acceptance': False,
        'initialized_at_utc': initialized_at,
    }
    connection = store.connection
    _require(not connection.in_transaction, 'store_transaction_active')

    def verify_existing(saved, existing):
        _require(len(existing) == 1 and existing[0]['payload'] == payload,
                 'initialization_event_changed')
        expected_row = (existing[0]['id'], store.run_id, parent['requirement_id'], VERSION,
                        EVENT_KIND, initialized_at, json.dumps(payload, sort_keys=True))
        actual_rows = connection.execute('SELECT * FROM events WHERE id=?',
                                         (existing[0]['id'],)).fetchall()
        _require(actual_rows == [expected_row], 'initialization_event_changed')
        _require(len(saved) == 1 and saved[0][0] == 1
                 and _state_fingerprint(json.loads(saved[0][1])) == digest(state),
                 'checkpoint_missing_or_changed')
        return dict(payload, event_id=existing[0]['id'], replayed=True)

    if verify_only:
        _require(bool(initialized), 'initialization_required')
        saved = connection.execute('SELECT singleton,body FROM checkpoint ORDER BY singleton').fetchall()
        return verify_existing(saved, initialized)
    connection.execute('BEGIN IMMEDIATE')
    try:
        # Re-read under the same transaction that appends the provenance and
        # state. Any pre-existing checkpoint without this exact event is foreign.
        current_events = store.events()
        _require(current_events == events, 'events_changed_during_initialization')
        saved = connection.execute('SELECT singleton,body FROM checkpoint ORDER BY singleton').fetchall()
        initialized = [event for event in current_events if event['kind'] == EVENT_KIND]
        if initialized:
            result = verify_existing(saved, initialized)
            connection.commit()
            return result
        _require(not saved, 'foreign_checkpoint')
        _require(current_events == failures, 'unbound_events_before_initialization')
        event_id = uuid4().hex
        connection.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?)', (
            event_id, store.run_id, parent['requirement_id'], VERSION, EVENT_KIND,
            initialized_at, json.dumps(payload, sort_keys=True)))
        connection.execute('INSERT INTO checkpoint VALUES(1,?)', (json.dumps(state, sort_keys=True),))
        connection.commit()
        return dict(payload, event_id=event_id, replayed=False)
    except BaseException:
        connection.rollback()
        raise
