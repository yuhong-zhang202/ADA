"""Zero-API host handoff for recovery review and explicit owner deferral."""
import argparse
import json
from pathlib import Path
from ada.adapters.catalog import CatalogSource
from ada.cli_gate_a_review import _read,_write,verify_registered_run
from ada.state.readiness_store import ReadinessStore
from ada.state import readiness_recovery as recovery


def verify_knowledge(source,state,corpus,grants,enterprise):
    config=state['manifest'].get('knowledge')
    if config is None:
        if any((corpus,grants,enterprise)):raise ValueError('recovery_unexpected_knowledge')
        return
    if not all((corpus,grants,enterprise)):raise ValueError('recovery_current_knowledge_required')
    from ada.adapters.knowledge import KnowledgeCatalog,KNOWLEDGE_TOOLS
    knowledge=KnowledgeCatalog(corpus,grants,role='ada',enterprise=enterprise,
                               as_of=source.manifest['as_of'][:10])
    if knowledge.identity!=config['session']:raise ValueError('recovery_knowledge_changed')
    knowledge.check_current()
    for e in state['evidence']:
        if e['tool'] in KNOWLEDGE_TOOLS or e['observation'].get('knowledge_session'):
            knowledge.validate_observation(e['observation'])


def main(argv):
    from ada.cli_gate_a import project_root,check_approved_environment
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation',choices=('export','begin','complete','authorize-deferral'))
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--runs',type=Path,required=True)
    p.add_argument('--run-id',required=True)
    p.add_argument('--task-id')
    p.add_argument('--output',type=Path)
    p.add_argument('--report',type=Path)
    p.add_argument('--report-sha256')
    p.add_argument('--owner-authorization',type=Path)
    p.add_argument('--knowledge-corpus',type=Path)
    p.add_argument('--knowledge-grants',type=Path)
    p.add_argument('--knowledge-enterprise')
    a=p.parse_args(argv);source=CatalogSource(a.environment);check_approved_environment(source)
    store=ReadinessStore(a.runs,a.run_id)
    try:
        state=store.load()
        if not state:raise ValueError('recovery_checkpoint_required')
        verify_registered_run(project_root(),store,state)
        verify_knowledge(source,state,a.knowledge_corpus,a.knowledge_grants,a.knowledge_enterprise)
        if a.operation=='export':
            if not a.output:p.error('--output required')
            _write(a.output,recovery.packet(source,state));result={'exported':str(a.output)}
        elif a.operation=='begin':
            if not a.task_id:p.error('--task-id required')
            result={'started_event':recovery.begin(source,store,a.task_id)}
        elif a.operation=='complete':
            if not a.task_id or not a.report or not a.report_sha256:p.error('--task-id, --report and --report-sha256 required')
            result={'registered_event':recovery.complete(source,store,a.task_id,_read(a.report),a.report_sha256)}
        else:
            if not a.owner_authorization:p.error('--owner-authorization required; operator must have observed specific owner approval')
            result={'deferral_event':recovery.authorize_deferral(source,store,json.loads(_read(a.owner_authorization)))}
        print(json.dumps(dict(result,model_api_calls=0,data_acceptance_performed=False)))
    finally:store.close()
