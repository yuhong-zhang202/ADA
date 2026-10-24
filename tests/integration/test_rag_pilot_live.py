import copy
import json
import socket

import pytest

from ada.adapters.catalog import CatalogSource, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.knowledge import KnowledgeCatalog
from ada.state import gate_a_pilot_budget as budget
from scripts import run_rag_pilot as live
from scripts.rag_pilot_preflight import RequirementSlice, OfflineTransport, fixture_requirements
from testbed.manufacturing.prepare import prepare
from tests.unit.test_gate_a_pilot_budget import history


@pytest.fixture
def setup(tmp_path,monkeypatch):
    def denied(*a,**kw):raise AssertionError('real network forbidden in software test')
    monkeypatch.setattr(socket.socket,'connect',denied)
    monkeypatch.setenv('DASHSCOPE_API_KEY','SYNTHETIC-NO-NETWORK-TEST')
    env=tmp_path/'env';prepare(env)
    source=RequirementSlice(CatalogSource(env))
    monkeypatch.setattr(live,'SOURCE_VERSION',source.original.version)
    monkeypatch.setattr(live,'SPECIFICATION_HASH',digest(source.specification))
    monkeypatch.setattr(live,'authority',lambda:None)
    workspace=tmp_path/'pilot'
    live.prepare(env,workspace,live.SCORING_SHA256)
    stage=tmp_path/'stage';ledger=history(stage)
    ledger.amend_plan(budget.upgrade_plan(ledger.plan),budget.AUTHORIZATION);ledger.close()
    return env,workspace,stage


@pytest.mark.parametrize('arm,expected',[('control',3),('enhanced',6)])
def test_real_driver_accounted_graph_with_fake_provider(setup,monkeypatch,arm,expected):
    env,workspace,stage=setup
    payloads=[]
    class Fake(OfflineTransport):
        def __init__(self):super().__init__(arm,fixture_requirements(8,180))
        def post(self,cfg,payload):
            self.envelope=json.loads(payload['messages'][1]['content'])['context']
            payloads.append(copy.deepcopy(self.envelope))
            return super().post(cfg,payload)
    monkeypatch.setattr(live,'HTTPSJSONTransport',Fake)
    result=live.execute(env,workspace,stage,arm)
    assert result['complete_requirement_prefix'] and result['run_usage'][0]==expected
    assert result['stage_usage'][0]==310+expected
    assert all(p['specification']['confirmed_business_reference']==CatalogSource(env).rules for p in payloads)
    assert ('method_reference_design_convention' in payloads[0]['specification'])==(arm=='control')
    with pytest.raises(FileExistsError):live.execute(env,workspace,stage,arm)


def test_revoked_inline_reference_is_known_not_sent(setup):
    env,workspace,stage=setup
    source=RequirementSlice(CatalogSource(env))
    grants=workspace/'knowledge/grants.json'
    knowledge=KnowledgeCatalog(workspace/'knowledge/corpus.json',grants,role='ada',
                                enterprise='gate-a-synthetic',as_of=source.manifest['as_of'][:10])
    class Never:
        def post(self,*unused):raise AssertionError('transport called after revocation')
    model=live.PilotModel(live.config(),Never(),source,knowledge,'control')
    g=json.loads(grants.read_bytes());g['documents']['analysis-method']['cloud_roles']=[]
    grants.write_text(json.dumps(g))
    from ada.adapters.readiness_model import _RequestNotSent
    with pytest.raises(_RequestNotSent):model.propose_projected({})


def test_graph_gate_denial_cannot_trigger_an_implicit_second_call(setup,monkeypatch):
    env,workspace,stage=setup
    calls=[]
    class BadGate(OfflineTransport):
        def __init__(self):super().__init__('control',fixture_requirements(8,180))
        def post(self,cfg,payload):
            self.envelope=json.loads(payload['messages'][1]['content'])['context']
            response=super().post(cfg,payload)
            action=json.loads(response['choices'][0]['message']['content'])
            action['reason']=' '
            response['choices'][0]['message']['content']=json.dumps(action)
            calls.append(1)
            return response
    monkeypatch.setattr(live,'HTTPSJSONTransport',BadGate)
    result=live.execute(env,workspace,stage,'control')
    assert len(calls)==1 and result['run_usage'][0]==1
    assert not result['complete_requirement_prefix']
    assert result['stop_reason']=='INCOMPLETE_MODEL_pilot_no_retry_after_gate_or_tool_failure'


def test_live_payload_rejects_discovery_and_changed_source(setup):
    env,workspace,stage=setup
    source=RequirementSlice(CatalogSource(env))
    knowledge=KnowledgeCatalog(workspace/'knowledge/corpus.json',workspace/'knowledge/grants.json',
        role='ada',enterprise='gate-a-synthetic',as_of=source.manifest['as_of'][:10])
    model=live.PilotModel(live.config(),object(),source,knowledge,'control')
    with pytest.raises(ModelCallError,match='pilot_scope_exhausted'):
        model.project({'role':'ada','state':{'phase':'discovery'}})
    with pytest.raises(ModelCallError,match='pilot_source_projection_changed'):
        model.project({'role':'ada','state':{'phase':'requirements'},'specification':{}})
