"""Seven neutral, deterministic interface probes; never business qualification.

This module neither opens a ledger nor sends a request. A reviewed entry point
may use ``build`` and ``configure_adapter`` with StageAccountedModel, consuming
one ordinary 20k slot per family. The correction probe is a software candidate
with a mechanical wrapping error, not a fabricated paid parent or a recovery
receipt. Supplier success, semantic quality and Gate A acceptance are separate.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
from types import MethodType
from typing import Callable

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import CloudConfig
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.thin_contract import expand
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement
from ada.policies.readiness import check as policy_check
from ada.state import priority_delivery_budget as budget
from ada.state import relation_contract_v2 as transitions
from ada.state.priority_delivery_runtime import expected_config

VERSION = 'priority-neutral-interfaces-v1'
UNITS = budget.COMPATIBILITY
_REQUEST_ID = 'software-interface:ada:0'
_ROOT = Path(__file__).resolve().parents[1]


def _method():
    value = json.loads((_ROOT / 'knowledge/analysis-method-v1.json').read_bytes())
    expected = digest({p: hashlib.sha256((_ROOT / p).read_bytes()).hexdigest()
                       for p in ('PRODUCT_SCOPE.md', 'docs/ARCHITECTURE.md')})
    if value['source_sha256'] != expected:
        raise ValueError('knowledge_method_source_changed')
    return value


class NeutralSource(CatalogSource):
    """Frozen in-memory software data; reuse real read-only catalog operations."""

    def __init__(self):
        self.rules = {
            'version': VERSION, 'classification': 'synthetic_business_rule',
            'as_of': '2026-10-25T00:00:00Z',
            'actor': {'id': 'sensor_custodian', 'version': VERSION,
                      'scope': ['approve_sandbox_identity_view']},
            'facts': [{'id': 'RULE-A', 'text': 'Sensor comparisons use the documented '
                       'threshold for that sensor and snapshot. No threshold is inferred '
                       'from an example reading.'},
                      {'id': 'RULE-B', 'text': 'The sensor custodian may approve a '
                       'read-only sandbox identity view supported by documented sensor '
                       'identifiers. The custodian cannot authorize source writes.'}]}
        self.specification = {
            'version': VERSION, 'classification': 'neutral_software_probe',
            'purpose': 'Software interface probe only; not a Gate A business candidate.',
            'clauses': [{'id': 'TASK-A', 'text': 'Compare a recorded sensor reading '
                        'with its documented threshold for the same snapshot and '
                        'report whether it is above that threshold.'}],
            'confirmed_business_reference': copy.deepcopy(self.rules),
            'business_reference_provenance': {'source_sha256': digest(self.rules)}}
        self.conditions = {'version': VERSION, 'checks': [],
                           'classification': 'no_business_acceptance_in_interface_probe'}
        self._data = {
            'readings': {'version': VERSION, 'owner': 'sensor_custodian', 'rows': [
                {'sensor_id': 'sensor_a', 'snapshot': 'snapshot_a', 'reading': 7, 'unit': 'C'}]},
            'thresholds': {'version': VERSION, 'owner': 'sensor_custodian', 'rows': [
                {'sensor_id': 'sensor_a', 'snapshot': 'snapshot_a', 'threshold': 9, 'unit': 'C'}]}}
        self.ids = set(self._data)
        self.catalog = [{'id': name, 'owner': 'sensor_custodian',
                         'fields': list(value['rows'][0]), 'classification': 'synthetic'}
                        for name, value in self._data.items()]
        self.version = digest(self._contents())

    def _contents(self):
        return {'specification': self.specification, 'rules': self.rules,
                'conditions': self.conditions, 'data': self._data, 'catalog': self.catalog,
                'ids': sorted(self.ids)}

    def check_unchanged(self):
        if digest(self._contents()) != self.version:
            raise ValueError('neutral_source_changed')

    def read(self, source):
        self.check_unchanged()
        if source not in self.ids:
            raise PermissionError('source_not_authorized')
        return copy.deepcopy(self._data[source])


def _seed_plan():
    # Prior-stage software setup, not a scored correct answer or acceptance rule.
    return {'operations': [{'id': 'OP-A', 'basis': {'source_ids': ['TASK-A']},
             'action': 'Compare the recorded reading and documented threshold.',
             'input_facts': ['Recorded sensor reading', 'Documented threshold'],
             'computed_outputs': ['Comparison result'],
             'applicability': 'The requested sensor snapshot.', 'clause_refs': ['TASK-A']}],
            'relations': []}


def _seed_requirement():
    return {'id': 'REQ-A', 'capability': 'Reading comparison',
            'description': 'The recorded reading and documented threshold can be identified.',
            'entities': ['Sensor reading', 'Threshold record'],
            'information': ['Recorded reading', 'Documented threshold'],
            'relationships': ['The sensor and snapshot association is documented.'],
            'freshness': 'Use the requested snapshot; no refresh interval is established.',
            'source_conditions': ['The record source and snapshot are identified.'],
            'dependencies': [], 'acceptance': ['Check the records and their documented association.'],
            'criticality': 'critical', 'alternative': 'Unknown if the documented threshold is absent.',
            'specification_refs': ['TASK-A'], 'coverage': 'deep'}


def _seed_critique():
    return {'findings': [{'id': 'ISSUE-A', 'kind': 'uncertain',
             'basis': {'source_ids': ['TASK-A']},
             'requirement_targets': [{'requirement_id': 'REQ-A', 'field': 'freshness', 'index': None}],
             'missing_or_unsupported': 'Check whether the snapshot wording needs clarification.',
             'admissible_situation': 'More than one snapshot may exist.',
             'affected_scope': 'Snapshot wording'}],
            'coverage_note': 'Prior-stage software fixture; not an independent quality judgment.'}


def _offline_adapter(audit_policy='action-audit-v1'):
    config = expected_config(20000)
    config['provider_parameters'] = tuple(tuple(x) for x in config['provider_parameters'])
    # Do not even inspect the user's real credential variable during preflight.
    config['credential_ref'] = 'env:ADA_NEUTRAL_PREFLIGHT_NO_CREDENTIAL'
    adapter = ReadinessModel(CloudConfig(**config), None)
    adapter.interface_version = 'thin-contract-v1'
    if audit_policy != 'action-audit-v1':
        adapter.bind_audit_policy(audit_policy)
    return adapter


def _family(unit):
    if unit not in UNITS:
        raise ValueError('priority_interface_unit_unknown')
    return unit.removeprefix('priority-interface-')


def _wire(action, binding, *, audit_policy='action-audit-v1'):
    value = copy.deepcopy(vars(Action.parse(copy.deepcopy(vars(action)), audit_policy=audit_policy)))
    bound = json.loads(binding.fields_json)
    for field, expected in bound['action'].items():
        if value.pop(field) != expected:
            raise ValueError('neutral_bound_action_changed')
    for field, expected in bound['parameters'].items():
        if value['parameters'].pop(field) != expected:
            raise ValueError('neutral_bound_parameter_changed')
    return value


def _correction_plan(envelope, payload):
    from ada.adapters.public_contract_checks import diagnose
    from ada.adapters.contract_repair import prepare_plan
    candidate = {'reason': 'Check the software fixture clause reference packaging.',
                 'parameters': {'plan': _seed_plan()}}
    candidate['parameters']['plan']['operations'][0]['clause_refs'] = 'TASK-A'
    report = diagnose(candidate, payload['response_format']['json_schema']['schema'])
    # SETTLED is only the pure helper's fixture precondition. No ledger parent,
    # settlement claim, or repair eligibility is created by this module.
    return prepare_plan(run_id='software-protocol-fixture',
        parent_request_id='software-protocol-fixture:documented-candidate',
        parent_status='SETTLED', parent_raw=canonical(candidate).decode(),
        snapshot_sha256=digest(envelope), report=report)


def _correction_projection(adapter, envelope, request_id):
    from ada.adapters.contract_repair import build_repair_payload
    payload, binding = ReadinessModel._thin_projection(adapter, envelope, request_id)
    plan = _correction_plan(envelope, payload)
    payload = build_repair_payload(payload, plan)
    # Preserve the real production context; the appended protocol wrapper is
    # also bound, so fresh-process original_request_reader reconstructs it.
    return payload, replace(binding, wire_payload_sha256=digest(payload),
                            original_payload_sha256=digest({
                                'original': binding.original_payload_sha256,
                                'software_correction_plan': plan.record()}))


def configure_adapter(adapter, unit):
    """Install only the correction probe wrapper; never send or bypass budgets."""
    family = _family(unit)
    if not isinstance(adapter, ReadinessModel) or adapter.interface_version != 'thin-contract-v1':
        raise ValueError('priority_thin_adapter_required')
    previous = getattr(adapter, '_neutral_interface_unit', unit)
    if previous != unit:
        raise ValueError('priority_interface_adapter_reuse_denied')
    if family == 'correction':
        adapter._thin_projection = MethodType(_correction_projection, adapter)
    adapter._neutral_interface_unit = unit
    return adapter


@dataclass(frozen=True)
class InterfaceCase:
    source: NeutralSource
    envelope: dict
    manifest: dict
    check: Callable
    knowledge: None = None
    # Explicit detached software setup for the narrowly authorized historical
    # neutral recovery. It is never derived from a model candidate. The full
    # checker retains its own original state, so a caller cannot alter it here.
    host_state: dict | None = None


def _relation_check(action, state, source):
    allowed, reason = policy_check(action, state)
    if not allowed:
        raise ValueError(reason)
    transitions.apply(copy.deepcopy(state), action, source.specification)


def _investigation_check(action, state, source):
    allowed, reason = policy_check(action, state)
    if not allowed:
        raise ValueError(reason)
    p = action.parameters
    if action.tool == 'inspect_source':
        source.inspect(p['source'], p['where'])
    elif action.tool == 'profile_source':
        source.profile(p['source'], p['keys'])
    elif action.tool == 'test_relationship':
        source.relationship(p['source'], p['target'], p['keys'], p['target_keys'])
    elif action.tool in {'read_requirement', 'retrieve_evidence'}:
        # Same uniqueness and current-version lookup as ReadinessGraph.execute;
        # no graph is run and no effect, model, approval or acceptance is invoked.
        key, rows = (('requirement_id', state['requirements']) if action.tool == 'read_requirement'
                     else ('evidence_id', state['evidence']))
        if len([row for row in rows if row['id'] == p[key]]) != 1:
            raise ValueError('requirement_missing' if key == 'requirement_id' else 'evidence_missing')
    elif action.tool != 'finish':
        raise ValueError('neutral_investigation_tool_not_supported')


def _owner_check(action, source, envelope, audit_policy='action-audit-v1'):
    from ada.tools.readiness import ReadinessTools

    class ExistingResponse:
        def propose(self, actual, request_id, requirement_id):
            if actual != envelope:
                raise ValueError('neutral_owner_context_changed')
            return canonical(vars(action)).decode(), {'software_contract_check': True}

    plan = dict(envelope['state']['plan'], requirement_versions={})
    # The genuine host validation runs; any computed software approval is
    # discarded. No model call, sandbox or runtime authority is created.
    response = ExistingResponse()
    response.audit_policy = audit_policy
    return ReadinessTools(source, None, response).align(
        {'questions': envelope['state']['questions']}, plan, 'software-owner-check')


def build(unit, *, audit_policy='action-audit-v1'):
    """Rebuild one neutral source, envelope and authoritative detached checker."""
    family = _family(unit)
    source = NeutralSource()
    manifest = {'interface_version': 'thin-contract-v1',
                'relation_reasoning': 'relation-reasoning-v2',
                'validation_scope': {'deep_clause_ids': ['TASK-A']},
                'plan': {'max_proposals_per_run': 37},
                'neutral_interface': VERSION}
    from ada.domain.action_audit import validate_policy
    validate_policy(audit_policy)
    if audit_policy != 'action-audit-v1':
        manifest['audit_policy'] = audit_policy
    phase = {'plan': 'relation_plan', 'draft': 'relation_draft',
             'critique': 'relation_critique', 'repair': 'relation_repair',
             'correction': 'relation_plan'}.get(family)
    state = {'manifest': copy.deepcopy(manifest), 'phase': phase,
             'requirements': [], 'model_calls': 0, 'tool_calls': 0,
             'evidence': [], 'method_reference': _method()}
    if phase:
        if family in {'draft', 'repair'}:
            state['relation_plan'] = _seed_plan()
        if family in {'critique', 'repair'}:
            state['requirements'] = [DataRequirement.parse(_seed_requirement(), {'TASK-A'}).record()]
        if family == 'repair':
            state['relation_critique'] = _seed_critique()
        envelope = transitions.context(source, state)
    elif family == 'investigation':
        manifest.pop('relation_reasoning')
        state.update(manifest=copy.deepcopy(manifest), phase='investigation', discovered=True,
                     requirements_refined=False, requirements=[DataRequirement.parse(
                         _seed_requirement(), {'TASK-A'}).record()])
        observation = source.discover()
        state['evidence'] = [{'id': 'E1', 'tool': 'discover_sources', 'observation': observation}]
        envelope = {'role': 'ada', 'specification': copy.deepcopy(source.specification),
            'state': {'phase': 'investigation', 'known_evidence': [{'id': 'E1', 'tool': 'discover_sources'}],
                      'requirements': copy.deepcopy(state['requirements']),
                      'requirements_review_required': True, 'calls_remaining': 1},
            'observations': copy.deepcopy(state['evidence']), 'documents': {}}
    else:
        manifest.pop('relation_reasoning')
        envelope = {'role': 'planning_owner', 'specification': {}, 'observations': [],
            'state': {'questions': ['Does the supplied documentation authorize this sandbox view?'],
                      'plan': {'id': 'software-view', 'transformation': 'identity_view_v1',
                               'source_version': source.version},
                      'requested_scope': 'approve_sandbox_identity_view'},
            'documents': {'facts': copy.deepcopy(source.rules['facts']),
                          'actor': copy.deepcopy(source.rules['actor']), 'version': source.rules['version']}}
    frozen = copy.deepcopy(envelope)

    def check(action, actual_envelope):
        checks = []
        try:
            source.check_unchanged()
            if actual_envelope != frozen:
                raise ValueError('neutral_envelope_changed')
            checks.append('frozen neutral source and exact envelope')
            adapter = configure_adapter(_offline_adapter(audit_policy), unit)
            adapter.bind_thin_request(_REQUEST_ID)
            payload = adapter.project(frozen)
            binding = adapter._thin_bindings[_REQUEST_ID]
            wire = _wire(action, binding, audit_policy=audit_policy)
            expanded = Action.parse(json.loads(expand(
                canonical(wire).decode(), binding, frozen, request_id=_REQUEST_ID,
                audit_policy=audit_policy)), audit_policy=audit_policy)
            if expanded != action:
                raise ValueError('neutral_action_roundtrip_changed')
            checks.append('actual native wire schema, fixed fields and thin expansion')
            if phase:
                _relation_check(action, state, source)
                checks.append('actual relation phase policy and detached full state transition')
                if family == 'correction':
                    from ada.adapters.contract_repair import CLAIM_KEY, claim_once, validate_replacement
                    from ada.adapters.public_contract_checks import diagnose
                    base, _ = ReadinessModel._thin_projection(adapter, frozen, _REQUEST_ID)
                    plan = _correction_plan(frozen, base)

                    def full_validate(value):
                        reconstructed = Action.parse(json.loads(expand(
                            canonical(value).decode(), binding, frozen, request_id=_REQUEST_ID,
                            audit_policy=audit_policy)), audit_policy=audit_policy)
                        _relation_check(reconstructed, state, source)
                        return diagnose(value, payload['response_format']['json_schema']['schema'])

                    validate_replacement(plan, canonical(wire).decode(),
                        claim=claim_once({}, plan)[CLAIM_KEY], current_snapshot_sha256=digest(frozen),
                        full_validate=full_validate)
                    checks.append('actual public diagnostics, local edit mask and full revalidation; software fixture only')
            elif family == 'owner':
                _owner_check(action, source, frozen, audit_policy)
                checks.append('actual bounded owner authority contract; approval discarded')
            else:
                _investigation_check(action, state, source)
                checks.append('actual dynamic tool phase policy and read-only source/reference contract')
            source.check_unchanged()
        except (ValueError, PermissionError, KeyError, TypeError, IndexError) as exc:
            # Public check reports remain host-side and are not repair prompts.
            return {'validator_version': VERSION, 'checks': checks or ['neutral input validation'],
                    'errors': [str(exc)]}
        return {'validator_version': VERSION, 'checks': checks, 'errors': []}

    return InterfaceCase(source, copy.deepcopy(frozen), manifest, check,
                         host_state=copy.deepcopy(state))


def project(unit, *, request_id=_REQUEST_ID):
    """Exact complete provider payload, without credential access or transport."""
    case = build(unit)
    adapter = configure_adapter(_offline_adapter(), unit)
    adapter.bind_thin_request(request_id)
    payload = adapter.project(case.envelope)
    return payload, adapter._thin_bindings[request_id]


def offline_report():
    rows = []
    for unit in UNITS:
        case = build(unit)
        payload, binding = project(unit)
        byte_count = len(json.dumps(payload, separators=(',', ':')).encode())
        conservative_tokens = len(canonical(payload)) + 512
        rows.append({'unit': unit, 'envelope_sha256': digest(case.envelope),
                     'source_version': case.source.version, 'wire_sha256': digest(payload),
                     'bytes': byte_count, 'conservative_input_tokens': conservative_tokens,
                     'input_cap': 20000, 'byte_cap': 262144,
                     'at_least_ten_percent_margin': conservative_tokens * 10 <= 20000 * 9
                          and byte_count * 10 <= 262144 * 9,
                     'binding_version': binding.version})
    return {'version': VERSION, 'model_api_calls': 0, 'supplier_verified': False,
            'business_qualified': False, 'interfaces': rows}


if __name__ == '__main__':
    print(json.dumps(offline_report(), ensure_ascii=False, indent=2))
