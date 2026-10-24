"""Actual v29 runner/graph/ledger with socket calls forbidden."""
import copy
import json
import socket
import pytest
from ada.adapters.catalog import CatalogSource,canonical
from ada.adapters.relation_reasoning import unpack_repeated_text
from ada.state import relation_budget as b
from scripts import run_relation_comparison as live
from scripts.relation_reasoning_preflight import FixtureModel,fixture_plan,requirements
from scripts.plus_comparison_preflight import FixtureTransport,candidates
from testbed.manufacturing.prepare import prepare
from tests.unit.test_relation_budget import amended


@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(socket.socket,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('network forbidden')))
    monkeypatch.setenv('DASHSCOPE_API_KEY','OFFLINE-ONLY-NOT-A-SECRET')
    monkeypatch.setattr(live,'authority',lambda:None)
    env=tmp_path/'environment';prepare(env);source=CatalogSource(env)
    inputs=tmp_path/'inputs';inputs.mkdir();spec=source.specification
    value={'version':'case-v1','classification':'synthetic_business_input','case_id':'D',
        'base_source_version':source.version,'clauses':[c for c in spec['clauses'] if c['id'] in {'S1','S2'}],
        'rules':copy.deepcopy(source.rules)}
    for name in ('D','U1','U2','DIAG1','DIAG2','DIAG3','DIAG4'):
        (inputs/(name+'.json')).write_bytes(canonical(dict(value,case_id=name)))
        if name.startswith('DIAG'):
            (inputs/(name+'.candidate.json')).write_bytes(canonical({'classification':'supplied_diagnostic_candidate',
                'requirements':requirements({'clauses':value['clauses']},8)}))
    w=tmp_path/'workflow.json';live.freeze_workflow(w);workspace=tmp_path/'experiment'
    live.prepare(env,workspace,inputs,w,'a'*64)
    stage=tmp_path/'ledger';l=amended(stage);l.close();monkeypatch.setattr(live,'ORIGINAL_STAGE',stage)
    return env,workspace,stage


def fake(monkeypatch,*,malformed=False,pressure=False):
    captures=[]
    class Fake(FixtureTransport):
        def __init__(self):super().__init__(candidates(20 if pressure else 8));self.broken=False
        def post(self,cfg,payload):
            body=json.loads(payload['messages'][1]['content'])
            self.envelope=unpack_repeated_text(body) if 'text_dictionary' in body else body['context']
            captures.append((cfg.max_input_tokens,copy.deepcopy(payload)))
            s=self.envelope['state']
            if s.get('format_feedback'):
                raw=json.loads(s['format_feedback']['invalid_previous_response']);raw['reason']='Same action, only required reason restored.'
                return {'model':cfg.model_id,'usage':{'prompt_tokens':1,'completion_tokens':1},
                    'choices':[{'message':{'content':json.dumps(raw)},'finish_reason':'stop'}]}
            if s.get('relation_reasoning'):
                self.contract_version=s['relation_reasoning']
                self.spec=self.envelope['specification'];self.plan=fixture_plan(self.spec)
                self.reqs=requirements(self.spec,40 if pressure else 8);self.pressure=pressure
                result=FixtureModel.post(self,cfg,payload)
            else:result=super().post(cfg,payload)
            if malformed and not self.broken:
                self.broken=True;v=json.loads(result['choices'][0]['message']['content']);v.pop('reason')
                result['choices'][0]['message']['content']=json.dumps(v)
            return result
    monkeypatch.setattr(live,'HTTPSJSONTransport',Fake)
    return captures


def test_five_step_arms_fixed_same_caps_and_all_diagnostics(setup,monkeypatch):
    env,w,stage=setup;c=fake(monkeypatch)
    cal=live.execute(env,w,stage,b.CAL);assert cal['complete'],cal
    assert [x[0] for x in c]==list(b.CAPS);c.clear()
    for u in b.PROTECTED:
        result=live.execute(env,w,stage,u);assert result['complete'],result
        assert [x[0] for x in c]==list(b.SCHEDULES[u]);c.clear()
    final=live.execute(env,w,stage,b.DIAGNOSTIC[-1],resume=True)
    assert final['api_calls']==0 and not c
    assert (w/'runs'/b.FORMAL[0]/'initial_draft.json').exists()


def test_calibration_format_cap_and_terminal_replay(setup,monkeypatch):
    env,w,stage=setup;c=fake(monkeypatch,malformed=True)
    result=live.execute(env,w,stage,b.CAL);assert result['complete'],result
    assert [x[0] for x in c]==[20000,190000,100000,120000,100000,160000]
    replay=live.execute(env,w,stage,b.CAL,resume=True)
    assert replay['api_calls']==0 and len(c)==6


def test_resume_does_not_reset_positions_or_duplicate_calls(setup,monkeypatch):
    env,w,stage=setup;c=fake(monkeypatch);calls=0
    def interrupt():
        nonlocal calls
        calls+=1
        if calls==4:raise KeyboardInterrupt()
    monkeypatch.setattr(live,'authority',interrupt)
    with pytest.raises(KeyboardInterrupt):live.execute(env,w,stage,b.CAL)
    assert [x[0] for x in c]==[20000,100000]
    monkeypatch.setattr(live,'authority',lambda:None)
    result=live.execute(env,w,stage,b.CAL,resume=True)
    assert result['complete'] and [x[0] for x in c]==list(b.CAPS)


def test_case_freeze_tamper_denied_before_paid_call(setup,monkeypatch):
    env,w,stage=setup;c=fake(monkeypatch)
    p=w/'D/input.json';v=json.loads(p.read_bytes());v['rules']['facts'][0]['text']='unapproved change';p.write_bytes(canonical(v))
    with pytest.raises(ValueError,match='case_or_permission_changed'):live.execute(env,w,stage,b.CAL)
    assert not c


def test_phase_and_margin_are_presend_gates(setup,monkeypatch):
    env,w,stage=setup;c=fake(monkeypatch)
    source,k,f=live.load(env,w,b.CAL);m=live.RelationModel(source,k,b.CAL,'r',object())
    m.bind_request('r:ada:0')
    with pytest.raises(live.ModelCallError,match='phase_changed'):
        m.project({'role':'ada','state':{'phase':'relation_repair'}})
    assert not c


def test_actual_runtime_pressure_both_arms_admitted(setup,monkeypatch):
    env,w,stage=setup;c=fake(monkeypatch,pressure=True)
    for unit in (b.CAL,b.FORMAL[0],b.FORMAL[1]):
        result=live.execute(env,w,stage,unit)
        assert result['complete'],result
        assert [x[0] for x in c]==list(b.CAPS)
        c.clear()


def test_cloned_stage_path_is_not_a_paid_entry_point(setup,monkeypatch,tmp_path):
    import shutil
    env,w,stage=setup;c=fake(monkeypatch);clone=tmp_path/'cloned';shutil.copytree(stage,clone)
    with pytest.raises(ValueError,match='original_stage_required'):live.execute(env,w,clone,b.CAL)
    assert not c


def test_diagnostic_missing_native_fields_is_saved_incomplete_without_retry(setup,monkeypatch):
    env,w,stage=setup;fake(monkeypatch)
    live.execute(env,w,stage,b.CAL)
    for unit in b.FORMAL:live.execute(env,w,stage,unit)
    class MissingField:
        def post(self,cfg,payload):
            action={'tool':'critique_relations','reason':'Synthetic invalid diagnostic.','evidence_ids':[],
                'parameters':{'critique':{'findings':[],'coverage_note':'Missing required hash.'}}}
            return {'model':cfg.model_id,'usage':{'prompt_tokens':1,'completion_tokens':1},
                'choices':[{'message':{'content':json.dumps(action)},'finish_reason':'stop'}]}
    monkeypatch.setattr(live,'HTTPSJSONTransport',MissingField)
    result=live.execute(env,w,stage,b.DIAGNOSTIC[0])
    assert not result['complete'] and result['run_usage'][0]==1
    replay=live.execute(env,w,stage,b.DIAGNOSTIC[0],resume=True)
    assert not replay['complete'] and replay['api_calls']==0


@pytest.mark.parametrize('unit',[b.CAL,b.FORMAL[0]])
def test_resume_exports_initial_after_checkpoint_before_fourth_call(setup,monkeypatch,unit):
    env,w,stage=setup;c=fake(monkeypatch)
    if unit!=b.CAL:live.execute(env,w,stage,b.CAL);c.clear()
    original=live.export_initial_draft
    def interrupt(source,store,target):
        state=store.load()
        if state and state.get('drafted_clause_ids')==['S1','S2']:raise KeyboardInterrupt()
        return original(source,store,target)
    monkeypatch.setattr(live,'export_initial_draft',interrupt)
    with pytest.raises(KeyboardInterrupt):live.execute(env,w,stage,unit)
    assert len(c)==3 and not (w/'runs'/unit/'initial_draft.json').exists()
    monkeypatch.setattr(live,'export_initial_draft',original)
    result=live.execute(env,w,stage,unit,resume=True)
    assert result['complete'] and len(c)==5
    initial=json.loads((w/'runs'/unit/'initial_draft.json').read_bytes())
    assert len(initial['requirements'])== (8 if unit==b.CAL else 16)
    report=json.loads((w/'runs'/unit/'result.json').read_bytes())
    assert report['initial_draft_sha256']==live.digest(initial)


def test_diagnostic_metadata_does_not_claim_manufacturing(setup):
    env,w,stage=setup
    source,k,f=live.load(env,w,b.DIAGNOSTIC[0])
    assert source.specification['title']=='数据需求核查任务'
    assert source.specification['version']=='diagnostic-normal-spec-v1'
    source.check_unchanged()


def test_schema_recovery_runs_real_graph_then_replays_without_requests(setup,monkeypatch):
    from tests.unit.test_relation_schema_recovery import failed_history
    from ada.state import relation_schema_recovery as recovery
    from ada.state.stage import StageLedger
    env,w,stage=setup
    l=StageLedger(stage,live.read_plan(stage));failed_history(l)
    l.amend_plan(recovery.upgrade_plan(l.plan),recovery.AUTHORIZATION);l.close()
    captures=fake(monkeypatch)
    result=live.execute(env,w,stage,b.RECOVERY)
    assert result['complete'] and [c[0] for c in captures]==list(b.CAPS)
    replay=live.execute(env,w,stage,b.RECOVERY,resume=True)
    assert replay['api_calls']==0 and len(captures)==5
    assert live.execute(env,w,stage,b.FORMAL[0])['complete']
