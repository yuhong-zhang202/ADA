"""Grouped mapping handoff through real temporary ledger, adapter and Graph.

The transport, review text and full-route sandbox are explicit software doubles.
No existing ledger, provider credential, evaluation answer or network is used.
"""
import copy
from dataclasses import asdict, replace
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.domain.action_audit import LEGACY, SEPARATED
from ada.domain.mapping_representation import GROUPED, STRICT, normalize
from ada.domain.reference_policy import LEGACY as LEGACY_REFERENCE
from ada.state import gate_a_delivery as delivery
from ada.state import priority_delivery_budget as priority
from ada.state.readiness_store import ReadinessStore, ReadOnlyReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from scripts.relation_reasoning_preflight import FixtureModel, requirements
from tests.integration.test_gate_a_delivery import case


def selected_rows(parameters, *, split=True):
    """Choose two neutral existing fields, then vary only their packaging."""
    rows=parameters['mappings']
    if not rows:
        return
    first=rows[0]
    extra={'requirement_id':first['targets'][0]['requirement_id'],
           'field':'description','index':None}
    if split:
        # Other items deliberately occur between repeated rows of the first ID.
        rows.append({'item_id':first['item_id'],'targets':[extra]})
    else:
        first['targets'].append(extra)


@pytest.fixture
def mapping_case(case,tmp_path,monkeypatch):
    created=[]
    def build(*,policy=GROUPED,split=True,defect=None,thin=True,audit_policy=SEPARATED,
              reference_policy=LEGACY_REFERENCE,action_transform=None,
              relation_version="relation-reasoning-v2",pause_after=None,max_proposals=37,normal_source_review=None,
              relation_representation=None):
        cfg=replace(configuration(190000),credential_ref='env:ADA_MAPPING_HANDOFF_TEST_KEY')
        monkeypatch.setenv('ADA_MAPPING_HANDOFF_TEST_KEY','SOFTWARE-FAKE-NO-PROVIDER-KEY')
        limits={'calls':40,'input_tokens':7600000,
                'output_tokens':40*cfg.output_reservation_tokens,'cost_micros':40000000}
        plan={'version':'offline-mapping-handoff-only','max_runs':1,
              'unknown_billing_policy':'stop',
              'limits':{scope:dict(limits) for scope in ('stage','run','requirement')}}
        ledger=StageLedger(tmp_path/('mapping-ledger-'+str(len(created))),plan)
        manifest=copy.deepcopy(case.manifest)
        manifest.update(model_config=asdict(cfg),audit_policy=audit_policy,relation_reasoning=relation_version)
        if reference_policy!=LEGACY_REFERENCE:manifest['reference_policy']=reference_policy
        if normal_source_review is not None:manifest['normal_source_review']=normal_source_review
        if relation_representation is not None:manifest['relation_representation']=relation_representation
        if policy is not None:
            manifest['mapping_policy']=policy
        manifest['plan']['max_proposals_per_run']=max_proposals
        manifest=json.loads(json.dumps(manifest))
        script=FixtureModel(case.source.specification,
                            requirements(case.source.specification,8),case.knowledge,
                            contract_version='relation-reasoning-v2')
        class Transport:
            def __init__(self):
                self.calls=[];self.raw=[];self.actions=[];self.followup=None;self.envelopes=[]
            def post(self,config,payload):
                envelope=copy.deepcopy(adapter.captured)
                script.envelope=envelope
                self.envelopes.append(copy.deepcopy(envelope))
                if envelope['state']['phase']=='relation_mapping':
                    # A neutral software selection, not a business-quality claim.
                    action={'tool':'select_relation_targets','reason':'Select explicit neutral fixture fields.',
                        'evidence_ids':[],'parameters':{'staged_sha256':envelope['state']['staged_sha256'],
                        'selections':[[{'requirement_id':envelope['state']['requirements'][0]['id'],
                            'field':'description','index':None}] for _ in envelope['state']['mapping_slots']]}}
                elif self.followup is not None and not envelope['state']['phase'].startswith('relation_'):
                    action=self.followup(envelope)
                else:
                    action=json.loads(script.post(SimpleNamespace(model_id='fixture'),{})
                                      ['choices'][0]['message']['content'])
                if action['tool'] in {'draft_related_requirements','repair_relations'}:
                    selected_rows(action['parameters'],split=split)
                    if defect=='unknown_requirement':
                        action['parameters']['mappings'][-1]['targets'][0]['requirement_id']='ABSENT'
                    elif defect=='duplicate_target':
                        action['parameters']['mappings'][-1]['targets'][0]=copy.deepcopy(
                            action['parameters']['mappings'][0]['targets'][0])
                    elif defect=='missing_final_mapping' and action['tool']=='repair_relations':
                        del action['parameters']['mappings'][1]
                if action_transform is not None:action_transform(action,envelope)
                if relation_version=='relation-reasoning-v3' and action['tool']=='repair_relations':
                    action['tool']='revise_relation_content';action['parameters'].pop('mappings')
                self.actions.append(copy.deepcopy(action))
                self.calls.append(envelope['state']['phase'])
                if thin:
                    bound=json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
                    for key in bound['action']:
                        action.pop(key)
                    for key in bound['parameters']:
                        action['parameters'].pop(key)
                    if 'relation_representation' in bound:
                        from ada.adapters.relation_representation import output_to_wire
                        action=output_to_wire(action,envelope)
                raw=json.dumps(action,ensure_ascii=False)
                self.raw.append(raw)
                return {'model':config.model_id,
                        'usage':{'prompt_tokens':100,'completion_tokens':50},
                        'choices':[{'finish_reason':'stop','message':{'content':raw}}]}
        class Capturing(ReadinessModel):
            def project(self,envelope):
                self.captured=copy.deepcopy(envelope)
                return super().project(envelope)
        transport=Transport();adapter=Capturing(cfg,transport)
        if thin:adapter.interface_version='thin-contract-v1'
        adapter.bind_knowledge(case.knowledge)
        adapter.bind_audit_policy(audit_policy)
        adapter.bind_mapping_policy(STRICT if policy is None else policy)
        adapter.bind_reference_policy(reference_policy)
        ledger.register_run(case.store.run_id,manifest)
        model=StageAccountedModel(adapter,ledger,case.store.run_id,lambda:None)
        case.model=model;case.manifest=manifest
        result=run(case.source,model,case.tools,case.store,manifest,pause_after=pause_after)
        value=SimpleNamespace(case=case,ledger=ledger,model=model,transport=transport,
                              manifest=manifest,result=result,adapter=adapter)
        created.append(value)
        return value
    yield build
    for value in created:
        value.ledger.close()


def frozen(c):
    assert c.result['stop_reason']==delivery.WAITING,c.result
    assert c.transport.calls==['relation_plan']+['relation_draft']*8+[
        'relation_critique','relation_repair']
    assert c.ledger.usage()==(11,1100,550,6600)
    return delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,
                                  c.model.original_request_reader)


def reopen(c,*,readonly):
    old=c.case.store;directory=old.directory.parent;rid=old.run_id;old.close()
    c.case.store=(ReadOnlyReadinessStore(directory,rid) if readonly
                  else ReadinessStore(directory,rid))
    return {'source':c.case.source,'store':c.case.store,'knowledge':c.case.knowledge,
            'model':c.model,'manifest':c.manifest,'case':None}


def test_grouped_draft_and_repair_persist_original_and_exact_canonical_edges(mapping_case,tmp_path):
    c=mapping_case();packet=frozen(c)
    events=c.case.store.events()
    responses=[e for e in events if e['kind']=='model_response']
    assert len(responses)==11
    for index,event in enumerate(responses):
        p=event['payload'];row=c.ledger.request(p['request_id'])
        assert row['response']==c.transport.raw[index]
        original=c.model.original_request_reader(p['request_id'],p['envelope'])
        expected,receipt=normalize(c.transport.actions[index],GROUPED)
        assert json.loads(original['host_interpretation']['raw'])==expected
        assert original['host_interpretation']['mapping_policy']==GROUPED
        assert original['host_interpretation']['mapping_receipt']==receipt
        assert p['mapping_receipt']==receipt
        assert delivery.canonical_settled_usage(original)['mapping_receipt']==receipt
        if receipt:
            assert receipt['raw_mapping_count']==receipt['canonical_mapping_count']+1
            assert receipt['positions'][-1]['canonical_mapping_index']==0
            assert len(expected['parameters']['mappings'][0]['targets'])==2
            assert receipt['raw_action_sha256']!=receipt['canonical_action_sha256']
        else:
            assert c.transport.actions[index]['tool'] in {'plan_relations','critique_relations'}
        assert row['actual_input']==100 and row['actual_output']==50 and row['actual_cost']==600
    assert packet['candidate']['requirements']==c.case.store.load()['requirements']
    assert not c.case.store.load().get('approval') and not c.case.store.load().get('artifact')
    assert not c.ledger.db.execute('SELECT 1 FROM plan_amendments').fetchall()


def test_grouped_full_candidate_readonly_export_and_resume_send_nothing(mapping_case,tmp_path,monkeypatch):
    c=mapping_case();packet=frozen(c)
    context=reopen(c,readonly=True)
    before=(list(c.ledger.db.iterdump()),list(c.case.store.connection.iterdump()))
    output=tmp_path/'authoritative-host-packet.json'
    result=entry.review(c.ledger,{priority.FULL:context},'requirements','export',output=output)
    assert result['model_api_calls']==0 and json.loads(output.read_bytes())==packet
    assert (list(c.ledger.db.iterdump()),list(c.case.store.connection.iterdump()))==before
    assert c.case.store.connection.execute('PRAGMA query_only').fetchone()[0]==1
    reopen(c,readonly=False)
    def forbidden(*args,**kwargs):
        raise AssertionError('already completed candidate attempted a transport call')
    monkeypatch.setattr(c.transport,'post',forbidden)
    calls=list(c.transport.calls);usage=c.ledger.usage()
    result=run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)
    assert result['stop_reason']==delivery.WAITING
    assert c.transport.calls==calls and c.ledger.usage()==usage
    assert delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,
                                  c.model.original_request_reader)==packet


@pytest.mark.parametrize('audit_policy',[LEGACY,SEPARATED])
def test_nonthin_grouped_candidate_keeps_raw_hash_and_replays_host_action(mapping_case,monkeypatch,audit_policy):
    c=mapping_case(thin=False,audit_policy=audit_policy)
    packet=frozen(c)
    responses=[e['payload'] for e in c.case.store.events() if e['kind']=='model_response']
    for response in responses:
        original=c.ledger.request(response['request_id'])
        assert response['thin_binding'] is None
        assert response['raw_is_host_interpretation'] is True
        assert response['raw_wire_sha256']==sha256(original['response'].encode()).hexdigest()
        interpreted=c.model.original_request_reader(response['request_id'],response['envelope'])
        assert response['host_action_sha256']==sha256(interpreted['host_interpretation']['raw'].encode()).hexdigest()
    reopen(c,readonly=True)
    before=(list(c.ledger.db.iterdump()),list(c.case.store.connection.iterdump()))
    assert delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)==packet
    assert before==(list(c.ledger.db.iterdump()),list(c.case.store.connection.iterdump()))
    reopen(c,readonly=False)
    def forbidden(*args,**kwargs):raise AssertionError('nonthin grouped resume attempted transport')
    monkeypatch.setattr(c.transport,'post',forbidden)
    result=run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)
    assert result['stop_reason']==delivery.WAITING
    assert c.ledger.usage()==(11,1100,550,6600)


def test_grouped_candidate_revision_invalidates_review_and_requires_new_handoff(mapping_case):
    from tests.unit.test_host_disposition_review import host_note
    c=mapping_case();first=frozen(c)
    def review(task):
        packet=delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,
                                      c.model.original_request_reader)
        delivery.begin_review(c.case.source,c.case.store,task,c.case.knowledge,
                              c.model.original_request_reader)
        raw=json.dumps({'task_id':task,'candidate_sha256':packet['candidate_sha256'],
            'events_sha256':packet['events_sha256'],'reviewer_kind':'independent_semantic_review',
            'decision':'PASS','findings':[],'unresolved':0,
            'software_fixture':'Not a semantic or Gate A acceptance result.'}).encode()
        delivery.complete_review(c.case.source,c.case.store,task,raw,
            expected_report_sha256=sha256(raw).hexdigest(),knowledge=c.case.knowledge,
            original_request_reader=c.model.original_request_reader)
    review('software-initial-grouped-review')
    c.case.source.inspect=c.case.source.original.inspect
    def investigate(envelope):
        state=envelope['state']
        if state['phase']=='discovery':
            return {'tool':'discover_sources','parameters':{},'reason':'Offline observation route.',
                    'evidence_ids':[state['known_evidence'][-1]['id']]}
        refs=[e['id'] for e in state['known_evidence'] if e['tool']=='inspect_source']
        if not refs:
            return {'tool':'inspect_source','parameters':{'source':'orders','where':{}},
                    'reason':'Read model-selected test source.','evidence_ids':[state['known_evidence'][-1]['id']]}
        rows=[copy.deepcopy(r) for r in state['requirements'] if r['coverage']=='deep']
        rows[0]['description']+=' Neutral observed-data revision.'
        notes=[host_note(r['id']) for r in rows]
        for note in notes:
            note['evidence_ids']=refs[-1:]
        return {'tool':'refine_requirements','parameters':{'requirements':rows,
                    'resolutions':[],'exclusions':[],'condition_reviews':notes},
                'reason':'Revise actual model candidate in this software fixture.','evidence_ids':refs[-1:]}
    c.transport.followup=investigate
    result=run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)
    state=c.case.store.load()
    assert result['stop_reason']==delivery.WAITING and len(c.transport.calls)==14, (
        result['stop_reason'],c.transport.calls,c.transport.actions[-1])
    assert state.get('delivery_review') is None
    second=delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,
                                  c.model.original_request_reader)
    assert second['candidate_sha256']!=first['candidate_sha256']
    assert second['events_sha256']!=first['events_sha256']
    assert not delivery.advance(c.case.source,state,c.case.store,c.case.knowledge,
                                c.model.original_request_reader)
    review('software-revised-grouped-review')
    assert delivery.advance(c.case.source,c.case.store.load(),c.case.store,c.case.knowledge,
                            c.model.original_request_reader)
    assert len(c.transport.calls)==14
    assert len([e for e in c.case.store.events() if e['kind']=='delivery_review_invalidated'])==1


@pytest.mark.parametrize('variant',[
    'raw_whitespace','raw_target','receipt_position','receipt_policy',
    'canonical_action','checkpoint_mapping','response_policy','usage_receipt',
    'manifest_policy','source','permission'])
def test_grouped_handoff_rejects_tampering_before_any_send(mapping_case,variant,monkeypatch):
    c=mapping_case();frozen(c);state=c.case.store.load();events=c.case.store.events()
    response=next(e for e in events if e['kind']=='model_response' and e['payload']['mapping_receipt'])
    p=copy.deepcopy(response['payload']);row=c.ledger.request(p['request_id'])
    changed_event=None
    if variant.startswith('raw_'):
        raw=row['response']
        if variant=='raw_whitespace':
            raw+=' '
        else:
            value=json.loads(raw);value['parameters']['mappings'][-1]['targets'][0]['field']='capability'
            raw=json.dumps(value,ensure_ascii=False)
        c.ledger.db.execute('UPDATE requests SET response=? WHERE id=?',(raw,row['id']))
    elif variant in {'receipt_position','receipt_policy','response_policy'}:
        if variant=='receipt_position':
            p['mapping_receipt']['positions'][-1]['canonical_target_indices']=[0]
        elif variant=='receipt_policy':
            p['mapping_receipt']['policy']=STRICT
        else:
            p['mapping_policy']=STRICT
        changed_event=(response['id'],p)
    elif variant=='canonical_action':
        action=next(e for e in events if e['kind']=='action'
                    and e['payload'].get('tool')=='draft_related_requirements')
        value=copy.deepcopy(action['payload']);value['parameters']['mappings'][0]['targets'][1]['field']='capability'
        changed_event=(action['id'],value)
    elif variant=='checkpoint_mapping':
        state['relation_mapping_receipt']['mappings'][0]['targets'][1]['field']='capability'
        c.case.store.save(state)
    elif variant=='usage_receipt':
        usage=next(e for e in events if e['id']==p['usage_event_id'])
        value=copy.deepcopy(usage['payload']);value['mapping_receipt']['canonical_mapping_count']+=1
        changed_event=(usage['id'],value)
    elif variant=='manifest_policy':
        state['manifest']['mapping_policy']=STRICT;c.case.store.save(state)
    elif variant=='source':
        c.case.source.specification['clauses'][0]['text']+=' changed'
    elif variant=='permission':
        grants=c.case.knowledge.grants_path
        value=json.loads(grants.read_bytes())
        value['documents']['analysis-method']['cloud_roles']=[]
        grants.write_text(json.dumps(value))
    if changed_event:
        c.case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',
            (json.dumps(changed_event[1]),changed_event[0]));c.case.store.connection.commit()
    def forbidden(*args,**kwargs):raise AssertionError('tampered handoff attempted transport')
    monkeypatch.setattr(c.transport,'post',forbidden)
    usage=c.ledger.usage();calls=list(c.transport.calls)
    with pytest.raises((ValueError,PermissionError)):
        delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)
    with pytest.raises((ValueError,PermissionError)):
        run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)
    assert c.ledger.usage()==usage and c.transport.calls==calls


@pytest.mark.parametrize('defect',['duplicate_target','unknown_requirement','missing_final_mapping'])
def test_grouping_preserves_invalid_edge_and_missing_coverage_rejection(mapping_case,defect):
    c=mapping_case(defect=defect)
    assert c.result['stop_reason']!=delivery.WAITING
    assert not c.case.store.load().get('delivery_snapshot')
    assert not c.case.store.load().get('approval') and not c.case.store.load().get('artifact')
    assert c.ledger.usage()[0]==len(c.transport.calls)
    assert not c.ledger.db.execute('SELECT 1 FROM plan_amendments').fetchall()


@pytest.mark.parametrize('policy',[None,STRICT])
def test_legacy_policy_retains_repeated_mapping_failure(mapping_case,policy):
    c=mapping_case(policy=policy)
    assert c.result['stop_reason']!=delivery.WAITING
    assert c.transport.calls==['relation_plan','relation_draft']
    assert len(json.loads(c.transport.raw[-1])['parameters']['mappings'])>1
    assert not c.case.store.load().get('delivery_snapshot')
    assert c.ledger.usage()==(2,200,100,1200)


def test_grouped_representation_retains_full_downstream_owner_acceptance_route(tmp_path,monkeypatch):
    from scripts import priority_delivery_offline_probe as probe
    original_run=probe.run;original_post=probe.ProbeTransport.post
    class MappingAdapter(probe.ProbeAdapter):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.bind_audit_policy(SEPARATED);self.bind_mapping_policy(GROUPED)
    class MappingLedger(StageLedger):
        def register_run(self,run_id,manifest):
            return super().register_run(run_id,dict(manifest,audit_policy=SEPARATED,mapping_policy=GROUPED))
    def mapped_run(source,model,tools,store,manifest,**kwargs):
        return original_run(source,model,tools,store,
                            dict(manifest,audit_policy=SEPARATED,mapping_policy=GROUPED),**kwargs)
    def post(self,cfg,payload):
        result=original_post(self,cfg,payload)
        if self.tools[-1] in {'draft_related_requirements','repair_relations'}:
            value=json.loads(result['choices'][0]['message']['content'])
            selected_rows(value['parameters'])
            result['choices'][0]['message']['content']=json.dumps(value,ensure_ascii=False)
        return result
    monkeypatch.setattr(probe,'ProbeAdapter',MappingAdapter)
    monkeypatch.setattr(probe,'StageLedger',MappingLedger)
    monkeypatch.setattr(probe,'run',mapped_run)
    monkeypatch.setattr(probe.ProbeTransport,'post',post)
    receipt=probe.probe(tmp_path/'grouped-full-route')
    assert receipt['api_calls']==0 and receipt['real_business_acceptance'] is False
    assert receipt['owner_responses']==1 and receipt['external_data_checks']['passed']
    assert receipt['original_source_unchanged'] and receipt['sandbox']=='OfflineRunner test double'
