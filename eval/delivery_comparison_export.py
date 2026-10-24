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
        if set(value)&{'arm','group','run_id','cost','seed','trace','events','manifest','budget_window','sequence'}:
            raise ValueError('execution_metadata_in_business_input')
        for v in value.values():no_execution_metadata(v)
    elif isinstance(value,list):
        for v in value:no_execution_metadata(v)


def exact_keys(value, keys):
    if not isinstance(value,dict) or set(value)!=set(keys):
        raise ValueError('unexpected_business_or_rubric_field')


def check_normal(normal):
    exact_keys(normal,('version','classification','case_id','base_source_version','clauses','rules'))
    for clause in normal['clauses']:exact_keys(clause,('id','text'))
    rules=normal['rules']
    exact_keys(rules,('version','classification','as_of','actor','facts','limits','required_departments'))
    exact_keys(rules['actor'],('id','role','scope','version'))
    exact_keys(rules['limits'],('alignment_rounds','freshness_hours'))
    for fact in rules['facts']:exact_keys(fact,('id','text'))
    # Only these explicitly named containers can contain dictionaries.
    text_values=[normal[k] for k in ('version','classification','case_id','base_source_version')]
    text_values += [v for item in normal['clauses']+rules['facts'] for v in item.values()]
    text_values += [rules[k] for k in ('version','classification','as_of')]
    text_values += [rules['actor'][k] for k in ('id','role','version')]
    for items in (rules['actor']['scope'],rules['required_departments']):
        if not isinstance(items,list):raise ValueError('business_text_list_required')
        text_values += items
    if any(not isinstance(v,str) for v in text_values) or any(type(v) is not int for v in rules['limits'].values()):
        raise ValueError('unexpected_nested_business_metadata')


def check_blind_rubric(value):
    exact_keys(value,('version','classification','common_criteria','case_extensions','judgment'))
    if any(not isinstance(value[k],str) for k in ('version','classification')):
        raise ValueError('rubric_identity_shape')
    for criterion in value['common_criteria']:
        exact_keys(criterion,('id','label','required','basis','clauses','equivalence','severity'))
        if (any(not isinstance(v,str) for k,v in criterion.items() if k!='clauses')
                or not isinstance(criterion['clauses'],list) or any(not isinstance(v,str) for v in criterion['clauses'])):
            raise ValueError('rubric_criterion_shape')
    exact_keys(value['case_extensions'],('D','V1','V2'))
    for extensions in value['case_extensions'].values():
        for key,criterion in extensions.items():
            if key not in {f'K{i:02}' for i in range(1,12)}:raise ValueError('rubric_extension_key')
            if isinstance(criterion,str):continue
            exact_keys(criterion,('basis','equivalence','label','required','severity'))
            if any(not isinstance(v,str) for v in criterion.values()):raise ValueError('rubric_extension_shape')
    for item in value['judgment'].values():
        if not isinstance(item,str) and not (isinstance(item,list) and all(isinstance(v,str) for v in item)):
            raise ValueError('rubric_judgment_shape')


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
            check_normal(normal)
            if result['complete']:check_candidates(result['requirements'],result['analysis_items'])
            records[unit]=(normal,result)
    # The grader needs criteria, not experiment labels/costs/aggregation metadata.
    blind_rubric={k:rubric[k] for k in ('version','classification','common_criteria','case_extensions')}
    blind_rubric['judgment']={k:rubric['judgment'][k] for k in
        ('errors','quality_pass','status','evidence','incomplete_runs')}
    no_execution_metadata(blind_rubric)
    check_blind_rubric(blind_rubric)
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
