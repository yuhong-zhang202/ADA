"""New reference diagnostics preserve authoritative tool gates, without APIs."""
import copy
import json

import pytest

from ada.agent.readiness import run
from ada.domain.reference_policy import ANCHORED
from ada.tools.readiness import ReadinessTools
from tests.integration.test_gate_a_route import Scripted, setup, requirements
from tests.integration.test_gate_a_recovery import review_record, register
from tests.unit.test_gate_a import source, parameters, reqs, evidence


@pytest.mark.parametrize('mutation', ['missing_binding', 'unknown_check', 'wrong_sources', 'missing_inspection'])
def test_invalid_plan_stops_before_owner_or_sandbox(tmp_path, mutation):
    source, runner, tools, store, _ = setup(tmp_path)
    class Owner:
        reference_policy = ANCHORED
        calls = 0
        def propose(self, *args):
            self.calls += 1
            raise AssertionError('An invalid execution plan cannot ask its owner.')
    tools.owner_model = Owner()
    class InvalidPlan(Scripted):
        reference_policy = ANCHORED
        def propose(self, envelope, *args):
            raw, usage = super().propose(envelope, *args)
            value = json.loads(raw)
            if mutation == 'missing_inspection' and value['tool'] == 'inspect_source':
                value['parameters']['source'] = 'orders'
            if value['tool'] == 'align_plan':
                if mutation == 'missing_binding': value['parameters']['bindings'] = {}
                elif mutation == 'unknown_check': value['parameters']['bindings']['R1'] = ['UNKNOWN-CHECK']
                elif mutation == 'wrong_sources': value['parameters']['data_sources'] = ['orders']
            return json.dumps(value), usage
    try:
        run(source, InvalidPlan(source), tools, store, {'reference_policy': ANCHORED}, pause_after=10)
        assert tools.owner_model.calls == 0 and runner.calls == 0
        assert not store.load().get('approval') and not store.load().get('artifact')
        failures = [e['payload'] for e in store.events() if e['kind'] == 'execution'
                    and e['payload'].get('tool') == 'align_plan']
        assert failures and all(v['success'] is False for v in failures)
    finally:
        store.close()


def test_authorized_held_requirement_keeps_its_empty_binding(tmp_path):
    from ada.state import readiness_recovery as recovery
    from ada.state.readiness_review import registered_acceptance_review
    source, runner, tools, store, _ = setup(tmp_path)
    class WithHeld(Scripted):
        reference_policy = ANCHORED
        def propose(self, envelope, *args):
            raw, usage = super().propose(envelope, *args); action = json.loads(raw)
            if action['tool'] in {'draft_requirements', 'refine_requirements'}:
                extra = copy.deepcopy(requirements()[0]); extra.update(id='R3', description='Unresolved software fixture input')
                action['parameters']['requirements'].append(extra)
            if action['tool'] == 'align_plan':
                action['parameters']['unresolved'] = ['Software fixture availability is unresolved.']
                action['parameters']['bindings']['R3'] = []
            return json.dumps(action), usage
    manifest = {'reference_policy': ANCHORED, 'recovery_review': recovery.VERSION,
        'independent_acceptance_required': True, 'execute_approved_plan': True,
        'plan': {'max_owner_calls_per_run': 2}}
    model = WithHeld(source)
    try:
        result = run(source, model, tools, store, manifest, offline_owner=True,
                     acceptance_review=registered_acceptance_review)
        assert result['stop_reason'] == recovery.WAITING and store.load()['alignments'] == 0
        register(source, store, review_record(source, store, 'BLOCKED'))
        result = run(source, model, tools, store, manifest, offline_owner=True,
                     acceptance_review=registered_acceptance_review)
        assert result['stop_reason'] == 'WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
        assert store.load()['plan']['bindings']['R3'] == []
        assert store.load()['alignments'] == 1 and runner.calls == 0
    finally:
        store.close()


@pytest.mark.parametrize('tool,args', [
    ('inspect', ('orders', {'unobserved_field': 1})),
    ('profile', ('orders', [])), ('profile', ('orders', ['unobserved_field'])),
    ('relationship', ('orders', 'inventory', ['id'], [])),
    ('relationship', ('orders', 'inventory', ['unobserved_field'], ['id'])),
])
def test_source_field_and_nonempty_key_contracts_still_reject_in_tool(source, tool, args):
    with pytest.raises(ValueError):
        getattr(source, tool)(*args)


@pytest.mark.parametrize('fault', ['actor', 'scope', 'document'])
def test_owner_response_cannot_grant_unauthorized_authority(source, fault):
    class Owner:
        calls = 0
        def propose(self, envelope, *args):
            self.calls += 1
            p = {'actor': source.rules['actor']['id'], 'scope': 'approve_sandbox_identity_view',
                'document_ids': [source.rules['facts'][0]['id']], 'decision': 'approve',
                'explanation': 'Software-only owner response.'}
            p[{'actor': 'actor', 'scope': 'scope', 'document': 'document_ids'}[fault]] = (
                ['UNKNOWN'] if fault == 'document' else 'UNKNOWN')
            return json.dumps({'tool': 'owner_response', 'parameters': p,
                               'reason': 'Use the declared scope.', 'evidence_ids': []}), {'offline': True}
    owner = Owner(); tools = ReadinessTools(source, None, owner)
    plan = tools.plan(parameters(source), reqs(), evidence(source))
    with pytest.raises(ValueError, match='owner_authority_contract'):
        tools.align(parameters(source), plan, 'software-owner')
    assert owner.calls == 1


@pytest.mark.parametrize('questions', [[], ['x'] * 21, ['x' * 801]])
def test_invalid_clarification_stops_before_owner_request(source, questions):
    class Owner:
        def propose(self, *args): raise AssertionError('No owner call before question/scope validation.')
    tools = ReadinessTools(source, None, Owner())
    with pytest.raises(ValueError, match='clarification_scope_or_questions'):
        tools.clarify(questions, 'software-clarify')
