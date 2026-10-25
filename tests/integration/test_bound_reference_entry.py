"""Whole neutral recovery entry, real temporary stores/contracts and fake HTTP.

Only test source/approval/hash pins are substituted. No production ledger,
credentials, request, or business acceptance evidence is accessed or created.
"""
import copy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical, digest
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.state import bound_reference_bridge as bridge
from ada.state import priority_admission as admission
from ada.state import priority_delivery_budget as policy
from ada.state import priority_delivery_runtime as runtime
from ada.state import priority_interface_recovery as recovery
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from scripts import priority_interface_preflight as probe
from scripts.build_requirement_knowledge import build_from_source
from tests.integration.test_priority_interface_preflight import action_for
from tests.unit.test_bound_reference_budget import RUNS, USAGE
from tests.unit.test_priority_delivery_runtime import seeded, activate_fixture, reserve
from tests.unit.test_priority_entry import frozen


def forbidden(*args, **kwargs):
    raise AssertionError('unexpected send or write in read-only check')


def _allow_test_cloud(corpus):
    path = corpus / 'grants.json'
    value = json.loads(path.read_bytes())
    for grant in value['documents'].values():
        grant['cloud_roles'] = ['ada']
    path.write_bytes(canonical(value))


@pytest.fixture
def prepared(frozen, seeded, tmp_path, monkeypatch):
    ledger, initial_path, _, source = frozen
    initial = json.loads(initial_path.read_bytes())
    monkeypatch.setattr(entry, 'interface_module', lambda: probe)
    qualification = tmp_path / 'qualification.json'
    qualification.write_bytes(canonical({
        'version': 'integration-fixture-v1', 'classification': 'synthetic_business_input',
        'case_id': 'integration-fixture', 'base_source_version': source.original.version,
        'clauses': copy.deepcopy(source.specification['clauses'][:2]),
        'rules': copy.deepcopy(source.rules),
    }))
    qualification_source = entry.Source(initial['environment'], qualification)
    qknowledge = tmp_path / 'qualification-knowledge'
    build_from_source(qualification_source, qknowledge, 'gate-a-synthetic')
    _allow_test_cloud(qknowledge)
    old_path = tmp_path / 'original-neutral-freeze.json'
    entry.prepare(tmp_path, ledger.directory, old_path,
        environment=initial['environment'], corpus=initial['knowledge']['corpus'],
        grants=initial['knowledge']['grants'], enterprise='gate-a-synthetic',
        qualification_case=qualification, qualification_corpus=qknowledge / 'corpus.json',
        qualification_grants=qknowledge / 'grants.json')
    old = json.loads(old_path.read_bytes())
    activate_fixture(seeded)
    monkeypatch.setattr(bridge, 'OLD_FREEZE', digest(old))
    runs = tmp_path / 'actual-neutral-journals'
    pins = {}
    for unit, run_id, usage in zip(policy.COMPATIBILITY[:4], RUNS, USAGE):
        store = ReadinessStore(runs)
        target = runs / run_id
        store.close()
        store.directory.rename(target)
        store = ReadinessStore(runs, run_id)
        try:
            case = probe.build(unit)
            manifest = entry.manifest_for(ledger, old, unit, case.source, None, case)
            ledger.register_run(run_id, manifest)
            config = entry.configuration(unit)
            monkeypatch.setenv(config.credential_ref[4:], 'SOFTWARE-INTEGRATION-ONLY')
            adapter = ReadinessModel(config, SimpleNamespace(post=forbidden))
            adapter.interface_version = 'thin-contract-v1'
            probe.configure_adapter(adapter, unit)
            rid = run_id + ':ada:0'
            adapter.bind_thin_request(rid)
            payload = adapter.project(case.envelope)
            native = adapter._thin_bindings[rid]
            action = action_for(unit)
            if unit == policy.COMPATIBILITY[3]:
                action.parameters['mappings'][0]['item_id'] = 'UNKNOWN-ORIGINAL-ITEM'
            raw = canonical(probe._wire(action, native)).decode()
            reserve(ledger, run_id, rid, payload=payload)
            inp, out = usage
            ledger.settle(rid, {'input_tokens': inp, 'output_tokens': out}, inp * 2 + out * 8, raw)
            model = StageAccountedModel(adapter, ledger, run_id, forbidden)
            model.bind_repair_store(store)
            admission.bind(ledger, run_id, source=case.source, store=store,
                           model=model, interface_check=case.check)
            admission.record_interface_check(ledger, run_id, case.envelope)
            event = store.events()[0]
            pins[run_id] = {'unit': unit, 'request_id': rid,
                'request_record_sha256': digest(ledger.request(rid)),
                'config_sha256': digest(asdict(config)),
                'material_sha256': digest(entry.interface_material(case)),
                'envelope_sha256': digest(case.envelope), 'provider_payload_sha256': digest(payload),
                'schema_sha256': digest(payload['response_format']), 'binding_sha256': digest(asdict(native)),
                'wire_response_sha256': hashlib.sha256(raw.encode()).hexdigest(),
                'host_action_sha256': digest(vars(action)), 'event_sha256': digest(event),
                'event_row_sha256': digest(store.connection.execute('SELECT * FROM events').fetchone()),
                'host_check': case.check(action, case.envelope)}
        finally:
            store.close()
            ledger._priority_run_stores.pop(run_id, None)
            ledger._priority_admission_contexts.pop(run_id, None)
    snap = runtime.snapshot(ledger)
    monkeypatch.setattr(bridge, 'PINS', pins)
    monkeypatch.setattr(policy, 'BOUND_RECOVERY', dict(policy.BOUND_RECOVERY,
        prior_plan_sha256=snap['plan_sha256'], prior_ledger_fingerprint=snap['ledger_fingerprint'],
        parent_response_sha256=pins[RUNS[3]]['wire_response_sha256']))
    approval = tmp_path / 'software-approval.txt'
    approval.write_text('Software fixture authorization; never used outside this temporary test.')
    monkeypatch.setattr(runtime, 'BOUND_AUTHORIZATION', {
        'version': 'software-test-only-authorization', 'proposal_path': approval.name,
        'proposal_sha256': hashlib.sha256(approval.read_bytes()).hexdigest()})
    monkeypatch.setattr(entry, 'implementation', lambda root: {'test-only-reviewed': 'b' * 64})
    freeze_path = tmp_path / 'bound-neutral-freeze.json'
    before = list(ledger.db.iterdump())
    prepared_result = entry.prepare_recovery(tmp_path, ledger.directory, freeze_path, old_path, runs)
    assert prepared_result['status'] == 'BOUND_RECOVERY_PREPARED_NOT_SENT'
    assert list(ledger.db.iterdump()) == before
    return SimpleNamespace(ledger=ledger, root=tmp_path, runs=runs, path=freeze_path,
                           freeze=json.loads(freeze_path.read_bytes()), snapshot=snap,
                           original_rows={rid: ledger.request(rid) for rid in [r + ':ada:0' for r in RUNS]})


class FakeTransport:
    def __init__(self, variant='valid'):
        self.variant = variant
        self.calls = []

    def post(self, config, payload):
        self.calls.append((config.max_input_tokens, copy.deepcopy(payload)))
        feedback = json.loads(payload['messages'][-1]['content'])
        candidate = copy.deepcopy(feedback['original_candidate'])
        target = feedback['allowed_targets'][0]
        value = candidate
        for part in target['path'][:-1]:
            value = value[part]
        leaf = target['path'][-1]
        if target['mode'] == 'reference':
            value[leaf] = target['values'][0]
        elif target['mode'] == 'wrap_singleton':
            value[leaf] = [value[leaf]]
        else:
            raise AssertionError('unexpected software repair mode')
        if self.variant == 'changed_business_text':
            candidate['reason'] += ' Unapproved semantic edit.'
        elif self.variant == 'added_mapping':
            candidate['parameters']['mappings'].append(copy.deepcopy(candidate['parameters']['mappings'][0]))
        return {'model': config.model_id, 'usage': {'prompt_tokens': 100, 'completion_tokens': 50},
                'choices': [{'finish_reason': 'stop', 'message': {'content': canonical(candidate).decode()}}]}


def _execute(p, monkeypatch, transport):
    monkeypatch.setattr(entry, 'HTTPSJSONTransport', lambda: transport)
    with entry.session(p.root, p.ledger.directory, p.path, p.runs,
                       execute=True, mutate=True) as (ledger, freeze, contexts):
        ctx = contexts[policy.COMPATIBILITY[3]]
        entry.execute_bound_recovery(ledger, freeze, contexts, ctx)
        return admission.bound_interface_result(ledger, require_success=True)


def _database_bytes(p):
    files = [p.ledger.directory / 'gate-a-issue30.sqlite', *sorted(p.runs.glob('*/state.sqlite'))]
    return {str(path): path.read_bytes() for path in files}


def test_real_session_parent_replay_unique_child_and_following_interface(prepared, monkeypatch):
    p = prepared
    transport = FakeTransport()
    result = _execute(p, monkeypatch, transport)
    assert len(transport.calls) == 1 and transport.calls[0][0] == 21000
    assert result['request_id'] == policy.BOUND_PARENT + ':contract:1'
    assert result['checks']['errors'] == [] and result['formal_acceptance'] is False
    assert result['original_failure_sha256'] == bridge.PINS[RUNS[3]]['event_sha256']
    for rid, original in p.original_rows.items():
        assert p.ledger.request(rid) == original
    assert p.ledger.db.execute('SELECT count(*) FROM plan_amendments').fetchone()[0] == 2
    before = _database_bytes(p)
    repeated = _execute(p, monkeypatch, transport)
    assert repeated == result and len(transport.calls) == 1
    assert _database_bytes(p) == before
    # The CLI then grants only the existing next neutral slot; the original
    # failed parent remains in the journal and is not rewritten to PASS.
    import ada.cli_gate_a as cli
    monkeypatch.setattr(cli, 'git', lambda *args: '')  # Temporary test root is not a Git checkout.
    next_result = entry.execute_unit(p.root, p.ledger.directory, p.path, p.runs,
                                    policy.COMPATIBILITY[4], execute=True)
    assert next_result['status'] == 'INTERFACE_CHECK_RECORDED'
    assert [cap for cap, _ in transport.calls] == [21000, 20000]
    with entry.session(p.root, p.ledger.directory, p.path, p.runs) as (ledger, _, contexts):
        events = contexts[policy.COMPATIBILITY[3]]['store'].events()
        failures = [e for e in events if e['kind'] == 'priority_interface_checked']
        assert len(failures) == 1 and failures[0]['payload']['checks']['errors'] == ['relation_mapping_coverage']
        assert len([e for e in events if e['kind'] == recovery.EVENT_KIND]) == 1
        assert len([e for e in events if e['kind'] == 'priority_interface_recovery_checked']) == 1
        with pytest.raises(ValueError, match='interfaces_incomplete'):
            admission.interface_packet(ledger)


@pytest.mark.parametrize('variant', ['changed_business_text', 'added_mapping'])
def test_child_outside_mask_stops_without_later_admission_or_second_send(prepared, monkeypatch, variant):
    p = prepared
    transport = FakeTransport(variant)
    with pytest.raises(ValueError, match='replacement_changed_frozen_content'):
        _execute(p, monkeypatch, transport)
    assert len(transport.calls) == 1
    child = p.ledger.request(policy.BOUND_PARENT + ':contract:1')
    assert child['status'] == 'SETTLED'  # Billing success is not contract success.
    with pytest.raises(ValueError):
        _execute(p, monkeypatch, transport)
    assert len(transport.calls) == 1
    import ada.cli_gate_a as cli
    monkeypatch.setattr(cli, 'git', lambda *args: '')
    with pytest.raises(ValueError):
        entry.execute_unit(p.root, p.ledger.directory, p.path, p.runs,
                           policy.COMPATIBILITY[4], execute=True)
    assert len(transport.calls) == 1
    assert p.ledger.request(policy.BOUND_PARENT) == p.original_rows[policy.BOUND_PARENT]


@pytest.mark.parametrize('after_settlement', [False, True])
def test_bound_preflight_is_readonly_before_and_after_real_correction(prepared, monkeypatch, after_settlement):
    p = prepared
    transport = FakeTransport()
    if after_settlement:
        _execute(p, monkeypatch, transport)
    before = _database_bytes(p)
    monkeypatch.setattr(entry, 'HTTPSJSONTransport', lambda: SimpleNamespace(post=forbidden))
    monkeypatch.setattr(StageLedger, '__init__', forbidden)
    for name in ('sender_guard', 'reserve', 'settle', 'unknown', 'amend_plan', 'register_run'):
        monkeypatch.setattr(entry.ReadOnlyLedger, name, forbidden)
    monkeypatch.setattr(ReadinessStore, 'save', forbidden)
    monkeypatch.setattr(ReadinessStore, 'append', forbidden)
    original_initialize = recovery.initialize
    def verify_existing_only(*args, **kwargs):
        assert kwargs.get('verify_only') is True
        return original_initialize(*args, **kwargs)
    monkeypatch.setattr(recovery, 'initialize', verify_existing_only)
    result = entry.preflight(p.root, p.ledger.directory, p.path, p.runs)
    assert result['status'] == 'BOUND_RECOVERY_READ_ONLY_CHECKED'
    assert result['model_api_calls'] == 0 and result['paid_enabled'] is False
    assert result['gate_a_pass'] is False
    assert _database_bytes(p) == before


class SoftwareCrash(BaseException):
    pass


@pytest.mark.parametrize('point', ['before_child_reservation', 'after_child_settlement'])
def test_bound_recovery_interruption_never_reissues_child(prepared, monkeypatch, point):
    p = prepared
    transport = FakeTransport()
    child_id = policy.BOUND_PARENT + ':contract:1'
    method = 'reserve' if point == 'before_child_reservation' else 'settle'
    original = getattr(StageLedger, method)

    def crash(ledger, request_id, *args, **kwargs):
        if request_id != child_id:
            return original(ledger, request_id, *args, **kwargs)
        if point == 'after_child_settlement':
            original(ledger, request_id, *args, **kwargs)
        raise SoftwareCrash()

    monkeypatch.setattr(StageLedger, method, crash)
    with pytest.raises(SoftwareCrash):
        _execute(p, monkeypatch, transport)
    monkeypatch.setattr(StageLedger, method, original)
    if point == 'before_child_reservation':
        assert p.ledger.request(child_id) is None and transport.calls == []
        with pytest.raises(ValueError, match='claim_consumed_without_settled_child'):
            _execute(p, monkeypatch, transport)
        assert p.ledger.request(child_id) is None and transport.calls == []
    else:
        assert p.ledger.request(child_id)['status'] == 'SETTLED'
        assert len(transport.calls) == 1
        result = _execute(p, monkeypatch, transport)
        assert result['checks']['errors'] == []
        assert len(transport.calls) == 1
    assert p.ledger.request(policy.BOUND_PARENT) == p.original_rows[policy.BOUND_PARENT]
