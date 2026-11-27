"""Approved v2 routes through real runner/graph/ledger, network prohibited."""
import json
import pytest
from ada.adapters.catalog import digest
from ada.adapters.relation_reasoning import unpack_repeated_text
from ada.state import relation_budget as b
from ada.state import relation_v2_window as v2
from ada.state.stage import StageLedger
from scripts import run_relation_comparison as live
from tests.integration.test_relation_runner import setup, fake
from tests.unit.test_relation_v2_window import v2_history, qualification


@pytest.fixture
def window(setup):
    env,w,stage=setup
    l=StageLedger(stage,live.read_plan(stage));v2_history(l)
    l.amend_plan(v2.upgrade_plan(l.plan),v2.AUTHORIZATION);l.close()
    return env,w,stage


def test_full_actual_runner_sequence_and_terminal_replay(window,monkeypatch):
    env,w,stage=window;captures=fake(monkeypatch)
    for unit in (b.V2_CAL,*b.PROTECTED):
        captures.clear();result=live.execute(env,w,stage,unit)
        assert result['complete'],result
        assert [cap for cap,_ in captures]==list(b.SCHEDULES[unit])
        for _,payload in captures:
            name=payload['response_format']['json_schema']['name']
            assert (name=='ada_relation_action_v2')==(b.arm(unit)=='N')
        if unit in b.DIAGNOSTIC:
            r=json.loads((w/'runs'/unit/'result.json').read_bytes())
            assert r['critique_receipt']['formal_acceptance'] is False
        else:
            assert (w/'runs'/unit/'initial_draft.json').exists()
    l=StageLedger(stage,live.read_plan(stage));freeze=json.loads((w/'freeze.json').read_bytes())
    q=qualification(l,freeze['workflow_sha256']);q['experiment_freeze']=digest(freeze)
    q['result_hashes']={u:digest(json.loads((w/'runs'/u/'result.json').read_bytes())) for u in b.PROTECTED}
    b.record_admission(l,'full_scope_qualification',q);l.close()
    captures.clear();result=live.execute(env,w,stage,b.FULL)
    assert result['complete'] and len(captures)==11
    report=json.loads((w/'runs'/b.FULL/'result.json').read_bytes())
    assert {c for r in report['requirements'] for c in r['specification_refs']}=={f'S{i}' for i in range(1,9)}
    for unit in (b.V2_CAL,b.DIAGNOSTIC[-1],b.FULL):
        replay=live.execute(env,w,stage,unit,resume=True)
        assert replay['api_calls']==0
    assert len(captures)==11


def test_failed_calibration_no_format_repair_or_restart(window,monkeypatch):
    env,w,stage=window;captures=fake(monkeypatch,malformed=True)
    result=live.execute(env,w,stage,b.V2_CAL)
    assert not result['complete'] and len(captures)==1
    assert live.execute(env,w,stage,b.V2_CAL,resume=True)['api_calls']==0
    with pytest.raises(ValueError,match='calibration_required'):live.execute(env,w,stage,b.FORMAL[0])
    assert len(captures)==1


def test_interrupted_v2_resumes_without_repaying(window,monkeypatch):
    env,w,stage=window;captures=fake(monkeypatch);calls=0
    def interrupt():
        nonlocal calls
        calls+=1
        if calls==4:raise KeyboardInterrupt()
    monkeypatch.setattr(live,'authority',interrupt)
    with pytest.raises(KeyboardInterrupt):live.execute(env,w,stage,b.V2_CAL)
    assert len(captures)==2
    monkeypatch.setattr(live,'authority',lambda:None)
    result=live.execute(env,w,stage,b.V2_CAL,resume=True)
    assert result['complete'] and len(captures)==5
    assert (w/'runs'/b.V2_CAL/'initial_draft.json').exists()


@pytest.mark.parametrize('invalid_pointer',[False,True])
def test_diagnostic_uses_v2_pointers_and_preserves_failure(window,monkeypatch,invalid_pointer):
    env,w,stage=window;fake(monkeypatch)
    for unit in (b.V2_CAL,*b.FORMAL):assert live.execute(env,w,stage,unit)['complete']
    class Diagnostic:
        calls=0
        def post(self,cfg,payload):
            self.calls+=1
            context=unpack_repeated_text(json.loads(payload['messages'][1]['content']))
            state=context['state'];r=state['requirements'][0]
            issue={'id':'ISSUE','kind':'missing_relation','basis':{'source_ids':['S1']},
                'requirement_targets':[{'requirement_id':r['id'],'field':'information','index':19 if invalid_pointer else 0}],
                'missing_or_unsupported':'Neutral diagnostic fixture, not a business finding.',
                'admissible_situation':'Synthetic diagnostic test.','affected_scope':'S1'}
            action={'reason':'Offline fixture.','evidence_ids':[],'tool':'critique_relations',
                'parameters':{'requirements_sha256':state['requirements_sha256'],
                    'critique':{'findings':[issue],'coverage_note':'Fixture only.'}}}
            return {'model':cfg.model_id,'usage':{'prompt_tokens':1,'completion_tokens':1},
                'choices':[{'message':{'content':json.dumps(action)},'finish_reason':'stop'}]}
    transport=Diagnostic();monkeypatch.setattr(live,'HTTPSJSONTransport',lambda:transport)
    result=live.execute(env,w,stage,b.DIAGNOSTIC[0])
    assert result['complete'] is (not invalid_pointer)
    report=json.loads((w/'runs'/b.DIAGNOSTIC[0]/'result.json').read_bytes())
    if invalid_pointer:assert report['stop_reason']=='relation_pointer_index'
    else:
        receipt=report['critique_receipt']['findings'][0]
        assert receipt['targets'][0]['quote']==report['requirements'][0]['information'][0]
        assert receipt['basis']['sources'][0]['source_id']=='S1'
    assert live.execute(env,w,stage,b.DIAGNOSTIC[0],resume=True)['api_calls']==0
    assert transport.calls==1
