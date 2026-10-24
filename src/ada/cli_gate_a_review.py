"""Operator-only independent review handoff; no model calls or data PASS shortcut."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from ada.adapters.catalog import CatalogSource,canonical
from ada.domain.acceptance_plan import build_acceptance_candidate
from ada.state.readiness_store import ReadinessStore
from ada.state.readiness_review import begin_review,complete_review,review_packet


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>1048576:
        raise ValueError('unsafe_review_input')
    return path.read_bytes()


def _write(path,value):
    # Operator chooses a new output; never overwrite a historic review artifact.
    if any(p.is_symlink() for p in (path,*path.parents)):
        raise ValueError('unsafe_review_output')
    with path.open('x') as f:
        json.dump(value,f,ensure_ascii=False,indent=2)
        f.write('\n')


def verify_registered_run(root,store,state):
    from ada.cli_gate_a import shared_stage
    db=shared_stage(root)/'gate-a-issue30.sqlite'
    with sqlite3.connect(f'file:{db}?mode=ro',uri=True) as c:
        row=c.execute('SELECT manifest FROM runs WHERE id=?',(store.run_id,)).fetchone()
    if row is None or canonical(json.loads(row[0]))!=canonical(state['manifest']):
        raise ValueError('review_run_not_registered')
    # A changed runtime cannot attach a new review to an old formal run.
    for relative,expected in state['manifest']['code'].items():
        path=root/relative
        if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('review_code_changed')


def main(argv):
    from ada.cli_gate_a import project_root,shared_stage,check_approved_environment
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('operation',choices=['export','candidate','begin','complete'])
    p.add_argument('--environment',type=Path,required=True)
    p.add_argument('--runs',type=Path,default=Path('.local/gate-a/runs'))
    p.add_argument('--run-id',required=True)
    p.add_argument('--output',type=Path)
    p.add_argument('--mappings',type=Path)
    p.add_argument('--candidate',type=Path)
    p.add_argument('--task-id')
    p.add_argument('--report',type=Path)
    p.add_argument('--report-sha256')
    args=p.parse_args(argv)
    root=project_root();source=CatalogSource(args.environment)
    check_approved_environment(source)
    store=ReadinessStore(args.runs,args.run_id)
    try:
        state=store.load()
        if not state: raise ValueError('review_checkpoint_required')
        verify_registered_run(root,store,state)
        if args.operation=='export':
            if not args.output: p.error('export requires --output')
            _write(args.output,review_packet(source,state));result={'exported':str(args.output)}
        elif args.operation=='candidate':
            if not args.mappings or not args.output: p.error('candidate requires --mappings and --output')
            review_packet(source,state)  # Require the exact waiting checkpoint.
            candidate=build_acceptance_candidate(source,state['requirements'],state['plan'],json.loads(_read(args.mappings)))
            _write(args.output,candidate);result={'candidate_id':candidate['id']}
        elif args.operation=='begin':
            if not args.candidate or not args.task_id: p.error('begin requires --candidate and --task-id')
            event=begin_review(source,store,json.loads(_read(args.candidate)),args.task_id)
            result={'review_started_event':event}
        else:
            if not args.task_id or not args.report or not args.report_sha256:
                p.error('complete requires --task-id, --report and independently inspected --report-sha256')
            event=complete_review(source,store,args.task_id,_read(args.report),expected_report_sha256=args.report_sha256)
            result={'review_registered_event':event,'data_acceptance_performed':False}
        print(json.dumps(dict(result,model_api_calls=0)))
    finally:store.close()
