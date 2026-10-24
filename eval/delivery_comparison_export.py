"""Host-only blind review packaging. No imports into ADA or provider requests."""
import hashlib
import json
import random
import sqlite3
from pathlib import Path

from eval.delivery_comparison import UNITS

REQUIREMENT_TEXT = {'id','version','capability','description','freshness','criticality','alternative','coverage'}
REQUIREMENT_LIST = {'entities','information','relationships','source_conditions','dependencies','acceptance','specification_refs'}


def check_candidates(requirements, analyses):
    if not isinstance(requirements,list) or not isinstance(analyses,list):
        raise ValueError('candidate_list_required')
    for r in requirements:
        if (not isinstance(r,dict) or set(r)!=REQUIREMENT_TEXT|REQUIREMENT_LIST
                or any(not isinstance(r[k],str) for k in REQUIREMENT_TEXT)
                or any(not isinstance(r[k],list) or any(not isinstance(v,str) for v in r[k]) for k in REQUIREMENT_LIST)):
            raise ValueError('unexpected_candidate_metadata_or_shape')
    for a in analyses:
        if not isinstance(a,dict) or set(a)!={'id','clause_id','kind','text'} or any(not isinstance(v,str) for v in a.values()):
            raise ValueError('unexpected_analysis_metadata_or_shape')


def no_execution_metadata(value):
    if isinstance(value,dict):
        if set(value)&{'arm','group','run_id','cost','seed','trace','events','manifest','budget_window'}:
            raise ValueError('execution_metadata_in_business_input')
        for v in value.values():no_execution_metadata(v)
    elif isinstance(value,list):
        for v in value:no_execution_metadata(v)


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()


def export(workspace, ledger_path, rubric_path, destination, seed):
    workspace, destination = Path(workspace), Path(destination)
    rubric_raw=Path(rubric_path).read_bytes(); rubric=json.loads(rubric_raw)
    freeze=json.loads((workspace/'freeze.json').read_bytes())
    if hashlib.sha256(rubric_raw).hexdigest()!=freeze['scoring_sha256']:
        raise ValueError('rubric_changed_after_freeze')
    records={}
    with sqlite3.connect(Path(ledger_path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        for unit in UNITS:
            folder=workspace/'runs'/unit
            result=json.loads((folder/'result.json').read_bytes())
            manifest=json.loads((folder/'manifest.json').read_bytes())
            if type(result['complete']) is not bool:
                raise ValueError('completion_must_be_boolean')
            digest=hashlib.sha256(canonical(result)).hexdigest()
            row=db.execute('SELECT run_id,complete,receipt_sha256 FROM comparison_results WHERE unit=?',(unit,)).fetchone()
            trusted=db.execute('SELECT manifest FROM runs WHERE id=?',(result['run_id'],)).fetchone()
            if (row!=(result['run_id'],int(result['complete']),digest)
                    or not trusted or json.loads(trusted[0])!=manifest
                    or manifest['comparison_freeze']!=hashlib.sha256(canonical(freeze)).hexdigest()):
                raise ValueError('terminal_receipt_or_freeze_mismatch')
            case=unit.split('-')[0].removesuffix('R')
            normal=json.loads((workspace/case/'input.json').read_bytes())
            if hashlib.sha256(canonical(normal)).hexdigest()!=rubric['case_hashes'][case]:
                raise ValueError('normal_case_changed')
            no_execution_metadata(normal)
            check_candidates(result['requirements'],result['analysis_items'])
            records[unit]=(normal,result)
    # The grader needs criteria, not experiment labels/costs/aggregation metadata.
    blind_rubric={k:rubric[k] for k in ('version','classification','common_criteria','case_extensions')}
    blind_rubric['judgment']={k:rubric['judgment'][k] for k in
        ('errors','quality_pass','status','evidence','incomplete_runs')}
    no_execution_metadata(blind_rubric)
    # Validate the complete set before creating any external review package.
    destination.mkdir(parents=True,exist_ok=False,mode=0o700)
    order=list(UNITS);random.Random(seed).shuffle(order)
    mapping={}
    for index,unit in enumerate(order,1):
        label=f'Sample{index:02}';mapping[label]=unit
        normal,result=records[unit]
        candidate={'anonymous_id':label,'complete':result['complete'],
            'normal_input':normal,'requirements':result['requirements'] if result['complete'] else [],
            'analysis_items':result['analysis_items'] if result['complete'] else [],
            'incomplete_not_semantically_scored':not result['complete']}
        (destination/(label+'.json')).write_bytes(canonical(candidate))
    (destination/'rubric.json').write_bytes(canonical(blind_rubric))
    # Caller saves this privately; it must not be put in the blind review pack.
    return mapping
