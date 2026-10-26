"""Read-only historical binding for the approved mapping representation successor.

The old provider inputs, results and failures remain authoritative history. A
detached grouped interpretation proves compatibility, never provider adherence,
qualification or business acceptance. This module has no evaluation dependency.
"""
import copy
from dataclasses import asdict, replace
from hashlib import sha256
import json

from ada.adapters.catalog import canonical, digest
from ada.domain.action_audit import LEGACY, SEPARATED
from ada.domain.contracts import Action
from ada.domain.mapping_representation import GROUPED, STRICT, normalize, policy_from_manifest
from ada.state import audit_text_successor_bridge as audit_bridge

VERSION = 'priority-mapping-successor-bridge-v1'
OLD_FREEZE = '37eb43604e0172dc849577e0431668a6727ec8f90a5216e4849040e6d579f861'
FAILED_QUALIFICATION = 'f950c3e0b5f1482283d6a8219b263dd6'
PINS = copy.deepcopy(audit_bridge.PINS)
PINS[FAILED_QUALIFICATION] = {
    'unit': 'priority-qualification',
    'manifest_sha256': '3ed546965231ad98793235fd422d646da35ce2dd44febe7c5ae2c7304d4ca798',
    'requests_sha256': 'a8f6a25f097026154d1dcec2cd78e2880b5d3aefd9ce2aa34636ae19ca292c55',
    'journal_tables': {
        'checkpoint': '8135fca5e92d97dd097ce614ca428d993c2bbdaaf8fe9fbff4eee6c1bc0dda94',
        'events': '2974b1e64c785135bac9249084d55f1da16f9b60f56feb4c87d0961793466883'}}


class _NoTransport:
    def post(self, *args, **kwargs):
        raise AssertionError('mapping_successor_cannot_send')


def _by_run(contexts):
    result = {}
    for ctx in contexts.values():
        run_id = ctx['store'].run_id
        if run_id in result:
            raise ValueError('mapping_successor_duplicate_context')
        result[run_id] = ctx
    if not set(PINS) <= set(result):
        raise ValueError('mapping_successor_historical_context_missing')
    return result


def _old_contexts(contexts):
    """Use the old eight runs even when the new QUALIFICATION key exists."""
    by_run = _by_run(contexts)
    return {pin['unit']: by_run[run_id] for run_id, pin in audit_bridge.PINS.items()}


def _historical(ledger, contexts):
    from ada.state import priority_delivery_runtime as runtime
    by_run = _by_run(contexts)
    for run_id, pin in PINS.items():
        ctx = by_run[run_id]
        ctx['source'].check_unchanged()
        if ctx['knowledge'] is not None:
            ctx['knowledge'].check_current()
        store = ctx['store']
        tables = {name: digest(store.connection.execute(
            'SELECT * FROM "' + name.replace('"', '""') + '" ORDER BY rowid').fetchall())
            for name, in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()}
        manifest = runtime._manifest(ledger, run_id)
        observed = {'unit': manifest['budget_window'], 'manifest_sha256': digest(manifest),
            'requests_sha256': digest(ledger.db.execute(
                'SELECT * FROM requests WHERE run_id=? ORDER BY rowid', (run_id,)).fetchall()),
            'journal_tables': tables}
        if observed != pin:
            raise ValueError('mapping_successor_historical_records_changed')
    return {run_id: pin['manifest_sha256'] for run_id, pin in PINS.items()}


def _business_effect(case, action, *, audit_policy, mapping_policy):
    """Run production permissions and detached effects without invoking a model."""
    from ada.policies.readiness import check
    state = copy.deepcopy(case.host_state)
    state['manifest']['audit_policy'] = audit_policy
    state['manifest']['mapping_policy'] = mapping_policy
    if case.envelope['role'] == 'planning_owner':
        from ada.tools.readiness import ReadinessTools

        class ExistingResponse:
            def propose(self, actual, request_id, requirement_id):
                if actual != case.envelope:
                    raise ValueError('mapping_successor_owner_context_changed')
                return canonical(vars(action)).decode(), {'software_contract_check': True}

        model = ExistingResponse()
        model.audit_policy = audit_policy
        model.mapping_policy = mapping_policy
        plan = dict(case.envelope['state']['plan'], requirement_versions={})
        result = ReadinessTools(case.source, None, model).align(
            {'questions': case.envelope['state']['questions']}, plan, 'software-owner-check')
        return {'authority_result': result, 'parameters': action.parameters}
    allowed, reason = check(action, state)
    if not allowed:
        raise ValueError(reason)
    if state['phase'].startswith('relation_'):
        from ada.state import relation_contract_v2
        result = relation_contract_v2.apply(state, action, case.source.specification)
    else:
        p = action.parameters
        if action.tool == 'inspect_source':
            case.source.inspect(p['source'], p['where'])
        elif action.tool == 'profile_source':
            case.source.profile(p['source'], p['keys'])
        elif action.tool == 'test_relationship':
            case.source.relationship(p['source'], p['target'], p['keys'], p['target_keys'])
        elif action.tool in {'read_requirement', 'retrieve_evidence'}:
            key, rows = (('requirement_id', state['requirements']) if action.tool == 'read_requirement'
                         else ('evidence_id', state['evidence']))
            if len([row for row in rows if row['id'] == p[key]]) != 1:
                raise ValueError('mapping_successor_reference_missing')
        elif action.tool != 'finish':
            raise ValueError('mapping_successor_investigation_tool_unsupported')
        result = {'tool': action.tool, 'parameters': p, 'evidence_ids': action.evidence_ids}
    # Policy selectors differ by design; business state and authority may not.
    state['manifest'].pop('audit_policy', None)
    state['manifest'].pop('mapping_policy', None)
    return {'state': state, 'result': result}


def _wire(action, binding):
    value = copy.deepcopy(vars(action))
    fields = json.loads(binding.fields_json)
    for field, expected in fields['action'].items():
        if value.pop(field) != expected:
            raise ValueError('mapping_successor_bound_action_changed')
    for field, expected in fields['parameters'].items():
        if value['parameters'].pop(field) != expected:
            raise ValueError('mapping_successor_bound_parameters_changed')
    return value


def _compatibility(ledger, contexts, packet):
    from ada.adapters.readiness_model import ReadinessModel
    from ada.adapters.thin_contract import interpret
    from ada.state import priority_delivery_budget as policy
    rows = []
    by_run = _by_run(contexts)
    for item in packet['items']:
        unit, rid = item['unit'], item['request_id']
        ctx = by_run[rid.split(':')[0]]
        case = ctx['case']
        original = ctx['model'].original_request_reader(rid, copy.deepcopy(case.envelope))
        if (original.get('offline_fixture') or original['run_id'] != ctx['store'].run_id
                or {k: original[k] for k in ledger.request(rid)} != ledger.request(rid)):
            raise ValueError('mapping_successor_actual_original_required')
        raw_action = json.loads(original['host_interpretation']['raw'])
        old_action = Action.parse(raw_action, audit_policy=LEGACY)
        if case.check(old_action, copy.deepcopy(case.envelope))['errors']:
            raise ValueError('mapping_successor_original_interface_invalid')
        canonical_action, receipt = normalize(raw_action, GROUPED)
        new_action = Action.parse(canonical_action, audit_policy=SEPARATED)
        old_effect = _business_effect(case, old_action, audit_policy=LEGACY, mapping_policy=STRICT)
        new_effect = _business_effect(case, new_action, audit_policy=SEPARATED, mapping_policy=GROUPED)
        if new_action != old_action or old_effect != new_effect:
            raise ValueError('mapping_successor_business_or_authority_changed')
        # Use the production ordinary contract for the accepted action. The
        # original correction wrapper/parent/child was verified by the reader
        # and old bridge; it is not reused as new provider evidence.
        cfg = replace(ctx['model'].model.config, credential_ref='env:ADA_NEUTRAL_PREFLIGHT_NO_CREDENTIAL')
        adapter = ReadinessModel(cfg, _NoTransport())
        adapter.interface_version = 'thin-contract-v1'
        adapter.bind_audit_policy(SEPARATED)
        adapter.bind_mapping_policy(GROUPED)
        adapter.bind_thin_request(rid)
        payload = adapter.project(copy.deepcopy(case.envelope))
        binding = adapter._thin_bindings[rid]
        host, wire_receipt = interpret(canonical(_wire(new_action, binding)).decode(), binding,
            case.envelope, request_id=rid, audit_policy=SEPARATED, mapping_policy=GROUPED)
        if json.loads(host) != canonical_action or wire_receipt != receipt:
            raise ValueError('mapping_successor_detached_wire_changed')
        rows.append({'unit': unit, 'request_id': rid,
            'historical_audit_policy': LEGACY, 'historical_mapping_policy': STRICT,
            'detached_audit_policy': SEPARATED, 'detached_mapping_policy': GROUPED,
            'raw_response_sha256': sha256(original['response'].encode()).hexdigest(),
            'original_request_sha256': digest({k: v for k, v in original.items() if k != 'host_interpretation'}),
            'original_projection_sha256': original['projection'],
            'original_binding_sha256': digest(original['host_interpretation']['thin_binding']),
            'original_action_sha256': digest(raw_action), 'canonical_action_sha256': digest(canonical_action),
            'normalization_receipt_sha256': digest(receipt),
            'detached_schema_sha256': digest(payload['response_format']),
            'detached_payload_sha256': digest(payload), 'detached_binding_sha256': digest(asdict(binding)),
            'business_effect_sha256': digest(old_effect), 'business_and_authority_equivalent': True,
            'grouping_changed_representation': False, 'new_provider_calls': 0,
            'new_provider_compliance_established': False,
            'corrected_parent_child_verified': rid.endswith(':contract:1')})
    if [row['unit'] for row in rows] != list(policy.COMPATIBILITY):
        raise ValueError('mapping_successor_seven_interfaces_required')
    return rows


def _failed_qualification(ledger, ctx):
    from ada.adapters.public_contract_checks import diagnose
    from ada.adapters.readiness_model import ReadinessModel
    from ada.adapters.thin_contract import expand
    from ada.agent.readiness import context, validate_correction_candidate
    state = ctx['store'].load()
    rid = FAILED_QUALIFICATION + ':ada:1'
    if (state.get('done') is not True or state.get('phase') != 'relation_draft'
            or state.get('model_calls') != 1 or state.get('stop_reason') !=
            'INCOMPLETE_MODEL_nonrepairable_contract_error'
            or policy_from_manifest(state['manifest']) != STRICT
            or state['manifest'].get('audit_policy') != SEPARATED):
        raise ValueError('mapping_successor_expected_failure_missing')
    cfg = ctx['model']._frozen_config(rid)
    adapter = ReadinessModel(cfg, _NoTransport())
    adapter.interface_version = 'thin-contract-v1'
    adapter.bind_audit_policy(SEPARATED)
    adapter.bind_mapping_policy(STRICT)
    if ctx['knowledge'] is not None:
        adapter.bind_knowledge(ctx['knowledge'])
    adapter.bind_thin_request(rid)
    envelope = context(ctx['source'], copy.deepcopy(state))
    payload = adapter.project(copy.deepcopy(envelope))
    binding = adapter._thin_bindings[rid]
    row = ledger.request(rid)
    if (row is None or row['status'] != 'SETTLED' or row['error'] is not None
            or digest(payload) != row['projection']):
        raise ValueError('mapping_successor_failure_projection_changed')
    ctx['model']._check_frozen_request(row, cfg, payload)

    def full(candidate):
        raw = expand(json.dumps(candidate, ensure_ascii=False), binding, envelope,
            request_id=rid, audit_policy=SEPARATED, mapping_policy=STRICT)
        return validate_correction_candidate(json.loads(raw), copy.deepcopy(state), ctx['source'].specification)

    report = json.loads(diagnose(json.loads(row['response']), json.loads(binding.schema_json),
                                host_validate=full).feedback_json)
    recorded = [e['payload'] for e in ctx['store'].events()
                if e['kind'] == 'contract_diagnostics' and e['payload'].get('parent_request_id') == rid]
    if (len(recorded) != 1 or recorded[0]['report'] != report or report['total_errors'] < 1
            or recorded[0]['parent_raw_sha256'] != sha256(row['response'].encode()).hexdigest()
            or any(e['kind'] == 'priority_candidate_frozen' for e in ctx['store'].events())):
        raise ValueError('mapping_successor_failure_diagnostic_changed')
    return {'run_id': FAILED_QUALIFICATION, 'request_id': rid, 'terminal': state['stop_reason'],
        'mapping_policy': STRICT, 'raw_response_sha256': sha256(row['response'].encode()).hexdigest(),
        'projection_sha256': digest(payload), 'schema_sha256': digest(json.loads(binding.schema_json)),
        'diagnostic_sha256': digest(recorded[0]), 'original_failure_preserved': True,
        'counterfactual_grouping_is_acceptance': False, 'retired_ordinary_slots': 3, 'retired_correction_slots': 1}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    keys = {'version', 'current_workflow_freeze', 'old_freeze_sha256', 'code_sha256',
        'audit_policy', 'mapping_policy', 'preserved_manifests', 'historical_pins_sha256',
        'original_audit_bridge_sha256', 'interface_packet_sha256', 'compatibility', 'failed_qualification'}
    if (not isinstance(value, dict) or set(value) != keys or value['version'] != VERSION
            or value['audit_policy'] != SEPARATED or value['mapping_policy'] != GROUPED
            or value['old_freeze_sha256'] != OLD_FREEZE or value['historical_pins_sha256'] != digest(PINS)
            or value['preserved_manifests'] != {k: v['manifest_sha256'] for k, v in PINS.items()}
            or any(not policy._hash(value[k]) for k in keys if k.endswith('_sha256') or k == 'current_workflow_freeze')
            or not isinstance(value['compatibility'], list)
            or any(not isinstance(row, dict) for row in value['compatibility'])
            or [row.get('unit') for row in value['compatibility']] != list(policy.COMPATIBILITY)):
        raise ValueError('mapping_successor_bridge_invalid')
    row_keys = {'unit', 'request_id', 'historical_audit_policy', 'historical_mapping_policy',
        'detached_audit_policy', 'detached_mapping_policy', 'raw_response_sha256',
        'original_request_sha256', 'original_projection_sha256', 'original_binding_sha256',
        'original_action_sha256', 'canonical_action_sha256', 'normalization_receipt_sha256',
        'detached_schema_sha256', 'detached_payload_sha256', 'detached_binding_sha256',
        'business_effect_sha256', 'business_and_authority_equivalent', 'grouping_changed_representation',
        'new_provider_calls', 'new_provider_compliance_established', 'corrected_parent_child_verified'}
    for row in value['compatibility']:
        run_id = next(run for run, pin in PINS.items() if pin['unit'] == row['unit'])
        if (set(row) != row_keys or not isinstance(row['request_id'], str)
                or not row['request_id'].startswith(run_id + ':')
                or row['historical_audit_policy'] != LEGACY or row['historical_mapping_policy'] != STRICT
                or row['detached_audit_policy'] != SEPARATED or row['detached_mapping_policy'] != GROUPED
                or row['business_and_authority_equivalent'] is not True
                or row['grouping_changed_representation'] is not False
                or type(row['new_provider_calls']) is not int or row['new_provider_calls'] != 0
                or row['new_provider_compliance_established'] is not False
                or row['corrected_parent_child_verified'] is not row['request_id'].endswith(':contract:1')
                or any(not policy._hash(row[k]) for k in row_keys if k.endswith('_sha256'))):
            raise ValueError('mapping_successor_compatibility_invalid')
    failed = value['failed_qualification']
    failed_keys = {'run_id', 'request_id', 'terminal', 'mapping_policy', 'raw_response_sha256',
        'projection_sha256', 'schema_sha256', 'diagnostic_sha256', 'original_failure_preserved',
        'counterfactual_grouping_is_acceptance', 'retired_ordinary_slots', 'retired_correction_slots'}
    if (not isinstance(failed, dict) or set(failed) != failed_keys
            or failed['run_id'] != FAILED_QUALIFICATION or failed['request_id'] != FAILED_QUALIFICATION + ':ada:1'
            or failed['terminal'] != 'INCOMPLETE_MODEL_nonrepairable_contract_error'
            or failed['mapping_policy'] != STRICT or failed['original_failure_preserved'] is not True
            or failed['counterfactual_grouping_is_acceptance'] is not False
            or type(failed['retired_ordinary_slots']) is not int or failed['retired_ordinary_slots'] != 3
            or type(failed['retired_correction_slots']) is not int or failed['retired_correction_slots'] != 1
            or any(not policy._hash(failed[k]) for k in failed_keys if k.endswith('_sha256'))):
        raise ValueError('mapping_successor_retired_failure_invalid')
    return value


def build(ledger, freeze, contexts):
    from ada.state import priority_admission as admission
    old = freeze.get('mapping_successor', {}).get('old_freeze')
    if digest(old) != OLD_FREEZE:
        raise ValueError('mapping_successor_old_freeze_changed')
    preserved = _historical(ledger, contexts)
    original_bridge = audit_bridge.bind(ledger, old, _old_contexts(contexts))
    packet = admission.interface_packet(ledger)
    return validate_bridge_shape({'version': VERSION, 'current_workflow_freeze': digest(freeze),
        'old_freeze_sha256': OLD_FREEZE, 'code_sha256': digest(freeze['code']),
        'audit_policy': SEPARATED, 'mapping_policy': GROUPED, 'preserved_manifests': preserved,
        'historical_pins_sha256': digest(PINS), 'original_audit_bridge_sha256': digest(original_bridge),
        'interface_packet_sha256': digest(packet), 'compatibility': _compatibility(ledger, contexts, packet),
        'failed_qualification': _failed_qualification(ledger, _by_run(contexts)[FAILED_QUALIFICATION])})


def bind(ledger, freeze, contexts):
    value = build(ledger, freeze, contexts)
    existing = ledger.plan.get('mapping_successor')
    if existing is not None and existing['bridge'] != value:
        raise ValueError('mapping_successor_continuation_changed')
    ledger._mapping_successor_bridge = copy.deepcopy(value)
    ledger._mapping_successor_contexts = contexts
    ledger._mapping_successor_freeze = copy.deepcopy(freeze)
    verify_bridge(ledger, value)
    return value


def verify_bridge(ledger, bridge):
    validate_bridge_shape(bridge)
    freeze = getattr(ledger, '_mapping_successor_freeze', {})
    if (getattr(ledger, '_mapping_successor_bridge', None) != bridge
            or digest(freeze) != bridge['current_workflow_freeze']
            or digest(freeze.get('code')) != bridge['code_sha256']
            or digest(freeze.get('mapping_successor', {}).get('old_freeze')) != OLD_FREEZE):
        raise ValueError('mapping_successor_host_binding_required')
    contexts = getattr(ledger, '_mapping_successor_contexts', {})
    _historical(ledger, contexts)
    original = ledger.plan['audit_text_successor']['bridge']
    audit_bridge.verify_bridge(ledger, original)
    if (digest(original) != bridge['original_audit_bridge_sha256']
            or _failed_qualification(ledger, _by_run(contexts)[FAILED_QUALIFICATION]) != bridge['failed_qualification']):
        raise ValueError('mapping_successor_original_evidence_changed')
    return bridge
