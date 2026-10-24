"""Explicit finite continuation of two pinned, unmodified pre-review checkpoints.

This is not the generic candidate-seed importer. Knowledge grants must be the
same current session; original event rows keep their original run IDs/lineage.
No semantic evaluator result, source record, or private diagnosis is read here.
"""
import argparse
import copy
import hashlib
import json
import os
import subprocess
from dataclasses import asdict
from pathlib import Path

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import CloudConfig, HTTPSJSONTransport
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import StageAccountedModel
from ada.agent.readiness import RunIdentity, context, run
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.state import gate_a_pilot_resume_budget as budget
from ada.tools.readiness import ReadinessTools
from scripts import run_rag_pilot as original
from scripts.rag_pilot_preflight import RequirementSlice


def authority():
    try:
        r=subprocess.run(['gh','api','repos/yuhong-zhang202/ADA/issues/comments/6377242159'],
                         capture_output=True,check=True,timeout=20)
        value=json.loads(r.stdout)
        if (value['user']['login']!='yuhong-zhang202' or value['html_url']!=budget.AUTHORIZATION['url']
                or hashlib.sha256(value['body'].encode()).hexdigest()!=budget.AUTHORIZATION['body_sha256']):
            raise ValueError()
    except (subprocess.SubprocessError,ValueError,KeyError):
        raise ValueError('continuation_authority_unverified') from None


def config():
    value=budget.expected_config()
    value['provider_parameters']=tuple(tuple(v) for v in value['provider_parameters'])
    return CloudConfig(**value)


def inputs(environment, workspace):
    source=RequirementSlice(CatalogSource(environment))
    k=KnowledgeCatalog(workspace/'knowledge/corpus.json',workspace/'knowledge/grants.json',
                       role='ada',enterprise='gate-a-synthetic',as_of=source.manifest['as_of'][:10])
    freeze=json.loads((workspace/'freeze.json').read_bytes())
    if (source.original.version!=original.SOURCE_VERSION
            or digest(source.specification)!=original.SPECIFICATION_HASH
            or freeze['knowledge_session']!=k.identity
            or freeze['scoring_sha256']!=original.SCORING_SHA256):
        raise ValueError('continuation_source_or_session_changed')
    source.check_unchanged()
    for doc in ('enterprise-rules','analysis-method'):k._doc(doc,'cloud')
    return source,k


def parent_state(parent, arm, source, knowledge, ledger):
    s=parent.load()
    rows=parent.connection.execute('SELECT * FROM events ORDER BY rowid').fetchall()
    expected=budget.PARENTS[arm+'_resume']
    if (parent.run_id!=expected['run_id'] or digest(s)!=expected['state_sha256']
            or digest(rows)!=expected['events_sha256']):
        raise ValueError('continuation_parent_changed')
    registered=ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(parent.run_id,)).fetchone()
    if not registered or json.loads(registered[0])!=s['manifest']:
        raise ValueError('continuation_parent_manifest_changed')
    paid=ledger.db.execute('SELECT status,error FROM requests WHERE run_id=?',(parent.run_id,)).fetchall()
    if paid!=[('SETTLED',None),('SETTLED',None)]:
        raise ValueError('continuation_parent_billing_not_settled')
    if (s['phase']!='requirement_review' or not s['done']
            or s['stop_reason']!='INCOMPLETE_MODEL_input_projection_too_large'
            or s['model_calls']!=2 or s['tool_calls']!=2 or s.get('knowledge_calls',0)
            or s.get('last_error') or s.get('pending_effect') or s.get('action')
            or s['gate_denials'] or s['source_version']!=source.version):
        raise ValueError('continuation_parent_not_safe_prefix')
    if (s['manifest'].get('pilot_freeze',{}).get('knowledge_session')!=knowledge.identity
            or (arm=='enhanced' and s['manifest'].get('knowledge',{}).get('session')!=knowledge.identity)):
        raise ValueError('continuation_parent_grants_changed')
    return s,rows


def child_state(s, plan, arm):
    state=copy.deepcopy(s);m=state['manifest'];window=arm+'_resume'
    m.update(plan=copy.deepcopy(plan),model_config=asdict(config()),budget_window=window,
             pilot_authorization=budget.AUTHORIZATION,pilot_parent=budget.PARENTS[window])
    m['plan']['max_proposals_per_run']=2+budget.ARMS[window]
    state.update(done=False,stop_reason=None)
    return json.loads(canonical(state))


def execute(environment,workspace,stage,arm, *, preflight=False):
    source,k=inputs(environment,workspace)
    old=original.read_plan(stage)
    plan=budget.upgrade_plan(old) if preflight else old
    if plan['version']!=budget.VERSION:raise ValueError('continuation_amendment_required')
    ledger=StageLedger(stage,old)
    parent=child=None
    try:
        budget.check_unknowns(ledger)
        parent=ReadinessStore(workspace/arm/'runs',resume=budget.PARENTS[arm+'_resume']['run_id'])
        s,rows=parent_state(parent,arm,source,k,ledger)
        state=child_state(s,plan,arm)
        model=original.PilotModel(config(),HTTPSJSONTransport(),source,k,arm)
        # Construct the complete request without transport; no dropped conditions.
        projection=model.project(context(source,state))
        if len(canonical(projection))+512>config().max_input_tokens:
            raise ValueError('continuation_input_reservation_insufficient')
        if preflight:
            return {'arm':arm,'api_calls':0,'parent_unchanged':True,
                    'projection_bytes':len(canonical(projection)), 'reservation':asdict(budget.AMOUNT),
                    'requirements':len(s['requirements'])}
        authority()
        target=workspace/(arm+'-resume');target.mkdir(exist_ok=False,mode=0o700)
        child=ReadinessStore(target/'runs')
        ledger.register_run(child.run_id,state['manifest'])
        child.connection.executemany('INSERT INTO events VALUES(?,?,?,?,?,?,?)',rows)
        child.connection.commit()
        child.append(RunIdentity(),'pilot_continuation',{
            'parent':budget.PARENTS[arm+'_resume'],'manifest':state['manifest'],
            'original_event_rows_retained':True,'formal_acceptance':False})
        child.save(state)
        original.save_new(target/'manifest.json',state['manifest'])
        accounted=StageAccountedModel(model,ledger,child.run_id,authority)
        tools=ReadinessTools(source,None,knowledge=k if arm=='enhanced' else None)
        for _ in range(budget.ARMS[arm+'_resume']):
            result=run(source,accounted,tools,child,state['manifest'],offline_owner=True,pause_after=1)
            state=child.load()
            complete=state['phase']=='discovery' and state.get('reviewed_clause_ids')==['S1']
            print(json.dumps({'arm':arm,'phase':state['phase'],'complete':complete,
                'stop_reason':result['stop_reason'],'run_usage':ledger.usage('run',child.run_id)}),flush=True)
            if complete or result['stop_reason']!='PAUSED_CHECKPOINT' or state.get('last_error'):break
        report={'arm':arm,'run_id':child.run_id,'parent':budget.PARENTS[arm+'_resume'],
                'complete_requirement_prefix':complete,'stop_reason':result['stop_reason'],
                'last_error':state.get('last_error'),'requirements':state['requirements'],
                'analysis_items':state['analysis_items'],'events':child.events(),
                'run_usage':ledger.usage('run',child.run_id),'stage_usage':ledger.usage(),
                'knowledge_calls':state.get('knowledge_calls',0),'formal_acceptance':False,
                'semantic_quality':'PENDING_INDEPENDENT_REVIEW'}
        if not complete and result['stop_reason']=='PAUSED_CHECKPOINT':report['stop_reason']='PILOT_CONTINUATION_LIMIT'
        parent_state(parent,arm,source,k,ledger)
        source.check_unchanged();k.check_current()
        original.save_new(target/'result.json',report)
        return {key:report[key] for key in ('arm','run_id','complete_requirement_prefix','stop_reason','run_usage','stage_usage')}
    finally:
        if parent:parent.close()
        if child:child.close()
        ledger.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=('preflight','amend','execute'))
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--stage',type=Path,required=True)
    p.add_argument('--arm',choices=('control','enhanced'))
    a=p.parse_args()
    if a.command=='amend':
        authority();old=original.read_plan(a.stage);ledger=StageLedger(a.stage,old)
        try:
            ledger.amend_plan(budget.upgrade_plan(old),budget.AUTHORIZATION)
            result={'version':ledger.plan['version'],'stage_usage':ledger.usage(),'api_calls':0}
        finally:ledger.close()
    else:
        if not a.arm:p.error('--arm required')
        if a.command=='execute' and not os.environ.get('DASHSCOPE_API_KEY'):raise ValueError('credential_unavailable')
        result=execute(a.environment,a.workspace,a.stage,a.arm,preflight=a.command=='preflight')
    print(json.dumps(result),flush=True)


if __name__=='__main__':main()
