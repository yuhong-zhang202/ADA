"""Check the production draft decoder against the preceding qualification's settled response."""
import copy
import json
from contextlib import closing
from dataclasses import replace

from ada import cli_gate_a_priority as entry
from ada.adapters import incremental_drafts as drafts, relation_representation as wire
from ada.adapters.catalog import canonical, digest
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import context, validate_correction_candidate
from ada.state import plan_link_window, priority_delivery_budget as policy, priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadOnlyReadinessStore
from docs.audits.gate_a_plan_link_draft_replay import RUN, replay as replay_predecessor


def replay():
    historical = replay_predecessor()
    request = RUN + ':ada:2'
    with closing(entry.ReadOnlyLedger(runtime.SELECTION_LEDGER_PATH.parent)) as ledger:
        settled = ledger.request(request)
    with closing(ReadOnlyReadinessStore(runtime.SELECTION_RUNS_DIRECTORY, RUN)) as journal:
        state = journal.load()
    freeze = json.loads((plan_link_window.DIRECTORY / 'launch/freeze.json').read_bytes())
    source, knowledge, _ = entry.materials(freeze, policy.QUALIFICATION)
    old = context(source, state)
    canonical_old = wire.output_from_wire(json.loads(settled['response']), old)
    state['manifest']['relation_representation'] = drafts.VERSION
    new = context(source, state)
    model = entry.ReadinessModel(replace(entry.configuration(policy.QUALIFICATION), max_input_tokens=100000),
                                 entry.HTTPSJSONTransport())
    model.interface_version = 'thin-contract-v1'
    model.bind_knowledge(knowledge)
    model.bind_audit_policy(state['manifest']['audit_policy'])
    model.bind_mapping_policy(state['manifest']['mapping_policy'])
    model.bind_reference_policy(state['manifest']['reference_policy'])
    model.bind_thin_request(request)
    payload = model.project(new)
    binding = model._thin_bindings[request]
    original_ids = {r['id'] for r in state['requirements']}
    selected = copy.deepcopy(canonical_old)
    all_rows = selected['parameters']['requirements']
    selected['parameters']['requirements'] = [r for r in all_rows if r['id'] not in original_ids]
    outbound = wire.output_to_wire(selected, new)
    host, _ = interpret(canonical(outbound).decode(), binding, new, request_id=request,
                        audit_policy=model.audit_policy, mapping_policy=model.mapping_policy,
                        reference_policy=model.reference_policy)
    decoded = json.loads(host)
    assert validate_correction_candidate(decoded, state, source.specification, source=source) == []
    assert decoded['parameters']['requirements'] == selected['parameters']['requirements']
    assert all(set(row).isdisjoint(drafts.OWNED) for row in outbound['parameters'][drafts.NEW_ROWS])
    assert wire.restore_context(json.loads(payload['messages'][-1]['content'])) == new
    spoof = copy.deepcopy(outbound)
    spoof['parameters'][drafts.NEW_ROWS][0]['id'] = sorted(original_ids)[0]
    try:
        interpret(canonical(spoof).decode(), binding, new, request_id=request, audit_policy=model.audit_policy,
                  mapping_policy=model.mapping_policy, reference_policy=model.reference_policy)
    except ValueError:
        pass
    else:
        raise AssertionError('client supplied identity accepted')
    echo = copy.deepcopy(state['requirements'][0])
    stripped = {k:v for k,v in echo.items() if k not in (*drafts.OWNED, 'version')}
    try:
        drafts.decode({drafts.NEW_ROWS:[stripped]}, new['state'])
    except ValueError as exc:
        assert str(exc) == 'incremental_draft_repeated_content'
    else:
        raise AssertionError('earlier requirement redefined')
    return dict(model_api_calls=0, historical_run=RUN, historical_failure=historical['original_codes'],
                original_response_sha256=historical['raw_response_sha256'], new_projection_sha256=digest(payload),
                previous_ids=sorted(original_ids), host_assigned_ids=[r['id'] for r in decoded['parameters']['requirements']],
                host_checks_passed=True, emitted_existing_id_rejected=True, verbatim_echo_rejected=True,
                full_request_context_retained=True)


if __name__ == '__main__':
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
