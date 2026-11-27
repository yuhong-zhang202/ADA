"""Read-only original-input replay of the independent November 27 qualification."""
import copy
import json
import socket
from contextlib import closing
from hashlib import sha256
from unittest.mock import patch

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import (CLAIM_KEY, ContractRepairError, build_repair_payload,
                                         claim_once, prepare_plan, validate_replacement)
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.relation_representation import wire_diagnostics
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import context, validate_correction_candidate
from ada.state import incremental_window as window, priority_delivery_budget as policy, priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadOnlyReadinessStore

RUN = '1ccb4f65fae94e739f34a195671eb43b'
# Analyst-selected counterfactual for this stopped case only. No provider or runtime loads this table.
SELECTIONS = {'R1':'op-filter-orders', 'R2':'op-filter-orders', 'R3':'op-track-production',
              'R4':'op-check-quality-freeze', 'R5':'op-validate-inventory', 'R6':'op-verify-logistics',
              'R7':'op-check-finance-permit', 'R8':'op-enforce-shipment-qty-rules'}


def replay(*, compare_short_links=False):
    parent_id = RUN + ':ada:0'
    with closing(entry.ReadOnlyLedger(runtime.SELECTION_LEDGER_PATH.parent)) as ledger:
        parent, child = (ledger.request(key) for key in (parent_id, parent_id + ':contract:1'))
        usage = ledger.usage()
    assert parent['status'] == child['status'] == 'SETTLED'
    with closing(ReadOnlyReadinessStore(runtime.SELECTION_RUNS_DIRECTORY, RUN)) as journal:
        state, events = journal.load(), journal.events()
    freeze = json.loads((window.DIRECTORY / 'launch/freeze.json').read_bytes())
    assert state['manifest']['priority_workflow_freeze'] == digest(freeze)
    source, knowledge, _ = entry.materials(freeze, policy.QUALIFICATION)
    envelope = context(source, state)
    adapter = entry.ReadinessModel(entry.configuration(policy.QUALIFICATION), entry.HTTPSJSONTransport())
    adapter.interface_version = 'thin-contract-v1'
    adapter.bind_knowledge(knowledge)
    adapter.bind_audit_policy(state['manifest']['audit_policy'])
    adapter.bind_mapping_policy(state['manifest']['mapping_policy'])
    adapter.bind_reference_policy(state['manifest']['reference_policy'])
    adapter.bind_thin_request(parent_id)
    payload = adapter.project(envelope)
    binding = adapter._thin_bindings[parent_id]
    assert digest(payload) == parent['projection']

    def host(value):
        raw, receipt = interpret(canonical(value).decode(), binding, envelope, request_id=parent_id,
                                 audit_policy=adapter.audit_policy, mapping_policy=adapter.mapping_policy,
                                 reference_policy=adapter.reference_policy)
        result = validate_correction_candidate(json.loads(raw), state, source.specification, source=source)
        return wire_diagnostics(result, receipt, binding, value, envelope=envelope)

    def check(value):
        return diagnose(value, json.loads(binding.schema_json), host_validate=host,
                        reference_policy=adapter.reference_policy, representation=window.REPRESENTATION)

    initial, returned = (json.loads(row['response']) for row in (parent, child))
    report = check(initial)
    recorded, = [e['payload']['report'] for e in events if e['kind'] == 'contract_diagnostics']
    assert json.loads(report.feedback_json) == recorded
    plan = prepare_plan(run_id=RUN, parent_request_id=parent_id, parent_status=parent['status'],
                        parent_raw=parent['response'], snapshot_sha256=digest(envelope), report=report,
                        allow_reference_keys=True, allow_source_roles=True)
    correction_payload = build_repair_payload(payload, plan)
    assert digest(correction_payload) == child['projection']
    message = json.loads(correction_payload['messages'][-1]['content'])
    assert message['original_candidate'] == initial and message['errors'] == recorded
    assert [t['values'][0] for t in message['allowed_targets']] == list(SELECTIONS)
    assert all(t['mode']=='select_operation_source' for t in message['allowed_targets'])
    assert 'Only add this ID with integer 1' in message['instruction']
    assert set(initial) == set(returned) == {'reason','parameters'}
    assert initial['parameters'] == returned['parameters'] and initial['reason'] != returned['reason']
    claim = claim_once({}, plan)[CLAIM_KEY]

    def adjudicate(value):
        try:
            validate_replacement(plan, canonical(value).decode(), claim=claim,
                                 current_snapshot_sha256=digest(envelope), full_validate=check)
        except ContractRepairError as exc:
            return str(exc)
        return 'PLANNING_HOST_CHECKS_PASSED'

    measured = adjudicate(returned)
    assert measured == 'operation_source_selection_required'
    variant = copy.deepcopy(initial)
    ops = {op['id']: op for op in variant['parameters']['plan']['operations']}
    assert all(set(op['basis']['sources']).isdisjoint(SELECTIONS) for op in ops.values())
    for rule, op in SELECTIONS.items():
        ops[op]['basis']['sources'][rule] = 1
    positive = adjudicate(variant)
    assert positive == 'PLANNING_HOST_CHECKS_PASSED'
    # Isolate every required selection, without an alternate model answer or witness from a hidden rubric.
    negatives = {}
    for rule, op in SELECTIONS.items():
        del ops[op]['basis']['sources'][rule]
        negatives[rule] = adjudicate(variant)
        ops[op]['basis']['sources'][rule] = 1
    assert set(negatives.values()) == {measured}
    with closing(entry.ReadOnlyLedger(runtime.SELECTION_LEDGER_PATH.parent)) as ledger:
        assert ledger.usage() == usage and ledger.request(parent['id']) == parent and ledger.request(child['id']) == child
    with closing(ReadOnlyReadinessStore(runtime.SELECTION_RUNS_DIRECTORY, RUN)) as journal:
        assert journal.load() == state and journal.events() == events
    if compare_short_links:
        compact = prepare_plan(run_id=RUN, parent_request_id=parent_id, parent_status=parent['status'],
                               parent_raw=parent['response'], snapshot_sha256=digest(envelope), report=report,
                               allow_reference_keys=True, allow_source_roles=True, compact_plan_links=True)
        patch_request = build_repair_payload(payload, compact)
        assert set(patch_request['response_format']['json_schema']['schema']['properties']) == {'links'}
        patch_claim = claim_once({}, compact)[CLAIM_KEY]
        links = {key:[operation] for key,operation in SELECTIONS.items()}
        def replacement(submission):
            return validate_replacement(compact, canonical(submission).decode(), claim=patch_claim,
                                        current_snapshot_sha256=digest(envelope), full_validate=check)
        restored = replacement({'links':links})
        assert restored == variant and restored['reason'] == initial['reason']
        negatives = {}
        for rule in links:
            try:
                replacement({'links':{k:v for k,v in links.items() if k != rule}})
            except ContractRepairError as exc:
                negatives[rule] = str(exc)
        assert set(negatives) == set(links)
        return dict(run_id=RUN, human_supplied_test_links=links, full_host_validation=True,
                    unchanged_except_selected_links=True, missing_single_rule_rejected=negatives,
                    old_full_response_bytes=len(child['response'].encode()),
                    short_test_response_bytes=len(canonical({'links':links})),
                    model_api_calls=0)
    return dict(original_parent_projection_sha256=digest(payload), original_correction_projection_sha256=digest(correction_payload),
                actual_parent_response_sha256=sha256(parent['response'].encode()).hexdigest(),
                actual_correction_response_sha256=sha256(child['response'].encode()).hexdigest(),
                actual_parent_business_parameters_sha256=digest(initial['parameters']),
                actual_correction_business_parameters_sha256=digest(returned['parameters']),
                actual_changed_top_level_fields=['reason'], original_plan_operations=len(ops),
                business_rules_flagged=list(SELECTIONS), actual_error_reproduced=measured,
                simulated_choices=SELECTIONS, simulated_eight_link_result=positive, leave_one_out_results=negatives,
                original_business_text_preserved_in_simulation=True, original_ledger_and_journal_unchanged=True,
                model_api_calls=0, semantic_review_performed=False)


def offline(*args, **kwargs):
    raise AssertionError('offline_replay_has_no_transport')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('replay_requires_assertions')
    with patch.object(socket.socket, 'connect', offline), patch.object(entry.HTTPSJSONTransport, 'post', offline):
        print(json.dumps(replay(), ensure_ascii=False, indent=2))
