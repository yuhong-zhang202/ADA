"""Candidate analysis trace cannot vanish during revision or act as semantic acceptance."""
import copy
import json
from pathlib import Path
import pytest
from ada.domain.requirement_trace import analysis_items,resolve_analysis
from tests.integration.test_gate_a_route import requirements


def example():
    reqs=requirements()
    analysis=[{'clause_id':'S1','necessary_inputs':['A deadline input'],
        'draft_gaps':['Time basis missing'],'unsupported_assumptions':['A live clock is installed']}]
    items=analysis_items(analysis)
    reqs[0]['information']=['Deadline date and time basis']
    reqs[0]['source_conditions']=['Availability of clock access is unknown']
    links=[{'analysis_id':x['id'],'requirement_id':'R1','quote':reqs[0]['information'][0]} for x in items[:2]]
    links.append({'analysis_id':'A3','requirement_id':'R1','quote':reqs[0]['source_conditions'][0]})
    spec={'clauses':[{'id':'S1','text':'Assess the deadline using authorized facts.'}]}
    return items,reqs,spec,links


def test_trace_survives_unrelated_edit_but_not_lost_condition():
    items,reqs,spec,links=example()
    trace=resolve_analysis(items,reqs,spec,links,[])
    changed=copy.deepcopy(reqs);changed[0]['description']='More precise description'
    updated=resolve_analysis(items,changed,spec,[],[],trace)
    assert updated['requirements_version']!=trace['requirements_version']
    assert updated['resolutions']==trace['resolutions'] and not updated['semantic_acceptance']
    changed[0]['information']=['Only a deadline date']
    with pytest.raises(ValueError,match='quote_stale'):
        resolve_analysis(items,changed,spec,[],[],trace)
    corrected=[dict(x,quote='Only a deadline date') for x in links[:2]]
    updated=resolve_analysis(items,changed,spec,corrected,[],trace)
    # Even structurally valid but semantically insufficient links cannot sign PASS.
    assert updated['structural_links_checked'] and updated['semantic_acceptance'] is False


@pytest.mark.parametrize('attack',['omission','duplicate','unknown','wrong_clause','fragment','fake_spec'])
def test_invalid_trace_cannot_silently_remove_analysis(attack):
    items,reqs,spec,links=example();exclusions=[]
    if attack=='omission':links.pop()
    elif attack=='duplicate':links.append(links[0])
    elif attack=='unknown':links[0]['analysis_id']='invented'
    elif attack=='wrong_clause':links[0]['requirement_id']='R2'
    elif attack=='fragment':links[0]['quote']='date'
    elif attack=='fake_spec':
        links.pop();exclusions=[{'analysis_id':'A3','specification_quote':'An assumed live clock','reason':'Unsupported'}]
    with pytest.raises(ValueError):resolve_analysis(items,reqs,spec,links,exclusions)


def test_mistaken_analysis_can_be_explicitly_excluded_with_specification_evidence():
    items,reqs,spec,links=example()
    exclusion={'analysis_id':'A3','specification_quote':'using authorized facts','reason':'Specification does not promise a live clock.'}
    trace=resolve_analysis(items,reqs,spec,links[:2],[exclusion])
    assert trace['exclusions']==[exclusion] and not trace['semantic_acceptance']
    # Later explicit linkage replaces the exclusion without duplicating the item.
    updated=resolve_analysis(items,reqs,spec,[links[2]],[],trace)
    assert not updated['exclusions'] and len(updated['resolutions'])==3


def test_actual_run15_unresolved_analysis_is_not_accepted_as_complete_revision():
    # This is original authorized synthetic model output, not evaluation answers.
    receipt=json.loads((Path(__file__).parents[2]/'docs/reports/gate_a_run15.json').read_text())
    analysis=next(a['parameters']['analyses'] for a in receipt['actions'] if a['tool']=='analyze_requirements')
    revised=next(a['parameters']['requirements'] for a in receipt['actions'] if a['tool']=='review_requirements')
    items=analysis_items(analysis)
    assert len(items)>20
    with pytest.raises(ValueError,match='incomplete'):
        resolve_analysis(items,revised,{'clauses':[]},[],[])


def test_real_analysis_and_complete_draft_trace_projection_is_bounded_and_read_only():
    from dataclasses import replace
    from ada.adapters.catalog import canonical
    from ada.adapters.readiness_model import ReadinessModel
    from ada.cli_gate_a import PLAN,APPROVED_VALIDATION_SCOPE
    from testbed.manufacturing.prepare import SPEC
    from tests.unit.test_gate_a import config
    receipt=json.loads((Path(__file__).parents[2]/'docs/reports/gate_a_run15.json').read_text())
    analysis=next(a['parameters']['analyses'] for a in receipt['actions'] if a['tool']=='analyze_requirements')
    reqs=next(a['parameters']['requirements'] for a in receipt['actions'] if a['tool']=='draft_requirements')
    items=analysis_items(analysis)
    envelope={'role':'ada','specification':SPEC,'documents':{},'state':{
        'phase':'requirement_review','requirements':reqs,'analysis_items':items,
        'requirement_traceability_required':True,'validation_scope':APPROVED_VALIDATION_SCOPE,
        'known_evidence':[{'id':'E1','tool':'draft_requirements'},{'id':'E2','tool':'analyze_requirements'}]},
        'observations':[{'id':'E2','tool':'analyze_requirements','observation':{'analyses':analysis,'formal_acceptance':False}}]}
    adapter=ReadinessModel(replace(config(),max_input_bytes=PLAN['max_input_bytes'],max_input_tokens=PLAN['max_input_tokens']),None)
    original=canonical(envelope);payload=adapter.project(envelope)
    assert canonical(envelope)==original
    projected=json.loads(payload['messages'][1]['content'])
    assert projected['context']['state']['requirements']==reqs
    assert projected['context']['state']['analysis_items']==items
    assert set(projected['tools']['review_requirements'])=={'requirements','resolutions','exclusions'}
    assert len(canonical(payload))+512<=PLAN['max_input_tokens']


@pytest.mark.parametrize('tool',['draft_requirements','review_requirements','refine_requirements'])
@pytest.mark.parametrize('mode',['quote','field_pointer_v1','field_pointer_v2'])
@pytest.mark.parametrize('condition_review',[False,True])
def test_format_repair_retains_trace_contract_and_parameters_after_restart(tmp_path,monkeypatch,tool,mode,condition_review):
    from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
    from ada.state.stage import StageLedger
    from ada.cli_gate_a import PLAN_V22 as PLAN
    from tests.unit.test_gate_a import config
    monkeypatch.setenv('DASHSCOPE_API_KEY','FAKE-TEST-ONLY')
    original={'requirements':requirements(),'resolutions':[{'analysis_id':'A1','requirement_id':'R1','quote':'required business facts'}], 'exclusions':[]}
    if mode in {'field_pointer_v1','field_pointer_v2'}:
        original['resolutions']=[{'analysis_id':'A1','targets':[{'requirement_id':'R1','field':'information','index':0}]}]
    if condition_review and tool in {'review_requirements','refine_requirements'}:
        original['condition_reviews']=[{'requirement_id':'R1','challenge':'A complete input can describe a negative result.',
            'disposition':'retained','rationale':'Input availability is distinct from the decision.','evidence_ids':['E1']}]
    class ShapeRespectingTransport:
        calls=0
        def __init__(self):self.formats=[]
        def post(self,c,p):
            self.calls+=1;self.formats.append(p['response_format']);content=json.loads(p['messages'][1]['content'])
            if tool=='draft_requirements':
                fields=p['response_format']['json_schema']['schema']['properties']['parameters']['properties']['requirements']['items']['properties']
                assert fields['specification_refs']['items']=={'const':'arbitrary-clause'}
                assert fields['coverage']=={'const':'deep'}
                assert p['response_format']['json_schema']['schema']['properties']['parameters']['properties']['requirements']['maxItems']==3
            if mode in {'field_pointer_v1','field_pointer_v2'}:
                schema=p['response_format']['json_schema']['schema']
                props=schema['properties']['parameters'].get('properties')
                if props is None:props=next(x['then']['properties']['parameters']['properties'] for x in schema['allOf'] if x['if']['properties']['tool']['const']==tool)
                assert props['resolutions']['items']['required']==['analysis_id','targets']
                assert props['exclusions']['items']['required']==['analysis_id','reason']
            # Simulate a schema-following decoder; removed contract keys vanish.
            permitted=content['tools'][tool]
            action={'tool':tool,'parameters':{k:v for k,v in original.items() if k in permitted}}
            if self.calls==2:action.update(reason='Repair outer shape only',evidence_ids=['E1'])
            return {'model':c.model_id,'choices':[{'finish_reason':'stop','message':{'content':json.dumps(action)}}],
                'usage':{'prompt_tokens':100,'completion_tokens':50}}
    t=ShapeRespectingTransport();ledger=StageLedger(tmp_path,PLAN);ledger.register_run('run',{})
    adapter=StageAccountedModel(ReadinessModel(config(),t),ledger,'run',lambda:None)
    envelope={'role':'ada','specification':{},'documents':{},'observations':[], 'state':{
        'phase':{'draft_requirements':'requirements','review_requirements':'requirement_review','refine_requirements':'investigation'}[tool],
        'clause_drafting':tool=='draft_requirements','analysis_reference_mode':mode,
        'condition_review_required':condition_review,'review_clause':{'id':'arbitrary-clause'},
        'current_clause_requirement_limit':3,'current_clause':{'id':'arbitrary-clause'},'validation_scope':{'deep_clause_ids':['arbitrary-clause']},
        'requirement_traceability_required':True,'known_evidence':[{'id':'E1','tool':'inspect_source'}]}}
    raw,usage=adapter.propose(envelope,'first','R1')
    assert json.loads(raw)['parameters']==original and t.calls==2
    assert t.formats[0]==t.formats[1]
    assert usage['format_repair']['repair_request_id']=='first:format:1'
    before=ledger.usage();ledger.close();ledger=StageLedger(tmp_path,PLAN)
    resumed=StageAccountedModel(ReadinessModel(config(),t),ledger,'run',lambda:None)
    assert resumed.propose(envelope,'first','R1')[0]==raw
    assert t.calls==2 and ledger.usage()==before
    ledger.close()
