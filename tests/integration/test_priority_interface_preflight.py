"""Neutral software responses, temporary SQLite, no supplier or business PASS."""
import copy
import json
import subprocess
import sys

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import CloudConfig
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.domain.contracts import Action
from ada.state import priority_admission as admission
from ada.state import priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadinessStore
from scripts import priority_interface_preflight as probe
from tests.unit.test_priority_delivery_runtime import seeded, activate_fixture, manifest


def action_for(unit):
    """Test-only lawful responses, never used by the supplier-facing builder."""
    family = probe._family(unit)
    case = probe.build(unit)
    reason = 'Check the documented neutral software inputs.'
    evidence = []
    target = {'requirement_id': 'REQ-A', 'field': 'information', 'index': 0}
    mapping = [{'item_id': 'OP-A', 'targets': [target]}]
    if family in {'plan', 'correction'}:
        tool, p = 'plan_relations', {'plan': probe._seed_plan()}
        if family == 'correction':
            reason = 'Check the software fixture clause reference packaging.'
    elif family == 'draft':
        tool, p = 'draft_related_requirements', {'requirements': [probe._seed_requirement()], 'mappings': mapping}
    elif family == 'critique':
        tool, p = 'critique_relations', {'requirements_sha256': case.envelope['state']['requirements_sha256'],
            'critique': {'findings': [], 'coverage_note': 'Software response without a mandatory finding.'}}
    elif family == 'repair':
        tool, p = 'repair_relations', {
            **{k: case.envelope['state'][k] for k in ('requirements_sha256', 'plan_sha256', 'critique_sha256')},
            'plan_updates': {'operations': [], 'relations': []}, 'updates': [], 'mappings': mapping,
            'dispositions': [{'issue_id': 'ISSUE-A', 'decision': 'unresolved',
                'basis': {'source_ids': ['TASK-A']}, 'rationale': 'This wording remains uncertain.',
                'affected_requirement_ids': ['REQ-A']}]}
    elif family == 'investigation':
        tool, p, evidence = 'inspect_source', {'source': 'readings', 'where': {}}, ['E1']
    else:
        tool, p = 'owner_response', {'actor': 'sensor_custodian', 'scope': 'approve_sandbox_identity_view',
            'document_ids': ['RULE-B'], 'decision': 'unknown',
            'explanation': 'The interface response does not authorize any real sandbox.'}
    return Action(tool, p, reason, evidence)


@pytest.mark.parametrize('unit', probe.UNITS)
def test_real_contract_check_accepts_neutral_response_without_mutation(unit):
    case = probe.build(unit)
    action = action_for(unit)
    before = canonical({'source': case.source._contents(), 'envelope': case.envelope, 'action': vars(action)})
    result = case.check(action, case.envelope)
    assert result['errors'] == [], result
    assert len(result['checks']) >= 3
    assert canonical({'source': case.source._contents(), 'envelope': case.envelope, 'action': vars(action)}) == before
    assert case.check(action, case.envelope) == result


def test_complete_serialized_payloads_have_fixed_twenty_k_margin_and_rebuild_cross_process():
    report = probe.offline_report()
    assert report['model_api_calls'] == 0 and report['supplier_verified'] is False
    assert report['business_qualified'] is False
    assert all(item['input_cap'] == 20000 and item['at_least_ten_percent_margin'] for item in report['interfaces'])
    actual = json.loads(subprocess.check_output([sys.executable, '-m', 'scripts.priority_interface_preflight'], text=True))
    assert actual == report
    for unit in probe.UNITS:
        first = probe.build(unit); second = probe.build(unit)
        assert first.envelope == second.envelope and first.source.version == second.source.version
        assert first.manifest == second.manifest


@pytest.mark.parametrize('unit', probe.UNITS)
def test_modified_material_or_envelope_never_receives_success(unit):
    case = probe.build(unit); action = action_for(unit)
    changed = copy.deepcopy(case.envelope); changed['state']['new_injected_field'] = True
    assert case.check(action, changed)['errors'] == ['neutral_envelope_changed']
    case.source.rules['facts'][0]['text'] = 'Mutated'
    assert case.check(action, case.envelope)['errors'] == ['neutral_source_changed']


@pytest.mark.parametrize('unit,field', [(probe.UNITS[0], 'clause'), (probe.UNITS[0], 'source'),
    (probe.UNITS[1], 'pointer'), (probe.UNITS[1], 'dependency'), (probe.UNITS[2], 'hash'),
    (probe.UNITS[3], 'disposition'), (probe.UNITS[3], 'accept_without_change'),
    (probe.UNITS[-1], 'scope'), (probe.UNITS[-1], 'document'), (probe.UNITS[-1], 'extra')])
def test_actual_contract_rejects_invalid_references_and_invariants(unit, field):
    case = probe.build(unit); action = action_for(unit); p = action.parameters
    if field == 'clause': p['plan']['operations'][0]['clause_refs'] = ['NO-SUCH-CLAUSE']
    elif field == 'source': p['plan']['operations'][0]['basis']['source_ids'] = ['NO-SUCH-SOURCE']
    elif field == 'pointer': p['mappings'][0]['targets'][0]['index'] = 19
    elif field == 'dependency': p['requirements'][0]['dependencies'] = ['NO-SUCH-REQ']
    elif field == 'hash': p['requirements_sha256'] = '0' * 64
    elif field == 'disposition': p['dispositions'] = []
    elif field == 'accept_without_change': p['dispositions'][0]['decision'] = 'accept'
    elif field == 'scope': p['scope'] = 'write_source'
    elif field == 'document': p['document_ids'] = ['NO-SUCH-DOC']
    elif field == 'extra': p['extra_permission'] = True
    assert case.check(action, case.envelope)['errors']


@pytest.mark.parametrize('decision', ['approve', 'deny', 'unknown'])
def test_owner_has_no_prescribed_decision(decision):
    case = probe.build(probe.UNITS[-1]); action = action_for(probe.UNITS[-1])
    action.parameters['decision'] = decision
    assert case.check(action, case.envelope)['errors'] == []


@pytest.mark.parametrize('decision', ['reject_with_basis', 'unresolved', 'accept'])
def test_revision_accepts_legitimate_alternatives_not_fixture_answer(decision):
    case = probe.build(probe.UNITS[3]); action = action_for(probe.UNITS[3])
    action.parameters['dispositions'][0]['decision'] = decision
    if decision == 'accept':
        changed = probe._seed_requirement(); changed['freshness'] = 'Use the requested sensor snapshot.'
        action.parameters['updates'] = [changed]
    assert case.check(action, case.envelope)['errors'] == []


@pytest.mark.parametrize('tool,parameters', [
    ('inspect_source', {'source': 'readings', 'where': {'sensor_id': 'sensor_a'}}),
    ('profile_source', {'source': 'readings', 'keys': ['sensor_id', 'snapshot']}),
    ('test_relationship', {'source': 'readings', 'target': 'thresholds',
                           'keys': ['sensor_id', 'snapshot'], 'target_keys': ['sensor_id', 'snapshot']}),
    ('read_requirement', {'requirement_id': 'REQ-A'}),
    ('retrieve_evidence', {'evidence_id': 'E1'}),
    ('finish', {'reason': 'This software probe stops without declaring data ready.'})])
def test_dynamic_investigation_keeps_all_actual_choices(tool, parameters):
    unit = probe.UNITS[-2]; case = probe.build(unit)
    action = Action(tool, parameters, 'Resolve the current neutral uncertainty.', ['E1'])
    assert case.check(action, case.envelope)['errors'] == []
    payload, _ = probe.project(unit)
    choices = payload['response_format']['json_schema']['schema']['anyOf']
    assert len(choices) == 6
    assert tool in {item['properties']['tool']['enum'][0] for item in choices}


@pytest.mark.parametrize('tool,parameters', [
    ('inspect_source', {'source': 'readings', 'where': {'invented_field': 1}}),
    ('profile_source', {'source': 'readings', 'keys': ['invented_field']}),
    ('test_relationship', {'source': 'readings', 'target': 'thresholds',
                           'keys': ['sensor_id'], 'target_keys': []}),
    ('read_requirement', {'requirement_id': 'missing'}),
    ('retrieve_evidence', {'evidence_id': 'missing'}),
    ('inspect_source', {'source': 'private_data', 'where': {}})])
def test_dynamic_tools_call_real_lookup_and_field_validation(tool, parameters):
    case = probe.build(probe.UNITS[-2])
    assert case.check(Action(tool, parameters, 'Check a reference.', ['E1']), case.envelope)['errors']


def test_correction_uses_actual_public_errors_preserves_other_values_and_full_context():
    unit = probe.UNITS[4]; case = probe.build(unit)
    payload, binding = probe.project(unit)
    base = probe.project(probe.UNITS[0])[0]
    assert payload['messages'][:-1] == base['messages']
    assert payload['response_format'] == base['response_format']
    feedback = json.loads(payload['messages'][-1]['content'])
    assert feedback['allowed_targets'] == [{'path': ['parameters', 'plan', 'operations', 0, 'clause_refs'],
        'mode': 'wrap_singleton', 'values': [], 'destination': None}]
    assert feedback['original_candidate']['parameters']['plan']['operations'][0]['clause_refs'] == 'TASK-A'
    action = action_for(unit)
    action.parameters['plan']['operations'][0]['action'] = 'A different but structurally valid business action.'
    assert case.check(action, case.envelope)['errors'] == ['replacement_changed_frozen_content']
    action = action_for(unit); action.reason = 'Changed reasoning outside the allowed mask.'
    assert case.check(action, case.envelope)['errors'] == ['replacement_changed_frozen_content']


def test_wrong_unit_and_adapter_reuse_fail_closed():
    with pytest.raises(ValueError): probe.build('unknown')
    adapter = probe.configure_adapter(probe._offline_adapter(), probe.UNITS[4])
    with pytest.raises(ValueError, match='reuse_denied'): probe.configure_adapter(adapter, probe.UNITS[0])


def test_real_stage_single_slot_all_families_and_fresh_adapter_reader(seeded, tmp_path, monkeypatch):
    ledger = activate_fixture(seeded)
    calls = []
    for index, unit in enumerate(probe.UNITS):
        case = probe.build(unit)
        store = ReadinessStore(tmp_path / f'neutral-{index}')
        run_id = store.run_id
        who = 'owner' if unit == probe.UNITS[-1] else 'ada'; rid = f'{run_id}:{who}:0'
        config = runtime.expected_config(20000)
        config['provider_parameters'] = tuple(tuple(v) for v in config['provider_parameters'])
        config = CloudConfig(**config)
        monkeypatch.setenv(config.credential_ref[4:], 'FAKE-SOFTWARE-TEST-ONLY')
        run_manifest = dict(case.manifest, **manifest(ledger, unit))
        ledger.register_run(run_id, run_manifest)
        store.save({'manifest': run_manifest, 'phase': case.envelope['state'].get('phase', 'owner')})

        class Transport:
            def post(self, config, payload):
                calls.append((unit, config.max_input_tokens, copy.deepcopy(payload)))
                wire = probe._wire(action_for(unit), adapter._thin_bindings[rid])
                return {'model': config.model_id, 'usage': {'prompt_tokens': 100, 'completion_tokens': 50},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': canonical(wire).decode()}}]}

        adapter = ReadinessModel(config, Transport())
        adapter.interface_version = 'thin-contract-v1'; probe.configure_adapter(adapter, unit)
        model = StageAccountedModel(adapter, ledger, run_id, case.source.check_unchanged)
        model.bind_repair_store(store)
        raw, usage = model.propose(case.envelope, rid, 'interface')
        assert case.check(Action.parse(json.loads(raw)), case.envelope)['errors'] == []
        row = ledger.request(rid)
        assert row['status'] == 'SETTLED' and row['reserve_input'] == 20000
        assert row['actual_cost'] == 600
        # A new adapter with no cached Binding must reproduce the full wire,
        # including correction wrapper. Reader cannot call Transport at all.
        fresh_adapter = ReadinessModel(config, None); fresh_adapter.interface_version = 'thin-contract-v1'
        probe.configure_adapter(fresh_adapter, unit)
        fresh = StageAccountedModel(fresh_adapter, ledger, run_id, case.source.check_unchanged)
        fresh.bind_repair_store(store)
        rebuilt = fresh.original_request_reader(rid, copy.deepcopy(case.envelope))
        assert rebuilt['response'] == row['response']
        assert rebuilt['host_interpretation']['raw'] == raw
        assert rebuilt['projection'] == digest(calls[-1][2])
        admission.bind(ledger, run_id, source=case.source, store=store, model=fresh,
                       interface_check=case.check)
        admission.record_interface_check(ledger, run_id, case.envelope)
    packet = admission.interface_packet(ledger)
    assert {item['unit'] for item in packet['items']} == set(probe.UNITS)
    assert len(calls) == 7 and {cap for _, cap, _ in calls} == {20000}
    assert not ledger.db.execute("SELECT id FROM requests WHERE id LIKE '%:contract:%'").fetchall()
    correction_request = runtime.records(ledger)[4]['requests'][0]['id']
    assert ledger.request(correction_request)['reserve_input'] == 20000
    for context in ledger._priority_admission_contexts.values():
        context['store'].close()
