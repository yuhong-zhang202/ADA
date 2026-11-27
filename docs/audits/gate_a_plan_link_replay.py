"""Offline diagnostic prototype. Historical input is read-only; variants are simulated."""
import argparse
import copy
import hashlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3

from ada.adapters import relation_representation as wire
from ada.domain import relation_contract_v2 as contract, source_obligations


def diagnose(parameters):
    ops = parameters['plan']['operations']
    issues = []
    for row in parameters['source_obligations']:
        if row['applicability'] != 'applies':
            continue
        source = row['source_id']
        if not row['operation_ids']:
            issues.append(dict(source=source, missing='selected_operation',
                declared_coverage=[op['id'] for op in ops if source in op['clause_refs']],
                declared_basis=[op['id'] for op in ops if source in op['basis']['source_ids']]))
        if not any(row[key] for key in ('available_facts', 'required_facts', 'computed_outputs')):
            issues.append(dict(source=source, missing='facts_or_outputs'))
    return issues


def replay(ledger, runs, receipt):
    run = receipt['run_id']
    def read(path, query):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            return db.execute(query, (run,) if path == ledger else ()).fetchone()[0]
    raw = read(ledger, "select response from requests where run_id=? and role='ada' order by rowid limit 1")
    assert hashlib.sha256(raw.encode()).hexdigest() == receipt['response_sha256']
    spec = json.loads(read(runs/run/'state.sqlite', "select payload from events where kind='use_case' order by rowid limit 1"))
    env = dict(specification=spec, state=dict(phase='relation_plan', requirements=[],
        normal_source_ids=list(contract.sources(spec)), relation_representation=wire.SOURCE_EDGES_VERSION))
    original = json.loads(raw)

    def check(response):
        pars = wire.output_from_wire(response, env)['parameters']
        contract.validate_plan(pars['plan'], spec)
        issues = diagnose(pars)
        try:
            source_obligations.bind_rows('plan_relations', pars['source_obligations'], pars, spec, [])
        except ValueError as err:
            return str(err), issues
        return 'STRUCTURE_ACCEPTED', issues

    rejected, issues = check(original)
    assert rejected == 'normal_source_obligation_required'
    assert issues and all(i['missing']=='selected_operation' and len(i['declared_coverage'])>=2 for i in issues)
    variants = {}
    for label, pick, role in [('first_reference',0,1),('last_reference',-1,1),('basis_only',0,0)]:
        response = copy.deepcopy(original)
        for issue in issues:
            op = next(op for op in response['parameters']['plan']['operations'] if op['id']==issue['declared_coverage'][pick])
            op['basis']['sources'][issue['source']] = role
        decision, remaining = check(response)
        assert decision == ('STRUCTURE_ACCEPTED' if role else rejected)
        variants[label] = dict(decision=decision,diagnostics=remaining)
    # A valid edge cannot supply absent business content.
    for row in response['parameters']['obligations']:
        for field in ('available','required','outputs'):
            row[field]=[]
    _, empty = check(response)
    assert any(i['missing']=='facts_or_outputs' for i in empty)
    control = dict(plan={'operations':[dict(id='step', clause_refs=['goal'], basis={'source_ids':['rule']})]},
                   source_obligations=[dict(source_id='rule', applicability='applies', operation_ids=[],
                       available_facts=['fact'], required_facts=[], computed_outputs=[])])
    assert diagnose(control) == [dict(source='rule', missing='selected_operation',
                                      declared_coverage=[], declared_basis=['step'])]
    return dict(renamed_rule_control=True, run_id=run, raw_sha256=receipt['response_sha256'], original_error=rejected,
                original_diagnostics=issues, simulated=variants, empty_content_diagnosed=True,
                api_calls=0, semantic_acceptance=False)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('ledger','runs','receipt'):
        p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(replay(a.ledger,a.runs,json.loads(a.receipt.read_bytes())),indent=2))
