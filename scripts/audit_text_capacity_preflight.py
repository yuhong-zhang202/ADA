"""Offline v2 audit-text capacity evidence, never model or semantic qualification.

Uses generated, explicitly neutral pressure candidates and actual production
serializers. No historical .local records, original ledger, rubric, credential
or network transport is read. Retains complete parent/context/candidate/feedback
for every measured correction; oversized branches remain visible stops.
"""
import argparse
import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import socket
import tempfile
from unittest.mock import patch
from types import SimpleNamespace

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import prepare_plan, build_repair_payload, ContractRepairError
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.relation_reasoning import unpack_repeated_text
from ada.adapters.thin_contract import expand
from ada.agent.readiness import context, validate_correction_candidate
from ada.domain.action_audit import SEPARATED
from ada.state.priority_delivery_budget import SCHEDULES, QUALIFICATION, FULL
from ada.state.relation_budget import configuration
from scripts import relation_reasoning_preflight as neutral
from docs.audits.gate_a_priority_capacity_audit import observations, owner_contexts

FAKE_REF = 'env:ADA_AUDIT_CAPACITY_NO_CREDENTIAL'
REASONS = {
    'english_2048': ('Neutral audit explanation; no business claim. ' * 100)[:2048],
    'chinese_2048': ('这是中性容量夹具的审计说明，不构成业务结论。' * 120)[:2048],
    'english_8192': ('Neutral audit explanation; no business claim. ' * 250)[:8192],
    'chinese_8192': ('这是中性容量夹具的审计说明，不构成业务结论。' * 500)[:8192],
}


def offline_config(cap):
    return replace(configuration(cap), credential_ref=FAKE_REF)


def never_connect(*args, **kwargs):
    raise AssertionError('audit_capacity_network_forbidden')


def adapter(cap, knowledge=None):
    model = ReadinessModel(offline_config(cap), None)
    model.interface_version = 'thin-contract-v1'
    model.bind_audit_policy(SEPARATED)
    if knowledge is not None:
        model.bind_knowledge(knowledge)
    return model


def sizes(payload):
    return {'wire_bytes': len(json.dumps(payload, separators=(',', ':')).encode()),
            'conservative_input_tokens': len(canonical(payload)) + 512,
            'payload_sha256': digest(payload)}


def measure(envelope, knowledge, name, cap):
    """Measure the same complete payload project() will admit or reject."""
    model = adapter(cap, knowledge)
    request_id = 'audit-capacity:' + name
    model.bind_thin_request(request_id)
    payload, binding = model._thin_projection(envelope, request_id)
    row = {'case': name, 'role': envelope['role'], 'phase': envelope['state'].get('phase'),
           'input_cap': cap, 'wire_cap': model.config.max_input_bytes,
           'envelope_sha256': digest(envelope), **sizes(payload)}
    try:
        actual = model.project(envelope)
        assert canonical(actual) == canonical(payload)
        error = None
    except ModelCallError as exc:
        error = exc.category
    margin = row['wire_bytes'] * 10 <= row['wire_cap'] * 9 and row['conservative_input_tokens'] * 10 <= cap * 9
    row.update(ten_percent_margin=margin, runtime_error=error, admitted=margin and error is None,
               additional_context_removed=False, api_calls=0)
    return row, model, payload, binding


def wire_action(action, binding):
    value = copy.deepcopy(action)
    bound = json.loads(binding.fields_json)
    for key, expected in bound['action'].items():
        assert value.pop(key) == expected
    for key, expected in bound['parameters'].items():
        assert value['parameters'].pop(key) == expected
    return value


def relation_host_state(envelope):
    """Detached control fixture only; no evaluation/business answers are added."""
    e = envelope['state']
    state = copy.deepcopy(e)
    state.update(tool_calls=0, model_calls=0, evidence=[],
                 manifest={'relation_reasoning': 'relation-reasoning-v2', 'audit_policy': SEPARATED,
                           'validation_scope': e['validation_scope'], 'plan': {'max_proposals_per_run': 37}})
    if e['phase'] == 'relation_draft':
        ids = [c['id'] for c in envelope['specification']['clauses']]
        state['drafted_clause_ids'] = ids[:ids.index(e['current_clause']['id'])]
    return state


def invalid_reference(value):
    """Corrupt one neutral reference, never suggest a correct business choice."""
    candidate = copy.deepcopy(value)
    def visit(node, path=()):
        if isinstance(node, dict):
            for key in ('source_ids', 'clause_refs', 'item_id', 'requirement_id', 'evidence_ids'):
                val = node.get(key)
                if isinstance(val, list) and val:
                    node[key][0] = 'INVALID-CAPACITY-REFERENCE'
                    return path + (key, 0)
                if key in {'item_id', 'requirement_id'} and isinstance(val, str):
                    node[key] = 'INVALID-CAPACITY-REFERENCE'
                    return path + (key,)
            for key, child in node.items():
                found = visit(child, path + (key,))
                if found is not None:
                    return found
        elif isinstance(node, list):
            for index, child in enumerate(node):
                found = visit(child, path + (index,))
                if found is not None:
                    return found
        return None
    path = visit(candidate)
    if path is None:
        raise ValueError('capacity_fixture_has_no_reference')
    return candidate, path


def correction_rows(envelope, knowledge, name, cap, action, host_state):
    """Actual diagnostics, bounded repair planner and whole-wire capacity check."""
    _, model, parent, binding = measure(envelope, knowledge, name, cap)
    valid = wire_action(action, binding)
    schema = json.loads(binding.schema_json)
    request_id = binding.request_id
    def full_validate(wire):
        expanded = json.loads(expand(canonical(wire).decode(), binding, envelope,
                                     request_id=request_id, audit_policy=SEPARATED))
        return validate_correction_candidate(expanded, host_state, envelope['specification'])
    base = diagnose(valid, schema, host_validate=full_validate)
    if base.errors or base.skipped_checks:
        raise ValueError(('capacity_fixture_not_host_valid', name, base.feedback_json))
    rows = []
    for variant, reason in REASONS.items():
        # Each labelled pressure variant is an independent offline branch,
        # never a second child or a replacement binding in one live run.
        model = adapter(cap, knowledge)
        model.bind_thin_request(request_id)
        value = copy.deepcopy(valid)
        value['reason'] = reason
        candidate, path = invalid_reference(value)
        raw = canonical(candidate).decode()
        report = diagnose(candidate, schema, host_validate=full_validate)
        row = {'case': name, 'variant': variant, 'reason_characters': len(reason),
               'reason_utf8_bytes': len(reason.encode()), 'raw_characters': len(raw),
               'raw_utf8_bytes': len(raw.encode()), 'invalid_reference_path': list(path),
               'parent_payload_sha256': digest(parent), 'candidate_sha256': digest(candidate),
               'diagnostic_error_codes': [e.code for e in report.errors],
               'feedback_bytes': len(report.feedback_json.encode()), 'api_calls': 0,
               'whole_candidate_retained': True, 'whole_parent_payload_retained': True}
        try:
            plan = prepare_plan(run_id='offline-audit-capacity', parent_request_id=request_id,
                parent_status='SETTLED', parent_raw=raw, snapshot_sha256=digest(envelope), report=report)
        except ContractRepairError as exc:
            row.update(status='REPAIR_NOT_ELIGIBLE', error=str(exc), admitted=False)
            rows.append(row)
            continue
        payload = build_repair_payload(parent, plan)
        assert payload['messages'][:-1] == parent['messages']
        added = json.loads(payload['messages'][-1]['content'])
        assert added['original_candidate'] == candidate
        # Exercise the actual model._repair_binding and project capacity paths.
        from ada.adapters.readiness_model import StageAccountedModel
        accounted = object.__new__(StageAccountedModel)
        accounted.model = model
        rebuilt, child_binding = accounted._repair_binding(parent, binding, envelope, plan, request_id + ':contract:1')
        assert canonical(rebuilt) == canonical(payload)
        model.config = offline_config(190000)
        model.bind_thin_request(child_binding.request_id)
        with patch.object(model, '_thin_projection', lambda e, rid: (copy.deepcopy(payload), child_binding)):
            try:
                measured = model.project(envelope)
                assert canonical(measured) == canonical(payload)
                error = None
            except ModelCallError as exc:
                error = exc.category
        measured = sizes(payload)
        margin = measured['wire_bytes'] * 10 <= 262144 * 9 and measured['conservative_input_tokens'] * 10 <= 190000 * 9
        # Long audit prose is kept exactly; it does not suppress a reference error.
        corrected = copy.deepcopy(valid)
        corrected['reason'] = reason
        corrected_report = diagnose(corrected, schema, host_validate=full_validate)
        assert not corrected_report.errors and not corrected_report.skipped_checks
        row.update(status='COMPLETE_CORRECTION_MEASURED', **measured, input_cap=190000,
                   wire_cap=262144, ten_percent_margin=margin, runtime_error=error,
                   admitted=margin and error is None and len(raw) <= 65536,
                   corrected_full_host_valid=True, contract_repair_plan_sha256=plan.plan_sha256)
        rows.append(row)
    return rows


def normal_materials(freeze_path, full):
    """Only the explicit normal-input branches; never load freeze scoring/ledger."""
    from ada.cli_gate_a_priority import materials
    freeze = json.loads(Path(freeze_path).read_bytes())
    source, knowledge, _ = materials(freeze, FULL if full else QUALIFICATION)
    expected = freeze['source_version'] if full else freeze['qualification']['source_version']
    if source.version != expected:
        raise ValueError('capacity_normal_source_changed')
    knowledge_record=freeze['knowledge'] if full else freeze['qualification']['knowledge']
    input_hashes={'freeze':hashlib.sha256(Path(freeze_path).read_bytes()).hexdigest(),
        **{'environment/'+name:expected for name,expected in source.original.manifest['files'].items()},
        'environment/manifest.json':hashlib.sha256((source.original.root/'manifest.json').read_bytes()).hexdigest(),
        **{'knowledge/'+name:knowledge_record[name+'_sha256'] for name in ('corpus','grants')}}
    if not full:
        input_hashes['qualification/case.json']=hashlib.sha256(Path(freeze['qualification']['case_path']).read_bytes()).hexdigest()
    return source, knowledge, {'freeze_sha256':digest(freeze),
        'source_version':source.version, 'base_source_version':source.original.version,
        'specification_sha256':digest(source.specification), 'rules_sha256':digest(source.rules),
        'knowledge_identity':knowledge.identity, 'rubric_or_candidate_loaded':False,
        'normal_input_file_sha256':input_hashes}


def normal_probe(root, source, knowledge):
    """Generate the same neutral pressure graph using the actual normal inputs.

    References are generated from actual clause IDs, so no candidate or authority
    selection is repaired after projection. All outputs remain software fixtures.
    """
    method=knowledge._doc('analysis-method','cloud')
    manifest={'requirement_analysis':True,'requirement_traceability':True,'clause_drafting':True,
        'clause_requirement_review':True,'analysis_reference_mode':'field_pointer_v2',
        'condition_review_mode':'counterexample_host_disposition_v2',
        'relation_reasoning':'relation-reasoning-v2',
        'reference_delivery':{'version':'reference-delivery-v1','arm':'B',
            'document_id':method['id'],'document_sha256':digest(method)},
        'knowledge':{'session':knowledge.identity,'max_calls':3},
        'validation_scope':{'deep_clause_ids':['S1','S2']},
        'plan':{'max_proposals_per_run':len(source.specification['clauses'])+3}}
    fixture=neutral.FixtureModel(source.specification,
        neutral.requirements(source.specification,40,300),knowledge,
        pressure=True,approved_capacity=True,contract_version='relation-reasoning-v2')
    store=neutral.ReadinessStore(root/'runs')
    try:
        neutral.run(source,fixture,neutral.ReadinessTools(source,None,knowledge=knowledge),
                    store,manifest,offline_owner=True)
        state=store.load()
        return {'mechanism_complete':state.get('phase')=='relation_complete'},state,fixture
    finally:
        store.close()


def pressure_report(normal_freeze=None):
    ordinary, corrections, cases = [], [], []
    with patch.object(socket.socket, 'connect', never_connect), patch.object(socket, 'create_connection', never_connect), \
         patch.object(neutral, 'configuration', lambda: offline_config(20000)), \
         patch('ada.state.relation_budget.configuration', offline_config), \
         tempfile.TemporaryDirectory(prefix='ada-audit-capacity-') as directory:
        for label, full in (('two_clauses_40', False), ('eight_clauses_40', True)):
            root = Path(directory) / label
            root.mkdir()
            if normal_freeze is None:
                report, final_state, fixture = neutral.probe(root, full=full, count=40, pressure=True,
                    approved_capacity=True, contract_version='relation-reasoning-v2')
                normal_record=None
            else:
                source, normal_knowledge, normal_record=normal_materials(normal_freeze,full)
                report,final_state,fixture=normal_probe(root,source,normal_knowledge)
            caps = SCHEDULES[FULL if full else QUALIFICATION]
            prefix_caps = caps[:11] if full else caps
            cases.append({'case': label, 'neutral_graph_complete': report['mechanism_complete'],
                          'fixture_requirements': 40, 'candidate_semantics': 'NOT_TESTED',
                          'prefix_steps': len(fixture.payloads), 'expected_steps': len(prefix_caps),
                          'normal_input_overlay':normal_record})
            assert report['mechanism_complete'] and len(fixture.payloads) == len(prefix_caps)
            knowledge = fixture.model.knowledge
            for i, old_payload in enumerate(fixture.payloads):
                content = json.loads(old_payload['messages'][1]['content'])
                envelope = unpack_repeated_text(content) if 'text_dictionary' in content else content['context']
                name = label + ':' + str(i)
                row, _, _, _ = measure(envelope, knowledge, name, prefix_caps[i])
                row['ordinary_schedule_positions'] = [i]
                row['scenario'] = 'reachable_prefix'
                ordinary.append(row)
                fixture.envelope = envelope
                action = json.loads(fixture.post(offline_config(prefix_caps[i]), old_payload)['choices'][0]['message']['content'])
                for item in correction_rows(envelope, knowledge, name, prefix_caps[i], action,
                                            relation_host_state(envelope)):
                    item['scenario'] = 'reachable_prefix'
                    corrections.append(item)
            if not full:
                continue
            if normal_freeze is None:
                source = neutral.FullSource(CatalogSource(root / 'environment'))
                source.rules, source.catalog, source.conditions = source.original.rules, source.original.catalog, source.original.conditions
            state = copy.deepcopy(final_state)
            state['manifest'].update(gate_a_delivery='gate-a-delivery-v1', recovery_review='requirement-recovery-v1', audit_policy=SEPARATED)
            state['manifest']['plan'].update(max_proposals_per_run=37, max_owner_calls_per_run=4)
            # Detached post-review control fixture for pure full host checks;
            # not a persisted review, admission record or authority to execute.
            state['delivery_review'] = {'software_fixture':'capacity-only-not-business-acceptance'}
            state.update(phase='discovery', discovered=False, done=False, model_calls=11, tool_calls=11)
            prefix_evidence = copy.deepcopy(state['evidence'])
            discovery = {'id':'capacity-discovery', 'tool':'discover_sources',
                         'observation':source.discover() if normal_freeze else source.original.discover()}
            queries = observations(SimpleNamespace(original=source) if normal_freeze else source)
            scenarios = (
                ('initial_discovery',0,'reachable_suffix'),
                ('22_queries_complete_route',22,'reachable_suffix'),
                ('24_queries_no_owner_slots_left',24,'budget_legal_incomplete_suffix'),
                ('27_queries_extra_stress',27,'unreachable_extra_stress'),
                ('27_queries_rejected_refinement_extra_stress',27,'unreachable_extra_stress'))
            for stage, query_count, scenario in scenarios:
                state.pop('rejected_proposal', None)
                state.pop('last_error', None)
                if query_count:
                    state.update(phase='investigation', discovered=True,
                                 evidence=prefix_evidence+[discovery]+copy.deepcopy(queries[:query_count]),
                                 model_calls=12+query_count, tool_calls=12+query_count)
                if 'rejected_refinement' in stage:
                    state['rejected_proposal'] = {'tool':'refine_requirements', 'reason':REASONS['chinese_8192'],
                        'evidence_ids':[e['id'] for e in state['evidence']], 'parameters':{
                            'requirements':[{k:v for k,v in r.items() if k!='version'} for r in state['requirements']],
                            'resolutions':[], 'exclusions':[], 'condition_reviews':[]}}
                    state['last_error'] = {'category':'TOOL_CONTRACT_OR_SYSTEM', 'tool':'refine_requirements', 'reason':'synthetic_capacity_only'}
                    state['model_calls'] += 1
                    state['tool_calls'] += 1
                envelope = context(source, state)
                row, _, _, _ = measure(envelope, knowledge, label + ':' + stage, 160000)
                row['ordinary_schedule_positions'] = list(range(11, 37))
                row.update(scenario=scenario, query_observations=query_count,
                    ordinary_requests_already_used=state['model_calls'],
                    full_route_can_still_fit_call_cap=query_count<=22,
                    remaining_required_ordinary={'refinement':1,'align_proposal':1,'owner_response':1} if query_count else {})
                ordinary.append(row)
                if query_count:
                    definitions = [{k:v for k,v in r.items() if k!='version'}
                                   for r in state['requirements'] if r['coverage']=='deep']
                    refs = [e['id'] for e in envelope['state']['known_evidence'] if e['tool']=='inspect_source'][:1]
                    notes = [dict(requirement_id=r['id'],
                        necessity_check='Neutral capacity check; no semantic evidence.',
                        sufficiency_check='Neutral capacity check; no semantic evidence.',
                        outcome_independence_check='Neutral capacity check; no semantic evidence.',
                        rationale='Preserve the neutral fixture definition.', evidence_ids=refs)
                        for r in definitions]
                    action = {'tool':'refine_requirements', 'reason':'Neutral capacity action.',
                        'evidence_ids':refs, 'parameters':{'requirements':definitions,
                        'resolutions':[], 'exclusions':[], 'condition_reviews':notes}}
                    # The oversized 27-query scenarios deliberately bypass the
                    # *count* precondition only in this detached software state
                    # to measure whole bytes. They can never obtain a live slot.
                    validation_state=copy.deepcopy(state)
                    if scenario=='unreachable_extra_stress':
                        validation_state['manifest']['plan']['max_proposals_per_run']=60
                        validation_state['tool_calls']=min(validation_state['tool_calls'],39)
                    for item in correction_rows(envelope, knowledge, label + ':' + stage + ':refinement',
                                                160000, action, validation_state):
                        item.update(scenario=scenario, query_observations=query_count,
                            full_route_can_still_fit_call_cap=query_count<=22,
                            detached_resource_counter_override=scenario=='unreachable_extra_stress')
                        if scenario=='unreachable_extra_stress':
                            item.update(corrected_full_host_valid=False,
                                detached_host_validation_passed=True,runtime_count_admission=False)
                        corrections.append(item)
            for index, envelope in enumerate(owner_contexts(source)):
                for pressure in (False,True):
                    owner_envelope=copy.deepcopy(envelope)
                    if pressure:
                        owner_envelope['state']['questions']=[(str(i)+'中性容量问题，不推断业务规则。'*60)[:800] for i in range(20)]
                    row, _, _, _ = measure(owner_envelope, None, label + ':owner:' + str(index)
                        +(':20_questions_800_chinese' if pressure else ''),160000)
                    row['ordinary_schedule_positions'] = list(range(11, 37))
                    row['scenario'] = 'reachable_suffix'
                    row['question_count']=len(owner_envelope['state']['questions'])
                    row['maximum_question_characters']=max(map(len,owner_envelope['state']['questions']))
                    ordinary.append(row)
    return {'version':'audit-text-capacity-v1', 'audit_policy':SEPARATED,
            'api_calls':0, 'network_disabled':True, 'credentials_read':False,
            'original_ledger_read':False,'normal_inputs_read':normal_freeze is not None,
            'historical_candidate_or_rubric_read':False, 'normal_input_overlay':normal_freeze is not None,
            'neutral_fixture_generation_legacy_graph':True,
            'measured_projection_policy':SEPARATED, 'cases':cases, 'ordinary':ordinary,
            'corrections':corrections,
            'all_ordinary_fit':all(r['admitted'] for r in ordinary),
            'all_measured_corrections_fit':all(r['admitted'] for r in corrections),
            'all_reachable_payloads_fit':all(r['admitted'] for r in ordinary+corrections
                if r['scenario'].startswith('reachable')),
            'all_budget_legal_incomplete_payloads_fit':all(r['admitted'] for r in ordinary+corrections
                if r['scenario']=='budget_legal_incomplete_suffix'),
            'suffix_call_derivation':{'ordinary_cap':37,'prefix':11,'discover':1,
                'refine':1,'align_ada_proposal':1,'owner_response':1,'maximum_queries_leaving_completion_slots':22,
                'tool_cap':40,'tool_calls_after_22_queries_refine_align_prepare_accept':38,
                'host_prepare_and_accept_model_requests':0,
                'qualification_or_semantic_quality_does_not_follow_from_capacity':True},
            'semantic_acceptance':False,
            'limitations':['Finite neutral fixtures do not bound every possible legal model answer.',
                ('Actual normal qualification/full materials included with unchanged neutral pressure candidates.'
                 if normal_freeze else 'Actual frozen qualification material needs a separate normal-input overlay.'),
                'Execution and acceptance use host tools; this report measures model inputs, not real Docker or data acceptance.',
                '24-query refinement can consume the final ordinary slot but cannot leave align/owner requests; it is not a complete Gate A route.',
                '27 observations exceed the suffix allowance; retained rejected refinement also cannot continue after a terminal error in this relation route. Both remain labelled extra stress, not live admission evidence.']}


def implementation_hashes():
    # Deliberately wider than six entry files: changes to any imported production
    # serializer, policy, fixture builder or helper invalidate this measurement.
    paths={*Path('src/ada').rglob('*.py'),*Path('scripts').rglob('*.py'),
        *Path('testbed/manufacturing').rglob('*.py'),
        Path('docs/audits/gate_a_priority_capacity_audit.py'),
        Path('tests/unit/test_audit_text_capacity.py')}
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--normal-freeze',type=Path,
        help='Explicitly authorized freeze; load only normal case/environment/knowledge branches')
    args = parser.parse_args()
    result = pressure_report(args.normal_freeze)
    result['implementation_sha256'] = implementation_hashes()
    result['test_metadata']={'path':'tests/unit/test_audit_text_capacity.py',
        'sha256':result['implementation_sha256']['tests/unit/test_audit_text_capacity.py'],
        'execution_result_recorded_separately':True}
    with args.output.open('x') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write('\n')
    print(json.dumps({'ordinary':len(result['ordinary']), 'corrections':len(result['corrections']),
        'all_ordinary_fit':result['all_ordinary_fit'],
        'all_measured_corrections_fit':result['all_measured_corrections_fit'],
        'all_reachable_payloads_fit':result['all_reachable_payloads_fit'],
        'all_budget_legal_incomplete_payloads_fit':result['all_budget_legal_incomplete_payloads_fit'], 'api_calls':0}))
    return 0 if result['all_reachable_payloads_fit'] and result['all_budget_legal_incomplete_payloads_fit'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
