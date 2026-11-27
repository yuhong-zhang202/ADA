"""Reproduce the second clause stop against the original ledger, without model calls."""
import copy
import json
import socket
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from unittest.mock import patch

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical, digest
from ada.adapters.relation_representation import wire_diagnostics
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import context, validate_correction_candidate
from ada.state import plan_link_window as window
from ada.state import priority_delivery_budget as policy, priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadOnlyReadinessStore


RUN = '7477639597f140c985954be9095d2d5a'


def replay():
    if not __debug__:
        raise ValueError('replay_requires_assertions')
    parent_id = RUN + ':ada:2'
    with closing(entry.ReadOnlyLedger(runtime.SELECTION_LEDGER_PATH.parent)) as ledger:
        parent = ledger.request(parent_id)
        first = ledger.request(RUN + ':ada:1')
        usage = ledger.usage()
        config = json.loads(ledger.db.execute(
            'SELECT model_config FROM request_pricing WHERE request_id=?', (parent_id,)).fetchone()[0])
    assert parent['status'] == first['status'] == 'SETTLED'
    with closing(ReadOnlyReadinessStore(runtime.SELECTION_RUNS_DIRECTORY, RUN)) as journal:
        state, events = journal.load(), journal.events()
    diagnostic, = [e['payload']['report'] for e in events if e['kind'] == 'contract_diagnostics']
    freeze = json.loads((window.DIRECTORY/'launch/freeze.json').read_bytes())
    assert state['manifest']['priority_workflow_freeze'] == digest(freeze)
    source, knowledge, _ = entry.materials(freeze, policy.QUALIFICATION)
    adapter = entry.ReadinessModel(replace(entry.configuration(policy.QUALIFICATION),
        max_input_tokens=config['max_input_tokens']), entry.HTTPSJSONTransport())
    adapter.interface_version = 'thin-contract-v1'
    adapter.bind_knowledge(knowledge)
    adapter.bind_audit_policy(state['manifest']['audit_policy'])
    adapter.bind_mapping_policy(state['manifest']['mapping_policy'])
    adapter.bind_reference_policy(state['manifest']['reference_policy'])
    adapter.bind_thin_request(parent_id)
    envelope = context(source, state)
    payload = adapter.project(envelope)
    assert digest(payload) == parent['projection']
    binding = adapter._thin_bindings[parent_id]

    def check(candidate):
        host, receipt = interpret(canonical(candidate).decode(), binding, envelope, request_id=parent_id,
            audit_policy=adapter.audit_policy, mapping_policy=adapter.mapping_policy,
            reference_policy=adapter.reference_policy)
        report = validate_correction_candidate(json.loads(host), state, source.specification, source=source)
        if report is None:
            return {'errors': [], 'total_errors': 0, 'skipped_checks': []}
        return json.loads(wire_diagnostics(report, receipt, binding, candidate, envelope=envelope).feedback_json)

    actual = json.loads(parent['response'])
    original = check(actual)
    assert original == diagnostic and [error['code'] for error in original['errors']] == ['requirement_identity_duplicate']
    first_rows = json.loads(first['response'])['parameters']['requirements']
    prior = {row['id']: row for row in first_rows}
    returned = actual['parameters']['requirements']
    assert len({r['id'] for r in returned}) == len(returned)
    duplicate_changes = {r['id']: [key for key in r if r[key] != prior[r['id']][key]]
                         for r in returned if r['id'] in prior}
    assert all(row['specification_refs'] == ['S1'] for row in first_rows)
    assert all(row['specification_refs'] == ['S2'] for row in returned)
    delta = copy.deepcopy(actual)
    delta['parameters']['requirements'] = [row for row in returned if row['id'] not in prior]
    trimmed = check(delta)
    assert trimmed['total_errors'] == 0 and not trimmed['skipped_checks']
    control = copy.deepcopy(delta)
    control['parameters']['requirements'].insert(0, copy.deepcopy(returned[0]))
    restored = check(control)
    assert [error['code'] for error in restored['errors']] == ['requirement_identity_duplicate']
    with closing(entry.ReadOnlyLedger(runtime.SELECTION_LEDGER_PATH.parent)) as ledger:
        assert ledger.usage() == usage and ledger.request(parent_id) == parent
    with closing(ReadOnlyReadinessStore(runtime.SELECTION_RUNS_DIRECTORY, RUN)) as journal:
        assert journal.load() == state and journal.events() == events
    return dict(run_id=RUN, source_version=source.version, input_projection_sha256=parent['projection'],
                raw_response_sha256=sha256(parent['response'].encode()).hexdigest(),
                original_codes=[error['code'] for error in original['errors']],
                first_clause_ids=list(prior), second_response_ids=[row['id'] for row in returned],
                repeated_ids_changed_fields=duplicate_changes,
                new_only_ids=[row['id'] for row in delta['parameters']['requirements']],
                new_only_full_host_checks=trimmed,
                one_old_definition_restored=[error['code'] for error in restored['errors']],
                original_ledger_and_journal_unchanged=True, simulated_variant_only=True,
                model_api_calls=0, semantic_verdict=None)


def deny_network(*args, **kwargs):
    raise AssertionError('offline_replay_has_no_transport')


if __name__ == '__main__':
    with patch.object(socket.socket, 'connect', deny_network), patch.object(entry.HTTPSJSONTransport, 'post', deny_network):
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
