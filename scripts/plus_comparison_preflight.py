"""Offline-only three-arm readiness probe. No credential or network transport.

Fixtures measure protocol/volume, never correctness. An historical candidate is
permitted only as a capacity fixture and is never a seed for a real experiment.
"""
import argparse
import copy
import json
import sqlite3
import tempfile
from pathlib import Path
from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import CloudConfig, ModelCallError
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from ada.tools.readiness import ReadinessTools
from scripts.build_requirement_knowledge import build
from scripts.rag_pilot_preflight import RequirementSlice, fixture_requirements, ledger_snapshot

VERSION = 'gate-a-stage-plan-v27-plus-comparison'
RESERVATION = 238384


def wire_bytes(payload):
    # Match HTTPSJSONTransport serialization, including ASCII escaping.
    return len(json.dumps(payload, separators=(',', ':')).encode())


def configuration(seed=1729):
    if seed not in (1729, 1730):
        raise ValueError('comparison_seed_invalid')
    return CloudConfig(VERSION, 'openai_compatible', 'qwen3.7-plus-2026-05-26',
        'https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions',
        'env:ADA_OFFLINE_SENTINEL_NEVER_LOADED', 'readiness_projection_v1', 360,
        65536, 70000, 12288, 0.6, 0, 2000000, 8000000,
        (('enable_thinking', True), ('preserve_thinking', False), ('thinking_budget', 2048), ('seed', seed)))


class TwoClauseSlice(RequirementSlice):
    def __init__(self, source):
        super().__init__(source)
        self.specification['clauses'] = [copy.deepcopy(c) for c in source.specification['clauses']
                                         if c['id'] in {'S1', 'S2'}]
        if {c['id'] for c in self.specification['clauses']} != {'S1', 'S2'}:
            raise ValueError('comparison_requires_complete_S1_S2')
        self.specification['ada_scope'] = 'Derive all data conditions for complete S1 and S2. No order decision, raw record investigation or acceptance.'
        self.version = digest({'parent': source.version, 'specification': self.specification})
        self._snapshot = digest(self.specification)


def candidates(count, historical=None):
    if type(count) is not int or not 1 <= count <= 20:
        raise ValueError('fixture_count_invalid')
    values = fixture_requirements(count, 300)
    if historical:
        # Only the caller-provided prior candidate, never evaluator/diagnostic files.
        path = Path(historical).resolve()
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            state = json.loads(db.execute('SELECT body FROM checkpoint WHERE singleton=1').fetchone()[0])
        values = [{k:v for k,v in r.items() if k != 'version'} for r in state['requirements']]
        if not values or any(r['specification_refs'] != ['S1'] for r in values):
            raise ValueError('historical_fixture_not_S1')
    second = fixture_requirements(count, 300)
    for i, r in enumerate(second):
        r['id'] = f'FixtureS2_{i+1}'
        r['specification_refs'] = ['S2']
        r['dependencies'] = [values[0]['id']]
    if not historical:
        for previous, current in zip(values, values[1:]):
            current['dependencies'] = [previous['id']]
    if len(values)+len(second)>40:
        raise ValueError('fixture_exceeds_existing_requirement_contract')
    return values+second


class FixtureTransport:
    def __init__(self, requirements):
        self.requirements = requirements
        self.calls = []
        self.envelope = None

    def post(self, cfg, payload):
        e = self.envelope
        s = e['state']
        phase = s['phase']
        refs = [x['id'] for x in s['known_evidence']][-1:]
        if phase == 'knowledge_preparation':
            hits = [x for x in e['observations'] if x['tool']=='search_knowledge']
            if not hits:
                tool, params = 'search_knowledge', {'query':'如何分析业务操作需要的数据条件与例外', 'offset':0}
            else:
                hit = next(v for v in hits[-1]['observation']['matches'] if v['id']=='analysis-method')
                tool, params = 'read_knowledge_document', {'document_id':hit['id'], 'document_sha256':hit['document_sha256']}
        elif phase == 'requirement_analysis':
            tool = 'analyze_requirements'
            params = {'analyses':[{'clause_id':clause, 'decisions_or_actions':['Synthetic capacity operation'],
                'necessary_inputs':[r['information'][0] for r in self.requirements if r['specification_refs']==[clause]],
                'draft_gaps':[], 'unsupported_assumptions':[]} for clause in ('S1','S2')]}
        else:
            clause = s['current_clause']['id'] if phase=='requirements' else s['review_clause']['id']
            values = copy.deepcopy([r for r in self.requirements if r['specification_refs']==[clause]])
            items = s['analysis_items']
            params = {'requirements':values, 'resolutions':[
                {'analysis_id':item['id'], 'targets':[{'requirement_id':r['id'], 'field':'information', 'index':0}]}
                for item,r in zip(items,values)], 'exclusions':[]}
            tool = 'draft_requirements' if phase=='requirements' else 'review_requirements'
            if tool == 'review_requirements':
                params['condition_reviews'] = [{'requirement_id':r['id'],
                    'necessity_check':'Synthetic input dependency capacity check; not a business conclusion.',
                    'sufficiency_check':'Synthetic counterexample capacity check; not independent acceptance.',
                    'outcome_independence_check':'Synthetic separation of input readiness from an adverse business result.',
                    'rationale':'Retain this capacity fixture without claiming semantic correctness.',
                    'evidence_ids':refs} for r in values]
        raw = json.dumps({'reason':'Offline structural/volume fixture only.', 'evidence_ids':refs,
                          'tool':tool, 'parameters':params}, ensure_ascii=False)
        self.calls.append({'phase':phase, 'tool':tool,
            'messages_bytes':len(canonical(payload['messages'])),
            'serialized_input_bytes':wire_bytes(payload),
            'canonical_input_bytes':len(canonical(payload)),
            'conservative_input_tokens':len(canonical(payload))+512,
            'response_bytes':len(raw.encode()), 'payload_sha256':digest(payload)})
        return {'model':cfg.model_id, 'usage':{'prompt_tokens':1, 'completion_tokens':1},
                'choices':[{'message':{'content':raw}, 'finish_reason':'stop'}]}


class ProbeModel:
    def __init__(self, requirements, knowledge, model_config=None):
        self.transport = FixtureTransport(requirements)
        self.model = ReadinessModel(model_config or configuration(), self.transport)
        if knowledge: self.model.bind_knowledge(knowledge)
        self.failed_phase = None
        self.blocked_input = None
        self.feedback_capacities = []

    def propose(self, envelope, *unused):
        self.transport.envelope = copy.deepcopy(envelope)
        try:
            payload = self.model.project(envelope)
            if (wire_bytes(payload) > self.model.config.max_input_bytes
                    or len(canonical(payload))+512 > self.model.config.max_input_tokens):
                self.blocked_input = {'serialized_input_bytes':wire_bytes(payload),
                    'conservative_input_tokens':len(canonical(payload))+512,
                    'payload_sha256':digest(payload),'sent':False}
                raise ModelCallError('input_projection_too_large')
            raw, metered = self.model.propose_projected(payload)
            if metered.get('error'):
                raise ModelCallError(metered['error'])
            if self.model.config.version == 'gate-a-stage-plan-v28-delivery-comparison':
                from ada.adapters.readiness_model import format_repair_context
                repair = self.model.project(format_repair_context(envelope,raw))
                self.feedback_capacities.append({'phase':envelope['state']['phase'],
                    'serialized_input_bytes':wire_bytes(repair),
                    'conservative_input_tokens':len(canonical(repair))+512,
                    'payload_sha256':digest(repair),'sent':False})
            return raw, metered
        except ModelCallError:
            self.failed_phase = envelope['state']['phase']
            raise


def probe(environment, arm, *, count=8, historical=None, model_config=None, case_path=None):
    if arm not in {'A','B','C'}: raise ValueError('comparison_arm_invalid')
    source = TwoClauseSlice(CatalogSource(environment))
    if case_path is not None:
        from scripts.run_delivery_comparison import CaseSource
        source = CaseSource(environment,case_path)
    reqs = candidates(count, historical)
    with tempfile.TemporaryDirectory(prefix='ada-plus-preflight-') as directory:
        root = Path(directory)
        if case_path is None:
            build(environment, root/'knowledge', 'gate-a-synthetic')
        else:
            from scripts.build_requirement_knowledge import build_from_source
            build_from_source(source,root/'knowledge','gate-a-synthetic')
        grants = root/'knowledge/grants.json'
        original_grants = grants.read_bytes()
        g = json.loads(original_grants)
        for d in g['documents'].values(): d['cloud_roles']=['ada']
        grants.write_bytes(canonical(g))  # Disposable fake-transport fixture only.
        k = None if arm=='A' else KnowledgeCatalog(root/'knowledge/corpus.json', grants,
            role='ada', enterprise='gate-a-synthetic', as_of=source.manifest['as_of'][:10], search_mode=('lexical-v3' if model_config and model_config.version == 'gate-a-stage-plan-v28-delivery-comparison' else 'lexical-v2'))
        method = k._doc('analysis-method','cloud') if k else None
        manifest = {'requirement_analysis':True, 'requirement_traceability':True,
            'clause_drafting':True, 'clause_requirement_review':True,
            'analysis_reference_mode':'field_pointer_v2', 'condition_review_mode':'counterexample_host_disposition_v2',
            'validation_scope':{'deep_clause_ids':['S1','S2']},
            'reference_delivery':{'version':'reference-delivery-v1','arm':arm,
                'document_id':method['id'] if method else '', 'document_sha256':digest(method) if method else ''},
            'plan':{'max_proposals_per_run':8 if arm=='C' else 5}}
        if k: manifest['knowledge']={'session':k.identity,'max_calls':3}
        model = ProbeModel(reqs,k,model_config)
        store = ReadinessStore(root/'runs')
        try:
            # One final entry observes the host's exhausted-budget terminal;
            # it cannot send another proposal after the enforced call limit.
            for _ in range(manifest['plan']['max_proposals_per_run'] + 1):
                result = run(source,model,ReadinessTools(source,None,knowledge=k),store,manifest,
                             offline_owner=True,pause_after=1)
                state = store.load()
                if state['phase']=='discovery' or result['stop_reason']!='PAUSED_CHECKPOINT': break
            calls = model.transport.calls
            complete = state['phase']=='discovery' and state.get('reviewed_clause_ids')==['S1','S2']
            cfg = model.model.config
            margin = complete and all(c['serialized_input_bytes']*10<=cfg.max_input_bytes*9 and
                c['conservative_input_tokens']*10<=cfg.max_input_tokens*9 for c in calls+model.feedback_capacities)
            source.check_unchanged()
            return {'arm':arm,'fixture_kind':'historical_S1_plus_synthetic_S2' if historical else 'synthetic_S1_S2',
                'fixture_requirements':len(reqs),'per_clause_synthetic_count':count,'complete':complete,'ten_percent_margin':margin,
                'admitted':complete and margin,'stop_reason':result['stop_reason'],'last_error':state.get('last_error'),
                'failed_phase':model.failed_phase,'calls':calls,'source_version':source.original.version,
                'blocked_input':model.blocked_input,
                'format_feedback_capacity':model.feedback_capacities,
                'business_rules_sha256':digest(getattr(source,'rules',source.original.rules)),'fixture_sha256':digest(reqs),
                'business_specification_sha256':digest(source.specification),
                'case_id':source.case['case_id'] if case_path is not None else 'D',
                'api_calls':0,'semantic_quality':'NOT_TESTED','historical_candidate_not_runtime_seed':True,
                'temporary_grants_only':True}
        finally: store.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--ledger',type=Path,required=True)
    p.add_argument('--historical-checkpoint',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    output=a.output.resolve()
    if (a.output.is_symlink() or output.exists() or a.environment.resolve() in output.parents
            or a.ledger.resolve().parent in output.parents or output==a.historical_checkpoint.resolve()):
        raise ValueError('unsafe_output')
    before=ledger_snapshot(a.ledger)
    reports=[probe(a.environment,arm,count=count,historical=history)
             for history,count in ((None,8),(a.historical_checkpoint,8),(None,16),(None,20))
             for arm in ('A','B','C')]
    after=ledger_snapshot(a.ledger)
    if before!=after: raise ValueError('original_ledger_changed')
    result={'version':VERSION,'admitted':all(r['admitted'] for r in reports),'api_calls':0,
        'original_ledger_unchanged':True,'ledger_before':before,'reports':reports,
        'requested_stage_cap_micros':40000000,'actual_ledger_not_amended':True,
        'base_request_ceiling':82,'base_full_reserve_micros':82*RESERVATION,
        'formal_request_ceiling':72,'formal_full_reserve_micros':72*RESERVATION,
        'base_cumulative_worst_micros':before['occupied_micros']+82*RESERVATION,
        'remaining_under_requested_cap_micros':40000000-before['occupied_micros'],
        'capacity_rule':{'serialized_input_bytes_max':65536,'conservative_input_tokens_max':70000,
            'required_headroom_percent':10,'conservative_token_bound':'canonical UTF-8 request bytes + 512',
            'byte_count':'HTTPSJSONTransport json.dumps separators comma/colon with default ASCII escaping',
            'no_required_content_removed':True},
        'checks_not_established':['arbitrary output capacity','real provider tokenization',
            'formal evaluator independence','paid calibration','semantic quality','full Gate A acceptance']}
    with a.output.open('x') as f: json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({'report':str(a.output),'admitted':result['admitted'],'api_calls':0}))
    if not result['admitted']:
        raise SystemExit(2)


if __name__=='__main__': main()
