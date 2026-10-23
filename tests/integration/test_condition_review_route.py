"""Scripted structural regressions, not proof of model semantic quality."""
import copy
import json

import pytest

from ada.agent.readiness import run
from ada.adapters.catalog import canonical
from ada.state.readiness_store import ReadinessStore
from tests.integration.test_clause_drafting import ClauseModel, MANIFEST
from tests.integration.test_gate_a_route import setup


REVIEW_MANIFEST = dict(MANIFEST, clause_requirement_review=True,
    analysis_reference_mode='field_pointer_v2', plan={'max_proposals_per_run':32})


class ReviewedModel(ClauseModel):
    def __init__(self, source, attack=None):
        super().__init__(source)
        self.review_attack = attack
        self.reviewed = []

    def propose(self, envelope, *args):
        state = envelope['state']
        if state['phase'] == 'requirement_review':
            self.calls += 1
            before = canonical(envelope)
            payload = self.adapter.project(envelope)
            assert canonical(envelope) == before
            self.bounds.append(len(canonical(payload)) + 512)
            clause = state['review_clause']['id']
            self.reviewed.append(clause)
            assert (state['discovery'] is not None)==getattr(self,'expect_discovery_in_review',False)
            assert not state['deep_definitions_complete']
            updates = copy.deepcopy([r for r in state['requirements'] if r['specification_refs'] == [clause]])
            assert {r['id'] for r in updates} == set(state['full_definition_ids'])
            assert all(x['clause_id'] == clause for x in state['analysis_items'])
            for r in updates:
                r['information'][0] += ' with observable support'
            refs = [e['id'] for e in state['known_evidence']][-1:]
            params = {'requirements':updates, 'resolutions':[
                {'analysis_id':x['id'],'targets':[{'requirement_id':updates[0]['id'],'field':'information','index':0}]}
                for x in state['analysis_items']], 'exclusions':[], 'condition_reviews':[
                {'requirement_id':r['id'], 'challenge':'An unresolved outcome can still have complete inputs.',
                 'disposition':'revised','rationale':'Describe the observable input independently of its value.', 'evidence_ids':refs}
                for r in updates]}
            tool = 'review_requirements'
            if self.review_attack == 'skip':
                tool, params = 'discover_sources', {}
            elif self.review_attack == 'lost_trace':
                params['resolutions'] = []
            elif self.review_attack == 'false_retained':
                params['condition_reviews'][0]['disposition'] = 'retained'
            elif self.review_attack == 'missing_note':
                params['condition_reviews'] = []
            elif self.review_attack == 'cross_clause':
                updates[0]['specification_refs'] = ['S8']
            elif self.review_attack == 'unknown_evidence':
                params['condition_reviews'][0]['evidence_ids'] = ['not-observed']
            elif self.review_attack == 'rewrite_other_trace':
                params['resolutions'].append({'analysis_id':'A8','targets':[{'requirement_id':'R-S8','field':'information','index':0}]})
            return json.dumps({'tool':tool, 'parameters':params, 'reason':'Counterexample-based candidate review', 'evidence_ids':refs}), {'offline':True}
        if state['phase'] == 'discovery':
            assert state['reviewed_clause_ids'] == [x['id'] for x in self.source.specification['clauses']]
        raw, usage = super().propose(envelope, *args)
        proposal = json.loads(raw)
        if proposal['tool'] == 'refine_requirements':
            refs = [e['id'] for e in state['known_evidence'] if e['tool']=='inspect_source']
            proposal['evidence_ids'] = refs
            proposal['parameters']['condition_reviews'] = [
                {'requirement_id':r['id'], 'challenge':'Would an unfavorable observed value invalidate input availability?',
                 'disposition':'retained', 'rationale':'Retain the definition; observed values do not prove semantic coverage.',
                 'evidence_ids':refs[:1]} for r in proposal['parameters']['requirements']]
            if self.review_attack == 'uncited_refinement':
                proposal['parameters']['condition_reviews'][0]['evidence_ids'] = []
            raw = json.dumps(proposal)
        return raw, usage


@pytest.mark.parametrize('resume',[False,True])
def test_full_clause_review_preserves_versions_trace_and_resume(tmp_path,resume):
    source, runner, tools, store, _ = setup(tmp_path)
    model = ReviewedModel(source)
    if resume:
        run(source,model,tools,store,REVIEW_MANIFEST,offline_owner=True,pause_after=11)
        state = store.load()
        assert state['reviewed_clause_ids'] == ['S1','S2'] and not state['discovered']
        first = copy.deepcopy(state['condition_reviews'])
        run_id = store.run_id
        store.close()
        store = ReadinessStore(tmp_path/'runs',run_id)
    result = run(source,model,tools,store,REVIEW_MANIFEST,offline_owner=True)
    assert model.reviewed == [x['id'] for x in source.specification['clauses']]
    assert model.calls == 26 and runner.calls == 1 and result['after']['passed']
    assert len(result['condition_reviews']) == 9
    assert all(not item['semantic_acceptance'] for item in result['condition_reviews'])
    if resume:
        assert result['condition_reviews'][:2] == first
    assert not result['whole_target_ready']
    assert all(r['information'][0].endswith('observable support') for r in store.load()['requirements'])
    assert len(result['analysis_resolution']['resolutions']) == 8
    assert len(result['condition_reviews'][-1]['reviews']) == 2
    assert all(x['disposition']=='retained' for x in result['condition_reviews'][-1]['reviews'])
    store.close()


@pytest.mark.parametrize('attack',['skip','lost_trace','false_retained','missing_note','cross_clause','unknown_evidence','rewrite_other_trace'])
def test_invalid_review_cannot_advance_or_overwrite_prior_definitions(tmp_path,attack):
    source, runner, tools, store, _ = setup(tmp_path)
    model = ReviewedModel(source,attack)
    run(source,model,tools,store,REVIEW_MANIFEST,offline_owner=True)
    state=store.load()
    assert state['done'] and not state['discovered'] and runner.calls == 0
    assert not state.get('reviewed_clause_ids') and not state.get('condition_reviews')
    assert all(not r['information'][0].endswith('observable support') for r in state['requirements'])
    store.close()


def test_refinement_requires_observed_cited_support_even_when_unchanged(tmp_path):
    source, runner, tools, store, _ = setup(tmp_path)
    run(source,ReviewedModel(source,'uncited_refinement'),tools,store,REVIEW_MANIFEST,offline_owner=True)
    state=store.load()
    assert state['done'] and not state.get('requirements_refined') and runner.calls == 0
    assert state['last_error']['reason'] == 'condition_review_investigation_required'
    store.close()


def test_review_mode_requires_batch_analysis_workflow(tmp_path):
    source,runner,tools,store,_=setup(tmp_path)
    with pytest.raises(ValueError,match='clause_review_requires_clause_drafting'):
        run(source,ReviewedModel(source),tools,store,dict(REVIEW_MANIFEST,clause_drafting=False),offline_owner=True)
    store.close()


@pytest.mark.parametrize('malformed',[None,17,'not a list'])
def test_malformed_review_notes_remain_rejected_candidate_and_can_be_corrected(tmp_path,malformed):
    class CorrectedModel(ReviewedModel):
        invalid=False
        def propose(self,envelope,*args):
            raw,usage=super().propose(envelope,*args)
            action=json.loads(raw)
            if action['tool']=='review_requirements' and not self.invalid:
                action['parameters']['condition_reviews']=malformed
                self.invalid=True
            elif envelope['state'].get('rejected_proposal'):
                assert envelope['state']['rejected_proposal']['parameters']['condition_reviews']==malformed
                assert envelope['state']['reviewed_clause_ids']==[]
            return json.dumps(action),usage
    source,runner,tools,store,_=setup(tmp_path)
    result=run(source,CorrectedModel(source),tools,store,REVIEW_MANIFEST,offline_owner=True)
    assert result['after']['passed'] and runner.calls==1
    assert len(result['condition_reviews'])==9 and not store.load().get('rejected_proposal')
    store.close()
