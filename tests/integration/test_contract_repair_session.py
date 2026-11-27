"""Real temporary SQLite store/ledger; fake counted sender, never model API."""
import copy
import json

import pytest

from ada.adapters.catalog import digest
from ada.adapters.contract_repair import CLAIM_KEY, ContractError, ContractRepairError, RepairTarget
from ada.cli_gate_a import BASE_PLAN
from ada.state.contract_repair_session import OUTCOME_KEY, SESSION_KEY, repair_once
from ada.state.control import Reservation
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger


class Crash(BaseException):
    pass


@pytest.fixture
def fixture(tmp_path):
    store = ReadinessStore(tmp_path / 'runs')
    store.save({'phase': 'relation_draft', 'model_calls': 3, 'requirements': []})
    ledger = StageLedger(tmp_path / 'stage', copy.deepcopy(BASE_PLAN))
    ledger.register_run(store.run_id, {})
    raw = json.dumps({'reason': 'same', 'parameters': {'reference': 'BAD', 'definition': 'Preserve this text.'}})
    payload = {'model': 'fixed-test-model', 'messages': [{'role': 'user', 'content': 'Neutral context'}],
               'response_format': {'type': 'json_schema', 'json_schema': {'schema': {'type': 'object'}}}}
    parent = store.run_id + ':ada:2'
    ledger.reserve(parent, store.run_id, 'R1', 'ada', digest(payload), Reservation(1000, 1000, 10000))
    ledger.settle(parent, {'input_tokens': 1, 'output_tokens': 1}, 10, raw)
    error = ContractError(('parameters', 'reference'), 'public_reference', 'Select a public source ID.',
                          'reference', RepairTarget(('parameters', 'reference'), 'reference', ('PUBLIC-A', 'PUBLIC-B')))
    env = {'role': 'ada', 'state': {'phase': 'relation_draft'}, 'specification': {'version': 'neutral'}}
    result = {'store': store, 'ledger': ledger, 'parent': parent, 'payload': payload, 'errors': [error],
              'envelope': env, 'raw': raw, 'count': 0, 'transport': 0, 'tmp_path': tmp_path}
    yield result
    result['store'].close()
    ledger.close()


def corrected(fixture):
    result = json.loads(fixture['raw'])
    result['parameters']['reference'] = 'PUBLIC-A'
    return result


def sender(fixture, *, after=None, child_error=None, child_payload=None, mutate=None):
    def send(*, request_id, payload):
        fixture['count'] += 1
        # The program rejection and claim must exist before entering sender.
        state = fixture['store'].load()
        assert CLAIM_KEY in state and SESSION_KEY in state
        kinds = [event['kind'] for event in fixture['store'].events()]
        assert kinds.count('contract_repair_rejected') == kinds.count('contract_repair_claimed') == 1
        ledger = fixture['ledger']
        with ledger.sender_guard():
            ledger.reserve(request_id, fixture['store'].run_id, 'R1', 'ada',
                           digest(payload if child_payload is None else child_payload),
                           Reservation(2000, 1000, 20000))
            if after == 'reserve':
                raise Crash()
            fixture['transport'] += 1
            value = corrected(fixture)
            if mutate:
                mutate(value)
            usage = {'input_tokens': 2, 'output_tokens': 3}
            if child_error is not None:
                usage['error'] = child_error
            ledger.settle(request_id, usage, 28, json.dumps(value))
            if after == 'settle':
                raise Crash()
            if after == 'settle_exception':
                raise RuntimeError('not exposed')
        # Deliberately false: the coordinator must use the ledger response.
        return {'status': 'FAILED', 'response': 'callback values are not authority'}
    return send


def invoke(fixture, **changes):
    args = dict(store=fixture['store'], ledger=fixture['ledger'],
                parent_request_id=fixture['parent'], envelope=fixture['envelope'],
                errors=fixture['errors'], original_payload=fixture['payload'],
                send_repair=sender(fixture), full_validate=lambda value: [],
                live_check=lambda envelope: None, allow_send=True)
    args.update(changes)
    return repair_once(**args)


def reopen(fixture):
    run_id = fixture['store'].run_id
    fixture['store'].close()
    fixture['store'] = ReadinessStore(fixture['tmp_path'] / 'runs', resume=run_id)


def test_real_ledger_request_used_and_same_run_state_not_committed(fixture):
    before = fixture['ledger'].request(fixture['parent'])
    candidate, receipt = invoke(fixture)
    assert candidate == corrected(fixture)
    assert receipt['formal_acceptance'] is False and receipt['replayed'] is False
    assert receipt['input_tokens'] == 2 and receipt['estimated_cost_micros'] == 28
    assert fixture['ledger'].request(fixture['parent']) == before
    state = fixture['store'].load()
    assert state['model_calls'] == 3 and state['phase'] == 'relation_draft' and state['requirements'] == []
    assert state[OUTCOME_KEY]['candidate_sha256'] == digest(candidate)
    assert fixture['count'] == fixture['transport'] == 1


def test_default_setting_prevents_claim_or_paid_send(fixture):
    args = dict(store=fixture['store'], ledger=fixture['ledger'], parent_request_id=fixture['parent'],
                envelope=fixture['envelope'], errors=fixture['errors'], original_payload=fixture['payload'],
                send_repair=sender(fixture), full_validate=lambda value: [], live_check=lambda envelope: None)
    with pytest.raises(ContractRepairError, match='sending_disabled'):
        repair_once(**args)
    assert fixture['count'] == 0 and not fixture['store'].events()
    assert CLAIM_KEY not in fixture['store'].load()


def test_settled_replay_after_reopen_does_not_send_or_charge_again(fixture):
    first, receipt = invoke(fixture)
    usage = fixture['ledger'].usage()
    reopen(fixture)
    second, replay = invoke(fixture, allow_send=False)
    assert first == second and replay['replayed'] is True
    assert fixture['ledger'].usage() == usage and fixture['count'] == 1
    kinds = [row['kind'] for row in fixture['store'].events()]
    assert kinds.count('contract_repair_validated') == 1


def test_crash_after_claim_before_reserve_never_resends(fixture):
    from ada.cli_gate_a_priority import require_source_edges_paid_resume
    def crash(**kwargs):
        fixture['count'] += 1
        raise Crash()
    with pytest.raises(Crash):
        invoke(fixture, send_repair=crash)
    assert fixture['ledger'].request(fixture['parent'] + ':contract:1') is None
    reopen(fixture)
    usage = fixture['ledger'].usage()
    with pytest.raises(ValueError, match='source_edges_paid_resume_stopped'):
        require_source_edges_paid_resume(fixture['store'].load(),fixture['store'].events(),ledger=fixture['ledger'])
    assert fixture['ledger'].usage() == usage
    with pytest.raises(ContractRepairError, match='consumed_without_settled_child'):
        invoke(fixture)
    assert fixture['count'] == 1 and fixture['transport'] == 0
    assert CLAIM_KEY in fixture['store'].load()


def test_crash_after_settle_replays_without_second_send(fixture):
    from ada.cli_gate_a_priority import require_source_edges_paid_resume
    with pytest.raises(Crash):
        invoke(fixture, send_repair=sender(fixture, after='settle'))
    usage = fixture['ledger'].usage()
    reopen(fixture)
    require_source_edges_paid_resume(fixture['store'].load(),fixture['store'].events(),ledger=fixture['ledger'])
    candidate, receipt = invoke(fixture, allow_send=False)
    assert candidate == corrected(fixture) and receipt['replayed'] is True
    assert fixture['count'] == fixture['transport'] == 1 and fixture['ledger'].usage() == usage


def test_sender_exception_after_settle_retains_known_usage_and_allows_replay(fixture):
    with pytest.raises(ContractRepairError, match='repair_sender_failed'):
        invoke(fixture, send_repair=sender(fixture, after='settle_exception'))
    assert fixture['ledger'].request(fixture['parent'] + ':contract:1')['status'] == 'SETTLED'
    _, receipt = invoke(fixture)
    assert receipt['replayed'] and fixture['count'] == 1


@pytest.mark.parametrize('status', ['PENDING', 'UNKNOWN'])
def test_reserved_or_unknown_child_never_retries(fixture, status):
    with pytest.raises(Crash):
        invoke(fixture, send_repair=sender(fixture, after='reserve'))
    child_id = fixture['parent'] + ':contract:1'
    if status == 'UNKNOWN':
        fixture['ledger'].unknown(child_id, 'timeout_unknown')
    usage = fixture['ledger'].usage()
    reopen(fixture)
    with pytest.raises(ContractRepairError, match='billing_or_result_unresolved'):
        invoke(fixture)
    assert fixture['count'] == 1 and fixture['transport'] == 0
    assert fixture['ledger'].usage() == usage
    assert fixture['ledger'].request(child_id)['status'] == status


def test_budget_rejection_consumes_slot_and_never_resets_it(fixture):
    def rejected(*, request_id, payload):
        fixture['count'] += 1
        fixture['ledger'].reserve(request_id, fixture['store'].run_id, 'R1', 'ada', digest(payload),
                                   Reservation(1, 1, BASE_PLAN['limits']['stage']['cost_micros'] + 1))
    with pytest.raises(ContractRepairError, match='sender_failed'):
        invoke(fixture, send_repair=rejected)
    state = fixture['store'].load()
    assert CLAIM_KEY in state and fixture['ledger'].usage()[0] == 1
    with pytest.raises(ContractRepairError, match='terminal_rejection'):
        invoke(fixture)
    assert fixture['count'] == 1


def test_callback_cannot_self_report_a_settled_response(fixture):
    def fake(**kwargs):
        fixture['count'] += 1
        return {'status': 'SETTLED', 'response': json.dumps(corrected(fixture))}
    with pytest.raises(ContractRepairError, match='consumed_without_settled_child'):
        invoke(fixture, send_repair=fake)
    assert OUTCOME_KEY not in fixture['store'].load()


def test_claim_is_shared_across_phases_and_cannot_change_parent(fixture):
    invoke(fixture)
    second = fixture['store'].run_id + ':ada:8'
    fixture['ledger'].reserve(second, fixture['store'].run_id, 'R1', 'ada', digest(fixture['payload']),
                              Reservation(1000, 1000, 10000))
    fixture['ledger'].settle(second, {'input_tokens': 1, 'output_tokens': 1}, 10, fixture['raw'])
    state = fixture['store'].load()
    state['phase'] = 'investigation'
    fixture['store'].save(state)
    with pytest.raises(ContractRepairError, match='repair_slot_already_spent'):
        invoke(fixture, parent_request_id=second)
    assert fixture['count'] == 1


def test_checkpoint_injection_without_program_events_is_rejected(fixture):
    state = fixture['store'].load()
    state[CLAIM_KEY] = {'status': 'CLAIMED'}
    state[SESSION_KEY] = {'origin': 'host.contract_repair_session.v1'}
    fixture['store'].save(state)
    with pytest.raises(ContractRepairError, match='program_event_missing'):
        invoke(fixture)
    assert fixture['count'] == 0


@pytest.mark.parametrize('change', ['claim', 'plan', 'remove_claim_event', 'duplicate_claim_event'])
def test_persisted_plan_and_program_event_must_agree(fixture, change):
    invoke(fixture)
    state = fixture['store'].load()
    if change == 'claim':
        state[CLAIM_KEY]['parent_raw_sha256'] = '0' * 64
    elif change == 'plan':
        state[SESSION_KEY]['plan']['snapshot_sha256'] = '0' * 64
    elif change == 'remove_claim_event':
        fixture['store'].connection.execute("DELETE FROM events WHERE kind='contract_repair_claimed'")
    else:
        fixture['store'].connection.execute("INSERT INTO events SELECT 'duplicate',run_id,requirement_id,version,kind,time,payload FROM events WHERE kind='contract_repair_claimed'")
    fixture['store'].save(state)
    with pytest.raises(ContractRepairError, match='program_event_missing|checkpoint_event_mismatch'):
        invoke(fixture)
    assert fixture['count'] == 1


@pytest.mark.parametrize('error', ['invalid_proposal', 'incomplete_or_unsupported_finish', 'not_sent:changed'])
def test_settled_child_with_any_error_stops(fixture, error):
    with pytest.raises(ContractRepairError, match='settled_with_error'):
        invoke(fixture, send_repair=sender(fixture, child_error=error))
    assert fixture['ledger'].request(fixture['parent'] + ':contract:1')['status'] == 'SETTLED'
    assert OUTCOME_KEY not in fixture['store'].load()


def test_different_child_payload_cannot_replay(fixture):
    with pytest.raises(ContractRepairError, match='child_identity_changed'):
        invoke(fixture, send_repair=sender(fixture, child_payload={'changed': True}))
    assert OUTCOME_KEY not in fixture['store'].load()


def test_changed_normal_context_or_original_payload_rejected(fixture):
    invoke(fixture)
    envelope = copy.deepcopy(fixture['envelope'])
    envelope['specification']['version'] = 'new'
    with pytest.raises(ContractRepairError, match='checkpoint_event_mismatch'):
        invoke(fixture, envelope=envelope)
    payload = copy.deepcopy(fixture['payload'])
    payload['messages'][0]['content'] = 'changed'
    with pytest.raises(ContractRepairError, match='parent_payload_changed'):
        invoke(fixture, original_payload=payload)
    assert fixture['count'] == 1


def test_revoked_source_or_knowledge_stops_before_claim_and_on_replay(fixture):
    def revoked(envelope):
        raise PermissionError('untrusted external detail')
    with pytest.raises(ContractRepairError, match='live_check_failed') as caught:
        invoke(fixture, live_check=revoked)
    assert 'external detail' not in str(caught.value)
    assert not fixture['store'].events() and fixture['count'] == 0
    invoke(fixture)
    with pytest.raises(ContractRepairError, match='live_check_failed'):
        invoke(fixture, live_check=revoked)
    assert fixture['count'] == 1


def test_full_validation_rejection_is_terminal_even_when_future_callback_changes(fixture):
    error = ContractError(('parameters', 'definition'), 'unresolved_host_rule',
                          'The complete authoritative rule failed.', 'global')
    with pytest.raises(ContractRepairError, match='failed_complete_host_validation'):
        invoke(fixture, full_validate=lambda value: [error])
    assert OUTCOME_KEY not in fixture['store'].load()
    with pytest.raises(ContractRepairError, match='terminal_rejection'):
        invoke(fixture, full_validate=lambda value: [])
    assert fixture['count'] == 1


def test_repair_cannot_change_legal_business_text(fixture):
    with pytest.raises(ContractRepairError, match='changed_frozen_content'):
        invoke(fixture, send_repair=sender(fixture, mutate=lambda value: value['parameters'].update(definition='invented')))
    assert OUTCOME_KEY not in fixture['store'].load()


def test_live_check_runs_again_after_settlement(fixture):
    checks = 0
    def revoke_after_send(envelope):
        nonlocal checks
        checks += 1
        return False if checks == 3 else None
    with pytest.raises(ContractRepairError, match='live_check_failed'):
        invoke(fixture, live_check=revoke_after_send)
    assert fixture['transport'] == 1 and OUTCOME_KEY not in fixture['store'].load()


def test_run_lock_prevents_competing_coordinator(fixture):
    with pytest.raises(ValueError, match='run_already_active'):
        ReadinessStore(fixture['tmp_path'] / 'runs', resume=fixture['store'].run_id)


def test_incomplete_parent_cannot_claim_even_if_caller_supplies_errors(fixture):
    fixture['ledger'].db.execute("UPDATE requests SET error='incomplete_or_unsupported_finish' WHERE id=?", (fixture['parent'],))
    with pytest.raises(ContractRepairError, match='parent_not_settled_complete'):
        invoke(fixture)
    assert fixture['count'] == 0 and CLAIM_KEY not in fixture['store'].load()


def test_successful_replay_still_requires_complete_revalidation(fixture):
    invoke(fixture)
    calls = []
    _, receipt = invoke(fixture, allow_send=False, full_validate=lambda value: calls.append(value) or [])
    assert receipt['replayed'] and calls == [corrected(fixture)] and fixture['count'] == 1


@pytest.mark.parametrize('key,value', [('phase', 'investigation'), ('requirements', [{'id': 'new-version'}]),
                                      ('model_calls', 4), ('pending_effect', True)])
def test_old_envelope_cannot_replay_against_changed_business_checkpoint(fixture, key, value):
    invoke(fixture)
    state = fixture['store'].load()
    state[key] = value
    fixture['store'].save(state)
    with pytest.raises(ContractRepairError, match='business_checkpoint_changed'):
        invoke(fixture, allow_send=False)
    assert fixture['count'] == 1


def test_full_host_validation_cannot_advance_checkpoint_before_return(fixture):
    def mutate(value):
        state = fixture['store'].load()
        state['phase'] = 'different'
        fixture['store'].save(state)
        return []
    with pytest.raises(ContractRepairError, match='business_checkpoint_changed'):
        invoke(fixture, full_validate=mutate)
    assert OUTCOME_KEY not in fixture['store'].load()


def test_source_revoked_during_full_validation_is_checked_before_return(fixture):
    active = True
    def validate(value):
        nonlocal active
        active = False
        return []
    with pytest.raises(ContractRepairError, match='live_check_failed'):
        invoke(fixture, full_validate=validate, live_check=lambda envelope: active)
    assert OUTCOME_KEY not in fixture['store'].load()


@pytest.mark.parametrize('row', ['parent', 'child'])
def test_ledger_response_changed_during_full_validation_is_detected(fixture, row):
    def mutate(value):
        request_id = fixture['parent'] + (':contract:1' if row == 'child' else '')
        fixture['ledger'].db.execute('UPDATE requests SET response=? WHERE id=?', ('{}', request_id))
        return []
    with pytest.raises(ContractRepairError, match='parent_changed|child_changed'):
        invoke(fixture, full_validate=mutate)
    assert OUTCOME_KEY not in fixture['store'].load()


@pytest.mark.parametrize('suffix', [':format:1', ':contract:1'])
def test_preexisting_other_repair_request_already_consumes_same_run_eligibility(fixture, suffix):
    request_id = fixture['store'].run_id + ':ada:earlier' + suffix
    fixture['ledger'].reserve(request_id, fixture['store'].run_id, 'R1', 'ada', 'legacy', Reservation(1000, 1000, 10000))
    fixture['ledger'].settle(request_id, {'input_tokens': 1, 'output_tokens': 1}, 10, '{}')
    with pytest.raises(ContractRepairError, match='repair_slot_already_spent'):
        invoke(fixture)
    assert fixture['count'] == 0 and CLAIM_KEY not in fixture['store'].load()
