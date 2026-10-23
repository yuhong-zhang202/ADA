"""Position references preserve text provenance without granting semantic acceptance."""
import copy
import json
from pathlib import Path
import pytest
from ada.domain.requirement_trace import resolve_pointer_analysis,resolve_analysis
from tests.unit.test_requirement_trace import example


def pointer_example():
    items,reqs,spec,_=example()
    links=[{'analysis_id':x['id'],'targets':[{'requirement_id':'R1','field':'information','index':0}]} for x in items[:2]]
    links.append({'analysis_id':'A3','targets':[{'requirement_id':'R1','field':'source_conditions','index':0}]})
    return items,reqs,spec,links


def test_multiple_fields_are_extracted_exactly_and_retained_links_cannot_drift():
    items,reqs,spec,links=pointer_example();links[0]['targets'].append({'requirement_id':'R1','field':'freshness','index':None})
    trace=resolve_pointer_analysis(items,reqs,spec,links,[])
    assert [x['quote'] for x in trace['resolutions'][0]['targets']]==[reqs[0]['information'][0],reqs[0]['freshness']]
    assert trace['semantic_acceptance'] is False
    changed=copy.deepcopy(reqs);changed[0]['description']='An unrelated edit'
    assert resolve_pointer_analysis(items,changed,spec,[],[],trace)['resolutions']==trace['resolutions']
    changed[0]['information'].insert(0,'A different condition')
    with pytest.raises(ValueError,match='analysis_reference_stale:A1'):
        resolve_pointer_analysis(items,changed,spec,[],[],trace)
    links[0]['targets'][0]['index']=1;links[1]['targets'][0]['index']=1
    updated=resolve_pointer_analysis(items,changed,spec,links[:2],[],trace)
    assert updated['resolutions'][0]['targets'][0]['quote']==reqs[0]['information'][0]
    assert trace['resolutions'][0]['targets'][0]['index']==0  # previous snapshot not mutated


@pytest.mark.parametrize('attack',['unknown_item','duplicate_item','omission','wrong_clause','unknown_requirement',
    'unknown_field','negative','out_of_range','boolean','float','scalar_index','duplicate_target','empty_targets',
    'too_many_targets','supplied_quote','mixed_exclusion','legacy_shape'])
def test_invalid_pointer_cannot_create_or_silently_drop_evidence(attack):
    items,reqs,spec,links=pointer_example();exclusions=[];target=links[0]['targets'][0]
    if attack=='unknown_item':links[0]['analysis_id']='invented'
    elif attack=='duplicate_item':links.append(copy.deepcopy(links[0]))
    elif attack=='omission':links.pop()
    elif attack=='wrong_clause':target['requirement_id']='R2'
    elif attack=='unknown_requirement':target['requirement_id']='missing'
    elif attack=='unknown_field':target['field']='capability'
    elif attack=='negative':target['index']=-1
    elif attack=='out_of_range':target['index']=99
    elif attack=='boolean':target['index']=False
    elif attack=='float':target['index']=0.0
    elif attack=='scalar_index':target.update(field='freshness',index=0)
    elif attack=='duplicate_target':links[0]['targets'].append(copy.deepcopy(target))
    elif attack=='empty_targets':links[0]['targets']=[]
    elif attack=='too_many_targets':links[0]['targets']=[target]*9
    elif attack=='supplied_quote':target['quote']='Fabricated text'
    elif attack=='mixed_exclusion':exclusions=[{'analysis_id':'A1','reason':'Mistaken'}]
    elif attack=='legacy_shape':links[0]={'analysis_id':'A1','requirement_id':'R1','quote':reqs[0]['information'][0]}
    with pytest.raises(ValueError):resolve_pointer_analysis(items,reqs,spec,links,exclusions)


def test_exclusion_attaches_original_clause_and_mode_cannot_change():
    items,reqs,spec,links=pointer_example()
    trace=resolve_pointer_analysis(items,reqs,spec,links[:2],[{'analysis_id':'A3','reason':'No clock specified.'}])
    assert trace['exclusions'][0]['specification_quote']==spec['clauses'][0]['text']
    assert not trace['semantic_acceptance']
    updated=resolve_pointer_analysis(items,reqs,spec,[links[2]],[],trace)
    assert not updated['exclusions'] and len(updated['resolutions'])==3
    with pytest.raises(ValueError,match='mode_changed'):
        resolve_pointer_analysis(items,reqs,spec,links,[],{'reference_mode':'quote'})


def test_real_run19_concatenated_text_is_not_accepted_but_two_positions_preserve_it():
    receipt=json.loads((Path(__file__).parents[2]/'docs/reports/gate_a_run19.json').read_text())
    action=receipt['actions'][-1];reqs=action['parameters']['requirements']
    item=next(x for x in receipt['analysis_items'] if x['id']=='A16')
    link=next(x for x in action['parameters']['resolutions'] if x['analysis_id']=='A16')
    from testbed.manufacturing.prepare import SPEC
    with pytest.raises(ValueError,match='quote_stale:A16'):
        resolve_analysis([item],reqs,SPEC,[link],[])
    selected=[{'analysis_id':'A16','targets':[{'requirement_id':link['requirement_id'],'field':'source_conditions','index':i} for i in (0,1)]}]
    original=copy.deepcopy(reqs)
    trace=resolve_pointer_analysis([item],reqs,SPEC,selected,[])
    req=next(x for x in reqs if x['id']==link['requirement_id'])
    assert [x['quote'] for x in trace['resolutions'][0]['targets']]==req['source_conditions']
    assert reqs==original and not trace['semantic_acceptance']


def test_one_candidate_may_span_multiple_requirements_but_none_can_disappear():
    items,reqs,spec,links=pointer_example()
    reqs.append(dict(reqs[0],id='R1-extra',information=['A separately defined supporting input']))
    links[0]['targets'].append({'requirement_id':'R1-extra','field':'information','index':0})
    trace=resolve_pointer_analysis(items,reqs,spec,links,[])
    assert {t['requirement_id'] for t in trace['resolutions'][0]['targets']}=={'R1','R1-extra'}
    with pytest.raises(ValueError,match='analysis_resolution_requirement'):
        resolve_pointer_analysis(items,reqs[:-1],spec,[],[],trace)


@pytest.mark.parametrize('retained', [False, True])
def test_wrong_clause_feedback_identifies_the_exact_analysis_without_suggesting_an_answer(retained):
    items, reqs, spec, links = pointer_example()
    previous = resolve_pointer_analysis(items, reqs, spec, links, []) if retained else None
    if retained:
        reqs[0]['specification_refs'] = ['S-other']
        links = []
    else:
        links[1]['targets'][0]['requirement_id'] = 'R2'
    expected = 'A1,A2,A3' if retained else 'A2'
    with pytest.raises(ValueError) as error:
        resolve_pointer_analysis(items, reqs, spec, links, [], previous)
    assert str(error.value) == 'analysis_resolution_requirement:' + expected


@pytest.mark.parametrize('retained', [False, True])
def test_multiple_bad_requirement_links_are_reported_together_without_mutation(retained):
    items, reqs, spec, links = pointer_example()
    previous = resolve_pointer_analysis(items, reqs, spec, links, []) if retained else None
    if retained:
        # A1/A3 retain references to the removed requirement; A2 supplies a
        # cross-clause target. Both sources of invalid links must be reported.
        reqs = reqs[1:]
        links = [links[1]]
        links[0]['targets'][0]['requirement_id'] = 'R2'
        expected = 'A1,A2,A3'
    else:
        links[0]['targets'][0]['requirement_id'] = 'missing'
        links[0]['targets'].append(dict(links[0]['targets'][0]))
        links[1]['targets'][0]['requirement_id'] = 'R2'
        links.reverse()
        expected = 'A1,A2'
    original = copy.deepcopy((items, reqs, spec, links, previous))
    with pytest.raises(ValueError) as error:
        resolve_pointer_analysis(items, reqs, spec, links, [], previous)
    assert str(error.value) == 'analysis_resolution_requirement:' + expected
    assert (items, reqs, spec, links, previous) == original


def test_aggregated_requirement_reference_feedback_is_bounded_and_stable():
    items, reqs, spec, _ = pointer_example()
    items = [dict(items[0], id=f'A{i}') for i in range(1, 61)]
    links = [{'analysis_id': item['id'], 'targets': [
        {'requirement_id': 'missing', 'field': 'information', 'index': 0}]} for item in items]
    messages = []
    for proposal in (links, list(reversed(links))):
        with pytest.raises(ValueError) as error:
            resolve_pointer_analysis(items, reqs, spec, proposal, [])
        messages.append(str(error.value))
    assert messages[0] == messages[1] and len(messages[0]) <= 120
    listed, omitted = messages[0].split(':', 1)[1].split(';omitted=')
    assert listed.split(',') == [item['id'] for item in items[:len(listed.split(','))]]
    assert len(listed.split(',')) + int(omitted) == len(items)


def test_whole_field_snapshots_are_explicit_nonempty_and_not_aliased():
    items,reqs,spec,links=pointer_example()
    for link in links:link['targets'][0]['index']=None
    with pytest.raises(ValueError,match='analysis_reference_index'):
        resolve_pointer_analysis(items,reqs,spec,links,[])
    trace=resolve_pointer_analysis(items,reqs,spec,links,[],reference_mode='field_pointer_v2')
    assert trace['resolutions'][0]['targets'][0]['quote']==reqs[0]['information']
    reqs[0]['information'].append('A new condition')
    assert trace['resolutions'][0]['targets'][0]['quote']!=reqs[0]['information']
    with pytest.raises(ValueError,match='analysis_reference_stale'):
        resolve_pointer_analysis(items,reqs,spec,[],[],trace,reference_mode='field_pointer_v2')
    updated=resolve_pointer_analysis(items,reqs,spec,links[:2],[],trace,reference_mode='field_pointer_v2')
    assert not updated['semantic_acceptance'] and len(updated['resolutions'][0]['targets'][0]['quote'])==2
    reqs[0]['relationships']=[];links[0]['targets'][0]['field']='relationships'
    with pytest.raises(ValueError,match='analysis_reference_empty_field'):
        resolve_pointer_analysis(items,reqs,spec,links,[],reference_mode='field_pointer_v2')


def test_run20_null_list_reference_is_supported_only_in_new_explicit_mode():
    receipt=json.loads((Path(__file__).parents[2]/'docs/reports/gate_a_run20.json').read_text())
    action=receipt['actions'][-1];reqs=action['parameters']['requirements']
    item=next(x for x in receipt['analysis_items'] if x['id']=='A9')
    link=next(x for x in action['parameters']['resolutions'] if x['analysis_id']=='A9')
    from testbed.manufacturing.prepare import SPEC
    with pytest.raises(ValueError,match='analysis_reference_index'):
        resolve_pointer_analysis([item],reqs,SPEC,[link],[])
    original=copy.deepcopy(reqs)
    trace=resolve_pointer_analysis([item],reqs,SPEC,[link],[],reference_mode='field_pointer_v2')
    target=trace['resolutions'][0]['targets'][0]
    assert target['quote']==next(r for r in reqs if r['id']==target['requirement_id'])[target['field']]
    assert reqs==original and trace['semantic_acceptance'] is False
