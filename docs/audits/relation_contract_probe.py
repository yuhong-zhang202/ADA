"""Read-only offline contract audit, neutral inputs, no API/ledger/environment.

A native-schema pass is not host or semantic acceptance. The negative probes
characterize the current contract; they do not authorize relaxing its checks.
Run: PYTHONPATH=src:. python docs/audits/relation_contract_probe.py
"""
import copy
import json
import socket
from types import SimpleNamespace

from ada.adapters.catalog import digest
from ada.adapters.relation_reasoning import schema
from ada.domain import relation_reasoning as c
from ada.domain.contracts import Action
from ada.state import relation_reasoning as workflow


def main():
    socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(AssertionError('network forbidden'))
    rules={'classification':'synthetic_business_rule','facts':[{'id':'RULE-Z','text':'A normal rule for the second task.'}]}
    spec={'clauses':[{'id':'TASK-A','text':'First normal clause has a beginning and an end.'},
                     {'id':'TASK-B','text':'Second normal clause refers to a normal rule.'}],
          'confirmed_business_reference':rules,'business_reference_provenance':{'source_sha256':digest(rules)}}
    source=SimpleNamespace(specification=spec)
    def operation(i):
        clause=spec['clauses'][i]
        return {'id':'OP'+str(i),'basis':{'clause_id':clause['id'],'quote':clause['text']},
                'action':'Neutral operation','input_facts':['Neutral input'],'computed_outputs':[],
                'applicability':'Synthetic interface check only.'}
    plan={'operations':[operation(0),operation(1)],'relations':[]}
    manifest={'relation_reasoning':c.VERSION,'validation_scope':{'deep_clause_ids':['TASK-A','TASK-B']},
              'plan':{'max_proposals_per_run':5}}
    state={'manifest':manifest,'phase':'relation_plan','requirements':[],'model_calls':0,
           'method_reference':{'id':'neutral-placeholder'},'tool_calls':0}
    results=[]
    def check(name,s,parameters,expected_host):
        candidate={'tool':c.PHASE_TO_TOOL[s['phase']],'parameters':parameters,'reason':'Neutral contract probe','evidence_ids':[]}
        try:c.shape(candidate,schema(workflow.context(source,s))['json_schema']['schema']);native='PASS'
        except ValueError as exc:native=str(exc)
        before=copy.deepcopy(s);target=copy.deepcopy(s)
        try:workflow.apply(target,Action.parse(candidate),spec);host='PASS'
        except ValueError as exc:
            host=str(exc);assert target==before,'failed action changed state'
        assert native=='PASS',(name,native)
        assert host==expected_host,(name,host,expected_host)
        results.append({'case':name,'native_schema':native,'host':host,'failed_action_atomic':True if host!='PASS' else None})
        return target
    drafted=check('valid_plan',state,{'plan':plan},'PASS')
    changed=copy.deepcopy(plan);changed['operations'][0]['basis']['quote']='First normal clause...an end.'
    check('ellipsis_in_quote',state,{'plan':changed},'relation_basis_missing')
    changed=copy.deepcopy(plan);changed['operations'][1]['basis']={'clause_id':'RULE-Z','quote':rules['facts'][0]['text']}
    check('normal_rule_instead_of_clause_basis',state,{'plan':changed},'relation_clause_coverage')
    def requirement(i,clause):
        return {'id':'REQ'+str(i),'capability':'Neutral capability','description':'Neutral requirement',
                'entities':['Neutral entity'],'information':['Neutral input'],'relationships':[],
                'freshness':'Unknown in this interface fixture','source_conditions':['Normal authority'],
                'dependencies':[],'acceptance':['Check input availability'],'criticality':'normal',
                'alternative':'Unknown in this interface fixture','specification_refs':[clause],'coverage':'deep'}
    batch=lambda n,clause,start=0:{'requirements':[requirement(i,clause) for i in range(start,start+n)],'mappings':[]}
    check('first_clause_schema_allows_40_host_reserves_1',drafted,batch(40,'TASK-A'),'clause_batch_slots_exhausted:max_new=39')
    many=check('first_clause_37_valid',drafted,batch(37,'TASK-A'),'PASS')
    check('second_clause_schema_allows_4_host_has_3',many,batch(4,'TASK-B',37),'clause_batch_slots_exhausted:max_new=3')
    first=check('first_clause_one_valid',drafted,batch(1,'TASK-A'),'PASS')
    second=check('second_clause_one_valid',first,batch(1,'TASK-B',1),'PASS')
    finding={'id':'ISSUE-X','kind':'missing_relation','basis':plan['operations'][0]['basis'],
             'requirement_quotes':[],'missing_or_unsupported':'Neutral alleged omission',
             'admissible_situation':'Neutral situation','affected_scope':'TASK-A'}
    check('missing_relation_without_requirement_quote',second,
          {'requirements_sha256':digest(second['requirements']),'critique':{'findings':[finding],'coverage_note':'Neutral probe'}},
          'relation_issue_reference_required')
    repair=check('empty_critique_valid',second,
                 {'requirements_sha256':digest(second['requirements']),'critique':{'findings':[],'coverage_note':'Neutral probe'}},'PASS')
    mappings=[{'item_id':op['id'],'targets':[{'requirement_id':'REQ'+str(i),'field':'information','quote':'Neutral input'}]}
              for i,op in enumerate(plan['operations'])]
    params={'requirements_sha256':digest(repair['requirements']),'plan_sha256':digest(plan),
            'critique_sha256':digest(repair['relation_critique']),'plan_updates':{'operations':[],'relations':[]},
            'updates':[],'mappings':mappings,'dispositions':[]}
    check('unchanged_repair_valid',repair,params,'PASS')
    changed=copy.deepcopy(params);changed['updates']=[requirement(0,'TASK-B')]
    check('existing_requirement_scope_change_is_forbidden',repair,changed,'requirement_revision_scope_changed:REQ0:specification_refs')
    changed=copy.deepcopy(params);changed['updates']=[requirement(0,'TASK-A')]
    changed['updates'][0]['information']=['Changed input']
    check('resubmitted_old_mapping_quote_must_match_new_definition',repair,changed,'relation_target_quote_missing')
    print(json.dumps({'scope':'neutral contract probes only, not semantic evaluation','api_calls':0,'ledger_access':False,
                      'production_code_changed':False,'cases':results},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
