"""Zero-network capacity and actual-graph probe. Fixtures are not business answers."""
import copy
import json
import tempfile
from pathlib import Path

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel, format_repair_context
from ada.agent.readiness import run
from ada.domain import relation_reasoning as contract
from ada.state.readiness_store import ReadinessStore
from ada.tools.readiness import ReadinessTools
from scripts.build_requirement_knowledge import build_from_source
from scripts.delivery_comparison_preflight import configuration
from scripts.plus_comparison_preflight import TwoClauseSlice, wire_bytes
from scripts.rag_pilot_preflight import fixture_requirements
from testbed.manufacturing.prepare import prepare


class FullSource(TwoClauseSlice):
    def __init__(self, original):
        super().__init__(original)
        self.specification['clauses'] = copy.deepcopy(original.specification['clauses'])
        self.specification['ada_scope'] = original.specification['ada_scope']
        self._snapshot = digest(self.specification)
        self.version = digest({'parent': original.version, 'specification': self.specification})


def fixture_plan(spec, operations=4, relations=4):
    clauses = spec['clauses']
    operations = max(operations, len(clauses))
    ops = []
    for i in range(operations):
        c = clauses[i % len(clauses)]
        ops.append({'id': f'OP{i+1}', 'basis': {'clause_id': c['id'], 'quote': c['text'][:45]},
            'action': f'Neutral capacity operation {i+1}; not a correct business answer.',
            'input_facts': [f'Observable input {i+1}'], 'computed_outputs': [f'Derived result {i+1}'],
            'applicability': 'Unknown until a normal business rule supports this synthetic relation.'})
    rel = []
    for i in range(relations):
        op = ops[i % len(ops)]
        rel.append({'id': f'LINK{i+1}', 'operation_ids': [op['id']], 'basis': copy.deepcopy(op['basis']),
            'kind': 'conditional', 'description': f'Neutral relationship {i+1}; the fixture only measures capacity and declared references.',
            'operands': [f'Operand {i+1}'], 'object_unit_scope': f'Scope {i+1} needs normal authority.',
            'time_perspective': f'Time perspective {i+1} is not an asserted business rule.',
            'trigger_alternatives_unknowns': 'Synthetic conditional relationship; no semantic acceptance is claimed.'})
    return {'operations': ops, 'relations': rel}


def requirements(spec, count=8, padding=100):
    values = fixture_requirements(count, padding)
    clauses = spec['clauses']
    for i, r in enumerate(values):
        c = clauses[i % len(clauses)]['id']
        r['specification_refs'] = [c]
        r['coverage'] = 'deep' if c in {'S1', 'S2'} else 'not_evaluated'
    return values


def mappings(plan, reqs):
    result = []
    for item in plan['operations'] + plan['relations']:
        available = [r for r in reqs if item['basis']['clause_id'] in r['specification_refs']]
        if available:
            r = available[0]
            result.append({'item_id': item['id'], 'targets': [{'requirement_id': r['id'],
                'field': 'information', 'quote': r['information'][0]}]})
    return result


def v2_fixture(value):
    """Convert this offline fixture only; never repair a real model response."""
    if isinstance(value,list):return [v2_fixture(x) for x in value]
    if not isinstance(value,dict):return value
    if set(value)=={'clause_id','quote'}:return {'source_ids':[value['clause_id']]}
    if set(value)=={'requirement_id','field','quote'}:
        return {'requirement_id':value['requirement_id'],'field':value['field'],'index':0}
    result={('requirement_targets' if k=='requirement_quotes' else k):v2_fixture(v) for k,v in value.items()}
    if 'input_facts' in value and 'computed_outputs' in value:
        result['clause_refs']=[value['basis']['clause_id']]
    return result


class FixtureModel:
    """Uses real projection/parser and graph. post() is a local fake only."""
    def __init__(self, spec, reqs, knowledge, *, pressure=False, approved_capacity=False, contract_version=contract.VERSION):
        self.contract_version=contract_version
        self.config = configuration()
        self.approved_capacity=approved_capacity
        self.model = ReadinessModel(self.config, self)
        self.model.bind_knowledge(knowledge)
        self.plan = fixture_plan(spec, 32 if pressure else 4, 64 if pressure else 4)
        self.reqs = reqs; self.calls = []; self.feedback = []; self.payloads = []
        self.spec = spec; self.pressure = pressure

    def post(self, cfg, payload):
        e = self.envelope; s = e['state']; phase = s['phase']
        if phase == 'relation_plan': params = {'plan': self.plan}
        elif phase == 'relation_draft':
            values = [r for r in self.reqs if r['specification_refs'] == [s['current_clause']['id']]]
            params = {'requirements': values, 'mappings': mappings(self.plan, values)}
        elif phase == 'relation_critique':
            findings = []
            if self.pressure:
                for i, r in enumerate(s['requirements']):
                    c = next(c for c in self.spec['clauses'] if c['id'] in r['specification_refs'])
                    findings.append({'id': f'ISSUE{i+1}', 'kind': 'uncertain',
                        'basis': {'clause_id': c['id'], 'quote': c['text'][:45]},
                        'requirement_quotes': [{'requirement_id': r['id'], 'field': 'information', 'quote': r['information'][0]}],
                        'missing_or_unsupported': f'Unresolved synthetic relation {i+1}; not an actual business defect.',
                        'admissible_situation': f'Synthetic input condition {i+1} for capacity only; independent semantics not tested.',
                        'affected_scope': f'Fixture requirement {r["id"]}'})
            params = {'requirements_sha256': s['requirements_sha256'], 'critique': {
                'findings': findings, 'coverage_note': 'Offline capacity fixture; no semantic judgment.'}}
        elif phase == 'relation_repair':
            params = {'requirements_sha256': s['requirements_sha256'], 'plan_sha256': s['plan_sha256'],
                'critique_sha256': s['critique_sha256'], 'plan_updates': {'operations': [], 'relations': []}, 'updates': [],
                'mappings': mappings(self.plan, s['requirements']), 'dispositions': [
                    {'issue_id': f['id'], 'decision': 'unresolved', 'basis': f['basis'],
                     'rationale': 'Retain synthetic uncertainty; do not claim semantic correction.',
                     'affected_requirement_ids': [q['requirement_id'] for q in f.get('requirement_quotes',f.get('requirement_targets',[]))]}
                    for f in s['relation_critique']['findings']]}
        else: raise AssertionError('Unexpected offline stage')
        if getattr(self,'contract_version',contract.VERSION)=='relation-reasoning-v2':params=v2_fixture(params)
        raw = json.dumps({'tool': contract.PHASE_TO_TOOL[phase], 'parameters': params,
                          'reason': 'Offline mechanism and volume fixture, never correctness evidence.', 'evidence_ids': []}, ensure_ascii=False)
        return {'model': cfg.model_id, 'usage': {'prompt_tokens': 1, 'completion_tokens': 1},
                'choices': [{'message': {'content': raw}, 'finish_reason': 'stop'}]}

    def measure(self, envelope, category):
        # Pure serializer for inspection; production project() always enforces bounds.
        from ada.adapters.relation_reasoning import build_payload
        self.model._check_knowledge(envelope)
        payload = build_payload(self.config, envelope)
        record = {'phase': envelope['state']['phase'], 'category': category,
                  'wire_bytes': wire_bytes(payload), 'conservative_tokens': len(canonical(payload)) + 512,
                  'sha256': digest(payload), 'api_sent': False,
                  'input_cap':self.config.max_input_tokens,'wire_cap':self.config.max_input_bytes}
        record['ten_percent_margin'] = (record['wire_bytes'] * 10 <= self.config.max_input_bytes * 9 and
            record['conservative_tokens'] * 10 <= self.config.max_input_tokens * 9)
        return payload, record

    def propose(self, envelope, *unused):
        self.envelope = copy.deepcopy(envelope)
        if self.approved_capacity:
            from ada.state.relation_budget import configuration as cfg, CAPS, SCHEDULES, FULL
            caps=SCHEDULES[FULL] if len(self.spec['clauses'])==8 else CAPS
            self.config=cfg(caps[len(self.calls)]);self.model.config=self.config
        payload, record = self.measure(envelope, 'ordinary')
        try:
            self.model.project(envelope)
            record['runtime_projection_error']=None
        except ModelCallError as exc:
            record['runtime_projection_error']=exc.category
        record['continued_for_offline_measurement_only']=True
        self.calls.append(record); self.payloads.append(payload)
        raw, metered = self.model.propose_projected(payload)  # fake transport, accounting not invoked
        if metered.get('error'): raise ModelCallError(metered['error'])
        if self.approved_capacity:
            from ada.state.relation_budget import configuration as cfg
            self.config=cfg(190000);self.model.config=self.config
        _, feedback = self.measure(format_repair_context(envelope, raw), 'calibration_format_feedback')
        try:
            self.model.project(format_repair_context(envelope,raw))
            feedback['runtime_projection_error']=None
        except ModelCallError as exc:
            feedback['runtime_projection_error']=exc.category
        self.feedback.append(feedback)
        return raw, metered


def probe(root, *, full=False, count=8, pressure=False, historical=None, checkpoint_each=False, approved_capacity=False, case_path=None, contract_version=contract.VERSION):
    environment = root/'environment'
    if not environment.exists(): prepare(environment)
    source = (FullSource if full else TwoClauseSlice)(CatalogSource(environment))
    source.rules = source.original.rules
    if case_path is not None:
        from scripts.run_delivery_comparison import CaseSource
        source=CaseSource(environment,case_path)
    knowledge_path = root/'knowledge'; build_from_source(source, knowledge_path, 'gate-a-synthetic')
    grants = knowledge_path/'grants.json'; g = json.loads(grants.read_bytes())
    for doc in g['documents'].values(): doc['cloud_roles'] = ['ada']
    grants.write_bytes(canonical(g))
    k = KnowledgeCatalog(knowledge_path/'corpus.json', grants, role='ada', enterprise='gate-a-synthetic',
                         as_of=source.manifest['as_of'][:10], search_mode='lexical-v3')
    method = k._doc('analysis-method', 'cloud')
    manifest = {'requirement_analysis': True, 'requirement_traceability': True, 'clause_drafting': True,
        'clause_requirement_review': True, 'analysis_reference_mode': 'field_pointer_v2',
        'condition_review_mode': 'counterexample_host_disposition_v2', 'relation_reasoning': contract_version,
        'reference_delivery': {'version': 'reference-delivery-v1', 'arm': 'B', 'document_id': method['id'], 'document_sha256': digest(method)},
        'knowledge': {'session': k.identity, 'max_calls': 3}, 'validation_scope': {'deep_clause_ids': ['S1', 'S2']},
        'plan': {'max_proposals_per_run': len(source.specification['clauses']) + 3}}
    reqs = historical or requirements(source.specification, count, 300 if pressure else 100)
    model = FixtureModel(source.specification, reqs, k, pressure=pressure,approved_capacity=approved_capacity,contract_version=contract_version)
    store = ReadinessStore(root/'runs')
    try:
        for _ in range(manifest['plan']['max_proposals_per_run']+1):
            result = run(source, model, ReadinessTools(source, None, knowledge=k), store, manifest,
                         offline_owner=True,pause_after=1 if checkpoint_each else None)
            state = store.load()
            if state.get('done') or result['stop_reason']!='PAUSED_CHECKPOINT': break
            # Close and reopen to test actual persisted state, not just RAM.
            run_id=store.run_id; store.close(); store=ReadinessStore(root/'runs',resume=run_id)
        measurements = model.calls + model.feedback
        return {'full_specification': full, 'pressure': pressure, 'requirements': len(reqs),
                'fixture_sha256': digest(reqs), 'plan_sha256': digest(model.plan),
                'mechanism_complete': state.get('phase') == 'relation_complete',
                'admitted': state.get('phase') == 'relation_complete' and all(x['ten_percent_margin'] for x in measurements),
                'stop_reason': result['stop_reason'], 'last_error': state.get('last_error'),
                'measurements': measurements, 'api_calls': 0, 'semantic_quality': 'NOT_TESTED'}, state, model
    finally: store.close()


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--historical-checkpoint', type=Path)
    parser.add_argument('--approved-v29',action='store_true',help='Offline only: inspect approved per-step CloudConfig ceilings')
    parser.add_argument('--contract-v2',action='store_true',help='Offline only: exercise the new unpriced relation contract')
    args = parser.parse_args()
    contract_version='relation-reasoning-v2' if args.contract_v2 else contract.VERSION
    reports = []
    with tempfile.TemporaryDirectory(prefix='ada-relation-preflight-') as d:
        for i, (full, count, pressure) in enumerate(((False,8,False),(False,40,True),(True,40,True))):
            root = Path(d)/str(i); root.mkdir()
            result, _, _ = probe(root, full=full, count=count, pressure=pressure,approved_capacity=args.approved_v29,contract_version=contract_version)
            reports.append(result)
    if args.historical_checkpoint:
        import sqlite3
        with sqlite3.connect(args.historical_checkpoint.resolve().as_uri()+'?mode=ro',uri=True) as db:
            candidate=json.loads(db.execute('SELECT body FROM checkpoint WHERE singleton=1').fetchone()[0])
        values=[{k:v for k,v in r.items() if k!='version'} for r in candidate['requirements']]
        if len(values)!=34: raise ValueError('historical_pressure_requires_34_actual_requirements')
        with tempfile.TemporaryDirectory(prefix='ada-relation-history-') as h:
            historic,_,_=probe(Path(h),full=True,count=34,pressure=True,historical=values,approved_capacity=args.approved_v29,contract_version=contract_version)
            historic['historical_candidate_sha256']=digest(candidate['requirements'])
            historic['historical_candidate_not_runtime_seed']=True
            reports.append(historic)
    result = {'version': contract.VERSION, 'contract_version':contract_version, 'api_calls': 0, 'admitted': all(x['admitted'] for x in reports),
              'limits': {'wire_bytes': 98304, 'conservative_tokens': 100000, 'margin_percent': 10},
              'reports': reports, 'measurement_limits_are_not_runtime_authorization': True}
    if args.approved_v29:
        from ada.state.relation_budget import VERSION,CAPS,SCHEDULES,FULL
        result.update(version=VERSION,limits={'wire_bytes':262144,'five_step_input_caps':list(CAPS),
            'full_scope_input_caps':list(SCHEDULES[FULL]),'format_input_cap':190000,'margin_percent':10},
            fresh_cases_pending=True,original_ledger_untouched=True)
        result['admitted']=result['admitted'] and all(m.get('runtime_projection_error') is None
            for r in reports for m in r['measurements'])
    with args.output.open('x') as out: json.dump(result, out, indent=2, ensure_ascii=False)
    print(json.dumps({'admitted': result['admitted'], 'api_calls': 0,
        'cases': [{'full': r['full_specification'], 'complete': r['mechanism_complete'], 'error': r['last_error'],
                   'max_wire': max([m['wire_bytes'] for m in r['measurements']] or [0])} for r in reports]}))
    return 0 if result['admitted'] else 2


if __name__ == '__main__': raise SystemExit(main())
