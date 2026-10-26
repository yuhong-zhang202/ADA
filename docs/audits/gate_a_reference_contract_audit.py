"""Offline diagnosis of CURRENT contracts; no proposed contract is implemented.

Only neutral software fixtures are used. No ledger, credentials, evaluator,
historical candidate or provider is read. Rejected cases must remain rejected.
"""
import argparse
import copy
from hashlib import sha256
import json
from pathlib import Path
import socket

from ada.adapters.catalog import canonical, digest
from ada.adapters.contract_repair import prepare_plan, ContractRepairError
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.relation_contract_v2 import schema
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import validate_correction_candidate
from scripts import priority_interface_preflight as probe
from tests.integration.test_priority_interface_preflight import action_for


def cases():
    return {
        'plan': ['valid', 'unknown_source', 'duplicate_source', 'missing_clause_coverage', 'duplicate_operation'],
        'draft': ['valid', 'unknown_requirement', 'out_of_range', 'empty_list', 'scalar_index',
                  'unknown_mapping', 'self_dependency'],
        'critique': ['valid', 'unknown_requirement', 'out_of_range', 'empty_list', 'scalar_index',
                     'missing_target', 'duplicate_finding', 'unknown_source'],
        'repair': ['valid', 'unknown_requirement', 'out_of_range', 'empty_list', 'scalar_index',
                   'unknown_mapping', 'unknown_issue', 'accept_without_change'],
    }


def candidate(family, name):
    unit = 'priority-interface-' + family
    case = probe.build(unit, audit_policy='action-audit-v2')
    state = copy.deepcopy(case.host_state)
    state['manifest']['mapping_policy'] = 'mapping-groups-v1'
    action = copy.deepcopy(vars(action_for(unit)))
    p = action['parameters']
    if family == 'critique':
        p['critique'] = probe._seed_critique()
        finding = p['critique']['findings'][0]
        finding['kind'] = 'missing_relation'
        finding['requirement_targets'] = [{'requirement_id': 'REQ-A', 'field': 'information', 'index': 0}]
    if family == 'plan':
        op = p['plan']['operations'][0]
        if name == 'unknown_source': op['basis']['source_ids'] = ['NO-SOURCE']
        elif name == 'duplicate_source': op['basis']['source_ids'] *= 2
        elif name == 'missing_clause_coverage': op['clause_refs'] = []
        elif name == 'duplicate_operation': p['plan']['operations'].append(copy.deepcopy(op))
    else:
        target = (p['critique']['findings'][0]['requirement_targets'][0] if family == 'critique'
                  else p['mappings'][0]['targets'][0])
        if name == 'unknown_requirement': target['requirement_id'] = 'NO-REQ'
        elif name == 'out_of_range': target['index'] = 19
        elif name == 'empty_list': target.update(field='dependencies', index=0)
        elif name == 'scalar_index': target.update(field='freshness', index=0)
        elif name == 'unknown_mapping': p['mappings'][0]['item_id'] = 'NO-OP'
        elif name == 'self_dependency': p['requirements'][0]['dependencies'] = ['REQ-A']
        elif name == 'missing_target': p['critique']['findings'][0]['requirement_targets'] = []
        elif name == 'duplicate_finding': p['critique']['findings'] *= 2
        elif name == 'unknown_source': p['critique']['findings'][0]['basis']['source_ids'] = ['NO-SOURCE']
        elif name == 'unknown_issue': p['dispositions'][0]['issue_id'] = 'NO-ISSUE'
        elif name == 'accept_without_change': p['dispositions'][0]['decision'] = 'accept'
    return case, state, action


def audit(root):
    def denied(*args, **kwargs):
        raise AssertionError('offline_reference_audit_network_forbidden')
    saved = socket.socket.connect; socket.socket.connect = denied
    try:
        rows = []
        for family, names in cases().items():
            for name in names:
                case, state, action = candidate(family, name)
                untouched = digest([state, action, case.source._contents()])
                adapter = probe._offline_adapter('action-audit-v2')
                adapter.bind_mapping_policy('mapping-groups-v1')
                rid = 'neutral-reference-audit:ada:0'; adapter.bind_thin_request(rid)
                payload = adapter.project(copy.deepcopy(case.envelope))
                binding = adapter._thin_bindings[rid]
                wire = copy.deepcopy(action); bound = json.loads(binding.fields_json)
                for field in bound['action']: wire.pop(field)
                for field in bound['parameters']: wire['parameters'].pop(field)
                def conditional_count(node):
                    if isinstance(node, dict):
                        return sum(k in {'allOf','if','then','not'} for k in node) + sum(conditional_count(v) for v in node.values())
                    return sum(conditional_count(v) for v in node) if isinstance(node, list) else 0
                native_conditionals = conditional_count(schema(case.envelope)['json_schema']['schema'])
                wire_report = diagnose(wire, json.loads(binding.schema_json))
                entered_complete_check = False
                def host(value):
                    nonlocal entered_complete_check
                    raw, _ = interpret(canonical(value).decode(), binding, case.envelope, request_id=rid,
                                       audit_policy='action-audit-v2', mapping_policy='mapping-groups-v1')
                    entered_complete_check = True
                    return validate_correction_candidate(json.loads(raw), state, case.source.specification)
                chain_error = None
                try:
                    result = host(wire)
                    chain_valid = not getattr(result, 'errors', result)
                except Exception as exc:
                    chain_valid = False; chain_error = str(exc)
                complete_reached = entered_complete_check
                full_report = diagnose(wire, json.loads(binding.schema_json), host_validate=host)
                repair = None
                if full_report.errors:
                    try:
                        # Pure plan eligibility; never a real settlement or send.
                        prepare_plan(run_id='software-only', parent_request_id=rid,
                            parent_status='SETTLED', parent_raw=canonical(wire).decode(),
                            snapshot_sha256=digest(case.envelope), report=full_report)
                        repair = 'eligible_in_pure_helper_only'
                    except ContractRepairError as exc:
                        repair = str(exc)
                assert digest([state, action, case.source._contents()]) == untouched
                assert chain_valid is (name == 'valid'), (family, name, chain_error)
                rows.append({'family': family, 'case': name, 'native_conditional_nodes': native_conditionals,
                    'wire_conditional_nodes': conditional_count(json.loads(binding.schema_json)),
                    'wire_schema_error_count': len(wire_report.errors), 'end_to_end_valid': chain_valid,
                    'complete_host_check_reached': complete_reached,
                    'complete_host_valid': chain_valid if complete_reached else None,
                    'complete_host_error': chain_error if complete_reached else None,
                    'thin_expansion_error': chain_error if not complete_reached else None,
                    'public_errors': json.loads(full_report.feedback_json)['errors'],
                    'pure_repair_eligibility': repair, 'source_and_candidate_unchanged': True})
        paths = [*sorted((root / 'src/ada').rglob('*.py')), Path(__file__).resolve(),
                 root / 'scripts/priority_interface_preflight.py',
                 root / 'tests/integration/test_priority_interface_preflight.py']
        return {'version': 'current-reference-contract-audit-v1', 'software_only': True, 'model_api_calls': 0,
            'credentials_read': False, 'ledger_read': False, 'evaluation_or_real_candidate_read': False,
            'product_behavior_changed': False, 'semantic_acceptance': False, 'vectors': rows,
            'external_jsonschema_validator_run': False,
            'all_invalid_vectors_rejected': all(not r['end_to_end_valid'] for r in rows if r['case'] != 'valid'),
            'invalid_rejected_by_complete_check': sum(r['complete_host_valid'] is False for r in rows),
            'invalid_rejected_before_complete_check': sum(not r['complete_host_check_reached'] for r in rows),
            'valid_baseline_count': sum(r['case'] == 'valid' for r in rows),
            'invalid_count': sum(r['case'] != 'valid' for r in rows),
            'global_fallback_count': sum(any(e['code'] == 'unlocatable_host_validation_failure'
                for e in r['public_errors']) for r in rows),
            'source_sha256': {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest() for p in paths},
            'limitation': 'Finite neutral vectors, not exhaustive, no model quality or paid eligibility proof.'}
    finally:
        socket.socket.connect = saved


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--output', type=Path, required=True)
    a = p.parse_args(); root = Path(__file__).resolve().parents[2]
    result = audit(root)
    with a.output.open('x') as stream: json.dump(result, stream, ensure_ascii=False, indent=2); stream.write('\n')
    print(json.dumps({k: result[k] for k in ('valid_baseline_count','invalid_count',
        'all_invalid_vectors_rejected','global_fallback_count','model_api_calls')}))
