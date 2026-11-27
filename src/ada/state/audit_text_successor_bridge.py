"""Read-only, host-bound compatibility for the one approved audit-policy successor.

Historical results remain v1 evidence.  Replaying them under v2 establishes
compatibility only; it does not assert new provider adherence or business PASS.
"""
import copy
import json
from dataclasses import asdict

from ada.adapters.catalog import digest
from ada.domain.contracts import Action
from ada.domain.action_audit import LEGACY, SEPARATED, action_json

VERSION = 'priority-audit-successor-bridge-v1'
OLD_FREEZE = 'cc0e6925262b5a70191fba28eecfc25bb03b3acfb5d3bb556f95e7b7d17f1158'
FAILED_QUALIFICATION = 'f4b3ba5dbd23460ba811bef178333cb5'
PINS = {
  "13195270882b45d1b5f8cfb8ee724710": {
    "journal_tables": {
      "checkpoint": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
      "events": "99ade3e7ead587da3ace0ccbdd9ba1ef8044892515d14692ff3ce5192fb8052b"
    },
    "manifest_sha256": "756f85978f9fa6cf377291b80c9946d1602912b320a9308204e20a001f15a3bb",
    "requests_sha256": "69509d93adba0448e50b4b4639f66a24efa30f9251c4aff244caa582e1605ab2",
    "unit": "priority-interface-correction"
  },
  "1eb08e7ef375467c8a82730bc143e302": {
    "journal_tables": {
      "checkpoint": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
      "events": "372afbbabc8bdd39b341abb8d999a143952dc981f6fddf792c4c6128834aef5e"
    },
    "manifest_sha256": "1f480f825c462f95409d743270689d022c414923004202ea283203ed51de909e",
    "requests_sha256": "50179507c86678d1d43e5d5c76afc1d9d34443d38810a48ec7933f3b131d182e",
    "unit": "priority-interface-owner"
  },
  "27e3e814458145a5aa93fd5dcec80e72": {
    "journal_tables": {
      "checkpoint": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
      "events": "3dce954ce18045881ea8eb7a17f1b3d757ed229e65a6d155d47aed775a4defa6"
    },
    "manifest_sha256": "327f700716efdf494879c8b20c23a399ee65afda89670b8b54c82a25ded5708d",
    "requests_sha256": "de5fe45297b4f5ac0ac4d3ccd67d5cbaaf310207af6034e451d888f554f53cc2",
    "unit": "priority-interface-draft"
  },
  "51389c611b6244f39ce078c9cea14c78": {
    "journal_tables": {
      "checkpoint": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
      "events": "286c6c3f28ef74719433e0a540302bafad29fb0ecfeb04876d2cfa0ad4771993"
    },
    "manifest_sha256": "7c47a514ce54a218dfaa8fc9a7953365c166795ae526cbdba5658844dd54dcad",
    "requests_sha256": "cd7e8dc876fcff1154d465d73cbfbaba052d6e4df962cb148ea609283e615d73",
    "unit": "priority-interface-critique"
  },
  "5215379ce3794a42a0dd98b6c596e1cd": {
    "journal_tables": {
      "checkpoint": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
      "events": "52fee8bd504ec675d06b542fdf11ac4b79d73495e8c08a6b7c6ae08b58f7177e"
    },
    "manifest_sha256": "871f8ef834cdb01ba9de36a3164870b85a2accf2f89c95b3e0b4664433d34811",
    "requests_sha256": "d78e5bec95d5806919782fb7839e1dd4360c873d61ab7f8e65123792f308cacb",
    "unit": "priority-interface-investigation"
  },
  "6eaffff9b21d425383657d065fa81797": {
    "journal_tables": {
      "checkpoint": "fc59759c883cee4845ed2a7957dde1f6ae86070e57bbfaa4d72b48ad6d890212",
      "events": "2f5273c2c5b93b8d6956c91d48a5c85353305766d9a4221f7a318970fc4b1daf"
    },
    "manifest_sha256": "c541b2984f2619e0a9e6b1b4efe51a37dfa9fedb39fc64402a344d0c6e3082ff",
    "requests_sha256": "23866efad914221569eb18e81da7efb19baaaaa4a4753b2180d1b57850ba30b2",
    "unit": "priority-interface-repair"
  },
  "ab74755ff03b489b9892dacedc65c285": {
    "journal_tables": {
      "checkpoint": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
      "events": "166adbf57bb732f5804a142e1df347d591f7ed1ded94355a320ff4c4899b96cb"
    },
    "manifest_sha256": "0018e695b82d7576287994ab4740d8fae97bef899e4f1785ef75655c7159119a",
    "requests_sha256": "a2fe6e3c544bb6c1ef0f529bc2b2ce78334dcaa2bf257b3e78a9076aa7aaf9fa",
    "unit": "priority-interface-plan"
  },
  "f4b3ba5dbd23460ba811bef178333cb5": {
    "journal_tables": {
      "checkpoint": "374b0e85afd3fe003e4fc7781ce2adde51bbe903a328e6df3dff115b7a8fcdc7",
      "events": "a1530304b69b809aeb86b0a5066c2055305b73d717cc135d9fe72b643fb45280"
    },
    "manifest_sha256": "12c9d311acb6c00ce5c001c729ca2760655d4163eb3c83a5f3ca99f0f2cc5c64",
    "requests_sha256": "31cb3d1987dff4f0f6b2a977450dca7a82b93667f5401382880ccb7edfb9cbdb",
    "unit": "priority-qualification"
  }
}


def _historical(ledger, contexts):
    from ada.state import priority_delivery_runtime as runtime
    for run_id, pin in PINS.items():
        ctx = next((v for v in contexts.values() if v['store'].run_id == run_id), None)
        if ctx is None:
            raise ValueError('audit_successor_historical_context_missing')
        ctx['source'].check_unchanged()
        if ctx['knowledge'] is not None: ctx['knowledge'].check_current()
        store = ctx['store']
        tables = {name: digest(store.connection.execute(
            'SELECT * FROM "' + name.replace('"', '""') + '" ORDER BY rowid').fetchall())
            for name, in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()}
        observed = {'unit': runtime._manifest(ledger, run_id)['budget_window'],
            'manifest_sha256': digest(runtime._manifest(ledger, run_id)),
            'requests_sha256': digest(ledger.db.execute(
                'SELECT * FROM requests WHERE run_id=? ORDER BY rowid', (run_id,)).fetchall()),
            'journal_tables': tables}
        if observed != pin:
            raise ValueError('audit_successor_historical_records_changed')
    return {run_id: pin['manifest_sha256'] for run_id, pin in PINS.items()}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    keys = {'version', 'current_workflow_freeze', 'old_freeze_sha256', 'code_sha256',
            'audit_policy', 'preserved_manifests', 'historical_pins_sha256',
            'interface_packet_sha256', 'compatibility', 'failed_qualification'}
    if (not isinstance(value, dict) or set(value) != keys or value['version'] != VERSION
            or value['audit_policy'] != SEPARATED or value['old_freeze_sha256'] != OLD_FREEZE
            or value['historical_pins_sha256'] != digest(PINS)
            or value['preserved_manifests'] != {k: v['manifest_sha256'] for k, v in PINS.items()}
            or any(not policy._hash(value[k]) for k in
                   ('current_workflow_freeze', 'code_sha256', 'interface_packet_sha256'))
            or not isinstance(value['compatibility'], list)
            or [x.get('unit') for x in value['compatibility']] != list(policy.COMPATIBILITY)):
        raise ValueError('audit_successor_bridge_invalid')
    for row in value['compatibility']:
        if (set(row) != {'unit', 'request_id', 'old_schema_sha256', 'new_schema_sha256',
                        'old_binding_sha256', 'new_binding_sha256', 'business_effect_sha256',
                        'action_sha256', 'historical_version', 'compatibility_version', 'new_provider_call'}
                or row['historical_version'] != LEGACY or row['compatibility_version'] != SEPARATED
                or row['new_provider_call'] is not False
                or not isinstance(row['request_id'], str)
                or any(not policy._hash(row[k]) for k in row if k.endswith('_sha256'))):
            raise ValueError('audit_successor_compatibility_invalid')
    failed = value['failed_qualification']
    if (not isinstance(failed, dict) or set(failed) != {'run_id', 'request_id', 'projection_sha256',
            'schema_sha256', 'diagnostic_sha256', 'terminal', 'retired_ordinary_slots', 'retired_correction_slots'}
            or failed['run_id'] != FAILED_QUALIFICATION
            or failed['request_id'] != FAILED_QUALIFICATION + ':ada:3'
            or failed['terminal'] != 'INCOMPLETE_MODEL_nonrepairable_contract_error'
            or type(failed['retired_ordinary_slots']) is not int or failed['retired_ordinary_slots'] != 1
            or type(failed['retired_correction_slots']) is not int or failed['retired_correction_slots'] != 1
            or any(not policy._hash(failed[k]) for k in failed if k.endswith('_sha256'))):
        raise ValueError('audit_successor_retired_failure_invalid')
    return value


def _business_effect(case, action):
    """Detached real transition/authority checks; no model, source writes or sandbox."""
    from scripts import priority_interface_preflight as probe
    state = copy.deepcopy(case.host_state)
    state['manifest'].pop('audit_policy', None)
    if state['phase'] and state['phase'].startswith('relation_'):
        from ada.state import relation_contract_v2 as transitions
        from ada.policies.readiness import check
        allowed, reason = check(action, state)
        if not allowed: raise ValueError(reason)
        result = transitions.apply(state, action, case.source.specification)
        return {'state': state, 'result': result}
    if case.envelope['role'] == 'planning_owner':
        result = probe._owner_check(action, case.source, case.envelope,
                                   case.manifest.get('audit_policy', LEGACY))
        return {'authority_result': result, 'parameters': action.parameters}
    probe._investigation_check(action, state, case.source)
    return {'state': state, 'tool': action.tool, 'parameters': action.parameters,
            'evidence_ids': action.evidence_ids}


def _failed_qualification(ledger, ctx):
    from ada.agent.readiness import context, validate_correction_candidate
    from ada.adapters.public_contract_checks import diagnose
    from ada.adapters.thin_contract import expand
    state = ctx['store'].load()
    if (state.get('done') is not True or state.get('phase') != 'relation_critique'
            or state.get('model_calls') != 3
            or state.get('stop_reason') != 'INCOMPLETE_MODEL_nonrepairable_contract_error'):
        raise ValueError('audit_successor_expected_failure_missing')
    rid = FAILED_QUALIFICATION + ':ada:3'
    row = ledger.request(rid)
    from ada.adapters.readiness_model import ReadinessModel
    adapter = ReadinessModel(ctx['model']._frozen_config(rid), None)
    adapter.interface_version = 'thin-contract-v1'
    if ctx['knowledge'] is not None: adapter.bind_knowledge(ctx['knowledge'])
    adapter.bind_thin_request(rid)
    envelope = context(ctx['source'], copy.deepcopy(state))
    payload = adapter.project(copy.deepcopy(envelope))
    binding = adapter._thin_bindings[rid]
    if (row is None or row['status'] != 'SETTLED' or row['error'] is not None
            or digest(payload) != row['projection']):
        raise ValueError('audit_successor_failure_projection_changed')
    ctx['model']._check_frozen_request(row, adapter.config, payload)
    schema = json.loads(binding.schema_json)
    def full(value):
        host = json.loads(expand(json.dumps(value, ensure_ascii=False), binding,
                                envelope, request_id=rid))
        return validate_correction_candidate(host, copy.deepcopy(state), ctx['source'].specification)
    report = json.loads(diagnose(json.loads(row['response']), schema, host_validate=full).feedback_json)
    recorded = [e['payload'] for e in ctx['store'].events()
                if e['kind'] == 'contract_diagnostics' and e['payload'].get('parent_request_id') == rid]
    import hashlib
    if (len(recorded) != 1 or recorded[0]['report'] != report
            or recorded[0]['parent_raw_sha256'] != hashlib.sha256(row['response'].encode()).hexdigest()
            or report['total_errors'] != 1 or report['errors'][0]['pointer'] != '/reason'
            or report['errors'][0]['code'] != 'maxLength_violated'):
        raise ValueError('audit_successor_failure_diagnostic_changed')
    return {'run_id': FAILED_QUALIFICATION, 'request_id': rid,
            'projection_sha256': digest(payload), 'schema_sha256': digest(schema),
            'diagnostic_sha256': digest(recorded[0]), 'terminal': state['stop_reason'],
            'retired_ordinary_slots': 1, 'retired_correction_slots': 1}


def build(ledger, freeze, contexts):
    from ada.state import bound_reference_bridge as old_bridge
    from ada.state import priority_admission as admission
    from ada.state import priority_delivery_budget as policy
    from scripts import priority_interface_preflight as probe
    from ada.adapters.thin_contract import expand
    old = freeze['audit_successor']['old_freeze']
    if digest(old) != OLD_FREEZE:
        raise ValueError('audit_successor_old_freeze_changed')
    preserved = _historical(ledger, contexts)
    # This rechecks original four receipts and the fourth's whole initialization,
    # frozen edit mask, parent, child and successful host validation chain.
    old_bridge.bind(ledger, old, contexts)
    packet = admission.interface_packet(ledger)
    compatible = []
    for item in packet['items']:
        unit = item['unit']; ctx = contexts[unit]; old_case = ctx['case']
        rid = item['request_id']; original = ctx['model'].original_request_reader(rid, old_case.envelope)
        action = Action.parse(json.loads(original['host_interpretation']['raw']))
        new_case = probe.build(unit, audit_policy=SEPARATED)
        if (new_case.source._contents() != old_case.source._contents()
                or new_case.envelope != old_case.envelope):
            raise ValueError('audit_successor_neutral_business_materials_changed')
        old_adapter = probe.configure_adapter(probe._offline_adapter(), unit)
        new_adapter = probe.configure_adapter(probe._offline_adapter(SEPARATED), unit)
        for adapter in (old_adapter, new_adapter):
            adapter.bind_thin_request(rid)
        old_payload = old_adapter.project(copy.deepcopy(old_case.envelope))
        new_payload = new_adapter.project(copy.deepcopy(new_case.envelope))
        old_binding = old_adapter._thin_bindings[rid]; new_binding = new_adapter._thin_bindings[rid]
        # The repaired fourth result is an expanded original child: project its
        # same accepted action into the ordinary interface contract for comparison,
        # while original_request_reader above separately verifies the child wire.
        wire = probe._wire(action, new_binding, audit_policy=SEPARATED)
        new_action = Action.parse(action_json(expand(json.dumps(wire, ensure_ascii=False), new_binding,
            new_case.envelope, request_id=rid, audit_policy=SEPARATED), SEPARATED), audit_policy=SEPARATED)
        if new_action != action or new_case.check(new_action, new_case.envelope)['errors']:
            raise ValueError('audit_successor_new_contract_incompatible')
        old_effect = _business_effect(old_case, action); new_effect = _business_effect(new_case, new_action)
        if old_effect != new_effect:
            raise ValueError('audit_successor_business_or_authority_changed')
        compatible.append({'unit': unit, 'request_id': rid,
            'old_schema_sha256': digest(old_payload['response_format']),
            'new_schema_sha256': digest(new_payload['response_format']),
            'old_binding_sha256': digest(asdict(old_binding)), 'new_binding_sha256': digest(asdict(new_binding)),
            'business_effect_sha256': digest(old_effect), 'action_sha256': digest(vars(action)),
            'historical_version': LEGACY, 'compatibility_version': SEPARATED, 'new_provider_call': False})
    historical_qualification = next(v for v in contexts.values() if v['store'].run_id == FAILED_QUALIFICATION)
    return validate_bridge_shape({'version': VERSION, 'current_workflow_freeze': digest(freeze),
        'old_freeze_sha256': OLD_FREEZE, 'code_sha256': digest(freeze['code']), 'audit_policy': SEPARATED,
        'preserved_manifests': preserved, 'historical_pins_sha256': digest(PINS),
        'interface_packet_sha256': digest(packet), 'compatibility': compatible,
        'failed_qualification': _failed_qualification(ledger, historical_qualification)})


def bind(ledger, freeze, contexts):
    value = build(ledger, freeze, contexts)
    existing = ledger.plan.get('audit_text_successor')
    if existing is not None and existing['bridge'] != value:
        raise ValueError('audit_successor_continuation_changed')
    ledger._audit_successor_bridge = copy.deepcopy(value)
    ledger._audit_successor_contexts = contexts
    verify_bridge(ledger, value)
    return value


def verify_bridge(ledger, bridge):
    validate_bridge_shape(bridge)
    if getattr(ledger, '_audit_successor_bridge', None) != bridge:
        raise ValueError('audit_successor_host_binding_required')
    _historical(ledger, getattr(ledger, '_audit_successor_contexts', {}))
    from ada.state import bound_reference_bridge as old_bridge
    old_bridge.verify_bridge(ledger, ledger.plan['bound_reference_recovery']['bridge'])
    return bridge
