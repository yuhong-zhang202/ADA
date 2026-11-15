"""Real adapter/SQLite/Graph with a declared software model, never an API call."""
import copy
import pytest
from ada.adapters.catalog import digest
from ada.agent.readiness import run
from ada.domain import source_obligations as sources
from ada.state import gate_a_delivery as delivery
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_mapping_representation_handoff import mapping_case,reopen
from tests.integration.test_relation_staging_handoff import build


def source_action(action,envelope):
    if action['tool'] not in {'plan_relations','critique_relations'}:
        return
    p=action['parameters'];catalog=sources.c.sources(envelope['specification'])
    if action['tool']=='plan_relations':
        operations=p['plan']['operations'];rows=[]
        for i,sid in enumerate(catalog):
            op=next((o for o in operations if sid in o['basis']['source_ids']),operations[i%len(operations)])
            if sid not in op['basis']['source_ids']:op['basis']['source_ids'].append(sid)
            rows.append({'source_id':sid,'applicability':'applies','rationale':'Neutral software fixture; no semantic claim.',
                'available_facts':['Normal source text'],'required_facts':['Explicit corresponding record'],
                'computed_outputs':['Target decision'],'operation_ids':[op['id']]})
        p['source_obligations']=rows
    elif action['tool']=='critique_relations':
        rows=[]
        for sid in catalog:
            findings=[f['id'] for f in p['critique']['findings'] if sid in f['basis']['source_ids']]
            rows.append({'source_id':sid,'verdict':'gap' if findings else 'covered',
                'rationale':'Neutral software review; not independent acceptance.',
                'requirement_targets':[{'requirement_id':envelope['state']['requirements'][0]['id'],'field':'description','index':None}],
                'finding_ids':findings})
        p['source_reviews']=rows


@pytest.mark.parametrize('representation',[None,'shared-context-fields-v1','shared-context-selections-v2','shared-context-source-edges-v3'])
def test_full_prefix_preserves_raw_source_rows_across_reopen(mapping_case,representation):
    c=build(mapping_case,normal_source_review=sources.POLICY,transform=source_action,
            relation_representation=representation)
    assert c.result['stop_reason']==delivery.WAITING,c.result
    assert len(c.transport.calls)==12
    state=c.case.store.load()
    for receipt in ('source_obligation_plan','source_obligation_review'):
        assert state[receipt]['policy']==sources.POLICY
        assert not state[receipt]['formal_acceptance']
        assert len(state[receipt]['rows'])==len(sources.c.sources(c.case.source.specification))
    critic=c.transport.envelopes[9]['state']
    assert 'source_obligation_plan' not in critic and 'relation_plan' not in critic
    packet=delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)
    assert packet['candidate']['relation_lineage']['source_obligation_review']==state['source_obligation_review']
    count=c.ledger.usage()[0];reopen(c,readonly=False)
    assert run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)['stop_reason']==delivery.WAITING
    assert c.ledger.usage()[0]==count
    assert delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)==packet


@pytest.mark.parametrize('representation',[None,'shared-context-fields-v1','shared-context-selections-v2','shared-context-source-edges-v3'])
def test_two_clause_qualification_stays_six_calls(case,mapping_case,representation):
    from scripts.relation_reasoning_preflight import TwoClauseSlice
    source=TwoClauseSlice(case.source.original)
    for key in ('rules','conditions','catalog'):setattr(source,key,getattr(case.source.original,key))
    case.source=source;case.manifest.pop('gate_a_delivery')
    c=build(mapping_case,normal_source_review=sources.POLICY,transform=source_action,max_proposals=6,
            relation_representation=representation)
    assert c.result['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED',c.result
    assert c.ledger.usage()[0]==6


@pytest.mark.parametrize('receipt',['source_obligation_plan','source_obligation_review'])
def test_receipt_tampering_fails_original_event_replay(mapping_case,receipt):
    c=build(mapping_case,normal_source_review=sources.POLICY,transform=source_action)
    state=c.case.store.load();state[receipt]['rows'][0]['rationale']='Changed after model response.'
    with pytest.raises(ValueError):
        delivery._replay(c.case.source,state,c.case.store.events(),c.model.original_request_reader)


def test_changed_source_review_policy_cannot_resume(mapping_case):
    c=build(mapping_case,normal_source_review=sources.POLICY,transform=source_action,pause_after=1)
    changed=copy.deepcopy(c.manifest);changed.pop(sources.KEY)
    with pytest.raises(ValueError,match='resume_version_changed'):
        run(c.case.source,c.model,c.case.tools,c.case.store,changed)
    assert len(c.transport.calls)==1
