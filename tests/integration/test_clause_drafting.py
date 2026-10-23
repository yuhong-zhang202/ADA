"""Offline workflow regressions; scripted drafts do not establish semantic quality."""
import copy
import json
from dataclasses import replace
import pytest
from ada.agent.readiness import run
from ada.adapters.catalog import canonical
from ada.adapters.readiness_model import ReadinessModel
from ada.cli_gate_a import PLAN,APPROVED_VALIDATION_SCOPE
from ada.state.readiness_store import ReadinessStore
from tests.integration.test_gate_a_route import setup,requirements
from tests.unit.test_gate_a import config

MANIFEST={'requirement_analysis':True,'requirement_traceability':True,'clause_drafting':True,
          'execute_approved_plan':True,'validation_scope':APPROVED_VALIDATION_SCOPE}

class ClauseModel:
    def __init__(self,source,attack=None):
        self.source,self.attack=source,attack;self.calls=0;self.bounds=[];self.drafted=[]
        self.adapter=ReadinessModel(replace(config(),max_input_bytes=PLAN['max_input_bytes'],max_input_tokens=PLAN['max_input_tokens']),None)
    def propose(self,envelope,*args):
        self.calls+=1;s=envelope['state'];phase=s['phase'];before=canonical(envelope)
        payload=self.adapter.project(envelope);assert canonical(envelope)==before
        self.bounds.append(len(canonical(payload))+512)
        refs=[e['id'] for e in s['known_evidence']][-1:]
        if phase=='requirement_analysis':
            assert not s['requirements'] and s['discovery'] is None and not refs
            tool='analyze_requirements';p={'analyses':[{'clause_id':c['id'],'decisions_or_actions':['Operation before decision'],
                'necessary_inputs':['Observable input for '+c['id']],'draft_gaps':[],'unsupported_assumptions':[]}
                for c in self.source.specification['clauses']]}
        elif phase=='requirements':
            assert s['discovery'] is None
            c=s['current_clause']['id'];self.drafted.append(c)
            assert all(x['clause_id']==c for x in s['analysis_items'])
            r=copy.deepcopy(requirements()[0]);r.update(id='R-'+c,specification_refs=[c],dependencies=[],
                coverage='deep' if c in APPROVED_VALIDATION_SCOPE['deep_clause_ids'] else 'not_evaluated',
                information=['Observable input for '+c])
            links=[{'analysis_id':x['id'],'requirement_id':r['id'],'quote':r['information'][0]} for x in s['analysis_items']]
            tool='draft_requirements';p={'requirements':[r],'resolutions':links,'exclusions':[]}
            if s['drafted_clause_ids'] and self.attack:
                if self.attack=='skip':tool,p='discover_sources',{}
                elif self.attack=='overwrite':r['id']=s['requirements'][0]['id']
                elif self.attack=='wrong_clause':r['specification_refs']=[s['drafted_clause_ids'][0]]
                elif self.attack=='missing_link':p['resolutions']=[]
                elif self.attack=='future_dependency':r['dependencies']=['NotDraftedYet']
                elif self.attack=='rewrite_prior_link':p['resolutions'].append({'analysis_id':'A1','requirement_id':s['requirements'][0]['id'],'quote':'Observable input for S1'})
                elif self.attack=='exhaust_slots':p['requirements']=[dict(r,id=f'New{i}') for i in range(20)]
        elif phase=='discovery':
            assert len(s['drafted_clause_ids'])==len(self.source.specification['clauses'])
            tool,p='discover_sources',{}
        else:
            inspected={e['parameters']['source'] for e in s['known_evidence'] if e['tool']=='inspect_source'}
            todo=[x['id'] for x in s['discovery']['sources'] if x['id'] not in inspected]
            if todo:tool,p='inspect_source',{'source':todo[0],'where':{}}
            elif s['requirements_review_required']:
                tool,p='refine_requirements',{'requirements':[r for r in s['requirements'] if r['coverage']=='deep'],
                                            'resolutions':[],'exclusions':[]}
            else:
                tool,p='align_plan',{'questions':['Confirm permitted view'],
                    'bindings':{r['id']:[c['id'] for c in s['discovery']['acceptance_catalog']['checks']] for r in s['requirements'] if r['coverage']=='deep'},
                    'mapping_source':'identities','data_sources':[x['id'] for x in s['discovery']['sources'] if x['id']!='identities'],'unresolved':[]}
        return json.dumps({'tool':tool,'parameters':p,'reason':'Resolve required inputs in this phase','evidence_ids':refs}),{'offline':True}


@pytest.mark.parametrize('resume',[False,True])
def test_analysis_before_append_only_clause_drafting_and_actual_file_acceptance(tmp_path,resume):
    source,runner,tools,store,_=setup(tmp_path);model=ClauseModel(source)
    if resume:
        run(source,model,tools,store,MANIFEST,offline_owner=True,pause_after=4)
        saved=store.load();assert len(saved['drafted_clause_ids'])==3 and not saved['discovered']
        original=copy.deepcopy(saved['requirements']);run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,MANIFEST,offline_owner=True)
    assert model.drafted==[c['id'] for c in source.specification['clauses']]
    assert len(store.load()['requirements'])==8 and len(result['analysis_resolution']['resolutions'])==8
    if resume:assert store.load()['requirements'][:3]==original
    assert model.calls==18 and max(model.bounds)<PLAN['max_input_tokens']
    assert result['after']['passed'] and runner.calls==1
    assert all(r['outcome']=='INCOMPLETE' for r in result['requirements'] if r['coverage']=='deep')
    assert not result['analysis_resolution']['semantic_acceptance'] and not result['whole_target_ready']
    store.close()


@pytest.mark.parametrize('attack',['skip','overwrite','wrong_clause','missing_link','future_dependency','rewrite_prior_link','exhaust_slots'])
def test_partial_draft_cannot_skip_clauses_overwrite_prior_or_lose_links(tmp_path,attack):
    source,runner,tools,store,_=setup(tmp_path);model=ClauseModel(source,attack)
    result=run(source,model,tools,store,MANIFEST,offline_owner=True)
    assert not store.load()['discovered'] and runner.calls==0 and result['after'] is None
    assert store.load()['drafted_clause_ids']==['S1'] and len(store.load()['requirements'])==1
    assert len(store.load()['analysis_resolution']['resolutions'])==1
    store.close()


def test_batch_mode_cannot_disable_analysis_or_trace(tmp_path):
    source,runner,tools,store,_=setup(tmp_path);model=ClauseModel(source)
    for key in ('requirement_analysis','requirement_traceability'):
        with pytest.raises(ValueError,match='requires_analysis_and_traceability'):
            run(source,model,tools,store,dict(MANIFEST,**{key:False}),offline_owner=True)
    assert model.calls==0 and runner.calls==0
    store.close()


def test_real_run17_invalid_drafts_remain_rejected_with_actionable_feedback():
    from pathlib import Path
    from ada.domain.readiness import DataRequirement,tool_contract
    from ada.domain.requirement_drafting import append_clause_batch
    receipt=json.loads((Path(__file__).resolve().parents[2]/'docs/reports/gate_a_run17.json').read_text())
    spec={'clauses':[{'id':f'S{i}'} for i in range(1,9)]}
    attempts=[x['parameters']['requirements'] for x in receipt['actions'] if x['tool']=='draft_requirements']
    parsed=[DataRequirement.parse(r,{c['id'] for c in spec['clauses']}).record() for r in attempts[0]]
    with pytest.raises(ValueError,match='clause_batch_scope'):
        append_clause_batch(spec,APPROVED_VALIDATION_SCOPE,[],[],parsed)
    for r in attempts[1]:
        with pytest.raises(ValueError,match='requirement_text:alternative:expected_1_to_800_characters'):
            DataRequirement.parse(r,{c['id'] for c in spec['clauses']})
    contract=tool_contract('draft_requirements',True,True)['requirements']
    assert 'never use an empty string' in contract and 'in current_clause; deep' in contract
    assert 'in the specification; deep' not in contract


@pytest.mark.parametrize('deep',[True,False])
def test_clause_shape_is_derived_from_current_input_and_normal_scope_is_retained(deep):
    from ada.adapters.readiness_schema import requirement_schema
    envelope={'state':{'phase':'requirements','clause_drafting':True,'current_clause':{'id':'arbitrary-clause'},
                       'validation_scope':{'deep_clause_ids':['arbitrary-clause'] if deep else ['other']}}}
    schema=requirement_schema(envelope);fields=schema['properties']
    assert fields['specification_refs']=={'type':'array','minItems':1,'maxItems':1,'items':{'const':'arbitrary-clause'}}
    assert fields['coverage']=={'const':'deep' if deep else 'not_evaluated'}
    assert fields['alternative']['minLength']==1
    envelope['state']['phase']='investigation'
    schema=requirement_schema(envelope)
    assert schema['properties']['coverage']=={'enum':['deep','not_evaluated']}
    assert 'allOf' in schema  # refinement can still cover multiple authorized clauses
