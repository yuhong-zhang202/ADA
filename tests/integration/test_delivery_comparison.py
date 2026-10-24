"""Actual runner, graph and cumulative ledger with an explicitly fake transport."""
import copy
import json
import socket

import pytest

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.state import delivery_comparison_budget as budget
from scripts import run_delivery_comparison as live
from scripts.plus_comparison_preflight import FixtureTransport, candidates
from testbed.manufacturing.prepare import prepare
from tests.unit.test_delivery_comparison_budget import amended


@pytest.fixture
def setup(tmp_path,monkeypatch):
    def no_network(*args,**kwargs):raise AssertionError('network forbidden in offline integration')
    monkeypatch.setattr(socket.socket,'connect',no_network)
    monkeypatch.setenv('DASHSCOPE_API_KEY','OFFLINE-ONLY-NOT-A-SECRET')
    monkeypatch.setattr(live,'authority',lambda:None)
    environment=tmp_path/'environment';prepare(environment)
    source=CatalogSource(environment); inputs=tmp_path/'inputs';inputs.mkdir()
    value={'version':'case-v1','classification':'synthetic_business_input','case_id':'D',
        'base_source_version':source.version,'clauses':[c for c in source.specification['clauses'] if c['id'] in {'S1','S2'}],
        'rules':copy.deepcopy(source.rules)}
    for case in ('D','V1','V2'):
        (inputs/(case+'.json')).write_bytes(canonical(dict(value,case_id=case)))
    workspace=tmp_path/'comparison';live.prepare(environment,workspace,inputs,'a'*64)
    stage=tmp_path/'ledger';ledger=amended(stage);ledger.close()
    return environment,workspace,stage


def fake_provider(monkeypatch):
    captures=[]
    class Fake(FixtureTransport):
        def __init__(self):super().__init__(candidates(8))
        def post(self,cfg,payload):
            self.envelope=json.loads(payload['messages'][1]['content'])['context']
            captures.append(copy.deepcopy(payload))
            return super().post(cfg,payload)
    monkeypatch.setattr(live,'HTTPSJSONTransport',Fake)
    return captures


def test_both_real_runner_paths_advance_five_steps_with_equal_common_inputs(setup,monkeypatch):
    environment,workspace,stage=setup
    captures=fake_provider(monkeypatch)
    cal=live.execute(environment,workspace,stage,'calibration')
    assert cal['complete'] and cal['run_usage'][0]==7
    captures.clear()
    b=live.execute(environment,workspace,stage,'D-B'); left=copy.deepcopy(captures);captures.clear()
    c=live.execute(environment,workspace,stage,'D-C'); right=copy.deepcopy(captures)
    assert b['complete'] and c['complete'] and (len(left),len(right))==(5,7)
    assert [digest(v) for v in left]==[digest(v) for v in right[2:]]
    assert c['stage_usage'][0]==330+19
    assert c['stage_usage'][3]==budget.BASELINE[3]+190
    with pytest.raises(FileExistsError):live.execute(environment,workspace,stage,'D-C')
    calls=len(captures)
    terminal=live.execute(environment,workspace,stage,'D-C',resume=True)
    assert terminal['replayed_terminal'] and terminal['api_calls']==0 and len(captures)==calls


def test_frozen_rules_and_grants_cannot_change_between_prepare_and_send(setup,monkeypatch):
    environment,workspace,stage=setup;fake_provider(monkeypatch)
    path=workspace/'D/input.json';case=json.loads(path.read_bytes())
    case['rules']['facts'][0]['text']='Changed after freeze.';path.write_bytes(canonical(case))
    with pytest.raises(ValueError,match='comparison_freeze_changed'):
        live.execute(environment,workspace,stage,'calibration')


def test_raw_data_phase_and_unapproved_projection_are_never_sent(setup,monkeypatch):
    environment,workspace,stage=setup
    source,k,_=live.load(environment,workspace,'calibration')
    model=live.ComparisonModel(live.configuration(live=True),object(),source,k,'calibration')
    with pytest.raises(live.ModelCallError,match='comparison_scope_exhausted'):
        model.project({'role':'ada','state':{'phase':'discovery'}})
    with pytest.raises(live.ModelCallError,match='comparison_source_projection_changed'):
        model.project({'role':'ada','state':{'phase':'requirement_analysis'},'specification':{'leaked_answer':'X'}})


def test_calibration_format_correction_retains_preparation_schema(setup,monkeypatch):
    environment,workspace,stage=setup
    class MalformedOnce(FixtureTransport):
        def __init__(self):super().__init__(candidates(8));self.broken=False
        def post(self,cfg,payload):
            self.envelope=json.loads(payload['messages'][1]['content'])['context']
            feedback=self.envelope['state'].get('format_feedback')
            if feedback:
                assert self.envelope['state']['reference_preparation']
                tools=payload['response_format']['json_schema']['schema']['properties']['tool']['enum']
                assert tools==['search_knowledge','read_knowledge_document']
                previous=json.loads(feedback['invalid_previous_response']);previous['reason']='Preserve requested search shape.'
                return {'model':cfg.model_id,'usage':{'prompt_tokens':1,'completion_tokens':1},
                    'choices':[{'message':{'content':json.dumps(previous)},'finish_reason':'stop'}]}
            result=super().post(cfg,payload)
            if not self.broken:
                self.broken=True;v=json.loads(result['choices'][0]['message']['content']);v.pop('reason')
                result['choices'][0]['message']['content']=json.dumps(v)
            return result
    monkeypatch.setattr(live,'HTTPSJSONTransport',MalformedOnce)
    result=live.execute(environment,workspace,stage,'calibration')
    assert result['complete'] and result['run_usage'][0]==8


def test_resume_preserves_prior_retrieval_without_duplicate_model_requests(setup,monkeypatch):
    environment,workspace,stage=setup;captures=fake_provider(monkeypatch)
    count=0
    def interrupted_authority():
        nonlocal count
        count+=1
        if count==4:raise KeyboardInterrupt('synthetic interruption before third reservation')
    monkeypatch.setattr(live,'authority',interrupted_authority)
    with pytest.raises(KeyboardInterrupt):live.execute(environment,workspace,stage,'calibration')
    assert len(captures)==2
    monkeypatch.setattr(live,'authority',lambda:None)
    resumed=live.execute(environment,workspace,stage,'calibration',resume=True)
    assert resumed['complete'] and resumed['run_usage'][0]==7 and len(captures)==7


def test_terminal_receipt_can_finalize_after_interruption_without_paid_replay(setup,monkeypatch):
    environment,workspace,stage=setup;captures=fake_provider(monkeypatch)
    original=budget.record_terminal
    monkeypatch.setattr(budget,'record_terminal',lambda *a,**k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):live.execute(environment,workspace,stage,'calibration')
    monkeypatch.setattr(budget,'record_terminal',original)
    replay=live.execute(environment,workspace,stage,'calibration',resume=True)
    assert replay['complete'] and replay['api_calls']==0 and len(captures)==7


@pytest.mark.parametrize('truncated',[False,True])
def test_registered_manifest_recovers_initialization_interruption(setup,monkeypatch,truncated):
    environment,workspace,stage=setup;captures=fake_provider(monkeypatch)
    save=live.save_new
    def interrupted_save(path,value):
        if path.name=='manifest.json':
            if truncated:path.write_text('{"plan":')
            raise KeyboardInterrupt()
        return save(path,value)
    monkeypatch.setattr(live,'save_new',interrupted_save)
    with pytest.raises(KeyboardInterrupt):live.execute(environment,workspace,stage,'calibration')
    assert len(captures)==0
    monkeypatch.setattr(live,'save_new',save)
    result=live.execute(environment,workspace,stage,'calibration',resume=True)
    assert result['complete'] and result['run_usage'][0]==7
    if truncated:assert list((workspace/'runs/calibration').glob('manifest.truncated.*.json'))
