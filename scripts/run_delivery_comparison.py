"""Real-provider B/C runner; source/score isolation, original ledger, no raw-data tools."""
import argparse
import copy
import hashlib
import json
import os
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import HTTPSJSONTransport, ModelCallError
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.state import delivery_comparison_budget as budget
from ada.tools.readiness import ReadinessTools
from scripts.plus_comparison_preflight import TwoClauseSlice
from scripts.delivery_comparison_preflight import configuration
from scripts.build_requirement_knowledge import build_from_source
from scripts.run_rag_pilot import read_plan, save_new


def authority():
    try:
        r=subprocess.run(['gh','api','repos/yuhong-zhang202/ADA/issues/comments/6385051290'],
            capture_output=True,check=True,timeout=20)
        value=json.loads(r.stdout)
        if (value['user']['login']!='yuhong-zhang202' or value['html_url']!=budget.AUTHORIZATION['url']
                or hashlib.sha256(value['body'].encode()).hexdigest()!=budget.AUTHORIZATION['body_sha256']):
            raise ValueError('issue_authorization_changed')
    except (subprocess.SubprocessError,ValueError,KeyError):
        raise ValueError('issue_authorization_unverified') from None


class CaseSource(TwoClauseSlice):
    def __init__(self, environment, case_path):
        super().__init__(CatalogSource(environment))
        self.case_path=Path(case_path)
        self.case=json.loads(self.case_path.read_bytes()); self.case_hash=digest(self.case)
        if (set(self.case)!={'version','classification','case_id','base_source_version','clauses','rules'}
                or self.case['classification']!='synthetic_business_input'
                or self.case['base_source_version']!=self.original.version
                or [c['id'] for c in self.case['clauses']]!=['S1','S2']
                or any(set(c)!={'id','text'} or not isinstance(c['text'],str) for c in self.case['clauses'])
                or self.case['rules']['classification']!='synthetic_business_rule'):
            raise ValueError('comparison_case_input_contract')
        self.rules=copy.deepcopy(self.case['rules'])
        self.specification['clauses']=copy.deepcopy(self.case['clauses'])
        self.specification['confirmed_business_reference']=copy.deepcopy(self.rules)
        self.specification['business_reference_provenance']['source']='case:rules'
        self.specification['business_reference_provenance']['source_sha256']=digest(self.rules)
        self.manifest=copy.deepcopy(self.manifest)
        self.manifest['files']['rules.json']=digest(self.rules)
        self.version=digest({'base':self.original.version,'case':self.case_hash,'specification':self.specification})
        self._snapshot=digest(self.specification)

    def check_unchanged(self):
        super().check_unchanged()
        if digest(json.loads(self.case_path.read_bytes()))!=self.case_hash or digest(self.rules)!=digest(self.case['rules']):
            raise ValueError('comparison_case_changed')


def implementation_hashes():
    root=Path(__file__).resolve().parents[1]
    # No case data or evaluator file is imported by this function.
    files=sorted(str(p.relative_to(root)) for p in (root/'src').rglob('*.py'))+[
        'scripts/run_delivery_comparison.py','scripts/delivery_comparison_preflight.py',
        'scripts/plus_comparison_preflight.py','scripts/build_requirement_knowledge.py',
        'knowledge/analysis-method-v1.json']
    return {f:hashlib.sha256((root/f).read_bytes()).hexdigest() for f in files}


def prepare(environment, workspace, inputs, scoring_sha256):
    if len(scoring_sha256)!=64 or any(c not in '0123456789abcdef' for c in scoring_sha256):
        raise ValueError('comparison_scoring_hash_required')
    authority()
    workspace=Path(workspace);workspace.mkdir(parents=True,exist_ok=False,mode=0o700)
    cases={}
    for case_path in sorted(Path(inputs).glob('*.json')):
        source=CaseSource(environment,case_path); name=source.case['case_id']
        if name not in {'D','V1','V2'} or name in cases:raise ValueError('comparison_case_identity')
        target=workspace/name;target.mkdir(mode=0o700)
        save_new(target/'input.json',source.case)
        build_from_source(source,target/'knowledge','gate-a-synthetic')
        grants=target/'knowledge/grants.json'; g=json.loads(grants.read_bytes())
        for v in g['documents'].values():v['cloud_roles']=['ada']
        grants.write_bytes(canonical(g))
        k=KnowledgeCatalog(target/'knowledge/corpus.json',grants,role='ada',enterprise='gate-a-synthetic',
            as_of=source.rules['as_of'][:10],search_mode='lexical-v2')
        cases[name]={'case_sha256':source.case_hash,'source_version':source.version,'knowledge_session':k.identity}
    if set(cases) not in ({'D'}, {'D','V1','V2'}):raise ValueError('comparison_case_set')
    freeze={'version':budget.VERSION,'authorization':budget.AUTHORIZATION,'cases':cases,
        'scoring_sha256':scoring_sha256,'implementation':implementation_hashes(),
        'configuration':asdict(configuration(live=True)),'sequence':list(budget.FORMAL),
        'semantic_answers_in_runtime':False}
    save_new(workspace/'freeze.json',freeze)
    return {'freeze_sha256':digest(freeze),'cases':list(cases),'api_calls':0}


def load(environment,workspace,unit):
    workspace=Path(workspace); f=json.loads((workspace/'freeze.json').read_bytes())
    if unit in budget.FORMAL and set(f['cases'])!={'D','V1','V2'}:
        raise ValueError('comparison_formal_cases_incomplete')
    name='D' if unit.startswith('calibration') else unit.split('-')[0].removesuffix('R')
    source=CaseSource(environment,workspace/name/'input.json')
    k=KnowledgeCatalog(workspace/name/'knowledge/corpus.json',workspace/name/'knowledge/grants.json',
        role='ada',enterprise='gate-a-synthetic',as_of=source.rules['as_of'][:10],search_mode='lexical-v2')
    if (f['version']!=budget.VERSION or f['authorization']!=budget.AUTHORIZATION
            or f['implementation']!=implementation_hashes()
            or f['configuration']!=json.loads(canonical(asdict(configuration(live=True))))
            or f['sequence']!=list(budget.FORMAL)
            or f['cases'][name]!={'case_sha256':source.case_hash,'source_version':source.version,'knowledge_session':k.identity}):
        raise ValueError('comparison_freeze_changed')
    return source,k,f


class ComparisonModel(ReadinessModel):
    def __init__(self,cfg,transport,source,knowledge,unit):
        super().__init__(cfg,transport);self.source=source;self.bind_knowledge(knowledge)
        self.allow_format_repair=unit.startswith('calibration')
        self.projections=[]

    def _check_knowledge(self,envelope=None):
        super()._check_knowledge(envelope)
        try:
            self.source.check_unchanged()
            self.knowledge._doc('analysis-method','cloud')
            self.knowledge._doc('enterprise-rules','cloud')
        except (ValueError,PermissionError,OSError):
            raise ModelCallError('comparison_material_changed') from None

    def project(self,envelope):
        if envelope['role']!='ada' or envelope['state']['phase'] not in {
                'knowledge_preparation','requirement_analysis','requirements','requirement_review'}:
            raise ModelCallError('comparison_scope_exhausted')
        if envelope['state'].get('last_error'):raise ModelCallError('comparison_no_retry_after_tool_failure')
        spec={k:v for k,v in envelope['specification'].items() if k!='method_reference_design_convention'}
        if spec!=self.source.specification:raise ModelCallError('comparison_source_projection_changed')
        payload=super().project(envelope)
        self.projections.append({'phase':envelope['state']['phase'],'payload_sha256':digest(payload),
            'request_bytes':len(json.dumps(payload,separators=(',',':')).encode()),
            'conservative_input_tokens':len(canonical(payload))+512})
        return payload


def execute(environment,workspace,stage,unit,*,resume=False):
    if unit not in budget.UNITS:raise ValueError('comparison_unit_required')
    source,k,freeze=load(environment,workspace,unit);authority()
    plan=read_plan(stage)
    if plan['version']!=budget.VERSION:raise ValueError('comparison_amendment_required')
    ledger=StageLedger(stage,plan);store=None;start=time.monotonic()
    try:
        target=Path(workspace)/'runs'/unit
        if resume:
            registered=[json.loads(row[0]) for row in ledger.db.execute('SELECT manifest FROM runs')
                if json.loads(row[0]).get('budget_window')==unit]
            if len(registered)!=1:raise ValueError('comparison_resume_registered_manifest_required')
            m=registered[0]
            manifest_path=target/'manifest.json'
            try:
                saved=json.loads(manifest_path.read_bytes())
            except (FileNotFoundError,json.JSONDecodeError):
                # The ledger committed the exact manifest before any paid call.
                # Preserve a truncated file and recover only from that authority.
                if manifest_path.exists():
                    raw=manifest_path.read_bytes()
                    backup=target/('manifest.truncated.'+hashlib.sha256(raw).hexdigest()+'.json')
                    if not backup.exists():backup.write_bytes(raw)
                temporary=target/'manifest.recovering.json'
                temporary.write_bytes(canonical(m));temporary.replace(manifest_path)
            else:
                if saved!=m:raise ValueError('comparison_resume_manifest_mismatch')
            store=ReadinessStore(target/'state',resume=m['comparison_run_id'])
        else:
            target.mkdir(parents=True,exist_ok=False,mode=0o700)
            store=ReadinessStore(target/'state')
            arm='C' if unit.startswith('calibration') else unit[-1]
            p=copy.deepcopy(plan);p['max_proposals_per_run']=8 if arm=='C' else 5
            m={'plan':p,'model_config':asdict(configuration(1730 if unit.startswith('V1R-') else 1729,live=True)),
                'budget_window':unit,'comparison_authorization':budget.AUTHORIZATION,'comparison_freeze':digest(freeze),
                'comparison_run_id':store.run_id,'source_version':source.version,
                'reference_delivery':{'version':'reference-delivery-v1','arm':arm,'document_id':'analysis-method',
                    'document_sha256':digest(k.documents['analysis-method'])},
                'knowledge':{'session':k.identity,'max_calls':3},
                'requirement_analysis':True,'requirement_traceability':True,'clause_drafting':True,
                'clause_requirement_review':True,'analysis_reference_mode':'field_pointer_v2',
                'condition_review_mode':'counterexample_host_disposition_v2',
                'validation_scope':{'deep_clause_ids':['S1','S2']}}
            m=json.loads(canonical(m));ledger.register_run(store.run_id,m);save_new(target/'manifest.json',m)
        if (m['comparison_freeze']!=digest(freeze) or m['source_version']!=source.version
                or m['budget_window']!=unit):raise ValueError('comparison_resume_identity_changed')
        if resume and (target/'result.json').exists():
            report=json.loads((target/'result.json').read_bytes());state=store.load()
            complete=state['phase']=='discovery' and state.get('reviewed_clause_ids')==['S1','S2']
            if (report['run_id']!=store.run_id or report['unit']!=unit or report['complete']!=complete
                    or report['run_usage']!=list(ledger.usage('run',store.run_id))):
                raise ValueError('comparison_terminal_receipt_changed')
            budget.record_terminal(ledger,store.run_id,complete,digest(report))
            return dict(unit=unit,run_id=store.run_id,complete=complete,replayed_terminal=True,api_calls=0)
        budget.check_unknowns(ledger)
        adapter=ComparisonModel(configuration(1730 if unit.startswith('V1R-') else 1729,live=True),
            HTTPSJSONTransport(),source,k,unit)
        model=StageAccountedModel(adapter,ledger,store.run_id,authority)
        for _ in range(m['plan']['max_proposals_per_run']+1):
            result=run(source,model,ReadinessTools(source,None,knowledge=k),store,m,offline_owner=True,pause_after=1)
            state=store.load(); complete=state['phase']=='discovery' and state.get('reviewed_clause_ids')==['S1','S2']
            print(json.dumps({'unit':unit,'run_id':store.run_id,'phase':state['phase'],
                'model_calls':state['model_calls'],'complete':complete,'stop_reason':result['stop_reason'],
                'stage_occupied_micros':ledger.usage()[3]}),flush=True)
            if complete or result['stop_reason']!='PAUSED_CHECKPOINT' or state.get('last_error'):break
        report={'unit':unit,'run_id':store.run_id,'complete':complete,'stop_reason':result['stop_reason'],
            'last_error':state.get('last_error'),'requirements':state['requirements'],
            'analysis_items':state.get('analysis_items',[]),'events':store.events(),
            'projections':adapter.projections,'run_usage':ledger.usage('run',store.run_id),
            'stage_usage':ledger.usage(),'knowledge_calls':state.get('knowledge_calls',0),
            'elapsed_segment_seconds':round(time.monotonic()-start,3),'resumed':resume,
            'formal_acceptance':False,'semantic_quality':'PENDING_INDEPENDENT_REVIEW'}
        source.check_unchanged();save_new(target/'result.json',report)
        budget.record_terminal(ledger,store.run_id,complete,digest(report))
        return {key:report[key] for key in ('unit','run_id','complete','stop_reason','run_usage','stage_usage')}
    finally:
        if store:store.close()
        ledger.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=('prepare','amend','execute'))
    p.add_argument('--environment',type=Path,required=True);p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--stage',type=Path,required=True);p.add_argument('--inputs',type=Path)
    p.add_argument('--scoring-sha256');p.add_argument('--unit',choices=tuple(budget.UNITS));p.add_argument('--resume',action='store_true')
    a=p.parse_args()
    if a.command=='prepare':value=prepare(a.environment,a.workspace,a.inputs,a.scoring_sha256 or '')
    elif a.command=='amend':
        authority();old=read_plan(a.stage);l=StageLedger(a.stage,old)
        try:l.amend_plan(budget.upgrade_plan(old),budget.AUTHORIZATION);value={'version':l.plan['version'],'usage':l.usage(),'api_calls':0}
        finally:l.close()
    else:
        if not a.unit:p.error('--unit required')
        if not os.environ.get('DASHSCOPE_API_KEY'):raise ValueError('credential_unavailable')
        value=execute(a.environment,a.workspace,a.stage,a.unit,resume=a.resume)
    print(json.dumps(value,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
