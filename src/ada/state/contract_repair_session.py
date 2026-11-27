"""Durable one-shot correction coordinator; sending is disabled by default.

The business model cannot grant authority or create a repair claim. Only this
host path writes the paired rejection/claim events. Checkpoint values alone are
not accepted as provenance. StageLedger remains the authority for request
identity, status and the original wire response; callback return values are not.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from ada.adapters.catalog import digest
from ada.adapters.contract_repair import (
    CLAIM_KEY, ContractError, ContractRepairError, ErrorReport, RepairPlan, RepairTarget, build_repair_payload,
    claim_once, prepare_plan, report_errors, validate_replacement,
)
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.adapters import plan_link_patch
from ada.adapters.relation_representation import KEY as REPRESENTATION_KEY, SELECTION_VERSIONS, SOURCE_ROLE_VERSIONS


VERSION = 'contract-repair-session-v1'
SESSION_KEY = 'contract_repair_session'
OUTCOME_KEY = 'contract_repair_outcome'
_CLAIM_EVENT = 'contract_repair_claimed'
_REJECT_EVENT = 'contract_repair_rejected'
_RESULT_EVENT = 'contract_repair_validated'
_ORIGIN = 'host.contract_repair_session.v1'


def _raw_hash(raw):
    if not isinstance(raw, str):
        raise ContractRepairError('repair_response_missing')
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _live(live_check, envelope):
    try:
        result = live_check(copy.deepcopy(envelope))
        if result is not None and result is not True:
            raise ValueError
    except Exception:
        raise ContractRepairError('contract_repair_live_check_failed') from None


def _events(store, kind):
    return [event for event in store.events() if event['kind'] == kind]


def _business_fingerprint(state):
    if not isinstance(state, dict):
        raise ContractRepairError('repair_checkpoint_required')
    # Exclude exactly the three keys owned by this coordinator. Phase,
    # requirements, counters, source versions, pending effects and all future
    # business keys remain bound; an old envelope cannot override live state.
    return digest({key: value for key, value in state.items()
                   if key not in {CLAIM_KEY, SESSION_KEY, OUTCOME_KEY}})


def _check_business_checkpoint(store, expected):
    if _business_fingerprint(store.load()) != expected['business_checkpoint_sha256']:
        raise ContractRepairError('repair_business_checkpoint_changed')


def _check_slots(ledger, run_id, *, permitted_child=None):
    rows = ledger.db.execute("SELECT id FROM requests WHERE run_id=? AND "
                             "(instr(id, ':contract:')>0 OR instr(id, ':format:')>0)",
                             (run_id,)).fetchall()
    if len(rows) > 1 or any(row[0] != permitted_child for row in rows):
        raise ContractRepairError('repair_slot_already_spent')


def _atomic_record(store, state, rows, requirement_id):
    """Use the existing run lock and one SQLite transaction, never two commits."""
    connection = store.connection
    if connection.in_transaction:
        raise ContractRepairError('repair_store_transaction_already_active')
    connection.execute('BEGIN IMMEDIATE')
    try:
        for event_id, kind, payload in rows:
            connection.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?)', (
                event_id, store.run_id, requirement_id, VERSION, kind,
                datetime.now(timezone.utc).isoformat(), json.dumps(payload, sort_keys=True)))
        connection.execute('INSERT OR REPLACE INTO checkpoint VALUES(1,?)',
                           (json.dumps(state, sort_keys=True),))
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def _parent(ledger, store, request_id, original_payload):
    parent = ledger.request(request_id)
    if not parent or parent['run_id'] != store.run_id:
        raise ContractRepairError('repair_parent_wrong_or_missing_run')
    if ':contract:' in request_id:
        raise ContractRepairError('repair_of_repair_forbidden')
    if parent['status'] != 'SETTLED' or parent.get('error') not in (None, 'invalid_proposal'):
        raise ContractRepairError('repair_parent_not_settled_complete')
    _raw_hash(parent.get('response'))
    if parent['projection'] != digest(original_payload):
        raise ContractRepairError('repair_parent_payload_changed')
    return parent


def _check_session(store, state, expected):
    claims, rejections = _events(store, _CLAIM_EVENT), _events(store, _REJECT_EVENT)
    if len(claims) != 1 or len(rejections) != 1:
        raise ContractRepairError('repair_program_event_missing_or_duplicated')
    session = state.get(SESSION_KEY)
    if not isinstance(session, dict):
        raise ContractRepairError('repair_checkpoint_event_mismatch')
    event_payload = {key: value for key, value in session.items()
                     if key not in {'claim_event_id', 'rejection_event_id'}}
    if (claims[0]['id'] != session.get('claim_event_id') or
            rejections[0]['id'] != session.get('rejection_event_id') or
            claims[0]['payload'] != event_payload or
            rejections[0]['payload'] != expected['rejection'] or
            event_payload != expected or state.get(CLAIM_KEY) != expected['claim']):
        raise ContractRepairError('repair_checkpoint_event_mismatch')


def _checked_child(ledger, parent, child_id, payload_hash):
    child = ledger.request(child_id)
    if not child:
        raise ContractRepairError('repair_claim_consumed_without_settled_child')
    identity = dict(id=child_id, run_id=parent['run_id'], requirement_id=parent['requirement_id'],
                    role=parent['role'], projection=payload_hash)
    if any(child.get(key) != value for key, value in identity.items()):
        raise ContractRepairError('repair_child_identity_changed')
    if child['status'] != 'SETTLED':
        raise ContractRepairError('repair_child_billing_or_result_unresolved')
    if child.get('error') is not None:
        raise ContractRepairError('repair_child_settled_with_error')
    _raw_hash(child.get('response'))
    return child


def _stop_event(store, parent, plan, child_id, code, ledger, *, terminal=True):
    child = ledger.request(child_id)
    state = store.load()
    _atomic_record(store, state, [(uuid4().hex, 'contract_repair_stopped', {
        'origin': _ORIGIN, 'plan_sha256': plan.plan_sha256,
        'parent_request_id': parent['id'], 'repair_request_id': child_id,
        'code': code, 'ledger_status': child['status'] if child else 'NO_REQUEST',
        'terminal': terminal,
    })], parent['requirement_id'])


def repair_once(store, ledger, parent_request_id, envelope, errors, original_payload,
                send_repair, full_validate, live_check, *, allow_send=False):
    """Validate/replay a single accounted repair, without committing business state.

    ``send_repair(*, request_id, payload)`` is a host callback that must perform
    sender locking, model/budget authorization, atomic reservation, transport and
    settlement in StageLedger. Its return value is ignored. ``allow_send`` is an
    explicit host setting, never read from the model's envelope. Default mode
    can replay an existing settled child but cannot create a claim or send.

    A crash after claiming but before a child reservation consumes the slot and
    stops on recovery. PENDING/UNKNOWN children also stop. Only a SETTLED child
    with identical identity/payload can be replayed, always with fresh live and
    complete host checks. There is no implicit transport retry or new parent.
    """
    if (not isinstance(store, ReadinessStore) or not isinstance(ledger, StageLedger)
            or store._lock.closed):
        raise ContractRepairError('repair_authoritative_stores_required')
    if type(allow_send) is not bool or not callable(live_check) or not callable(full_validate):
        raise ContractRepairError('repair_host_callbacks_required')
    state = store.load()
    if not isinstance(state, dict):
        raise ContractRepairError('repair_checkpoint_required')
    _live(live_check, envelope)
    parent = _parent(ledger, store, parent_request_id, original_payload)
    parent_hash = digest(parent)
    report = errors if isinstance(errors, ErrorReport) else report_errors(errors)
    plan = prepare_plan(run_id=store.run_id, parent_request_id=parent_request_id,
                        parent_status=parent['status'], parent_raw=parent['response'],
                        snapshot_sha256=digest(envelope), report=report,
                        allow_reference_keys=envelope.get('state', {}).get(REPRESENTATION_KEY) in SELECTION_VERSIONS,
                        allow_source_roles=envelope.get('state', {}).get(REPRESENTATION_KEY) in SOURCE_ROLE_VERSIONS,
                        compact_plan_links=plan_link_patch.enabled(envelope.get('state', {})))
    payload = build_repair_payload(original_payload, plan)
    child_id = parent_request_id + ':contract:1'
    payload_hash = digest(payload)
    claim = claim_once({}, plan)[CLAIM_KEY]
    rejection = dict(origin=_ORIGIN, version=VERSION, parent_request_id=parent_request_id,
                     parent_raw_sha256=plan.parent_raw_sha256, plan_sha256=plan.plan_sha256,
                     feedback=json.loads(plan.feedback_json))
    expected = dict(origin=_ORIGIN, version=VERSION, parent_row_sha256=parent_hash,
                    parent_request_id=parent_request_id, repair_request_id=child_id,
                    original_payload_sha256=digest(original_payload),
                    repair_payload_sha256=payload_hash, plan=plan.record(), claim=claim,
                    rejection=rejection)
    exists = (CLAIM_KEY in state or SESSION_KEY in state or OUTCOME_KEY in state or _events(store, _CLAIM_EVENT)
              or _events(store, _REJECT_EVENT))
    replayed = bool(exists)
    saved_session = state.get(SESSION_KEY)
    expected['business_checkpoint_sha256'] = (saved_session.get('business_checkpoint_sha256')
        if exists and isinstance(saved_session, dict) else _business_fingerprint(state))
    _check_slots(ledger, store.run_id, permitted_child=child_id if exists else None)
    if exists:
        _check_session(store, state, expected)
        _check_business_checkpoint(store, expected)
        if any(event['payload'].get('terminal') for event in _events(store, 'contract_repair_stopped')):
            raise ContractRepairError('repair_terminal_rejection')
    else:
        if ledger.request(child_id):
            raise ContractRepairError('repair_child_without_program_claim')
        if not allow_send:
            raise ContractRepairError('contract_repair_sending_disabled')
        if not callable(send_repair):
            raise ContractRepairError('repair_accounted_sender_required')
        claimed = claim_once(state, plan)
        claim_id, rejection_id = uuid4().hex, uuid4().hex
        claimed[SESSION_KEY] = dict(expected, claim_event_id=claim_id, rejection_event_id=rejection_id)
        _atomic_record(store, claimed, [(rejection_id, _REJECT_EVENT, rejection),
                                       (claim_id, _CLAIM_EVENT, expected)], parent['requirement_id'])
        # After this point no recovery path calls send_repair, even if transport
        # was never entered. This deliberately trades availability for one-shot
        # spend safety in the gap between the two independent SQLite databases.
        try:
            _live(live_check, envelope)
            _check_business_checkpoint(store, expected)
            _check_slots(ledger, store.run_id)
            if digest(ledger.request(parent_request_id)) != parent_hash:
                raise ContractRepairError('repair_parent_changed')
            send_repair(request_id=child_id, payload=copy.deepcopy(payload))
        except Exception:
            child = ledger.request(child_id)
            recoverable = bool(child and child['status'] == 'SETTLED' and child.get('error') is None)
            _stop_event(store, parent, plan, child_id, 'repair_sender_failed', ledger, terminal=not recoverable)
            raise ContractRepairError('repair_sender_failed') from None
    try:
        _live(live_check, envelope)
        _check_business_checkpoint(store, expected)
        _check_slots(ledger, store.run_id, permitted_child=child_id)
        if digest(ledger.request(parent_request_id)) != parent_hash:
            raise ContractRepairError('repair_parent_changed')
        child = _checked_child(ledger, parent, child_id, payload_hash)
        # Re-read the durable program claim after the callback. It cannot be
        # replaced with a self-reported successful callback result/checkpoint.
        _check_session(store, store.load(), expected)
        candidate = validate_replacement(plan, child['response'], claim=claim,
                                         current_snapshot_sha256=digest(envelope),
                                         full_validate=full_validate)
        _live(live_check, envelope)
        _check_session(store, store.load(), expected)
        _check_business_checkpoint(store, expected)
        _check_slots(ledger, store.run_id, permitted_child=child_id)
        if digest(ledger.request(parent_request_id)) != parent_hash:
            raise ContractRepairError('repair_parent_changed')
        if digest(ledger.request(child_id)) != digest(child):
            raise ContractRepairError('repair_child_changed')
        receipt = dict(origin=_ORIGIN, version=VERSION, run_id=store.run_id,
                       parent_request_id=parent_request_id, repair_request_id=child_id,
                       parent_raw_sha256=plan.parent_raw_sha256,
                       repair_raw_sha256=_raw_hash(child['response']),
                       repair_payload_sha256=payload_hash, plan_sha256=plan.plan_sha256,
                       business_checkpoint_sha256=expected['business_checkpoint_sha256'],
                       candidate_sha256=digest(candidate), formal_acceptance=False,
                       input_tokens=child['actual_input'], output_tokens=child['actual_output'],
                       estimated_cost_micros=child['actual_cost'])
        state = store.load()
        results = _events(store, _RESULT_EVENT)
        if results or OUTCOME_KEY in state:
            if len(results) != 1 or results[0]['payload'] != receipt or state.get(OUTCOME_KEY) != receipt:
                raise ContractRepairError('repair_result_event_mismatch')
        else:
            state[OUTCOME_KEY] = receipt
            _atomic_record(store, state, [(uuid4().hex, _RESULT_EVENT, receipt)], parent['requirement_id'])
        return candidate, dict(receipt, replayed=replayed)
    except ContractRepairError as exc:
        _stop_event(store, parent, plan, child_id, str(exc), ledger)
        raise


def validated_record(store, ledger, child_id, envelope):
    """Read-only historical provenance, after business state legitimately advances.

    Unlike repair_once this cannot send, claim, resume or authorize execution.
    It verifies the completed correction's program events/ledger, reconstructs
    its plan from public diagnostics and enforces its frozen edit mask again.
    The caller must rebuild the normal parent payload and compare both payload
    hashes, recheck live source/knowledge rights and replay business transitions.
    """
    if not isinstance(store, ReadinessStore) or not isinstance(ledger, StageLedger):
        raise ContractRepairError('repair_authoritative_stores_required')
    state=store.load(); session=state.get(SESSION_KEY) if isinstance(state,dict) else None
    if not isinstance(session,dict) or session.get('repair_request_id')!=child_id:
        raise ContractRepairError('repair_historical_session_missing')
    expected={key:value for key,value in session.items() if key not in {'claim_event_id','rejection_event_id'}}
    _check_session(store,state,expected)
    _check_slots(ledger,store.run_id,permitted_child=child_id)
    plan=RepairPlan(**session['plan'])
    feedback=json.loads(plan.feedback_json)
    errors=[]
    for row in feedback['errors']:
        target=row['repair']
        target=(RepairTarget(tuple(target['path']),target['mode'],tuple(target['values']),target['destination'])
                if target else None)
        errors.append(ContractError(tuple(row['path']),row['code'],row['rule'],row['category'],
                                    target,row['dependent_checks_skipped']))
    parent=ledger.request(plan.parent_request_id)
    if (not parent or parent['run_id']!=store.run_id or digest(parent)!=session['parent_row_sha256']
            or child_id!=plan.parent_request_id+':contract:1'):
        raise ContractRepairError('repair_parent_changed')
    rebuilt=prepare_plan(run_id=store.run_id,parent_request_id=parent['id'],parent_status=parent['status'],
        parent_raw=parent['response'],snapshot_sha256=digest(envelope),
        report=report_errors(errors,skipped_checks=feedback['skipped_checks']),
        allow_reference_keys=envelope.get('state', {}).get(REPRESENTATION_KEY) in SELECTION_VERSIONS,
        allow_source_roles=envelope.get('state', {}).get(REPRESENTATION_KEY) in SOURCE_ROLE_VERSIONS,
        compact_plan_links=plan_link_patch.enabled(envelope.get('state', {})))
    if rebuilt!=plan:
        raise ContractRepairError('repair_historical_plan_changed')
    child=_checked_child(ledger,parent,child_id,session['repair_payload_sha256'])
    results=_events(store,_RESULT_EVENT)
    receipt=state.get(OUTCOME_KEY)
    if (len(results)!=1 or results[0]['payload']!=receipt or not isinstance(receipt,dict)
            or receipt.get('repair_request_id')!=child_id or receipt.get('plan_sha256')!=plan.plan_sha256
            or receipt.get('parent_raw_sha256')!=_raw_hash(parent['response'])
            or receipt.get('repair_raw_sha256')!=_raw_hash(child['response'])
            or receipt.get('repair_payload_sha256')!=child['projection']
            or receipt.get('input_tokens')!=child['actual_input']
            or receipt.get('output_tokens')!=child['actual_output']
            or receipt.get('estimated_cost_micros')!=child['actual_cost']
            or receipt.get('business_checkpoint_sha256')!=session['business_checkpoint_sha256']):
        raise ContractRepairError('repair_result_event_mismatch')
    candidate=validate_replacement(plan,child['response'],claim=session['claim'],
        current_snapshot_sha256=digest(envelope),full_validate=lambda value: [])
    if receipt.get('candidate_sha256')!=digest(candidate):
        raise ContractRepairError('repair_historical_candidate_changed')
    return plan,copy.deepcopy(parent),copy.deepcopy(child),copy.deepcopy(receipt)
