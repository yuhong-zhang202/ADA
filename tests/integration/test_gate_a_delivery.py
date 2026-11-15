"""Same-run host review boundaries with neutral scripts; no semantic/API evidence."""
import copy
import json
import socket
from hashlib import sha256
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.knowledge import KnowledgeCatalog
from ada.agent.readiness import run
from ada.domain.contracts import Action
from ada.policies.readiness import check
from ada.state import gate_a_delivery as d
from ada.state.readiness_store import ReadinessStore
from ada.tools.readiness import ReadinessTools
from scripts.build_requirement_knowledge import build_from_source
from scripts.relation_reasoning_preflight import FullSource, FixtureModel, requirements
from testbed.manufacturing.prepare import prepare


class NeutralModel:
    def __init__(self, source, knowledge):
        self.fixture = FixtureModel(source.specification, requirements(source.specification, 8),
                                    knowledge, contract_version='relation-reasoning-v2')
        self.calls = []
        self.originals = {}

    def propose(self, envelope, request_id, requirement_id):
        phase = envelope['state']['phase']; self.calls.append(phase)
        if phase.startswith('relation_'):
            self.fixture.envelope = envelope
            raw = self.fixture.post(SimpleNamespace(model_id='offline-fixture'), {})['choices'][0]['message']['content']
        elif phase == 'discovery':
            raw = json.dumps({'tool': 'discover_sources', 'parameters': {},
                              'reason': 'Read authorized catalog', 'evidence_ids': []})
        else:
            raise AssertionError('No unplanned autonomous behavior in software fixture')
        self.record_original(envelope,request_id,raw)
        return raw, {'offline': True}

    def record_original(self,envelope,request_id,raw):
        self.originals[request_id]={'id':request_id,'status':'SETTLED','error':None,
            'response':raw,'projection':digest(envelope),'offline_fixture':True}

    def original_request_reader(self,request_id,envelope):
        row=self.originals.get(request_id)
        if row and row['projection'] != digest(envelope):
            raise ValueError('delivery_fixture_projection_changed')
        return copy.deepcopy(row)


@pytest.fixture
def case(tmp_path, monkeypatch):
    def deny(*args, **kwargs): raise AssertionError('network forbidden')
    monkeypatch.setattr(socket.socket, 'connect', deny)
    prepare(tmp_path/'environment')
    source = FullSource(CatalogSource(tmp_path/'environment'))
    source.rules = source.original.rules
    source.conditions = source.original.conditions
    source.catalog = source.original.catalog
    source.discover = source.original.discover
    path = tmp_path/'knowledge'; build_from_source(source, path, 'gate-a-synthetic')
    grants = json.loads((path/'grants.json').read_bytes())
    for item in grants['documents'].values(): item['cloud_roles'] = ['ada']
    (path/'grants.json').write_bytes(canonical(grants))
    knowledge = KnowledgeCatalog(path/'corpus.json', path/'grants.json', role='ada',
        enterprise='gate-a-synthetic', as_of=source.manifest['as_of'][:10], search_mode='lexical-v3')
    method = knowledge.read_document('analysis-method', digest(knowledge.documents['analysis-method']), audience='cloud')['document']
    manifest = {'gate_a_delivery': d.VERSION, 'relation_reasoning': 'relation-reasoning-v2',
        'requirement_analysis': True, 'requirement_traceability': True, 'clause_drafting': True,
        'clause_requirement_review': True, 'analysis_reference_mode': 'field_pointer_v2',
        'condition_review_mode': 'counterexample_host_disposition_v2',
        'reference_delivery': {'version': 'reference-delivery-v1', 'arm': 'B',
            'document_id': 'analysis-method', 'document_sha256': digest(knowledge.documents['analysis-method'])},
        'knowledge': {'session': knowledge.identity, 'max_calls': 3},
        'validation_scope': {'deep_clause_ids': ['S1','S2']},
        'execute_approved_plan': True, 'independent_acceptance_required': True,
        'recovery_review': 'requirement-recovery-v1',
        'plan': {'max_proposals_per_run': 40, 'max_tool_calls_per_run': 40,
                 'max_owner_calls_per_run': 4}}
    store = ReadinessStore(tmp_path/'runs'); model = NeutralModel(source, knowledge)
    tools = ReadinessTools(source, None, knowledge=knowledge)
    value=SimpleNamespace(source=source, knowledge=knowledge, manifest=manifest,
                          store=store, model=model, tools=tools, root=tmp_path)
    yield value
    value.store.close()


def pause(c):
    result = run(c.source, c.model, c.tools, c.store, c.manifest)
    assert result['stop_reason'] == d.WAITING
    assert c.store.load()['done'] is False
    assert len(c.model.calls) == 11
    return c.store.load()


def register(c, decision='PASS', findings=None, unresolved=0, task='offline-external-review'):
    packet = d.review_packet(c.source, c.store, c.knowledge,c.model.original_request_reader)
    d.begin_review(c.source, c.store, task, c.knowledge,c.model.original_request_reader)
    record = {'task_id': task, 'candidate_sha256': packet['candidate_sha256'],
              'events_sha256': packet['events_sha256'], 'reviewer_kind': 'independent_semantic_review',
              'decision': decision, 'findings': findings or [], 'unresolved': unresolved}
    raw = json.dumps(record).encode()
    d.complete_review(c.source, c.store, task, raw,
                      expected_report_sha256=sha256(raw).hexdigest(), knowledge=c.knowledge,original_request_reader=c.model.original_request_reader)
    return record


def test_candidate_waits_then_same_run_resumes_without_reset(case):
    before = pause(case)
    assert before['tool_calls'] == before['model_calls'] == 11
    assert len(before['requirements']) == 8
    packet = d.review_packet(case.source, case.store, case.knowledge,case.model.original_request_reader)
    assert 'raw_response' not in packet and 'report_text' not in packet
    result = run(case.source, case.model, case.tools, case.store, case.manifest)
    assert result['stop_reason'] == d.WAITING and len(case.model.calls) == 11
    register(case)
    run_id = case.store.run_id
    case.store.close(); case.store = ReadinessStore(case.root/'runs', run_id)
    result = run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=12)
    state = case.store.load()
    assert result['stop_reason'] == 'PAUSED_CHECKPOINT'
    assert state['phase'] == 'investigation' and state['discovered']
    assert state['model_calls'] == state['tool_calls'] == 12
    assert state['requirements'] == before['requirements']
    assert state['relation_plan'] == before['relation_plan']
    assert state['manifest'] == before['manifest'] and case.store.run_id == run_id
    responses = [e for e in case.store.events() if e['kind']=='model_response']
    assert len(responses) == 12 and all(len(e['payload']['host_action_sha256'])==64 for e in responses)
    from ada.agent.readiness import context
    envelope = context(case.source, state)
    assert envelope['state']['historical_relation_lineage'] is True
    assert 'offline-external-review' not in json.dumps(envelope)
    assert 'report_text' not in json.dumps(envelope)


@pytest.mark.parametrize('decision,unresolved,findings', [('NOT_MET',0,[]),('PASS',1,[]),('PASS',0,['gap'])])
def test_not_met_or_unresolved_never_continues(case, decision, unresolved, findings):
    pause(case)
    if decision == 'PASS':
        with pytest.raises(ValueError, match='unresolved'):
            register(case,decision,findings,unresolved)
    else: register(case,decision,findings,unresolved)
    result = run(case.source, case.model, case.tools, case.store, case.manifest)
    assert result['stop_reason']==d.WAITING and len(case.model.calls)==11


@pytest.mark.parametrize('change', ['requirement','lineage','method','original_action','response_digest','counterfeit_receipt'])
def test_changed_checkpoint_or_original_events_fail_before_model(case, change):
    pause(case); register(case)
    state = case.store.load()
    if change=='requirement': state['requirements'][0]['description'] += ' changed'
    elif change=='lineage': state['relation_plan']['operations'][0]['action'] += ' changed'
    elif change=='method': state['method_reference']['title']='changed'
    elif change=='counterfeit_receipt':
        state['delivery_review']={'event_id':'fake','candidate_sha256':state['delivery_snapshot']['candidate_sha256'],'report_sha256':'0'*64}
    else:
        kind='action' if change=='original_action' else 'model_response'
        event=next(e for e in case.store.events() if e['kind']==kind)
        payload=event['payload']; payload['tampered']=True
        case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(payload),event['id']))
        case.store.connection.commit()
    case.store.save(state)
    with pytest.raises(ValueError):run(case.source,case.model,case.tools,case.store,case.manifest)
    assert len(case.model.calls)==11


def test_interrupted_execution_without_evidence_rejects_before_new_model_call(case, monkeypatch):
    """The existing full-run replay refuses this crash gap before graph execution."""
    class Crash(BaseException):
        pass
    append=case.store.append
    def interrupt(identity,kind,payload,**kwargs):
        result=append(identity,kind,payload,**kwargs)
        if kind=='execution' and payload.get('success'):
            raise Crash()
        return result
    monkeypatch.setattr(case.store,'append',interrupt)
    with pytest.raises(Crash):
        run(case.source,case.model,case.tools,case.store,case.manifest)
    monkeypatch.setattr(case.store,'append',append)
    calls=list(case.model.calls);originals=copy.deepcopy(case.model.originals)
    assert calls and any(e['kind']=='execution' for e in case.store.events())
    with pytest.raises(ValueError,match='delivery_execution_evidence_missing'):
        run(case.source,case.model,case.tools,case.store,case.manifest)
    assert case.model.calls==calls and case.model.originals==originals


@pytest.mark.parametrize('change',['source','permission'])
def test_source_change_or_revoked_material_blocks_review_and_resume(case,change):
    pause(case)
    if change=='source':
        case.source.specification['clauses'][0]['text'] += 'changed'
    else:
        p=case.knowledge.grants_path; grants=json.loads(p.read_bytes())
        grants['documents']['analysis-method']['cloud_roles']=[];p.write_bytes(canonical(grants))
    with pytest.raises((ValueError,PermissionError)):
        d.begin_review(case.source,case.store,'no',case.knowledge,case.model.original_request_reader)
    with pytest.raises((ValueError,PermissionError)):
        run(case.source,case.model,case.tools,case.store,case.manifest)
    assert len(case.model.calls)==11


def test_model_cannot_register_review_and_tool_count_not_reset(case):
    state=pause(case)
    assert not check(Action('register_requirement_review',{},'Claim pass',[]),state)[0]
    register(case);d.advance(case.source,state,case.store,case.knowledge,case.model.original_request_reader)
    state['tool_calls']=40
    assert check(Action('discover_sources',{},'Discover',[]),state)==(False,'tool_budget_exhausted')


def test_legacy_relation_candidate_still_terminates(case):
    manifest=copy.deepcopy(case.manifest);manifest.pop('gate_a_delivery')
    result=run(case.source,case.model,case.tools,case.store,manifest)
    assert result['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert case.store.load()['done'] is True and len(case.model.calls)==11
    assert not any(e['kind'].startswith('delivery_') for e in case.store.events())


def test_revision_invalidates_old_semantic_receipt(case):
    state=pause(case);register(case)
    d.advance(case.source,state,case.store,case.knowledge,case.model.original_request_reader)
    before=digest(state['requirements'])
    state['requirements'][0]['description'] += ' revised'
    d.revised(state,case.store,before);case.store.save(state)
    assert state['phase']==d.PHASE and state.get('delivery_review') is None
    assert state.get('delivery_snapshot') is None and state['done'] is False
    # A checkpoint-only mutation cannot be dressed up as a model revision.
    with pytest.raises(ValueError,match='candidate_not_from_actions'):
        d.advance(case.source,state,case.store,case.knowledge,case.model.original_request_reader)


def test_scope_and_role_configuration_rejected_before_calls(case):
    bad=copy.deepcopy(case.manifest);bad['plan']['max_owner_calls_per_run']=5
    with pytest.raises(ValueError,match='delivery_configuration_invalid'):
        run(case.source,case.model,case.tools,case.store,bad)
    assert not case.model.calls


def test_real_graph_revision_requires_new_host_review_before_further_actions(case):
    from tests.unit.test_host_disposition_review import host_note
    pause(case);register(case)
    run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=12)
    case.source.inspect=case.source.original.inspect
    class Investigation:
        def __init__(self):
            self.calls=0
            self.original_request_reader=case.model.original_request_reader
        def propose(self,envelope,*args):
            self.calls+=1;s=envelope['state']
            refs=[e['id'] for e in s['known_evidence'] if e['tool']=='inspect_source']
            if not refs:
                action={'tool':'inspect_source','parameters':{'source':'orders','where':{}},
                        'reason':'Inspect a model-selected source in this test','evidence_ids':[s['known_evidence'][-1]['id']]}
            else:
                rows=[copy.deepcopy(r) for r in s['requirements'] if r['coverage']=='deep']
                rows[0]['description']+=' Neutral revision after observation.'
                notes=[host_note(r['id']) for r in rows]
                for note in notes:note['evidence_ids']=refs[-1:]
                action={'tool':'refine_requirements','parameters':{'requirements':rows,
                    'resolutions':[],'exclusions':[],'condition_reviews':notes},
                    'reason':'Revise candidate against actual observed source','evidence_ids':refs[-1:]}
            raw=json.dumps(action)
            case.model.record_original(envelope,args[0],raw)
            return raw,{'offline':True}
    model=Investigation()
    result=run(case.source,model,case.tools,case.store,case.manifest)
    state=case.store.load()
    assert result['stop_reason']==d.WAITING and model.calls==2
    assert state['model_calls']==state['tool_calls']==14 and state['requirements_refined']
    assert state.get('delivery_review') is None and state.get('delivery_snapshot')
    assert 'analysis_items' not in state  # no invented O-analysis to satisfy a legacy parser
    events=case.store.events()
    assert len([e for e in events if e['kind']=='delivery_review_invalidated'])==1
    assert len([e for e in events if e['kind']=='delivery_candidate_frozen'])==2
    register(case,task='second-offline-review')
    assert d.advance(case.source,state,case.store,case.knowledge,case.model.original_request_reader)
    assert state['phase']=='investigation' and state['model_calls']==14


def test_delivery_owner_clarifications_share_four_request_limit(case):
    state=pause(case);register(case);d.advance(case.source,state,case.store,case.knowledge,case.model.original_request_reader)
    state.update(phase='investigation',discovered=True,alignments=3)
    assert check(Action('clarify_rules',{'questions':['Which documented rule applies?']},'Clarify',[]),state)[0]
    state['alignments']=4
    assert not check(Action('clarify_rules',{'questions':['Which documented rule applies?']},'Clarify',[]),state)[0]


def test_persisted_response_binding_rejects_action_changed_before_freeze(case):
    # Stop immediately after model repair but before the host freeze node.
    result=run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=11)
    assert result['stop_reason']=='PAUSED_CHECKPOINT'
    state=case.store.load();assert state['phase']==d.PHASE and not state.get('delivery_snapshot')
    event=next(e for e in case.store.events() if e['kind']=='action')
    p=event['payload'];p['parameters']['plan']['operations'][0]['action']+=' altered'
    case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(p),event['id']))
    case.store.connection.commit()
    with pytest.raises(ValueError,match='response_action_binding'):
        run(case.source,case.model,case.tools,case.store,case.manifest)

@pytest.mark.parametrize('field,value', [('raw_wire_sha256','0'*64),('host_action_sha256','1'*64),('thin_binding',{'forged':True})])
def test_pre_freeze_response_metadata_requires_original_ledger(case,field,value):
    run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=11)
    event=next(e for e in case.store.events() if e['kind']=='model_response')
    payload=event['payload'];payload[field]=value
    case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(payload),event['id']))
    case.store.connection.commit()
    with pytest.raises(ValueError,match='delivery_'):
        run(case.source,case.model,case.tools,case.store,case.manifest)

@pytest.mark.parametrize('change',['evidence','discovered','phase','delivery_resume_phase','model_calls','tool_calls','alignments','contract_errors','gate_denials'])
def test_checkpoint_control_and_evidence_are_reconstructed(case,change):
    pause(case);register(case)
    state=case.store.load()
    if change=='evidence':state['evidence'].append({'id':'forged-evidence','tool':'inspect_source'})
    elif change=='discovered':state[change]=True
    elif change=='phase':state[change]='investigation'
    elif change=='delivery_resume_phase':state[change]='validating'
    else:state[change]=0 if state.get(change,0) else 7
    case.store.save(state)
    with pytest.raises(ValueError,match='delivery_'):
        run(case.source,case.model,case.tools,case.store,case.manifest)
    assert len(case.model.calls)==11

@pytest.mark.parametrize('change',['missing','unknown','raw','projection','usage'])
def test_original_ledger_and_model_usage_required_before_freeze(case,change):
    run(case.source,case.model,case.tools,case.store,case.manifest,pause_after=11)
    response=next(e for e in case.store.events() if e['kind']=='model_response')
    row=case.model.originals[response['payload']['request_id']]
    if change=='missing':del case.model.originals[row['id']]
    elif change=='unknown':row['status']='UNKNOWN'
    elif change=='raw':row['response']='{}'
    elif change=='projection':row['projection']='0'*64
    else:
        payload=response['payload'];payload['usage_event_id']='forged-usage'
        case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(payload),response['id']))
        case.store.connection.commit()
    with pytest.raises(ValueError,match='delivery_'):
        run(case.source,case.model,case.tools,case.store,case.manifest)


def test_delivery_without_original_reader_is_closed_and_fixture_labeled(case):
    pause(case)
    assert d.review_packet(case.source,case.store,case.knowledge,case.model.original_request_reader)['evidence_class']=='offline_fixture_only'
    with pytest.raises(ValueError,match='original_request_reader_required'):
        d.review_packet(case.source,case.store,case.knowledge)
    with pytest.raises(ValueError,match='original_request_reader_required'):
        run(case.source,SimpleNamespace(propose=case.model.propose),case.tools,case.store,case.manifest)


def test_failed_execution_remains_in_counters_on_resume(case):
    pause(case);register(case)
    def fail():raise ValueError('offline_source_failure')
    case.source.discover=fail
    result=run(case.source,case.model,case.tools,case.store,case.manifest)
    state=case.store.load()
    assert state['tool_calls']==12 and state['model_calls']==12 and state['contract_errors']==1
    d.verify(case.source,state,case.store,case.knowledge,case.model.original_request_reader)
    state['tool_calls']=11;case.store.save(state)
    with pytest.raises(ValueError,match='tool_calls_changed'):
        run(case.source,case.model,case.tools,case.store,case.manifest)
