"""Predeclared neutral capacity audit. No provider, ledger or evaluation reads.

The unchanged legacy software graph supplies pressure contexts only. New-policy
requests and complete original-wire corrections use the production adapters and
host checks. This is not new-policy graph integration or semantic qualification.
"""
from __future__ import annotations

import argparse
import copy
from functools import lru_cache
from hashlib import sha256
from importlib import metadata
import json
from pathlib import Path
import socket
from unittest.mock import patch

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import (CLAIM_KEY, ContractRepairError, build_repair_payload,
    claim_once, prepare_plan, validate_replacement)
from ada.adapters.relation_representation import (wire_diagnostics, rename_fields, ALIASES, REVERSE, KEY,
    SELECTION_VERSIONS, SOURCE_ROLE_VERSIONS, SELECTION_FIELDS, output_to_wire, output_from_wire)
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import validate_correction_candidate
from ada.domain.readiness import DataRequirement
from scripts import audit_text_capacity_preflight as inherited
from scripts import mapping_representation_capacity_preflight as mapping

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).with_name('gate_a_reference_capacity_manifest.json')
DECLARED_SHA256 = '63ec96a143a4e2f97f2817dd27a1e4e7f121317ed4300922bd7983228c418dc4'
POLICY = 'requirement-anchors-v1'
_OLD_MEASURE = inherited.measure


def read_manifest(path=MANIFEST):
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != DECLARED_SHA256:
        raise ValueError('predeclared_capacity_manifest_changed')
    return json.loads(raw)


def adapter(cap, knowledge=None):
    model = ReadinessModel(inherited.offline_config(cap), None)
    model.interface_version = 'thin-contract-v1'
    model.bind_audit_policy('action-audit-v2')
    model.bind_mapping_policy('mapping-groups-v1')
    model.bind_reference_policy(POLICY)
    if knowledge is not None:
        model.bind_knowledge(knowledge)
    return model


def content_targets(requirement, count):
    values = []
    # Retain the inherited first mapping target before adding distinct positions.
    fields = ['information'] + [f for f in mapping.TARGET['properties']['field']['enum'] if f != 'information']
    for field in fields:
        value = requirement[field]
        for index in range(len(value)) if isinstance(value, list) else (None,):
            values.append({'requirement_id': requirement['id'], 'field': field, 'index': index})
    if len(values) < count:
        raise ValueError('predeclared_content_targets_unavailable')
    return values[:count]


def anchored_critique(critique, requirements, profile):
    result = copy.deepcopy(critique)
    if len(requirements) < profile['anchors_per_finding']:
        raise ValueError('predeclared_anchor_targets_unavailable')
    for i, finding in enumerate(result['findings']):
        requirement = requirements[i % len(requirements)]
        finding['requirement_anchors'] = [requirements[(i + j) % len(requirements)]['id']
            for j in range(profile['anchors_per_finding'])]
        finding['requirement_targets'] = content_targets(requirement, profile['content_targets_per_finding'])
        finding['kind'] = ('unsupported_condition' if profile['id'] == 'eight_content_targets' else 'missing_relation')
    return result


def envelope_for_policy(envelope, profile):
    result = copy.deepcopy(envelope)
    state = result['state']
    state['reference_policy'] = POLICY
    if 'relation_critique' in state:
        state['relation_critique'] = anchored_critique(state['relation_critique'], state['requirements'], profile)
        state['critique_sha256'] = digest(state['relation_critique'])
    return result


def action_for_policy(action, envelope, profile):
    value = copy.deepcopy(action)
    if value['tool'] == 'critique_relations':
        value['parameters']['critique'] = anchored_critique(value['parameters']['critique'], envelope['state']['requirements'], profile)
    if value['tool'] == 'repair_relations':
        value['parameters']['critique_sha256'] = envelope['state']['critique_sha256']
    return value


def host_for_policy(state, profile, specification):
    result = copy.deepcopy(state)
    result['manifest'].update(reference_policy=POLICY, mapping_policy='mapping-groups-v1')
    if 'relation_critique' in result:
        result['relation_critique'] = anchored_critique(result['relation_critique'], result['requirements'], profile)
        from ada.domain.relation_contract_v2 import validate_critique
        result['relation_critique_receipt'] = validate_critique(result['relation_critique'],
            result['requirements'], specification, reference_policy=POLICY)
    return result


@lru_cache(maxsize=128)
def _standard_validator(schema_json):
    from jsonschema import Draft202012Validator
    schema = json.loads(schema_json)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def schema_result(schema, instance=None):
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        return {'status': 'NOT_RUN_DEPENDENCY_UNAVAILABLE', 'version': None, 'valid': None}
    version = metadata.version('jsonschema')
    try:
        # Only an identical canonical schema reuses its already checked validator;
        # every instance still undergoes the complete standard validation.
        validator = _standard_validator(canonical(schema).decode())
        errors = list(validator.iter_errors(instance)) if instance is not None else []
        return {'status': 'RAN', 'version': version, 'valid': not errors,
                'error_paths': [list(error.absolute_path) for error in errors]}
    except Exception as error:
        return {'status': 'RAN', 'version': version, 'valid': False, 'error_type': type(error).__name__}


def measure(envelope, knowledge, name, cap, *, profile):
    envelope = envelope_for_policy(envelope, profile)
    result, model, payload, binding = _OLD_MEASURE(envelope, knowledge, name, cap)
    result.update(reference_policy=POLICY, anchor_profile=profile['id'],
                  wire_schema=schema_result(json.loads(binding.schema_json)),
                  complete_envelope_retained=True)
    return result, model, payload, binding


def correction_rows(envelope, knowledge, name, cap, action, host_state, *, profile, target_count=1, correction_cap=190000, missing_plan_links=False):
    envelope = envelope_for_policy(envelope, profile)
    host_state = host_for_policy(host_state, profile, envelope['specification'])
    action = action_for_policy(action, envelope, profile)
    action = mapping.interleaved_action(action, envelope, target_count)
    _, _, parent, binding = measure(envelope, knowledge, name, cap, profile=profile)
    valid = inherited.wire_action(action, binding)
    representation = KEY in json.loads(binding.fields_json)
    selections = envelope['state'].get(KEY) in SELECTION_VERSIONS
    if representation:
        from ada.adapters import incremental_drafts as drafts
        if envelope['state'].get(KEY) == drafts.VERSION and envelope['state']['phase'] == 'relation_draft':
            # The neutral pressure fixture historically named rows itself. Bind its reference choices
            # to the host-issued IDs, just as a sender reads the new request's ordered slots.
            rows = valid['parameters']['requirements']
            names = dict(zip((r['id'] for r in rows), drafts.slots(envelope['state'])))
            for row in rows:
                row['id'] = names[row['id']]
                row['dependencies'] = [names.get(dep, dep) for dep in row['dependencies']]
            for mapping_row in valid['parameters']['mappings']:
                for target in mapping_row['targets']:
                    target['requirement_id'] = names.get(target['requirement_id'], target['requirement_id'])
        valid = output_to_wire(valid, envelope)
    schema, rid = json.loads(binding.schema_json), binding.request_id

    def full_validate(wire):
        raw, receipt = interpret(canonical(wire).decode(), binding, envelope, request_id=rid,
            audit_policy='action-audit-v2', mapping_policy='mapping-groups-v1', reference_policy=POLICY)
        result = validate_correction_candidate(json.loads(raw), host_state, envelope['specification'])
        return wire_diagnostics(result, receipt, binding, wire, envelope=envelope)

    diagnostic_policy = { 'representation': json.loads(binding.fields_json)[KEY]['version'] } if representation else {}
    base = diagnose(valid, schema, host_validate=full_validate, reference_policy=POLICY, **diagnostic_policy)
    standard = schema_result(schema, valid)
    if base.errors or base.skipped_checks or standard['valid'] is False:
        return [{'case': name, 'anchor_profile': profile['id'], 'status': 'INVALID_PREDECLARED_BASELINE',
            'admitted': False, 'host_feedback': json.loads(base.feedback_json), 'wire_schema': standard,
            'api_calls': 0, 'baseline_failure_not_reduced': True}]
    rows = []
    for variant, reason in inherited.REASONS.items():
        corrected = copy.deepcopy(valid)
        corrected['reason'] = reason
        if missing_plan_links and action['tool'] == 'plan_relations':
            candidate = copy.deepcopy(corrected)
            applicable = {source for source, row in zip(envelope['state']['normal_source_ids'],
                candidate['parameters']['obligations'], strict=True) if row['applicability']=='applies'}
            for op in candidate['parameters']['plan']['operations']:
                for source in applicable.intersection(op['basis']['sources']):
                    op['basis']['sources'][source] = 0
            path = ('parameters', 'obligations')
        elif selections:
            decoded = output_from_wire(corrected, envelope)
            invalid, path = mapping.invalid_candidate(decoded, action['tool'])
            if len(path) >= 2 and path[-2] in SELECTION_FIELDS:
                # Keep the same invalid ID, selection count and all business text.
                # Only its representation changes from array member to object key.
                prior, bad = decoded, invalid
                for key in path:
                    prior, bad = prior[key], bad[key]
                candidate = copy.deepcopy(corrected)
                path = tuple(ALIASES.get(p, p) for p in path[:-1])
                parent_set = candidate
                for key in path:
                    parent_set = parent_set[key]
                parent_set[bad] = parent_set.pop(prior)
                path += (bad,)
            else:
                candidate = output_to_wire(invalid, envelope)
                path = tuple(ALIASES.get(p, p) for p in path)
        else:
            candidate, path = mapping.invalid_candidate(rename_fields(corrected, REVERSE) if representation else corrected, action['tool'])
        if representation and not selections:
            candidate = rename_fields(candidate)
            path = tuple(ALIASES.get(p, p) for p in path)
        raw = canonical(candidate).decode()
        report = diagnose(candidate, schema, host_validate=full_validate, reference_policy=POLICY, **diagnostic_policy)
        row = {'case': name, 'anchor_profile': profile['id'], 'variant': variant,
            'reference_policy': POLICY, 'input_measured_from_original_wire': True,
            'reason_characters': len(reason), 'raw_characters': len(raw), 'raw_utf8_bytes': len(raw.encode()),
            'raw_mapping_rows': len(candidate['parameters'].get('mappings', [])),
            'invalid_reference_path': list(path), 'diagnostic_paths': [list(e.path) for e in report.errors],
            'diagnostic_error_codes': [e.code for e in report.errors], 'feedback_bytes': len(report.feedback_json.encode()),
            'parent_payload_sha256': digest(parent), 'candidate_sha256': digest(candidate),
            'whole_candidate_retained': True, 'whole_parent_payload_retained': True,
            'wire_schema': schema_result(schema, corrected), 'api_calls': 0}
        try:
            plan = prepare_plan(run_id='offline-reference-capacity', parent_request_id=rid,
                parent_status='SETTLED', parent_raw=raw, snapshot_sha256=digest(envelope), report=report,
                allow_reference_keys=selections, allow_source_roles=envelope['state'].get(KEY) in SOURCE_ROLE_VERSIONS)
        except ContractRepairError as error:
            expected_stop = (action['tool'] == 'critique_relations'
                and profile['id'] in {'one_anchor_one_target', 'eight_anchors'}
                and str(error) == 'nonrepairable_contract_error'
                and [e.code for e in report.errors] == ['ambiguous_schema_branch'])
            row.update(status='REPAIR_NOT_ELIGIBLE', error=str(error), admitted=False,
                expected_contract_stop=expected_stop, correction_capacity_measured=False,
                capacity_requirement='not_applicable_after_required_terminal_stop' if expected_stop else 'unresolved_required_case')
            rows.append(row)
            continue
        payload = build_repair_payload(parent, plan)
        assert payload['messages'][:-1] == parent['messages']
        assert json.loads(payload['messages'][-1]['content'])['original_candidate'] == candidate
        model = adapter(cap, knowledge)
        accounted = object.__new__(StageAccountedModel)
        accounted.model = model
        rebuilt, child = accounted._repair_binding(parent, binding, envelope, plan, rid + ':contract:1')
        assert canonical(rebuilt) == canonical(payload)
        model.config = correction_configuration(correction_cap)
        model.bind_thin_request(child.request_id)
        with patch.object(model, '_thin_projection', lambda e, r: (copy.deepcopy(payload), child)):
            try:
                assert canonical(model.project(envelope)) == canonical(payload)
                error = None
            except ModelCallError as exc:
                error = exc.category
        sizes = inherited.sizes(payload)
        margin = sizes['wire_bytes'] * 10 <= 262144 * 9 and sizes['conservative_input_tokens'] * 10 <= correction_cap * 9
        checked = diagnose(corrected, schema, host_validate=full_validate, reference_policy=POLICY, **diagnostic_policy)
        valid_corrected = not checked.errors and not checked.skipped_checks
        if selections:
            validate_replacement(plan, canonical(corrected).decode(), claim=claim_once({}, plan)[CLAIM_KEY],
                current_snapshot_sha256=digest(envelope), full_validate=lambda value: diagnose(value, schema,
                    host_validate=full_validate, reference_policy=POLICY, **diagnostic_policy))
        row.update(status='COMPLETE_ORIGINAL_WIRE_CORRECTION_MEASURED', **sizes,
            input_cap=correction_cap, wire_cap=262144, ten_percent_margin=margin, runtime_error=error,
            corrected_full_host_valid=valid_corrected, contract_repair_plan_sha256=plan.plan_sha256,
            response_character_limit_passed=len(raw) <= 65536,
            admitted=margin and error is None and len(raw) <= 65536 and valid_corrected and row['wire_schema']['valid'] is not False)
        rows.append(row)
    return rows


def extreme_requirements(requirements, mode):
    result = []
    fields = ['entities', 'information', 'relationships', 'source_conditions', 'dependencies', 'acceptance']
    for i, original in enumerate(requirements):
        value = {k: copy.deepcopy(v) for k, v in original.items() if k != 'version'}
        def text(label, length):
            seed = f'{i}:{label}:中性容量文本并非业务答案。'
            return (seed * (length // len(seed) + 1))[:length]
        for field in ('capability', 'description', 'freshness', 'alternative'):
            value[field] = text(field, 800)
        for j, field in enumerate(fields):
            count = 20 if mode == 'maximum_text_frozen_domains' else ((i + j) % 21 if field in {'relationships', 'dependencies'} else 1 + (i + j) % 20)
            value[field] = ([requirements[(i + k + 1) % len(requirements)]['id'] for k in range(count)]
                if field == 'dependencies' else [text(f'{field}:{k}', 300) for k in range(count)])
        result.append(DataRequirement.parse(value, {f'S{k}' for k in range(1, 9)}).record())
    return result


def implementation_hashes():
    paths = {*ROOT.joinpath('src/ada').rglob('*.py'), Path(__file__), MANIFEST,
        ROOT/'scripts/audit_text_capacity_preflight.py', ROOT/'scripts/mapping_representation_capacity_preflight.py',
        ROOT/'scripts/relation_reasoning_preflight.py', ROOT/'scripts/rag_pilot_preflight.py',
        ROOT/'scripts/build_requirement_knowledge.py', ROOT/'docs/audits/gate_a_priority_capacity_audit.py',
        ROOT/'testbed/manufacturing/prepare.py'}
    return {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def correction_configuration(cap):
    if cap == 190000:
        return inherited.offline_config(cap)
    from ada.adapters.cloud import CloudConfig
    from ada.state import priority_delivery_runtime as runtime
    value = runtime.expected_config(cap)
    value['credential_ref'] = inherited.FAKE_REF
    value['provider_parameters'] = tuple(tuple(v) for v in value['provider_parameters'])
    return CloudConfig(**value)


def selected_correction_cap(reference_successor):
    if not reference_successor:
        return 190000
    from ada.cli_gate_a_priority import reference_approval
    from ada.state import priority_delivery_budget as budget
    reference_approval(ROOT)
    return budget.correction_cap({'reference_successor': budget.REFERENCE_SUCCESSOR})


def run_report(*, reference_successor=False, normal_freeze=None):
    manifest = read_manifest()
    correction_cap = selected_correction_cap(reference_successor)
    reports, extremes = [], []
    original_plan = inherited.neutral.fixture_plan
    import testbed.manufacturing.prepare as generator
    original_save = generator.save

    def normal_save(path, value):
        # Original generator also emits separate evaluation fixtures. Those are
        # irrelevant here: do not persist, inspect, hash or read them.
        if 'evaluation' in Path(path).parts:
            return
        return original_save(path, value)

    with patch.object(generator, 'save', normal_save):
        for family in manifest['inherited_geometry']['plan_families']:
            for profile in manifest['mandatory_routes']['anchor_profiles']:
                extra_ordinary = []
                def selected_measure(envelope, knowledge, name, cap):
                    if name == 'eight_clauses_40:22_queries_complete_route':
                        # Refinement retains these neutral definitions. Build the
                        # next explicit align-proposal envelope too: its allowed
                        # tools differ from the preceding refinement request.
                        aligned = copy.deepcopy(envelope)
                        aligned['state']['requirements_review_required'] = False
                        aligned['state']['calls_remaining'] -= 1
                        row, _, _, _ = measure(aligned, knowledge, name + ':align_after_refinement', cap, profile=profile)
                        row.update(scenario='reachable_suffix', ordinary_schedule_positions=[35],
                            detached_unchanged_refinement_state=True, query_observations=22,
                            full_route_can_still_fit_call_cap=True)
                        extra_ordinary.append(row)
                    return measure(envelope, knowledge, name, cap, profile=profile)
                def selected_corrections(envelope, knowledge, name, cap, action, host_state):
                    return correction_rows(envelope, knowledge, name, cap, action, host_state,
                        profile=profile, target_count=family['mapping_targets_per_item'], correction_cap=correction_cap)
                with patch.object(inherited, 'adapter', adapter), patch.object(inherited, 'measure', selected_measure), \
                     patch.object(inherited, 'correction_rows', selected_corrections), \
                     patch.object(inherited.neutral, 'fixture_plan', lambda spec, *a, **k: original_plan(spec, family['operations'], family['relations'])):
                    report = inherited.pressure_report(normal_freeze)
                report['ordinary'].extend(extra_ordinary)
                report['all_ordinary_fit'] = all(row['admitted'] for row in report['ordinary'])
                report['all_reachable_payloads_fit'] = all(row['admitted'] for key in ('ordinary', 'corrections')
                    for row in report[key] if row['scenario'].startswith('reachable'))
                report.update(plan_family=family['id'], anchor_profile=profile['id'])
                reports.append(report)
                print(json.dumps({'measured_family': family['id'], 'anchor_profile': profile['id']}), flush=True)
    # Extreme envelopes contain full method/rules context, but their temporary
    # knowledge handles have expired. Rebuild them during a fresh pressure call.
    largest = manifest['mandatory_routes']['anchor_profiles'][1]
    def extreme_measure(envelope, knowledge, name, cap):
        if name.startswith('eight_clauses_40:') and envelope['state'].get('phase') in {'relation_critique', 'relation_repair'}:
            for shape in manifest['syntax_extremes']:
                changed = copy.deepcopy(envelope)
                changed['state']['requirements'] = extreme_requirements(changed['state']['requirements'], shape['id'])
                changed['state']['requirements_sha256'] = digest(changed['state']['requirements'])
                row, _, _, _ = measure(changed, knowledge, shape['id'] + ':' + changed['state']['phase'], cap, profile=largest)
                row.update(scenario='syntax_extreme', capacity_covered=row['admitted'],
                    capacity_status='COVERED' if row['admitted'] else 'CAPACITY_NOT_COVERED_NO_GO',
                    complete_route_evidence=False)
                extremes.append(row)
        return measure(envelope, knowledge, name, cap, profile=largest)
    # Only ordinary payloads are needed for syntax extrema; inherited correction
    # scenarios were already exercised unchanged above.
    with patch.object(generator, 'save', normal_save), patch.object(inherited, 'adapter', adapter), \
         patch.object(inherited, 'measure', extreme_measure), patch.object(inherited, 'correction_rows', lambda *a, **k: []), \
         patch.object(inherited.neutral, 'fixture_plan', lambda spec, *a, **k: original_plan(spec, 32, 64)):
        inherited.pressure_report(normal_freeze)
    rows = [row for report in reports for key in ('ordinary', 'corrections') for row in report[key]]
    mandatory = [row for row in rows if row['scenario'].startswith('reachable')]
    stops = [row for row in mandatory if row.get('expected_contract_stop')]
    required_payloads = [row for row in mandatory if not row.get('expected_contract_stop')]
    schema_complete = all(row.get('wire_schema', {}).get('status') == 'RAN' and row['wire_schema']['valid'] for row in mandatory)
    passed = bool(required_payloads) and all(row['admitted'] for row in required_payloads) and schema_complete
    return {'version': 'gate-a-reference-capacity-v1', 'predeclared_manifest_sha256': DECLARED_SHA256,
        'reference_policy': POLICY, 'effective_correction_input_cap': correction_cap,
        'approved_reference_successor': reference_successor, 'reports': reports, 'syntax_extremes': extremes,
        'mandatory_route_capacity_status': 'GO_OFFLINE_CAPACITY_ONLY' if passed else 'NO_GO',
        'mandatory_route_payloads_fit': all(row['admitted'] for row in required_payloads),
        'required_measured_or_blocked_payload_count': len(required_payloads),
        'unmeasured_expected_terminal_correction_count': len(stops),
        'terminal_stops_counted_as_capacity_success': False,
        'standard_wire_schema_validation_complete': schema_complete,
        'all_syntax_extremes_covered': all(row['admitted'] for row in extremes),
        'new_policy_graph_integration_tested': False, 'semantic_acceptance': False, 'paid_authorized': False,
        'model_api_calls': 0, 'credentials_read': False, 'original_ledger_read': False,
        'raw_candidate_or_evaluation_read': False, 'normal_frozen_material_overlay_tested': normal_freeze is not None,
        'limitations': manifest['validation_boundaries']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference-successor', action='store_true')
    parser.add_argument('--normal-freeze', type=Path)
    args = parser.parse_args()
    read_manifest()
    before = implementation_hashes()
    with patch.object(socket.socket, 'connect', inherited.never_connect), patch.object(socket, 'create_connection', inherited.never_connect):
        result = run_report(reference_successor=args.reference_successor, normal_freeze=args.normal_freeze)
    after = implementation_hashes()
    result.update(implementation_sha256_at_start=before, implementation_sha256=after,
                  implementation_unchanged_during_measurement=before == after)
    if before != after:
        result['mandatory_route_capacity_status'] = 'NO_GO_IMPLEMENTATION_CHANGED'
    with args.output.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({k: result[k] for k in ('mandatory_route_capacity_status', 'mandatory_route_payloads_fit',
        'standard_wire_schema_validation_complete', 'all_syntax_extremes_covered', 'model_api_calls')}))
    return 0 if result['mandatory_route_capacity_status'] == 'GO_OFFLINE_CAPACITY_ONLY' else 2


if __name__ == '__main__':
    raise SystemExit(main())
