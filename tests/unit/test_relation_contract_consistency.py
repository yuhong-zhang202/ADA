"""Neutral host/native audit vectors; export for a real JSON Schema validator.

No evaluation answer or paid transport. Native-only gaps are explicitly labelled
cross-output constraints, never counted as provider/host equivalence.
"""
import copy
import json
from types import SimpleNamespace
import pytest
from ada.adapters.catalog import digest
from ada.adapters.relation_reasoning import schema
from ada.adapters.relation_contract_v2 import INSTRUCTIONS
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement
from ada.state import relation_reasoning as workflow
from tests.unit.test_relation_contract_v2 import spec, state, req, plan


def vectors():
    specification=spec(); s=state(); rows=[]
    def add(name, parameters, host=True, native=True, change=None):
        before=copy.deepcopy(s)
        if change:change(parameters)
        envelope=workflow.context(SimpleNamespace(specification=specification),s)
        tool={'relation_plan':'plan_relations','relation_draft':'draft_related_requirements',
              'relation_critique':'critique_relations','relation_repair':'repair_relations'}[s['phase']]
        action={'tool':tool,'parameters':parameters,'reason':'Neutral audit vector','evidence_ids':[]}
        rows.append(dict(name=name,state=before,specification=specification,action=action,
            schema=schema(envelope)['json_schema']['schema'],host_expected=host,native_expected=native))
    p={'plan':plan()}
    add('plan-valid',copy.deepcopy(p))
    add('plan-blank',copy.deepcopy(p),False,True,lambda p:p['plan']['operations'][0].update(action=' \t\n'))
    add('plan-unknown-source',copy.deepcopy(p),False,False,lambda p:p['plan']['operations'][0]['basis'].update(source_ids=['UNKNOWN']))
    add('plan-duplicate-id',copy.deepcopy(p),False,True,lambda p:p['plan']['operations'][1].update(id=p['plan']['operations'][0]['id']))
    add('plan-missing-clause',copy.deepcopy(p),False,True,lambda p:p['plan']['operations'][1].update(clause_refs=['TASK-A']))
    add('plan-unknown-operation',copy.deepcopy(p),False,True,lambda p:p['plan']['relations'][0].update(operation_ids=['UNKNOWN']))
    add('plan-duplicate-source',copy.deepcopy(p),False,True,lambda p:p['plan']['operations'][0]['basis'].update(source_ids=['TASK-A','TASK-A']))
    workflow.apply(s,Action('plan_relations',p,'Test',[]),specification)
    for i,clause in enumerate(['TASK-A','TASK-B']):
        p={'requirements':[req(i,clause)],'mappings':[]}
        add('draft-'+clause,copy.deepcopy(p))
        add('draft-wrong-clause-'+clause,copy.deepcopy(p),False,False,lambda p:p['requirements'][0].update(specification_refs=['TASK-B' if i==0 else 'TASK-A']))
        add('draft-self-dependency-'+clause,copy.deepcopy(p),False,True,lambda p:p['requirements'][0].update(dependencies=[f'R{i}']))
        add('draft-empty-definition-'+clause,copy.deepcopy(p),False,False,lambda p:p['requirements'][0].update(information=[]))
        if i:add('draft-existing-id',copy.deepcopy(p),False,False,lambda p:p['requirements'][0].update(id='R0'))
        workflow.apply(s,Action('draft_related_requirements',p,'Test',[]),specification)
    finding={'id':'I','kind':'missing_relation','basis':{'source_ids':['TASK-A']},
        'requirement_targets':[{'requirement_id':'R0','field':'information','index':0}],
        'missing_or_unsupported':'Neutral possible omission','admissible_situation':'Neutral case','affected_scope':'TASK-A'}
    p={'requirements_sha256':digest(s['requirements']),'critique':{'findings':[finding],'coverage_note':'Neutral coverage'}}
    add('critique-valid',copy.deepcopy(p))
    for name,index,native in [('null',None,False),('negative',-1,False),('out-of-range',2,False),('boolean',True,False)]:
        add('critique-index-'+name,copy.deepcopy(p),False,native,lambda p,index=index:p['critique']['findings'][0]['requirement_targets'][0].update(index=index))
    add('critique-unknown-id',copy.deepcopy(p),False,False,lambda p:p['critique']['findings'][0]['requirement_targets'][0].update(requirement_id='UNKNOWN'))
    add('critique-required-target',copy.deepcopy(p),False,False,lambda p:p['critique']['findings'][0].update(requirement_targets=[]))
    add('critique-stale',copy.deepcopy(p),False,False,lambda p:p.update(requirements_sha256='0'*64))
    add('critique-entirely-missing',copy.deepcopy(p),True,True,lambda p:p['critique']['findings'][0].update(kind='missing_requirement',requirement_targets=[]))
    workflow.apply(s,Action('critique_relations',p,'Test',[]),specification)
    mappings=[{'item_id':x['id'],'targets':[{'requirement_id':'R0','field':'information','index':0}]} for kind in ('operations','relations') for x in s['relation_plan'][kind]]
    p={'requirements_sha256':digest(s['requirements']),'plan_sha256':digest(s['relation_plan']),
       'critique_sha256':digest(s['relation_critique']),'plan_updates':{'operations':[],'relations':[]},'updates':[],
       'mappings':mappings,'dispositions':[{'issue_id':'I','decision':'unresolved','basis':{'source_ids':['TASK-A']},
          'rationale':'Neutral unresolved finding','affected_requirement_ids':['R0']}]}
    add('repair-retain-unresolved',copy.deepcopy(p))
    changed=copy.deepcopy(p);changed['updates']=[dict(req(),description='Changed neutral definition')];changed['dispositions'][0]['decision']='accept'
    add('repair-actual-change',copy.deepcopy(changed))
    add('repair-immutable-coverage',copy.deepcopy(changed),False,False,lambda p:p['updates'][0].update(coverage='not_evaluated'))
    add('repair-immutable-refs',copy.deepcopy(changed),False,False,lambda p:p['updates'][0].update(specification_refs=['TASK-B']))
    add('repair-accept-no-target',copy.deepcopy(changed),False,False,lambda p:p['dispositions'][0].update(affected_requirement_ids=[]))
    add('repair-accept-no-change',copy.deepcopy(p),False,True,lambda p:p['dispositions'][0].update(decision='accept'))
    add('repair-missing-mapping',copy.deepcopy(p),False,True,lambda p:p['mappings'].pop())
    add('repair-duplicate-target',copy.deepcopy(p),False,True,lambda p:p['mappings'][0]['targets'].append(copy.deepcopy(p['mappings'][0]['targets'][0])))
    add('repair-missing-disposition',copy.deepcopy(p),False,False,lambda p:p.update(dispositions=[]))
    add('repair-unknown-disposition',copy.deepcopy(p),False,False,lambda p:p['dispositions'][0].update(issue_id='UNKNOWN'))
    return rows


@pytest.mark.parametrize('row',vectors(),ids=lambda r:r['name'])
def test_all_host_rules_are_atomic(row):
    s=copy.deepcopy(row['state']);before=copy.deepcopy(s);a=row['action']
    if row['host_expected']:
        result=workflow.apply(s,Action(a['tool'],a['parameters'],a['reason'],[]),row['specification'])
        assert result['formal_acceptance'] is False
    else:
        with pytest.raises(ValueError):workflow.apply(s,Action(a['tool'],a['parameters'],a['reason'],[]),row['specification'])
        assert s==before


def test_remaining_cross_output_constraints_are_disclosed():
    all_text=' '.join(INSTRUCTIONS.values())
    for phrase in ('no duplicates','share one namespace','strictly less','at most 40','actually changed','exactly one disposition','cannot refer to self'):
        assert phrase in all_text


if __name__=='__main__':
    import sys
    with open(sys.argv[1],'w') as f:json.dump(vectors(),f)


def test_no_search_style_patterns_or_silent_text_repair():
    # Standard JSON Schema searches; constrained decoders may match the whole
    # string. Every transmitted regex must accept representative valid strings
    # under BOTH interpretations. Free text must retain native length bounds,
    # never be reduced to a one-character grammar just to reject whitespace.
    import re
    for row in vectors():
        def walk(node):
            if isinstance(node,dict):
                if 'pattern' in node:
                    assert node['pattern'].startswith('^') and node['pattern'].endswith('$')
                    for value in ('R','req-s1-03','OP_123'):
                        assert re.search(node['pattern'],value) and re.fullmatch(node['pattern'],value)
                if node.get('type')=='string' and 'pattern' not in node:
                    assert node.get('minLength')==1 and node.get('maxLength',0)>1
                for child in node.values():walk(child)
            elif isinstance(node,list):
                for child in node:walk(child)
        walk(row['schema'])
