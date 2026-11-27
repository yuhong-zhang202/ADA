"""Finite O/N relation experiment, actual readiness graph and original stage ledger.

Only normal case inputs enter runtime. Scoring stays outside this workspace.
Diagnostics are explicitly supplied candidates, never autonomous ADA outputs.
"""
import argparse
import copy
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from ada.adapters.catalog import CatalogSource,canonical,digest
from ada.adapters.cloud import HTTPSJSONTransport,ModelCallError
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import run
from ada.domain import relation_reasoning as contract
from ada.domain.readiness import DataRequirement,validate_scope
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.state import relation_budget as budget
from ada.state import relation_schema_recovery as recovery
from ada.state import relation_v2_window as v2_window
from ada.state import relation_v2_recalibration as recal
from ada.tools.readiness import ReadinessTools
from scripts.run_delivery_comparison import CaseSource
from scripts.relation_reasoning_preflight import FullSource
from scripts.build_requirement_knowledge import build_from_source
from scripts.run_rag_pilot import read_plan,save_new

# The paid entry point is bound to the one existing stage, not an arbitrary
# cloned ledger with matching history. Offline tests explicitly replace this.
ORIGINAL_STAGE=Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development/.local/gate-a-stage-issue30')


def check_stage(stage):
    if Path(stage).resolve()!=ORIGINAL_STAGE.resolve():
        raise ValueError('relation_original_stage_required')



def authority():
    try:
        for receipt in (budget.AUTHORIZATION,recovery.AUTHORIZATION,v2_window.AUTHORIZATION,recal.AUTHORIZATION):
            comment=receipt['url'].split('issuecomment-')[1]
            r=subprocess.run(['gh','api','repos/yuhong-zhang202/ADA/issues/comments/'+comment],
                capture_output=True,check=True,timeout=20)
            v=json.loads(r.stdout)
            if (v['user']['login']!='yuhong-zhang202' or v['html_url']!=receipt['url']
                or hashlib.sha256(v['body'].encode()).hexdigest()!=receipt['body_sha256']):
                raise ValueError('issue_authorization_changed')
    except (subprocess.SubprocessError,ValueError,KeyError):
        raise ValueError('issue_authorization_unverified') from None


def implementation_hashes():
    root=Path(__file__).resolve().parents[1]
    files=sorted(str(p.relative_to(root)) for p in (root/'src').rglob('*.py'))+[
        'scripts/run_relation_comparison.py','scripts/run_delivery_comparison.py',
        'scripts/relation_reasoning_preflight.py','scripts/plus_comparison_preflight.py',
        'scripts/build_requirement_knowledge.py','knowledge/analysis-method-v1.json']
    return {f:hashlib.sha256((root/f).read_bytes()).hexdigest() for f in files}


def workflow():
    return {'version':budget.VERSION,'implementation':implementation_hashes(),
        'configuration_by_unit':{u:[budget.expected_config(c,budget.seed(u)) for c in caps]
            for u,caps in budget.SCHEDULES.items()},'authorization':budget.AUTHORIZATION,
        'schema_recovery_authorization':recovery.AUTHORIZATION,'relation_v2_authorization':v2_window.AUTHORIZATION,
        'relation_v2_recalibration_authorization':recal.AUTHORIZATION,
        'formal_order':list(budget.FORMAL),'diagnostic_order':list(budget.DIAGNOSTIC)}


def freeze_workflow(path):
    value=workflow();save_new(Path(path),value)
    return {'workflow_sha256':digest(value),'api_calls':0}


def case_name(unit):
    if unit in {budget.CAL,budget.RETRY,budget.RECOVERY,budget.V2_CAL,budget.V2_RECAL}:return 'D'
    if unit==budget.FULL:return 'FULL'
    if unit in budget.DIAGNOSTIC:return 'DIAG'+unit[-1]
    return unit.split('-')[1].removesuffix('R')


def read_source(environment,path,name):
    if name=='FULL':
        source=FullSource(CatalogSource(environment));source.rules=source.original.rules
        return source
    source=CaseSource(environment,path)
    if source.case['case_id']!=name:raise ValueError('relation_case_identity')
    if name.startswith('DIAG'):
        # Evaluation-only non-manufacturing tasks must not inherit the base
        # manufacturing title/version. Clauses and rules remain literal input.
        source.specification['title']='数据需求核查任务'
        source.specification['version']='diagnostic-normal-spec-v1'
        source._snapshot=digest(source.specification)
        source.version=digest({'base':source.original.version,'case':source.case_hash,'specification':source.specification})
    return source


def knowledge(source,target):
    return KnowledgeCatalog(target/'knowledge/corpus.json',target/'knowledge/grants.json',role='ada',
        enterprise='gate-a-synthetic',as_of=source.rules['as_of'][:10],search_mode='lexical-v3')


def prepare(environment,workspace,inputs,workflow_path,scoring_sha256):
    if not budget.is_sha(scoring_sha256):raise ValueError('relation_scoring_hash_required')
    w=json.loads(Path(workflow_path).read_bytes())
    if w!=workflow():raise ValueError('relation_workflow_changed')
    authority();workspace=Path(workspace);workspace.mkdir(parents=True,exist_ok=False,mode=0o700)
    cases={}
    for path in sorted(Path(inputs).glob('*.json')):
        if path.name.endswith('.candidate.json'):continue
        name=path.stem
        if name not in {'D','U1','U2','DIAG1','DIAG2','DIAG3','DIAG4'}:raise ValueError('relation_case_identity')
        source=read_source(environment,path,name);target=workspace/name;target.mkdir(mode=0o700)
        save_new(target/'input.json',source.case)
        build_from_source(source,target/'knowledge','gate-a-synthetic')
        grants=target/'knowledge/grants.json';g=json.loads(grants.read_bytes())
        for doc in g['documents'].values():doc['cloud_roles']=['ada']
        grants.write_bytes(canonical(g));k=knowledge(source,target)
        cases[name]={'source_version':source.version,'case_sha256':source.case_hash,'knowledge_session':k.identity}
        if name.startswith('DIAG'):
            candidate=json.loads((Path(inputs)/(name+'.candidate.json')).read_bytes())
            if set(candidate)!={'classification','requirements'} or candidate['classification']!='supplied_diagnostic_candidate':
                raise ValueError('relation_diagnostic_candidate_contract')
            requirements=[DataRequirement.parse(r,{'S1','S2'}).record() for r in candidate['requirements']]
            validate_scope(requirements,{'deep_clause_ids':['S1','S2']})
            if len({r['id'] for r in requirements})!=len(requirements):raise ValueError('relation_diagnostic_duplicate')
            ids={r['id'] for r in requirements}
            if any(not set(r['dependencies'])<=ids or r['id'] in r['dependencies'] for r in requirements):
                raise ValueError('relation_diagnostic_dependencies')
            save_new(target/'candidate.json',candidate);cases[name]['candidate_sha256']=digest(candidate)
    if set(cases) not in ({'D'},{'D','U1','U2','DIAG1','DIAG2','DIAG3','DIAG4'}):raise ValueError('relation_case_set')
    source=read_source(environment,None,'FULL');target=workspace/'FULL';target.mkdir(mode=0o700)
    build_from_source(source,target/'knowledge','gate-a-synthetic')
    grants=target/'knowledge/grants.json';g=json.loads(grants.read_bytes())
    for doc in g['documents'].values():doc['cloud_roles']=['ada']
    grants.write_bytes(canonical(g));k=knowledge(source,target)
    cases['FULL']={'source_version':source.version,'case_sha256':digest(source.specification),'knowledge_session':k.identity}
    f={'workflow':w,'workflow_sha256':digest(w),'cases':cases,'scoring_sha256':scoring_sha256,
        'semantic_answers_in_runtime':False}
    save_new(workspace/'freeze.json',f)
    return {'freeze_sha256':digest(f),'workflow_sha256':digest(w),'api_calls':0}


def load(environment,workspace,unit):
    workspace=Path(workspace);f=json.loads((workspace/'freeze.json').read_bytes())
    if f['workflow']!=workflow() or f['workflow_sha256']!=digest(f['workflow']):
        raise ValueError('relation_workflow_changed')
    if unit in budget.PROTECTED and set(f['cases'])!={'D','U1','U2','DIAG1','DIAG2','DIAG3','DIAG4','FULL'}:
        raise ValueError('relation_formal_cases_incomplete')
    name=case_name(unit);target=workspace/name
    source=read_source(environment,target/'input.json',name);k=knowledge(source,target)
    expected={'source_version':source.version,'case_sha256':digest(source.specification) if unit==budget.FULL else source.case_hash,'knowledge_session':k.identity}
    if unit in budget.DIAGNOSTIC:
        expected['candidate_sha256']=digest(json.loads((target/'candidate.json').read_bytes()))
    if f['cases'][name]!=expected:raise ValueError('relation_case_or_permission_changed')
    return source,k,f


class RelationModel(ReadinessModel):
    def __init__(self,source,k,unit,run_id,transport,*,contract_version=contract.VERSION):
        super().__init__(budget.configuration(budget.SCHEDULES[unit][0],budget.seed(unit)),transport)
        self.contract_version=contract_version
        self.source=source;self.bind_knowledge(k);self.unit=unit;self.run_id=run_id
        self.allow_format_repair=unit==budget.CAL;self.projections=[];self.index=None

    def bind_request(self,request_id):
        self.index,self.correction,cap=budget.slot(self.run_id,self.unit,request_id)
        if self.config.max_input_tokens!=cap:raise ModelCallError('relation_position_config_changed')

    def _check_knowledge(self,envelope=None):
        super()._check_knowledge(envelope)
        try:
            self.source.check_unchanged()
            self.knowledge._doc('analysis-method','cloud');self.knowledge._doc('enterprise-rules','cloud')
        except (ValueError,PermissionError,OSError):raise ModelCallError('relation_material_changed') from None

    def project(self,envelope):
        if self.index is None:raise ModelCallError('relation_request_slot_unbound')
        n=len(self.source.specification['clauses'])
        if self.unit in budget.DIAGNOSTIC:phases=['relation_critique']
        elif budget.arm(self.unit)=='N':phases=['relation_plan']+['relation_draft']*n+['relation_critique','relation_repair']
        else:phases=['requirement_analysis','requirements','requirements','requirement_review','requirement_review']
        s=envelope['state']
        if envelope['role']!='ada' or s['phase']!=phases[self.index] or s.get('last_error'):
            raise ModelCallError('relation_request_phase_changed')
        if bool(s.get('format_feedback'))!=self.correction:raise ModelCallError('relation_feedback_slot_changed')
        spec={k:v for k,v in envelope['specification'].items() if k!='method_reference_design_convention'}
        if spec!=self.source.specification:raise ModelCallError('relation_source_projection_changed')
        payload=super().project(envelope)
        wire=len(json.dumps(payload,separators=(',',':')).encode());tokens=len(canonical(payload))+512
        # A runtime output can exceed the preflight fixtures. Fail closed without
        # silently truncating or spending to test a known overflowing request.
        if wire*10>self.config.max_input_bytes*9 or tokens*10>self.config.max_input_tokens*9:
            raise ModelCallError('relation_runtime_capacity_margin')
        self.projections.append({'phase':s['phase'],'slot':self.index,'format':self.correction,
            'payload_sha256':digest(payload),'request_bytes':wire,'conservative_input_tokens':tokens,
            'input_cap':self.config.max_input_tokens})
        return payload


def manifest(plan,source,k,freeze,unit,run_id):
    p=copy.deepcopy(plan);p['max_proposals_per_run']=len(budget.SCHEDULES[unit])
    m={'plan':p,'model_config':budget.expected_config(budget.SCHEDULES[unit][0],budget.seed(unit)),
        'budget_window':unit,'relation_run_id':run_id,'relation_authorization':budget.AUTHORIZATION,
        'relation_workflow_freeze':freeze['workflow_sha256'],'relation_experiment_freeze':digest(freeze),
        'relation_arm':budget.arm(unit),'relation_clause_ids':[c['id'] for c in source.specification['clauses']],
        'source_version':source.version,'reference_delivery':{'version':'reference-delivery-v1','arm':'B',
            'document_id':'analysis-method','document_sha256':digest(k.documents['analysis-method'])},
        'knowledge':{'session':k.identity,'max_calls':3},'requirement_analysis':True,'requirement_traceability':True,
        'clause_drafting':True,'clause_requirement_review':True,'analysis_reference_mode':'field_pointer_v2',
        'condition_review_mode':'counterexample_host_disposition_v2','validation_scope':{'deep_clause_ids':['S1','S2']}}
    if plan.get('schema_recovery_authorization') is not None:
        m['schema_recovery_authorization']=plan['schema_recovery_authorization']
    if plan.get('relation_v2_recalibration_authorization') is not None:
        m['relation_v2_recalibration_authorization']=plan['relation_v2_recalibration_authorization']
    if plan.get('relation_v2_authorization') is not None:
        m['relation_v2_authorization']=plan['relation_v2_authorization']
    if budget.arm(unit)=='N':
        m['relation_reasoning']='relation-reasoning-v2' if plan.get('relation_v2_authorization') else contract.VERSION
    if unit in budget.DIAGNOSTIC:m['diagnostic_input_sha256']=freeze['cases'][case_name(unit)]['candidate_sha256']
    return m


def complete_state(state,unit):
    if budget.arm(unit)=='N':return state.get('phase')=='relation_complete'
    return state.get('phase')=='discovery' and state.get('reviewed_clause_ids')==['S1','S2']



def export_initial_draft(source,store,target):
    """Persist the completed draft before any review step, including on resume."""
    state=store.load()
    if not state:return
    ids=[c['id'] for c in source.specification['clauses']]
    if state.get('drafted_clause_ids')!=ids:return
    path=target/'initial_draft.json'
    if path.exists():return
    # An interrupted proposal may already increment model_calls while its action
    # has not executed. Clause completion, not the counter alone, proves draft.
    if state.get('relation_initial_draft') is not None:
        requirements=state['relation_initial_draft']
    elif not state.get('reviewed_clause_ids'):
        requirements=state['requirements']
    else:raise ValueError('relation_initial_draft_missing_after_review')
    value={'requirements':requirements,'source_version':source.version,
        'classification':'actual_model_draft','formal_acceptance':False}
    temporary=target/'initial_draft.pending.json'
    temporary.write_bytes(canonical(value));temporary.replace(path)


def diagnostic(source,k,model,target,workspace,unit):
    version=model.model.contract_version
    candidate=json.loads((Path(workspace)/case_name(unit)/'candidate.json').read_bytes())
    reqs=[DataRequirement.parse(r,{'S1','S2'}).record() for r in candidate['requirements']]
    envelope={'role':'ada','specification':dict(source.specification,
        method_reference_design_convention=k.read_document('analysis-method',digest(k.documents['analysis-method']),audience='cloud')['document']),
        'state':{'phase':'relation_critique','relation_reasoning':version,
            'validation_scope':{'deep_clause_ids':['S1','S2']},'requirements':reqs,'requirements_sha256':digest(reqs),
            'known_evidence':[],'knowledge':{'session':k.identity,'max_calls':3},'calls_remaining':1},
        'observations':[],'documents':{}}
    raw,usage=model.propose(envelope,model.run_id+':ada:0','diagnostic')
    action=json.loads(raw)
    from ada.adapters.relation_reasoning import schema,requirement_shape
    if version=='relation-reasoning-v2':
        from ada.domain import relation_contract_v2 as validator
        # Native anyOf helps generation; host shape and semantic pointer checks
        # use the base contract, never the v1 shape walker on a v2 native schema.
        shape=validator.obj(reason=validator.txt(600),evidence_ids=validator.arr(validator.txt(),0),
            tool={'enum':['critique_relations']},
            parameters=validator.parameters_schema('critique_relations',requirement_shape()))
    else:
        validator=contract;shape=schema(envelope)['json_schema']['schema']
    validator.shape(action,shape)
    if action['tool']!='critique_relations':raise ValueError('relation_diagnostic_tool')
    p=action['parameters']
    if p['requirements_sha256']!=digest(reqs):raise ValueError('relation_stale_critique')
    receipt=validator.validate_critique(p['critique'],reqs,source.specification)
    result={'complete':True,'stop_reason':'DIAGNOSTIC_COMPLETE_NOT_ACCEPTED',
        'supplied_candidate':True,'requirements':reqs,'critique':p['critique'],'model_usage':usage}
    if version=='relation-reasoning-v2':result['critique_receipt']=receipt
    return result


def execute(environment,workspace,stage,unit,*,resume=False):
    if unit not in budget.SCHEDULES:raise ValueError('relation_unit_required')
    check_stage(stage)
    source,k,freeze=load(environment,workspace,unit);authority();plan=read_plan(stage)
    if plan['version']!=budget.VERSION:raise ValueError('relation_amendment_required')
    ledger=StageLedger(stage,plan);store=None;start=time.monotonic()
    try:
        target=Path(workspace)/'runs'/unit
        if resume:
            rows=[json.loads(r[0]) for r in ledger.db.execute('SELECT manifest FROM runs')
                if json.loads(r[0]).get('budget_window')==unit]
            if len(rows)!=1:raise ValueError('relation_resume_manifest_required')
            m=rows[0];path=target/'manifest.json'
            try:saved=json.loads(path.read_bytes())
            except (FileNotFoundError,json.JSONDecodeError):
                if path.exists():
                    backup=target/('manifest.truncated.'+hashlib.sha256(path.read_bytes()).hexdigest()+'.json')
                    if not backup.exists():backup.write_bytes(path.read_bytes())
                tmp=target/'manifest.recovering.json';tmp.write_bytes(canonical(m));tmp.replace(path)
            else:
                if saved!=m:raise ValueError('relation_resume_manifest_mismatch')
            store=ReadinessStore(target/'state',resume=m['relation_run_id'])
        else:
            target.mkdir(parents=True,exist_ok=False,mode=0o700);store=ReadinessStore(target/'state')
            m=manifest(plan,source,k,freeze,unit,store.run_id)
            ledger.register_run(store.run_id,m);save_new(target/'manifest.json',m)
        if (m['relation_experiment_freeze']!=digest(freeze) or m['source_version']!=source.version
            or m['relation_workflow_freeze']!=freeze['workflow_sha256'] or m['budget_window']!=unit):
            raise ValueError('relation_resume_identity_changed')
        if unit not in budget.DIAGNOSTIC:export_initial_draft(source,store,target)
        if resume and (target/'result.json').exists():
            report=json.loads((target/'result.json').read_bytes())
            if (report['run_id']!=store.run_id or report['unit']!=unit or report['run_usage']!=list(ledger.usage('run',store.run_id))):
                raise ValueError('relation_terminal_receipt_changed')
            if unit not in budget.DIAGNOSTIC:
                if report['complete']!=complete_state(store.load(),unit):raise ValueError('relation_terminal_state_changed')
                path=target/'initial_draft.json'
                actual=digest(json.loads(path.read_bytes())) if path.exists() else None
                if report.get('initial_draft_sha256')!=actual:raise ValueError('relation_initial_draft_changed')
            budget.record_terminal(ledger,store.run_id,report['complete'],digest(report))
            return dict(unit=unit,complete=report['complete'],api_calls=0,replayed_terminal=True)
        budget.check_unknowns(ledger)
        adapter=RelationModel(source,k,unit,store.run_id,HTTPSJSONTransport(),
            contract_version=m.get('relation_reasoning',contract.VERSION))
        model=StageAccountedModel(adapter,ledger,store.run_id,authority)
        if unit in budget.DIAGNOSTIC:
            try:report=diagnostic(source,k,model,target,workspace,unit)
            except (ModelCallError,ValueError) as exc:
                report={'complete':False,'stop_reason':getattr(exc,'category',str(exc)),
                    'supplied_candidate':True,'requirements':[]}
        else:
            for _ in range(len(budget.SCHEDULES[unit])+1):
                result=run(source,model,ReadinessTools(source,None,knowledge=k),store,m,offline_owner=True,pause_after=1)
                state=store.load();complete=complete_state(state,unit)
                export_initial_draft(source,store,target)
                print(json.dumps({'unit':unit,'phase':state['phase'],'model_calls':state['model_calls'],
                    'complete':complete,'stop_reason':result['stop_reason'],'stage_occupied_micros':ledger.usage()[3]}),flush=True)
                if complete or result['stop_reason']!='PAUSED_CHECKPOINT' or state.get('last_error'):break
            report={'complete':complete,'stop_reason':result['stop_reason'],'last_error':state.get('last_error'),
                'requirements':state['requirements'],'analysis_items':state.get('analysis_items',[]),'events':store.events()}
        initial=target/'initial_draft.json'
        if unit not in budget.DIAGNOSTIC:
            report['initial_draft_sha256']=digest(json.loads(initial.read_bytes())) if initial.exists() else None
        report.update(unit=unit,run_id=store.run_id,projections=adapter.projections,
            run_usage=ledger.usage('run',store.run_id),stage_usage=ledger.usage(),
            elapsed_segment_seconds=round(time.monotonic()-start,3),resumed=resume,
            workflow_sha256=freeze['workflow_sha256'],experiment_sha256=digest(freeze),
            formal_acceptance=False,semantic_quality='PENDING_INDEPENDENT_REVIEW')
        source.check_unchanged();save_new(target/'result.json',report)
        budget.record_terminal(ledger,store.run_id,report['complete'],digest(report))
        return {key:report[key] for key in ('unit','run_id','complete','stop_reason','run_usage','stage_usage')}
    finally:
        if store:store.close()
        ledger.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=('freeze-workflow','prepare','amend','amend-schema-recovery','amend-v2-window','amend-v2-recalibration','execute'))
    for name in ('environment','workspace','stage','inputs','workflow'):p.add_argument('--'+name,type=Path)
    p.add_argument('--scoring-sha256');p.add_argument('--unit',choices=tuple(budget.SCHEDULES));p.add_argument('--resume',action='store_true')
    a=p.parse_args()
    if a.command=='freeze-workflow':value=freeze_workflow(a.workflow)
    elif a.command=='prepare':value=prepare(a.environment,a.workspace,a.inputs,a.workflow,a.scoring_sha256 or '')
    elif a.command=='amend-v2-recalibration':
        check_stage(a.stage);authority();l=StageLedger(a.stage,read_plan(a.stage))
        try:l.amend_plan(recal.upgrade_plan(l.plan),recal.AUTHORIZATION);value={'version':l.plan['version'],'usage':l.usage(),'api_calls':0}
        finally:l.close()
    elif a.command=='amend-v2-window':
        check_stage(a.stage);authority();l=StageLedger(a.stage,read_plan(a.stage))
        try:l.amend_plan(v2_window.upgrade_plan(l.plan),v2_window.AUTHORIZATION);value={'version':l.plan['version'],'usage':l.usage(),'api_calls':0}
        finally:l.close()
    elif a.command=='amend-schema-recovery':
        check_stage(a.stage);authority();l=StageLedger(a.stage,read_plan(a.stage))
        try:l.amend_plan(recovery.upgrade_plan(l.plan),recovery.AUTHORIZATION);value={'version':l.plan['version'],'usage':l.usage(),'api_calls':0}
        finally:l.close()
    elif a.command=='amend':
        check_stage(a.stage);authority();l=StageLedger(a.stage,read_plan(a.stage))
        try:l.amend_plan(budget.upgrade_plan(l.plan),budget.AUTHORIZATION);value={'version':l.plan['version'],'usage':l.usage(),'api_calls':0}
        finally:l.close()
    else:
        if not a.unit:p.error('--unit required')
        if not os.environ.get('DASHSCOPE_API_KEY'):raise ValueError('credential_unavailable')
        value=execute(a.environment,a.workspace,a.stage,a.unit,resume=a.resume)
    print(json.dumps(value,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
