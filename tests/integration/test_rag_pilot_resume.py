import copy
import json
from dataclasses import replace

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.state.stage import StageLedger
from ada.state.readiness_store import ReadinessStore
from ada.state import gate_a_pilot_resume_budget as budget
from scripts import resume_rag_pilot as resume
from scripts import run_rag_pilot as live
from scripts.rag_pilot_preflight import OfflineTransport,fixture_requirements
from tests.integration.test_rag_pilot_live import setup


@pytest.fixture
def stopped(setup,monkeypatch):
    env,workspace,stage=setup
    class DraftOnly(OfflineTransport):
        def __init__(self):super().__init__('control',fixture_requirements(8,180))
        def post(self,cfg,payload):
            self.envelope=json.loads(payload['messages'][1]['content'])['context']
            return super().post(cfg,payload)
    project=live.PilotModel.project
    def capped(self,envelope):
        if envelope['state']['phase']=='requirement_review':
            raise ModelCallError('input_projection_too_large')
        return project(self,envelope)
    monkeypatch.setattr(live,'HTTPSJSONTransport',DraftOnly)
    monkeypatch.setattr(live.PilotModel,'project',capped)
    parents={}
    for arm in ('control','enhanced'):
        r=live.execute(env,workspace,stage,arm)
        p=ReadinessStore(workspace/arm/'runs',resume=r['run_id'])
        parents[arm+'_resume']={'run_id':p.run_id,'state_sha256':digest(p.load()),
            'events_sha256':digest(p.connection.execute('SELECT * FROM events ORDER BY rowid').fetchall())}
        p.close()
    monkeypatch.setattr(live.PilotModel,'project',project)
    monkeypatch.setattr(budget,'PARENTS',parents)
    ledger=StageLedger(stage,live.read_plan(stage));monkeypatch.setattr(budget,'BASELINE',ledger.usage())
    ledger.close()
    monkeypatch.setattr(resume,'authority',lambda:None)
    return env,workspace,stage


def amend(stage):
    old=live.read_plan(stage);ledger=StageLedger(stage,old)
    before=ledger.db.execute('SELECT * FROM requests').fetchall()
    oldruns=ledger.db.execute('SELECT * FROM runs').fetchall()
    plan=budget.upgrade_plan(old);ledger.amend_plan(plan,budget.AUTHORIZATION)
    assert ledger.db.execute('SELECT * FROM requests').fetchall()==before
    assert ledger.db.execute('SELECT * FROM runs').fetchall()==oldruns
    ledger.close()
    return plan


@pytest.mark.parametrize('arm,count',[('control',1),('enhanced',4)])
def test_continuation_runs_original_graph_preserves_parents_and_caps(stopped,monkeypatch,arm,count):
    env,w,stage=stopped
    assert resume.execute(env,w,stage,arm,preflight=True)['api_calls']==0
    plan=amend(stage)
    payloads=[]
    class Fake(OfflineTransport):
        def __init__(self):super().__init__(arm,fixture_requirements(8,180))
        def post(self,cfg,payload):
            self.envelope=json.loads(payload['messages'][1]['content'])['context']
            payloads.append(self.envelope)
            return super().post(cfg,payload)
    monkeypatch.setattr(resume,'HTTPSJSONTransport',Fake)
    result=resume.execute(env,w,stage,arm)
    assert result['complete_requirement_prefix'] and result['run_usage'][0]==count
    assert len(payloads)==count and all(p['state']['phase']=='requirement_review' for p in payloads)
    with pytest.raises(FileExistsError):resume.execute(env,w,stage,arm)
    ledger=StageLedger(stage,plan)
    with pytest.raises(ValueError,match='pilot_arm_exhausted'):
        ledger.reserve('extra',result['run_id'],'R','ada','payload',budget.AMOUNT)
    assert result['stage_usage'][0]==318 if arm=='enhanced' else result['stage_usage'][0]==315
    ledger.close()
    with pytest.raises(ValueError,match='requires_original_stage_history'):StageLedger(w/'new-ledger',plan)


def test_changed_parent_and_revoked_knowledge_stop_without_reservation(stopped):
    env,w,stage=stopped
    p=ReadinessStore(w/'enhanced/runs',resume=budget.PARENTS['enhanced_resume']['run_id'])
    s=p.load();s['requirements'][0]['information'].append('tamper');p.save(s);p.close()
    with pytest.raises(ValueError,match='continuation_parent_changed'):
        resume.execute(env,w,stage,'enhanced',preflight=True)
    grants=w/'knowledge/grants.json';g=json.loads(grants.read_bytes())
    g['documents']['analysis-method']['cloud_roles']=[];grants.write_text(json.dumps(g))
    with pytest.raises(ValueError,match='continuation_source_or_session_changed'):
        resume.execute(env,w,stage,'control',preflight=True)


def test_new_unknown_blocks_continuation_and_exact_config_required(stopped):
    env,w,stage=stopped;plan=amend(stage)
    ledger=StageLedger(stage,plan)
    source,k=resume.inputs(env,w)
    p=ReadinessStore(w/'control/runs',resume=budget.PARENTS['control_resume']['run_id'])
    state=resume.child_state(p.load(),plan,'control');p.close()
    ledger.register_run('child',state['manifest'])
    with pytest.raises(ValueError,match='request_model_config_changed'):
        ledger.validate_model('child',dict(budget.expected_config(),max_output_tokens=13000))
    ledger.reserve('timeout','child','R','ada','p',budget.AMOUNT);ledger.unknown('timeout','timeout_unknown')
    with pytest.raises(ValueError,match='pilot_new_or_changed_unknown'):
        ledger.reserve('retry','child','R','ada','p',budget.AMOUNT)
    ledger.close()


def test_full_worst_case_fits_actual_remaining_budget_and_timeout_bound():
    assert 15404466+5*budget.AMOUNT.cost_micros==21818106<22000000
    cfg=resume.config();assert cfg.timeout_seconds==360 and cfg.output_reservation_tokens==12298
    with pytest.raises(ValueError,match='invalid_cloud_config'):replace(cfg,timeout_seconds=361)


def test_replaced_corpus_and_refreshed_freeze_cannot_launder_control_parent(stopped):
    env,w,stage=stopped
    from ada.adapters.knowledge import KnowledgeCatalog
    corpus=w/'knowledge/corpus.json';value=json.loads(corpus.read_bytes())
    value['documents'][0]['sections'][0]['text']+=' Changed reference.'
    corpus.write_text(json.dumps(value))
    k=KnowledgeCatalog(corpus,w/'knowledge/grants.json',role='ada',enterprise='gate-a-synthetic',as_of='2026-10-20')
    freeze=w/'freeze.json';f=json.loads(freeze.read_bytes());f['knowledge_session']=k.identity
    freeze.write_text(json.dumps(f))
    with pytest.raises(ValueError,match='continuation_parent_grants_changed'):
        resume.execute(env,w,stage,'control',preflight=True)
