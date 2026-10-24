"""Host-only blind review packaging. No imports into ADA or provider requests."""
import hashlib
import json
import random
import sqlite3
from pathlib import Path

from eval.delivery_comparison import UNITS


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
            digest=hashlib.sha256(canonical(result)).hexdigest()
            row=db.execute('SELECT run_id,complete,receipt_sha256 FROM comparison_results WHERE unit=?',(unit,)).fetchone()
            if (row!=(result['run_id'],int(result['complete']),digest)
                    or manifest['comparison_freeze']!=hashlib.sha256(canonical(freeze)).hexdigest()):
                raise ValueError('terminal_receipt_or_freeze_mismatch')
            case=unit.split('-')[0].removesuffix('R')
            normal=json.loads((workspace/case/'input.json').read_bytes())
            if hashlib.sha256(canonical(normal)).hexdigest()!=rubric['case_hashes'][case]:
                raise ValueError('normal_case_changed')
            records[unit]=(normal,result)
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
    (destination/'rubric.json').write_bytes(rubric_raw)
    # Caller saves this privately; it must not be put in the blind review pack.
    return mapping
