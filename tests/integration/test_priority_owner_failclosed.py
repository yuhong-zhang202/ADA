"""Owner failures stop the real graph; fake transport and temporary SQLite only.

These tests do not establish business quality or create v30 admission records.
They reuse the existing owner contract and never enable owner correction.
"""
import copy
from dataclasses import asdict, replace
import json
import socket

import pytest

from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.cli_gate_a import PLAN_V22
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from tests.integration.test_gate_a_route import Scripted, setup
from tests.unit.test_priority_delivery_runtime import (
    seeded, activate_fixture, register_interfaces, manifest, reserve, settle,
    admit_qualification_fixture,
)


def test_v30_owner_correction_is_rejected_before_any_fee_reservation(seeded, tmp_path):
    from ada.adapters.contract_repair import ContractError, ContractRepairError, RepairTarget
    from ada.state.contract_repair_session import repair_once, OUTCOME_KEY
    from ada.state import priority_delivery_budget as policy
    from ada.state import priority_delivery_runtime as runtime

    # Only the established synthetic fixture can activate this temporary ledger.
    ledger = activate_fixture(seeded); register_interfaces(ledger)
    ledger.register_run('q', manifest(ledger, policy.QUALIFICATION))
    for index in range(5):
        reserve(ledger, 'q', f'q:ada:{index}'); settle(ledger, f'q:ada:{index}')
    admit_qualification_fixture(ledger)
    store = ReadinessStore(tmp_path/'owner-correction-attempt')
    try:
        run_id = store.run_id
        ledger.register_run(run_id, manifest(ledger, policy.FULL))
        store.save({'phase': 'investigation', 'requirements': [], 'model_calls': 11})
        runtime.bind_run_store(ledger, store)
        for index in range(11):
            reserve(ledger, run_id, f'{run_id}:ada:{index}'); settle(ledger, f'{run_id}:ada:{index}')
        parent = run_id + ':owner:0'; payload = {'messages': []}
        reserve(ledger, run_id, parent, 'planning_owner', payload)
        ledger.settle(parent, {'input_tokens': 100, 'output_tokens': 50}, 600,
                      '{"parameters":{"reference":"BAD"}}')
        before = list(ledger.db.iterdump()); rejected = []

        def sender(*, request_id, payload):
            try: reserve(ledger, run_id, request_id, 'planning_owner', payload)
            except ValueError as exc:
                rejected.append(str(exc)); raise
            raise AssertionError('Owner correction unexpectedly reserved funds')

        error = ContractError(('parameters', 'reference'), 'public_reference',
            'Select an existing public reference.', 'reference',
            RepairTarget(('parameters', 'reference'), 'reference', ('PUBLIC-A', 'PUBLIC-B')))
        with pytest.raises(ContractRepairError, match='repair_sender_failed'):
            repair_once(store, ledger, parent, {'role': 'planning_owner'}, [error], payload,
                        sender, lambda value: [], lambda envelope: None, allow_send=True)
        assert rejected == ['priority_owner_correction_unavailable']
        assert ledger.request(parent + ':contract:1') is None
        assert list(ledger.db.iterdump()) == before and OUTCOME_KEY not in store.load()
        assert not any(e['kind'] == 'contract_repair_validated' for e in store.events())
    finally: store.close()


def owner_adapter(tmp_path, store, source, monkeypatch, mutation=None):
    monkeypatch.setattr(socket.socket, 'connect',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('network forbidden')))
    monkeypatch.setenv('ADA_OWNER_FAILCLOSED_TEST_KEY', 'FAKE-TEST-ONLY')
    cfg = replace(configuration(190000), credential_ref='env:ADA_OWNER_FAILCLOSED_TEST_KEY')
    ledger = StageLedger(tmp_path/'temporary-owner-ledger', copy.deepcopy(PLAN_V22))
    ledger.register_run(store.run_id, {'model_config': json.loads(json.dumps(asdict(cfg)))})

    class Transport:
        calls = 0

        def post(self, config, payload):
            self.calls += 1
            scope = self.envelope['state']['requested_scope']
            params = {'actor': source.rules['actor']['id'], 'scope': scope,
                      'document_ids': [source.rules['facts'][0]['id']],
                      'decision': 'clarified' if scope == 'clarify_documented_rules' else 'approve',
                      'explanation': 'A neutral scripted owner response, not business acceptance.'}
            if mutation == 'scope': params['scope'] = 'unauthorized_scope'
            elif mutation == 'actor': params['actor'] = 'unauthorized_actor'
            elif mutation == 'reference': params['document_ids'] = ['UNKNOWN_DOCUMENT']
            elif mutation == 'mechanical': params['document_ids'] = params['document_ids'][0]
            elif mutation == 'decision': params['decision'] = 'PASS'
            raw = json.dumps({'parameters': params, 'reason': 'Use the documented scope.'})
            return {'model': config.model_id, 'usage': {'prompt_tokens': 3, 'completion_tokens': 4},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': raw}}]}

    class Capturing(ReadinessModel):
        def project(self, envelope):
            self.transport.envelope = copy.deepcopy(envelope)
            return super().project(envelope)

    transport = Transport(); adapter = Capturing(cfg, transport)
    adapter.interface_version = 'thin-contract-v1'
    owner = StageAccountedModel(adapter, ledger, store.run_id, lambda: None)
    # Tools must not silently opt the owner into the ADA-only correction path.
    def forbidden(*args, **kwargs): raise AssertionError('owner correction is not supported')
    monkeypatch.setattr(owner, 'propose_checked', forbidden)
    return owner, ledger, transport


@pytest.mark.parametrize('operation', ['align', 'clarify'])
@pytest.mark.parametrize('mutation', ['mechanical', 'scope', 'actor', 'reference', 'decision'])
def test_owner_contract_failure_stops_and_reopening_never_resends(tmp_path, monkeypatch, operation, mutation):
    source, runner, tools, store, model = setup(tmp_path)
    owner, ledger, transport = owner_adapter(tmp_path, store, source, monkeypatch, mutation)
    tools.owner_model = owner
    manifest = {}
    if operation == 'clarify':
        manifest = {'recovery_review': 'requirement-recovery-v1',
                    'independent_acceptance_required': True, 'plan': {'max_owner_calls_per_run': 4}}

        class Clarifying(Scripted):
            def propose(self, envelope, request_id, requirement_id):
                if int(request_id.split(':')[-1]) == 2:
                    self.calls += 1
                    return json.dumps({'tool': 'clarify_rules', 'parameters': {'questions': ['Which documented rule applies?']},
                        'reason': 'Clarify the existing rule.',
                        'evidence_ids': [envelope['state']['known_evidence'][-1]['id']]}), {'offline': True}
                return super().propose(envelope, request_id, requirement_id)
        model = Clarifying(source)
    try:
        result = run(source, model, tools, store, manifest)
        assert result['stop_reason'] == 'TOOL_CONTRACT_OR_SYSTEM'
        assert store.load()['done'] and not store.load().get('approval')
        assert store.load()['last_error']['tool'] == ('align_plan' if operation == 'align' else 'clarify_rules')
        assert transport.calls == ledger.usage()[0] == 1
        assert runner.calls == 0 and result['after'] is None
        assert not any(e['kind'] == 'contract_repair_claimed' for e in store.events())
        assert not ledger.db.execute("SELECT id FROM requests WHERE instr(id, ':contract:')>0").fetchall()
        parent = ledger.request(store.run_id + ':owner:0')
        assert parent['status'] == 'SETTLED' and parent['response']
        before = list(ledger.db.iterdump()); calls = model.calls
        run_id = store.run_id; store.close(); store = ReadinessStore(tmp_path/'runs', run_id)
        resumed = run(source, model, tools, store, manifest)
        assert resumed == result and model.calls == calls and transport.calls == 1
        assert list(ledger.db.iterdump()) == before and runner.calls == 0
    finally:
        store.close(); ledger.close()


@pytest.mark.parametrize('operation', ['align', 'clarify'])
def test_valid_owner_contract_remains_scoped_and_is_not_acceptance(tmp_path, monkeypatch, operation):
    source, runner, tools, store, _ = setup(tmp_path)
    owner, ledger, transport = owner_adapter(tmp_path, store, source, monkeypatch)
    tools.owner_model = owner
    try:
        if operation == 'align':
            plan = {'id': 'neutral-plan', 'transformation': 'identity_view_v1',
                    'source_version': source.version, 'requirement_versions': {}}
            observation, approval = tools.align({'questions': ['Confirm documented scope.']}, plan,
                                                store.run_id + ':owner:0')
            assert observation['natural_language_is_not_authority'] is True
            assert approval['scope'] == 'approve_sandbox_identity_view' and approval['plan_id'] == plan['id']
        else:
            observation = tools.clarify(['Which documented rule applies?'], store.run_id + ':owner:0')
            assert observation['approval'] is False and observation['facts'] == source.rules['facts'][:1]
            assert observation['generated_explanation_omitted'] is True
        assert transport.calls == 1 and runner.calls == 0
        assert 'formal_outcome' not in observation
    finally:
        store.close(); ledger.close()
