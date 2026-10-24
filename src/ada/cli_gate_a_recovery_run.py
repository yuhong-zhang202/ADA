"""Approved single recovery window; normal Harness, source adapter and stage ledger."""
import argparse
import hashlib
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from ada.adapters.catalog import CatalogSource,canonical
from ada.adapters.cloud import CloudConfig,HTTPSJSONTransport,ModelCallError
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import run
from ada.state import gate_a_recovery_budget as budget
from ada.state.readiness_seed import load_candidate_seed
from ada.state.readiness_store import ReadinessStore
from ada.state.readiness_review import registered_acceptance_review
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools


def authority():
    from ada.cli_gate_a import authorization_json
    item=authorization_json('repos/yuhong-zhang202/ADA/issues/comments/6383389818','continuation_authorization_unavailable')
    if (item.get('user',{}).get('login')!='yuhong-zhang202'
            or item.get('html_url')!=budget.AUTHORIZATION['url']
            or item.get('issue_url')!='https://api.github.com/repos/yuhong-zhang202/ADA/issues/30'
            or hashlib.sha256(item.get('body','').encode()).hexdigest()!=budget.AUTHORIZATION['body_sha256']):
        raise ValueError('continuation_authorization_changed')


def read_plan(directory):
    path=directory/'gate-a-issue30.sqlite'
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError('original_stage_ledger_required')
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
        current=json.loads(db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0])
    sha=hashlib.sha256(json.dumps(current,sort_keys=True).encode()).hexdigest()
    if sha not in {budget.PRIOR_PLAN_SHA256,budget.PLAN_SHA256}:raise ValueError('recovery_plan_changed')
    return current


def configuration():
    c=budget.expected_config();c['provider_parameters']=tuple(tuple(x) for x in c['provider_parameters'])
    return CloudConfig(**c)


def projection_probe(source,manifest,seed):
    """Run the ordinary source replay and serialize the first request, never send."""
    class Capture:
        def __init__(self):self.size=None
        def propose(self,envelope,*unused):
            payload=ReadinessModel(configuration(),HTTPSJSONTransport()).project(envelope)
            self.size=len(canonical(payload))
            if self.size+512>configuration().max_input_tokens:raise ValueError('recovery_projection_too_large')
            raise ModelCallError('offline_projection_complete')
    capture=Capture()
    with TemporaryDirectory(prefix='ada-recovery-preflight-') as folder:
        store=ReadinessStore(Path(folder)/'runs')
        try:
            run(source,capture,ReadinessTools(source,None),store,manifest,candidate_seed=seed)
            state=store.load()
            if capture.size is None or state.get('candidate_query_cursor')!=len(seed['queries']):
                raise ValueError('recovery_preflight_source_replay_failed')
            return {'model_api_calls':0,'first_projection_bytes':capture.size,
                    'revalidated_source_queries':state['candidate_query_cursor'],'candidate_requirements':len(seed['requirements'])}
        finally:store.close()


def main(argv):
    from ada.cli_gate_a import (project_root,shared_stage,code_manifest,
                               APPROVED_VALIDATION_SCOPE,runner,save_report)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--runs',type=Path,required=True)
    p.add_argument('--parent-runs',type=Path,required=True)
    p.add_argument('--resume')
    p.add_argument('--apply-budget',action='store_true')
    p.add_argument('--execute',action='store_true')
    a=p.parse_args(argv)
    root=project_root();source=CatalogSource(a.environment)
    current=read_plan(shared_stage(root));ledger=StageLedger(shared_stage(root),current)
    store=None
    try:
        plan=current if current['version']==budget.VERSION else budget.upgrade_plan(current)
        manifest=code_manifest(root,source)
        manifest.update(plan=plan,plan_sha256=hashlib.sha256(canonical(plan)).hexdigest(),
            model_config=asdict(configuration()),budget_window=budget.WINDOW,
            recovery_review='requirement-recovery-v1',recovery_authorization=budget.AUTHORIZATION)
        seed=load_candidate_seed(a.parent_runs/budget.PARENT,source,ledger,validation_scope=APPROVED_VALIDATION_SCOPE)
        manifest['candidate_lineage']=seed['lineage'];manifest=json.loads(canonical(manifest))
        # Validate the planned window without changing the current ledger.
        from types import SimpleNamespace
        budget.run_model(SimpleNamespace(plan=plan),manifest);budget.check_unknowns(ledger)
        if not a.execute:
            if a.apply_budget:p.error('--apply-budget requires --execute after reviewed preflight')
            print(json.dumps(dict(projection_probe(source,manifest,seed),stage_usage=ledger.usage(),
                manifest=manifest),ensure_ascii=False));return
        authority()
        if current['version']!=budget.VERSION:
            if not a.apply_budget:raise ValueError('recovery_budget_amendment_required')
            ledger.amend_plan(plan,budget.AUTHORIZATION)
        elif a.apply_budget:raise ValueError('recovery_budget_already_applied')
        sandbox=runner(a.runs/'sandbox')
        store=ReadinessStore(a.runs,a.resume)
        ledger.register_run(store.run_id,manifest)
        model=StageAccountedModel(ReadinessModel(configuration(),HTTPSJSONTransport()),ledger,store.run_id,authority)
        result=run(source,model,ReadinessTools(source,sandbox,model),store,manifest,
                   candidate_seed=seed,acceptance_review=registered_acceptance_review)
        result['cost_estimate_and_reserved_usage']=ledger.usage()
        save_report(store.directory,result)
        print(json.dumps({'run_id':store.run_id,'stop_reason':result['stop_reason'],
            'stage_usage':ledger.usage(),'run_usage':ledger.usage('run',store.run_id),
            'report':str(store.directory/'report.json')},ensure_ascii=False))
    finally:
        if store:store.close()
        ledger.close()
