"""Offline candidate continuation: no business-model or semantic acceptance claim."""
import copy
import json
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import digest
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from tests.integration.test_condition_review_route import ReviewedModel, REVIEW_MANIFEST
from tests.integration.test_gate_a_route import setup


def candidate_fixture(tmp_path):
    source,runner,tools,parent,_=setup(tmp_path)
    run(source,ReviewedModel(source),tools,parent,REVIEW_MANIFEST,offline_owner=True,pause_after=24)
    old=parent.load()
    assert len(old['reviewed_clause_ids'])==8 and old['discovered'] and not old.get('plan')
    events=parent.events()
    actions={e['id']:e['payload'] for e in events if e['kind']=='action'}
    executions={e['id']:e['payload'] for e in events if e['kind']=='execution'}
    queries=[]
    for event in events:
        if event['kind']!='evidence' or event['payload']['tool'] not in {
                'discover_sources','inspect_source','profile_source','test_relationship'}:
            continue
        execution=executions[event['payload']['execution_id']]
        action=actions[execution['action_id']]
        queries.append(dict(tool=action['tool'],parameters=action['parameters'],
            observation_sha256=digest(event['payload']['observation']),parent_action_id=execution['action_id'],
            parent_evidence_id=event['id'],parent_request_id=f"{parent.run_id}:ada:{action['call']-1}"))
    body={k:copy.deepcopy(old[k]) for k in ('requirements','analysis_items','analysis_resolution')}
    body['queries']=queries
    seed=dict(body,lineage={'seed_version':'candidate-seed-v1','parent_run_id':parent.run_id,
        'parent_manifest_sha256':digest(REVIEW_MANIFEST),'candidate_snapshot_sha256':digest(body),
        'source_version':source.version,'parent_event_sha256':digest(events)})
    parent.close()
    child=ReadinessStore(tmp_path/'runs')
    manifest=dict(REVIEW_MANIFEST,candidate_lineage=seed['lineage'])
    return source,tools,child,manifest,seed


@pytest.mark.parametrize('resume_at',[None,3,9,14])
def test_candidate_rechecks_all_clauses_and_queries_with_fresh_authority(tmp_path,resume_at):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    initial=copy.deepcopy(seed)
    model=ReviewedModel(source)
    if resume_at is not None:
        run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True,pause_after=resume_at)
        saved=store.load()
        assert not saved.get('approval') and not saved.get('artifact')
        run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True)
    state=store.load()
    assert model.drafted==[] and model.calls==10
    assert model.reviewed==[c['id'] for c in source.specification['clauses']]
    assert result['after']['passed'] and not result['whole_target_ready']
    assert result['revalidated_parent_queries']==len(seed['queries'])==7
    assert seed==initial and state['candidate_seed']==initial
    events=store.events()
    imports=[e for e in events if e['kind']=='candidate_import']
    validations=[e for e in events if e['kind']=='source_revalidation']
    assert len(imports)==1 and len(validations)==7
    assert not imports[0]['payload']['formal_acceptance']
    assert len({e['payload']['child_evidence_id'] for e in validations})==7
    assert not {e['id'] for e in state['evidence']}&{q['parent_evidence_id'] for q in seed['queries']}
    assert all(not e['payload']['formal_acceptance'] for e in validations)
    first_validation=events.index(validations[0])
    assert sum(e['kind']=='condition_review' for e in events[:first_validation])==8
    assert [e['payload']['origin'] for e in events if e['kind']=='action' and e['payload']['tool']=='align_plan']==['model']
    assert all(r['outcome']!='FIXED' for r in result['requirements'])
    store.close()


def test_candidate_never_imports_parent_approval_or_effect(tmp_path):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    seed['approval']={'approved':True}
    with pytest.raises(ValueError,match='candidate_seed_contract'):
        run(source,ReviewedModel(source),tools,store,manifest,candidate_seed=seed,offline_owner=True)
    assert store.load() is None and tools.runner.calls==0
    store.close()


@pytest.mark.parametrize('changed',['requirements','lineage','version','resume'])
def test_candidate_payload_and_manifest_bound_on_start_and_resume(tmp_path,changed):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    if changed=='resume':
        run(source,ReviewedModel(source),tools,store,manifest,candidate_seed=seed,offline_owner=True,pause_after=1)
        state=store.load();state['candidate_seed']['requirements'][0]['information']=['changed'];store.save(state)
    elif changed=='requirements': seed['requirements'][0]['information']=['changed']
    elif changed=='lineage': manifest=copy.deepcopy(manifest);manifest['candidate_lineage']['parent_event_sha256']='changed'
    else:
        seed['requirements'][0]['version']='wrong'
        seed['lineage']['candidate_snapshot_sha256']=digest({k:v for k,v in seed.items() if k!='lineage'})
    with pytest.raises(ValueError,match='candidate_seed_'):
        run(source,ReviewedModel(source),tools,store,manifest,candidate_seed=seed,offline_owner=True)
    assert tools.runner.calls==0
    store.close()


def test_changed_observation_stops_revalidation_before_alignment(tmp_path,monkeypatch):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    original=source.inspect
    monkeypatch.setattr(source,'inspect',lambda *args:dict(original(*args),matching_rows=True))
    result=run(source,ReviewedModel(source),tools,store,manifest,candidate_seed=seed,offline_owner=True)
    state=store.load()
    assert state['candidate_query_cursor']==1 and not state.get('plan') and tools.runner.calls==0
    assert result['stop_reason']=='TOOL_CONTRACT_OR_SYSTEM'
    assert state['last_error']['reason']=='candidate_source_observation_changed'
    assert sum(e['kind']=='source_revalidation' for e in store.events())==1
    store.close()


def test_revalidation_uses_current_gate_and_stops_on_denial(tmp_path,monkeypatch):
    from ada.agent import readiness
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    original=readiness.check
    def deny(action,state):
        return (False,'current_policy_denied') if state.get('action_origin')=='parent_query_revalidation' else original(action,state)
    monkeypatch.setattr(readiness,'check',deny)
    result=run(source,ReviewedModel(source),tools,store,manifest,candidate_seed=seed,offline_owner=True)
    assert result['stop_reason']=='INCOMPLETE_GATE_current_policy_denied'
    assert store.load()['candidate_query_cursor']==0 and tools.runner.calls==0
    store.close()


def test_empty_parent_queries_require_model_discovery_again(tmp_path):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    seed['queries']=[]
    seed['lineage']['candidate_snapshot_sha256']=digest({k:v for k,v in seed.items() if k!='lineage'})
    model=ReviewedModel(source)
    result=run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True)
    assert model.calls==17 and result['after']['passed']
    assert result['revalidated_parent_queries']==0
    store.close()


def test_cli_continuation_is_bound_to_registered_child_manifest(tmp_path,monkeypatch):
    import sqlite3
    import ada.cli_gate_a as cli
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    db=sqlite3.connect(':memory:');db.execute('CREATE TABLE runs(id TEXT,manifest TEXT)')
    db.execute('INSERT INTO runs VALUES(?,?)',(store.run_id,json.dumps(manifest)))
    ledger=SimpleNamespace(db=db)
    captured=[]
    def load(path,*args,**kwargs):
        captured.append((path,kwargs));return copy.deepcopy(seed)
    monkeypatch.setattr(cli,'load_candidate_seed',load)
    args=SimpleNamespace(continue_candidates=None,resume=store.run_id,runs=tmp_path/'runs')
    current={k:v for k,v in manifest.items() if k!='candidate_lineage'}
    assert cli.candidate_continuation(args,source,ledger,current)==seed
    assert captured[0][0].name==seed['lineage']['parent_run_id']
    assert captured[0][1]['validation_scope']==cli.APPROVED_VALIDATION_SCOPE
    with pytest.raises(ValueError,match='resume_version_changed'):
        cli.candidate_continuation(args,source,ledger,dict(current,condition_review_mode='changed'))
    db.close();store.close()


@pytest.mark.parametrize('invalid',[False,True])
@pytest.mark.parametrize('mode',['counterexample_v1','counterexample_host_disposition_v1'])
def test_counterexample_mode_connects_to_seed_route_without_extra_review_calls(tmp_path,invalid,mode):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    manifest['condition_review_mode']=mode
    class Counterexamples(ReviewedModel):
        def propose(self,envelope,*args):
            assert envelope['state']['condition_review_mode']==mode
            raw,usage=super().propose(envelope,*args)
            action=json.loads(raw)
            for note in action['parameters'].get('condition_reviews',[]):
                note.pop('challenge')
                if mode=='counterexample_host_disposition_v1': note.pop('disposition')
                note.update(necessity_check='Test whether the input is necessary for the stated branch.',
                    sufficiency_check='Test whether all operands are present for the stated operation.',
                    outcome_independence_check='A negative outcome may still have complete input data.')
                if invalid: note['necessity_check']=' '
            return json.dumps(action),usage
    model=Counterexamples(source)
    result=run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True)
    if invalid:
        assert not store.load()['reviewed_clause_ids'] and not store.load().get('plan')
        assert store.load()['requirements']==seed['requirements'] and tools.runner.calls==0
    else:
        assert model.calls==10 and len(result['condition_reviews'])==9 and result['after']['passed']
        assert all(not note['semantic_acceptance'] for note in result['condition_reviews'])
        if mode=='counterexample_host_disposition_v1':
            assert all(note['disposition_origin']=='host' for review in result['condition_reviews'] for note in review['reviews'])
    store.close()


@pytest.mark.parametrize('parent_mode',['quote','field_pointer_v1','field_pointer_v2'])
def test_preflight_and_direct_run_reject_incompatible_parent_trace_before_model(tmp_path,parent_mode):
    from ada.cli_gate_a import candidate_continuation
    from tests.unit.test_readiness_seed import fixture,load
    parent=fixture(tmp_path,mode=parent_mode)
    directory,source,ledger,state=parent
    manifest=dict(state['manifest'],analysis_reference_mode='field_pointer_v2',condition_review_mode='counterexample_v1')
    args=SimpleNamespace(continue_candidates=directory.name,resume=None,runs=directory.parent)
    before=ledger.usage()
    if parent_mode=='field_pointer_v2':
        seed=candidate_continuation(args,source,ledger,manifest)
        assert seed['analysis_resolution']['reference_mode']==parent_mode
    else:
        with pytest.raises(ValueError,match='candidate_seed_reference_mode_changed'):
            candidate_continuation(args,source,ledger,manifest)
        seed=load(parent)
        store=ReadinessStore(directory.parent)
        class NeverModel:
            def propose(self,*args): pytest.fail('Incompatible trace reached model')
        with pytest.raises(ValueError,match='candidate_seed_reference_mode_changed'):
            run(source,NeverModel(),None,store,manifest,candidate_seed=seed)
        assert store.load() is None and store.events()==[]
        store.close()
    assert ledger.usage()==before
    ledger.close()


def test_candidate_only_window_rejects_restart_from_scratch_before_registration(tmp_path):
    from ada.cli_gate_a import candidate_continuation
    args=SimpleNamespace(continue_candidates=None,resume=None,runs=tmp_path)
    with pytest.raises(ValueError,match='candidate_continuation_required_for_window'):
        candidate_continuation(args,None,None,{'candidate_continuation_required':True})


@pytest.mark.parametrize('resume_at',[None,3,7,10])
def test_candidate_revalidates_observed_business_facts_before_single_review_pass(tmp_path,resume_at):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    manifest['candidate_revalidate_before_review']=True
    class InformedReview(ReviewedModel):
        expect_discovery_in_review=True
        def propose(self,envelope,*args):
            state=envelope['state']
            if state['phase']=='requirement_review':
                assert state['discovery']['rules']==source.rules
                assert {e['source'] for e in state['known_evidence'] if e['tool']=='inspect_source'}==set(source.ids)
                assert envelope['observations']
            return super().propose(envelope,*args)
    model=InformedReview(source)
    if resume_at is not None:
        run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True,pause_after=resume_at)
        run_id=store.run_id;store.close();store=ReadinessStore(tmp_path/'runs',run_id)
    result=run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True)
    assert result['after']['passed'] and model.calls==10
    assert len(model.reviewed)==8 and result['revalidated_parent_queries']==7
    events=store.events()
    first_review=next(i for i,e in enumerate(events) if e['kind']=='condition_review')
    assert sum(e['kind']=='source_revalidation' for e in events[:first_review])==7
    assert not any(e['kind']=='action' and e['payload']['tool']=='discover_sources' and
                   e['payload']['origin']=='model' for e in events)
    store.close()


def test_pre_review_revalidation_rejects_parent_without_queries_before_execution(tmp_path):
    source,tools,store,manifest,seed=candidate_fixture(tmp_path)
    manifest['candidate_revalidate_before_review']=True
    seed['queries']=[]
    seed['lineage']['candidate_snapshot_sha256']=digest({k:seed[k] for k in ('requirements','analysis_items','analysis_resolution','queries')})
    model=ReviewedModel(source)
    with pytest.raises(ValueError,match='candidate_revalidation_queries_required'):
        run(source,model,tools,store,manifest,candidate_seed=seed,offline_owner=True)
    assert store.load() is None and model.calls==0 and tools.runner.calls==0
    store.close()
