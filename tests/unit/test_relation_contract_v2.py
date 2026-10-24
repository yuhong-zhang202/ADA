"""Neutral v2 reference boundaries; no manufacturing answers or API access."""
import copy
import pytest
from types import SimpleNamespace
from ada.adapters.catalog import digest
from ada.adapters.relation_reasoning import schema,build_payload
from ada.adapters.cloud import ModelCallError
from ada.domain import relation_contract_v2 as c
from ada.domain.readiness import DataRequirement
from ada.domain.contracts import Action
from ada.state import relation_reasoning as workflow
from ada.state.relation_budget import configuration
from scripts.relation_reasoning_preflight import fixture_plan,v2_fixture


def spec():
    rules={'classification':'synthetic_business_rule','version':'RULE-V1',
           'facts':[{'id':'RULE-X','text':'A normal authority for multiple tasks.'}]}
    return {'version':'SPEC-V1','clauses':[{'id':'TASK-A','text':'A normal task.'},{'id':'TASK-B','text':'Another normal task.'}],
            'confirmed_business_reference':rules,'business_reference_provenance':{'source_sha256':digest(rules)}}


def req(i=0,clause='TASK-A'):
    return {'id':f'R{i}','capability':'Task input','description':'Full input requirement',
            'entities':['Object'],'information':['same text','same text'],'relationships':[],
            'freshness':'unknown','source_conditions':['Normal authority'],'dependencies':[],
            'acceptance':['Input is evidenced'],'criticality':'critical','alternative':'unknown',
            'specification_refs':[clause],'coverage':'deep'}


def state(phase='relation_plan'):
    return {'phase':phase,'manifest':{'relation_reasoning':c.VERSION,'validation_scope':{'deep_clause_ids':['TASK-A','TASK-B']},
        'plan':{'max_proposals_per_run':5}},'requirements':[],'model_calls':0,'tool_calls':0,'method_reference':{'id':'method'}}


def plan():return v2_fixture(fixture_plan(spec(),2,1))


@pytest.mark.parametrize('phase',['relation_draft','relation_critique','relation_repair'])
def test_native_pointer_pairs_field_kind_with_index_kind_in_every_route(phase):
    s=state(phase);s['relation_plan']=plan()
    s['relation_critique']={'findings':[],'coverage_note':'Neutral fixture.'}
    e=workflow.context(SimpleNamespace(specification=spec()),s)
    pairs=[]
    def walk(node):
        if isinstance(node,dict):
            options=node.get('anyOf',[])
            if options and all(set(x.get('properties',{}))=={'requirement_id','field','index'} for x in options):
                pairs.append(options)
            for v in node.values():walk(v)
        elif isinstance(node,list):
            for v in node:walk(v)
    walk(schema(e))
    assert pairs
    sample=req()
    for options in pairs:
        assert len(options)==2
        seen=set()
        for option in options:
            props=option['properties'];fields=props['field']['enum']
            assert fields and not seen.intersection(fields);seen.update(fields)
            for field in fields:
                if isinstance(sample[field],list):
                    assert props['index']=={'type':'integer','minimum':0,'maximum':19}
                else:assert props['index']=={'type':'null'}
        assert seen==c.old.FIELDS


def test_sources_and_coverage_are_independent_and_binding_is_exact():
    s=spec();p=plan();p['operations']=[p['operations'][0]];p['operations'][0]['clause_refs']=['TASK-A','TASK-B']
    p['operations'][0]['basis']={'source_ids':['RULE-X','TASK-B']};p['relations']=[]
    receipt=c.validate_plan(p,s)
    bound=receipt['bindings']['OP1']
    assert [x['text'] for x in bound['sources']]==[s['confirmed_business_reference']['facts'][0]['text'],s['clauses'][1]['text']]
    assert not bound['semantic_acceptance'] and not receipt['formal_acceptance']
    assert bound['model_selection']==p['operations'][0]['basis']
    assert bound['sources'][0]['source_version']=='RULE-V1'
    assert bound['sources'][0]['specification_sha256']==digest(s)
    p['operations'][0]['basis']['source_ids']=[]
    assert bound['model_selection']['source_ids']==['RULE-X','TASK-B']


@pytest.mark.parametrize('fault',['unknown','duplicate_selection','collision','duplicate_clause','bad_hash','wrong_classification','missing_coverage','bad_clause','method_source'])
def test_normal_source_errors_and_coverage_are_not_guessed(fault):
    s=spec();p=plan()
    if fault=='unknown':p['operations'][0]['basis']['source_ids']=['UNKNOWN']
    elif fault=='duplicate_selection':p['operations'][0]['basis']['source_ids']=['TASK-A','TASK-A']
    elif fault=='collision':
        s['confirmed_business_reference']['facts'][0]['id']='TASK-A';s['business_reference_provenance']['source_sha256']=digest(s['confirmed_business_reference'])
    elif fault=='duplicate_clause':s['clauses'][1]['id']='TASK-A'
    elif fault=='bad_hash':s['business_reference_provenance']['source_sha256']='0'*64
    elif fault=='wrong_classification':s['confirmed_business_reference']['classification']='model_claim'
    elif fault=='missing_coverage':p['operations'][1]['clause_refs']=['TASK-A']
    elif fault=='bad_clause':p['operations'][0]['clause_refs']=['RULE-X']
    else:p['operations'][0]['basis']['source_ids']=['method']
    with pytest.raises(ValueError):c.validate_plan(p,s)


@pytest.mark.parametrize('index',[None,-1,2,True,0.0,'0'])
def test_list_pointer_rejects_invalid_position_or_type(index):
    r=DataRequirement.parse(req(),['TASK-A']).record()
    with pytest.raises(ValueError):c.bind_target({'requirement_id':'R0','field':'information','index':index},[r])


def test_scalar_and_list_snapshots_keep_positions_and_versions():
    r=DataRequirement.parse(req(),['TASK-A']).record()
    targets=[c.bind_target({'requirement_id':'R0','field':'information','index':i},[r]) for i in (0,1)]
    assert targets[0]['quote']==targets[1]['quote'] and targets[0]['index']!=targets[1]['index']
    assert targets[0]['requirement_version']==r['version']
    t=c.bind_target({'requirement_id':'R0','field':'description','index':None},[r]);assert t['quote']==r['description']
    for bad in ({'requirement_id':'MISSING','field':'description','index':None},
                {'requirement_id':'R0','field':'description','index':0},
                {'requirement_id':'R0','field':'unknown','index':None}):
        with pytest.raises(ValueError):c.bind_target(bad,[r])


@pytest.mark.parametrize('count,completed,expected',[(0,[],39),(1,[],38),(39,[],0),(40,[], -1),(37,['TASK-A'],3),(39,['TASK-A'],1),(40,['TASK-A'],0)])
def test_dynamic_schema_uses_exact_host_capacity(count,completed,expected):
    s=state('relation_draft');s['relation_plan']=plan();s['drafted_clause_ids']=completed
    s['requirements']=[DataRequirement.parse(req(i),['TASK-A']).record() for i in range(count)]
    e=workflow.context(SimpleNamespace(specification=spec()),s)
    assert e['state']['current_clause_requirement_limit']==expected
    if expected<1:
        with pytest.raises(ModelCallError,match='relation_draft_capacity_exhausted'):build_payload(configuration(100000),e)
    else:
        props=schema(e)['json_schema']['schema']['properties']['parameters']['properties']
        assert props['requirements']['maxItems']==expected
        e['state']['current_clause_requirement_limit']+=1
        with pytest.raises(ModelCallError,match='relation_draft_limit_changed'):schema(e)


def test_conditional_critic_targets_are_explicit_in_native_schema_and_host():
    s=state('relation_critique');e=workflow.context(SimpleNamespace(specification=spec()),s)
    findings=schema(e)['json_schema']['schema']['properties']['parameters']['properties']['critique']['properties']['findings']
    options=findings['items']['anyOf'];assert options[1]['properties']['requirement_targets']['minItems']==1
    issue={'id':'I','kind':'missing_requirement','basis':{'source_ids':['TASK-A']},'requirement_targets':[],
        'missing_or_unsupported':'Neutral missing input','admissible_situation':'Neutral possible case','affected_scope':'TASK-A'}
    for kind in ('missing_requirement','uncertain','missing_relation','unsupported_condition'):
        issue['kind']=kind;crit={'findings':[issue],'coverage_note':'Neutral test'}
        if kind in ('missing_requirement','uncertain'):assert not c.validate_critique(crit,[],spec())['formal_acceptance']
        else:
            with pytest.raises(ValueError,match='relation_issue_reference_required'):c.validate_critique(crit,[],spec())


def test_source_change_has_new_receipt_not_reused_old_text():
    s=spec();selection={'source_ids':['RULE-X']};before=c.bind_basis(selection,s)
    s['confirmed_business_reference']['facts'][0]['text']='Changed normal rule.'
    with pytest.raises(ValueError,match='unverified'):c.bind_basis(selection,s)
    s['business_reference_provenance']['source_sha256']=digest(s['confirmed_business_reference'])
    after=c.bind_basis(selection,s)
    assert before['sources'][0]['text']!=after['sources'][0]['text']
    assert before['sources'][0]['specification_sha256']!=after['sources'][0]['specification_sha256']
