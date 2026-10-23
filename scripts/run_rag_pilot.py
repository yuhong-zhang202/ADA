"""Bounded real-provider S1 pilot, using the original graph and shared stage ledger.

No fake transport, expected requirements, evaluation imports, retries or raw-data tools.
"""
import argparse
import copy
import hashlib
import json
import os
import sqlite3
import subprocess
from dataclasses import asdict
from pathlib import Path

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import CloudConfig, HTTPSJSONTransport, ModelCallError
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from ada.state.gate_a_pilot_budget import (VERSION, AUTHORIZATION, ARMS, expected_config,
                                         upgrade_plan, check_unknowns)
from ada.tools.readiness import ReadinessTools
from scripts.build_requirement_knowledge import build
from scripts.rag_pilot_preflight import RequirementSlice

SOURCE_VERSION='63fe9e320e97d1b87202b921f632be823c2d32fb58926bbde676abdc8d68671e'
SCORING_SHA256='1f336e24a34d60a6e54e45d56be41839b7636aa43fd3f539afb750d0bbf37d4f'
SPECIFICATION_HASH='dae98b8dadd34fdb2d66610a6f52571510e09e2078c1f79dc4b86a1e4b182879'


def authority():
    try:
        result=subprocess.run(['gh','api','repos/yuhong-zhang202/ADA/issues/comments/6376891417'],
                              capture_output=True,check=True,timeout=20)
        record=json.loads(result.stdout)
        if (record['user']['login']!='yuhong-zhang202' or record['html_url']!=AUTHORIZATION['url']
                or hashlib.sha256(record['body'].encode()).hexdigest()!=AUTHORIZATION['body_sha256']):
            raise ValueError('issue_authorization_changed')
    except (subprocess.SubprocessError,ValueError,KeyError):
        raise ValueError('issue_authorization_unverified') from None


def read_plan(directory):
    p=Path(directory)/'gate-a-issue30.sqlite'
    if p.is_symlink() or not p.is_file(): raise ValueError('original_stage_ledger_required')
    with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as db:
        return json.loads(db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0])


def config():
    value=expected_config(); value['provider_parameters']=tuple(tuple(v) for v in value['provider_parameters'])
    return CloudConfig(**value)


class PilotModel(ReadinessModel):
    def __init__(self, cfg, transport, source, knowledge, arm):
        super().__init__(cfg,transport)
        self.source=source;self.arm=arm
        self.bind_knowledge(knowledge)

    def _check_knowledge(self,envelope=None):
        super()._check_knowledge(envelope)
        try:
            self.source.check_unchanged()
            self.knowledge._doc('enterprise-rules','cloud')
            self.knowledge._doc('analysis-method','cloud')
        except (ValueError,PermissionError,OSError):
            raise ModelCallError('pilot_source_or_grant_changed') from None

    def project(self,envelope):
        # The shared graph normally permits one gate correction. This finite
        # experiment disallows it before projection/reservation/transport.
        if envelope['state'].get('last_error'):
            raise ModelCallError('pilot_no_retry_after_gate_or_tool_failure')
        if envelope['role']!='ada' or envelope['state']['phase'] not in {
                'requirement_analysis','requirements','requirement_review'}:
            raise ModelCallError('pilot_scope_exhausted')
        if envelope['specification']!=self.source.specification:
            raise ModelCallError('pilot_source_projection_changed')
        e=copy.deepcopy(envelope)
        if self.arm=='control':
            e['specification']['method_reference_design_convention']=copy.deepcopy(
                self.knowledge._doc('analysis-method','cloud'))
        return super().project(e)


def manifest(plan, arm, source, knowledge, freeze):
    p=copy.deepcopy(plan);p['max_proposals_per_run']=ARMS[arm]
    m={'plan':p,'model_config':asdict(config()),'budget_window':arm,'pilot_authorization':AUTHORIZATION,
       'pilot_freeze':freeze,'source_version':source.version,
       'requirement_analysis':True,'requirement_traceability':True,'clause_drafting':True,
       'clause_requirement_review':True,'analysis_reference_mode':'field_pointer_v2',
       'condition_review_mode':'counterexample_host_disposition_v2',
       'validation_scope':{'deep_clause_ids':['S1']}}
    if arm=='enhanced':m['knowledge']={'session':knowledge.identity,'max_calls':3}
    # Checkpoints deserialize JSON; normalize tuples before immutable comparison.
    return json.loads(canonical(m))


def save_new(path,value):
    with Path(path).open('xb') as handle:handle.write(canonical(value))


def prepare(environment, workspace, scoring_sha256):
    if scoring_sha256!=SCORING_SHA256:raise ValueError('scoring_freeze_hash_required')
    source=RequirementSlice(CatalogSource(environment))
    if source.original.version!=SOURCE_VERSION or digest(source.specification)!=SPECIFICATION_HASH:
        raise ValueError('pilot_frozen_source_changed')
    authority()
    workspace=Path(workspace);workspace.mkdir(parents=True,exist_ok=False,mode=0o700)
    build(environment,workspace/'knowledge','gate-a-synthetic')
    grants=workspace/'knowledge/grants.json'
    g=json.loads(grants.read_bytes())
    for entry in g['documents'].values():entry['cloud_roles']=['ada']
    grants.write_bytes(canonical(g))
    k=KnowledgeCatalog(workspace/'knowledge/corpus.json',grants,role='ada',
                       enterprise='gate-a-synthetic',as_of=source.manifest['as_of'][:10])
    freeze={'source_version':source.original.version,'specification_sha256':digest(source.specification),
            'knowledge_session':k.identity,'scoring_sha256':scoring_sha256,'authorization':AUTHORIZATION,
            'model_config':asdict(config()),'arms':ARMS,'semantic_answers_in_runtime':False}
    save_new(workspace/'freeze.json',freeze)
    return freeze


def execute(environment,workspace,stage,arm):
    workspace=Path(workspace)
    freeze=json.loads((workspace/'freeze.json').read_bytes())
    source=RequirementSlice(CatalogSource(environment))
    k=KnowledgeCatalog(workspace/'knowledge/corpus.json',workspace/'knowledge/grants.json',
                       role='ada',enterprise='gate-a-synthetic',as_of=source.manifest['as_of'][:10])
    if (freeze['authorization']!=AUTHORIZATION or freeze['source_version']!=source.original.version
            or freeze['scoring_sha256']!=SCORING_SHA256
            or source.original.version!=SOURCE_VERSION or digest(source.specification)!=SPECIFICATION_HASH
            or freeze['specification_sha256']!=digest(source.specification)
            or freeze['knowledge_session']!=k.identity or freeze['model_config']!=json.loads(canonical(asdict(config())))
            or freeze['arms']!=ARMS):
        raise ValueError('pilot_freeze_changed')
    authority()
    plan=read_plan(stage)
    if plan['version']!=VERSION:raise ValueError('pilot_amendment_required')
    ledger=StageLedger(stage,plan)
    store=None
    try:
        check_unknowns(ledger)
        # Persistent arm files and the ledger both prevent an implicit restart.
        arm_dir=workspace/arm;arm_dir.mkdir(exist_ok=False,mode=0o700)
        store=ReadinessStore(arm_dir/'runs')
        m=manifest(plan,arm,source,k,freeze)
        ledger.register_run(store.run_id,m)
        save_new(arm_dir/'manifest.json',m)
        model=StageAccountedModel(PilotModel(config(),HTTPSJSONTransport(),source,k,arm),
                                  ledger,store.run_id,authority)
        tools=ReadinessTools(source,None,knowledge=k if arm=='enhanced' else None)
        result=None
        for _ in range(ARMS[arm]):
            result=run(source,model,tools,store,m,offline_owner=True,pause_after=1)
            state=store.load()
            complete=state['phase']=='discovery' and state.get('reviewed_clause_ids')==['S1']
            progress={'arm':arm,'run_id':store.run_id,'phase':state['phase'],
                      'model_calls':state['model_calls'],'stop_reason':result['stop_reason'],
                      'complete_requirement_prefix':complete,'stage_usage':ledger.usage()}
            print(json.dumps(progress),flush=True)
            if complete or result['stop_reason']!='PAUSED_CHECKPOINT' or state.get('last_error'):
                break
        state=store.load()
        complete=state['phase']=='discovery' and state.get('reviewed_clause_ids')==['S1']
        report={'arm':arm,'run_id':store.run_id,'complete_requirement_prefix':complete,
                'stop_reason':result['stop_reason'] if complete or result['stop_reason']!='PAUSED_CHECKPOINT'
                              else ('PILOT_TOOL_FAILURE' if state.get('last_error') else 'PILOT_CALL_LIMIT'),
                'last_error':state.get('last_error'),'requirements':state['requirements'],
                'analysis_items':state.get('analysis_items',[]),'events':store.events(),
                'run_usage':ledger.usage('run',store.run_id),'stage_usage':ledger.usage(),
                'knowledge_calls':state.get('knowledge_calls',0),'formal_acceptance':False,
                'semantic_quality':'PENDING_INDEPENDENT_REVIEW'}
        source.check_unchanged()
        save_new(arm_dir/'result.json',report)
        return {key:report[key] for key in ('arm','run_id','complete_requirement_prefix','stop_reason','run_usage','stage_usage')}
    finally:
        if store:store.close()
        ledger.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=('prepare','amend','execute'))
    p.add_argument('--stage',type=Path,required=True)
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--scoring-sha256')
    p.add_argument('--arm',choices=tuple(ARMS))
    a=p.parse_args()
    if a.command=='prepare':result=prepare(a.environment,a.workspace,a.scoring_sha256 or '')
    elif a.command=='amend':
        authority();old=read_plan(a.stage);ledger=StageLedger(a.stage,old)
        try:
            ledger.amend_plan(upgrade_plan(old),AUTHORIZATION)
            result={'version':ledger.plan['version'],'stage_usage':ledger.usage(),'api_calls':0}
        finally:ledger.close()
    else:
        if a.arm is None:p.error('--arm required')
        if not os.environ.get('DASHSCOPE_API_KEY'):raise ValueError('credential_unavailable')
        result=execute(a.environment,a.workspace,a.stage,a.arm)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
