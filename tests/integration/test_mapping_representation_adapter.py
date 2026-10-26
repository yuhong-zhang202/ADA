"""Actual temporary ledger/adapter/correction with neutral fake responses only.

These tests establish representation and replay mechanics, never business
quality. No original ledger, customer data, credentials or paid API is used.
"""
import copy
from dataclasses import asdict, replace
import json
import socket
from types import SimpleNamespace

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractError, RepairTarget, ContractRepairError
from ada.adapters.mapping_representation import wire_diagnostics
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.adapters.thin_contract import expand, interpret
from ada.agent.readiness import validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.domain.mapping_representation import GROUPED, STRICT, normalize
from ada.domain.action_audit import LEGACY
from ada.state import relation_reasoning as workflow
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools
from tests.unit.test_gate_a import source
from tests.unit.test_relation_reference_checks import fixture as reference_fixture


@pytest.fixture
def mapping_run(tmp_path, monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', lambda *a, **k:
                        (_ for _ in ()).throw(AssertionError('network forbidden')))
    monkeypatch.setenv('ADA_MAPPING_TEST_KEY', 'FAKE-TEST-ONLY')
    parameters, state, spec = reference_fixture.__wrapped__()
    state.update(model_calls=4, tool_calls=4, evidence=[], method_reference={'id':'neutral-method'})
    state['manifest']['mapping_policy'] = GROUPED
    # Interleave items so canonical row 0, target 1 is raw row 2, target 0.
    extra = copy.deepcopy(parameters['mappings'][0]);extra['targets'][0]['index'] = 1
    parameters['mappings'].append(extra)
    action = {'tool':'repair_relations','parameters':parameters,'reason':'Neutral mapping fixture.', 'evidence_ids':[]}
    envelope = workflow.context(SimpleNamespace(specification=spec), state)
    cfg = replace(configuration(190000), credential_ref='env:ADA_MAPPING_TEST_KEY')
    store = ReadinessStore(tmp_path/'runs'); store.save(state)
    ledger = StageLedger(tmp_path/'ledger', copy.deepcopy(PLAN_V22))
    ledger.register_run(store.run_id, dict(state['manifest'], model_config=asdict(cfg)))
    class Transport:
        calls = 0
        parent = copy.deepcopy(action)
        child = copy.deepcopy(action)
        sent = []
        def post(self, config, payload):
            self.calls += 1
            rid = adapter._thin_request_id
            value = copy.deepcopy(self.child if rid.endswith(':contract:1') else self.parent)
            bound = json.loads(adapter._thin_bindings[rid].fields_json)
            for key in bound['action']: value.pop(key)
            for key in bound['parameters']: value['parameters'].pop(key)
            raw = json.dumps(value,ensure_ascii=False)
            self.sent.append((rid,copy.deepcopy(payload),raw))
            return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                    'choices':[{'finish_reason':'stop','message':{'content':raw}}]}
    transport = Transport();adapter = ReadinessModel(cfg,transport)
    adapter.interface_version='thin-contract-v1';adapter.bind_mapping_policy(GROUPED)
    model = StageAccountedModel(adapter,ledger,store.run_id,lambda:None,allow_contract_repair_send=True)
    model.bind_repair_store(store)
    result = SimpleNamespace(state=state,spec=spec,envelope=envelope,action=action,adapter=adapter,
        model=model,ledger=ledger,store=store,transport=transport,request_id=store.run_id+':ada:4')
    yield result
    store.close();ledger.close()


def checked(c):
    return c.model.propose_checked(c.envelope,c.request_id,'requirements',
        host_validate=lambda value:validate_correction_candidate(value,c.state,c.spec),
        live_check=lambda _:True,repair_tools={'repair_relations'})


def test_grouping_retains_raw_ledger_and_original_reader_rebuilds_canonical(mapping_run):
    c=mapping_run;raw,usage=checked(c);canonical=json.loads(raw)
    assert len(canonical['parameters']['mappings'])==2
    assert len(canonical['parameters']['mappings'][0]['targets'])==2
    assert usage['mapping_policy']==GROUPED and usage['mapping_receipt']['raw_mapping_count']==3
    assert usage['mapping_receipt']['canonical_mapping_count']==2
    assert 'mapping_raw_action' not in usage
    row=c.ledger.request(c.request_id)
    assert row['response']==c.transport.sent[0][2]
    assert len(json.loads(row['response'])['parameters']['mappings'])==3
    before=list(c.ledger.db.iterdump()),list(c.store.connection.iterdump())
    original=c.model.original_request_reader(c.request_id,c.envelope)
    assert original['host_interpretation']['mapping_raw_action']==c.action
    assert original['host_interpretation']['mapping_receipt']==usage['mapping_receipt']
    assert original['host_interpretation']['raw']==raw
    repeated,replay_usage=checked(c)
    assert repeated==raw and replay_usage['replayed'] and c.transport.calls==1
    assert before==(list(c.ledger.db.iterdump()),list(c.store.connection.iterdump()))


def test_host_reference_correction_edits_raw_leaf_and_recomputes_both_receipts(mapping_run):
    c=mapping_run;c.transport.parent['parameters']['mappings'][2]['targets'][0]['index']=19
    raw,usage=checked(c)
    assert c.transport.calls==2
    child_id=c.request_id+':contract:1'
    old=c.ledger.request(c.request_id);new=c.ledger.request(child_id)
    assert json.loads(old['response'])['parameters']['mappings'][2]['targets'][0]['index']==19
    assert json.loads(new['response'])['parameters']['mappings'][2]['targets'][0]['index']==1
    diagnostic=next(e['payload'] for e in c.store.events() if e['kind']=='contract_diagnostics')
    error=diagnostic['report']['errors'][0]
    assert error['path']==['parameters','mappings',2,'targets',0,'index']
    assert error['repair']['path']==error['path'] and error['repair']['values']==[0,1]
    assert diagnostic['mapping_receipt']['raw_mapping_count']==3
    assert usage['mapping_parent_receipt']==diagnostic['mapping_receipt']
    assert usage['mapping_receipt']['canonical_action_sha256']!=usage['mapping_parent_receipt']['canonical_action_sha256']
    before=list(c.ledger.db.iterdump()),list(c.store.connection.iterdump())
    original=c.model.original_request_reader(child_id,c.envelope)
    assert original['host_interpretation']['raw']==raw
    assert original['host_interpretation']['mapping_parent_receipt']==usage['mapping_parent_receipt']
    assert c.transport.calls==2 and before==(list(c.ledger.db.iterdump()),list(c.store.connection.iterdump()))


def test_shape_correction_keeps_unavailable_parent_receipt_explicit(mapping_run):
    c=mapping_run
    row=c.transport.parent['parameters']['dispositions'][0]
    row['affected_requirement_ids']=row['affected_requirement_ids'][0]
    raw,usage=checked(c)
    assert c.transport.calls==2 and usage['mapping_parent_receipt'] is None
    assert usage['mapping_receipt']['raw_mapping_count']==3
    diagnostic=next(e['payload'] for e in c.store.events() if e['kind']=='contract_diagnostics')
    assert diagnostic['mapping_receipt'] is None
    assert diagnostic['host_failure_category']=='thin_wire_type'
    before=list(c.ledger.db.iterdump())
    original=c.model.original_request_reader(c.request_id+':contract:1',c.envelope)
    assert original['host_interpretation']['mapping_parent_receipt'] is None
    assert original['host_interpretation']['raw']==raw
    assert c.transport.calls==2 and list(c.ledger.db.iterdump())==before


@pytest.mark.parametrize('mutation',['canonical_coordinate','regroup','business_text'])
def test_child_cannot_use_stale_coordinates_or_change_packaging_beyond_mask(mapping_run,mutation):
    c=mapping_run;c.transport.parent['parameters']['mappings'][2]['targets'][0]['index']=19
    c.transport.child=copy.deepcopy(c.transport.parent)
    if mutation=='canonical_coordinate':
        c.transport.child['parameters']['mappings'][0]['targets'][0]['index']=1
    elif mutation=='regroup':
        c.transport.child['parameters']['mappings'][2]['targets'][0]['index']=1
        c.transport.child=normalize(c.transport.child,GROUPED)[0]
    else:
        c.transport.child['parameters']['mappings'][2]['targets'][0]['index']=1
        c.transport.child['reason']='Changed outside the approved leaf.'
    with pytest.raises(ContractRepairError):checked(c)
    assert c.transport.calls==2
    assert not any(e['kind']=='contract_repair_validated' for e in c.store.events())


@pytest.mark.parametrize('mutation',['duplicate_target','group_nine','raw_ninety_seven','missing_mapping'])
def test_invalid_grouping_or_host_coverage_is_never_fixed_by_packaging(mapping_run,mutation):
    c=mapping_run;p=c.transport.parent['parameters'];rows=p['mappings']
    if mutation=='duplicate_target':rows[2]['targets'][0]['index']=0
    elif mutation=='group_nine':
        rows[:]=[{'item_id':'OP-A','targets':[{'requirement_id':'REQ-A','field':'information','index':i}]} for i in range(9)]
    elif mutation=='raw_ninety_seven':rows[:]=[copy.deepcopy(rows[0]) for _ in range(97)]
    else:rows.pop(1)
    with pytest.raises((ContractRepairError,ModelCallError)):checked(c)
    assert c.transport.calls==1
    assert c.ledger.request(c.request_id)['status']=='SETTLED'


def test_ambiguous_grouped_item_diagnostic_never_guesses_one_raw_row(mapping_run):
    _,receipt=normalize(mapping_run.action,GROUPED)
    path=('parameters','mappings',0,'item_id')
    error=ContractError(path,'unknown_item','Choose a current item.','reference',
                        RepairTarget(path,'reference',('OP-A','OP-B')))
    report=wire_diagnostics([error],receipt)
    assert report.total_errors==1 and report.errors[0].target is None
    assert report.errors[0].code=='mapping_diagnostic_not_uniquely_reversible'


def test_legacy_projection_and_expansion_remain_identical_and_mixed_versions_reject(mapping_run):
    c=mapping_run;a=ReadinessModel(c.adapter.config,None);a.interface_version='thin-contract-v1'
    a.bind_thin_request('strict');before=a.project(c.envelope)
    a.bind_mapping_policy(STRICT)
    assert a.project(c.envelope)==before and a._project_full(c.envelope,thin=True)==a._project_full_legacy(c.envelope,thin=True)
    c.adapter.bind_thin_request(c.request_id);grouped=c.adapter.project(c.envelope)
    prompt=grouped['messages'][0]['content']
    assert 'may use several rows' in prompt and 'mapping item IDs' not in prompt
    c.model.propose(c.envelope,c.request_id,'requirements')
    binding=c.adapter._thin_bindings[c.request_id];wire=c.ledger.request(c.request_id)['response']
    with pytest.raises(ValueError,match='thin_mapping_policy_mismatch'):
        expand(wire,binding,c.envelope,request_id=c.request_id)
    assert interpret(wire,binding,c.envelope,request_id=c.request_id,mapping_policy=GROUPED)[1]


@pytest.mark.parametrize('policy',[None,'unknown',STRICT])
def test_manifest_policy_mismatch_stops_before_reservation(mapping_run,policy):
    c=mapping_run;row=c.ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(c.store.run_id,)).fetchone()
    manifest=json.loads(row[0]);manifest['mapping_policy']=policy
    c.ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',(json.dumps(manifest),c.store.run_id))
    before=list(c.ledger.db.iterdump())
    with pytest.raises(ModelCallError):c.model.propose(c.envelope,c.request_id,'requirements')
    assert c.transport.calls==0 and before==list(c.ledger.db.iterdump())


def test_nonthin_host_boundary_groups_once_and_original_reader_keeps_original_action(mapping_run):
    c=mapping_run;c.adapter.interface_version=None
    raw=json.dumps(c.action,ensure_ascii=False)
    class Transport:
        calls=0
        def post(self,config,payload):
            self.calls+=1
            return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                    'choices':[{'finish_reason':'stop','message':{'content':raw}}]}
    transport=Transport();c.adapter.transport=transport
    host,usage=c.model.propose(c.envelope,c.request_id,'requirements')
    assert len(json.loads(host)['parameters']['mappings'])==2
    assert c.ledger.request(c.request_id)['response']==raw
    assert usage['mapping_receipt']['raw_mapping_count']==3 and 'thin_binding' not in usage
    original=c.model.original_request_reader(c.request_id,c.envelope)
    assert original['host_interpretation']['raw']==host
    assert original['host_interpretation']['mapping_raw_action']==c.action and transport.calls==1


@pytest.mark.parametrize('mutation',['extra_top_field','evidence_type','raw_ninety_seven','row_nine'])
def test_nonthin_settled_replay_rechecks_original_action_shape_and_mapping_caps(mapping_run,mutation):
    c=mapping_run;c.adapter.interface_version=None
    raw=json.dumps(c.action,ensure_ascii=False)
    class Transport:
        calls=0
        def post(self,config,payload):
            self.calls+=1
            return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                    'choices':[{'finish_reason':'stop','message':{'content':raw}}]}
    transport=Transport();c.adapter.transport=transport
    c.model.propose(c.envelope,c.request_id,'requirements')
    value=copy.deepcopy(c.action)
    if mutation=='extra_top_field':value['unapproved']='extra'
    elif mutation=='evidence_type':value['evidence_ids']='invalid'
    elif mutation=='raw_ninety_seven':
        value['parameters']['mappings']=[copy.deepcopy(value['parameters']['mappings'][0]) for _ in range(97)]
    else:
        value['parameters']['mappings'][0]['targets']=[
            {'requirement_id':'REQ-A','field':'information','index':i} for i in range(9)]
    c.ledger.db.execute('UPDATE requests SET response=? WHERE id=?',(json.dumps(value),c.request_id))
    before=list(c.ledger.db.iterdump())
    with pytest.raises((ValueError,ModelCallError)):
        c.model.propose(c.envelope,c.request_id,'requirements')
    with pytest.raises(ModelCallError):c.model.original_request_reader(c.request_id,c.envelope)
    assert transport.calls==1 and before==list(c.ledger.db.iterdump())


@pytest.mark.parametrize('tool',['align_plan','clarify_rules'])
def test_owner_binds_grouping_version_without_grouping_its_response(mapping_run,source,tool):
    c=mapping_run;scope='approve_sandbox_identity_view' if tool=='align_plan' else 'clarify_documented_rules'
    questions=['Which normal documented rule applies?']
    action={'tool':'owner_response','evidence_ids':[],'reason':'Neutral scoped owner response.',
            'parameters':{'actor':source.rules['actor']['id'],'scope':scope,
                'document_ids':[source.rules['facts'][0]['id']],
                'decision':'unknown','explanation':'No new permission or business semantics.'}}
    c.transport.parent=action
    tools=ReadinessTools(source,None,c.model);rid=c.store.run_id+':owner:0'
    state={'questions':questions,'requested_scope':scope};plan=None
    if tool=='align_plan':
        plan={'id':'software-plan','transformation':'identity_view_v1',
              'source_version':source.version,'requirement_versions':{}}
        observation,approval=tools.align({'questions':questions},plan,rid)
        assert approval is None
        state['plan']={k:plan[k] for k in ('id','transformation','source_version')}
    else:observation=tools.clarify(questions,rid)
    assert observation['usage']['mapping_policy']==GROUPED
    assert observation['usage']['mapping_receipt'] is None
    assert 'mapping_raw_action' not in observation['usage']
    envelope={'role':'planning_owner','specification':{},'observations':[],'state':state,
              'documents':{'facts':source.rules['facts'],'actor':source.rules['actor'],'version':source.rules['version']}}
    original=c.model.original_request_reader(rid,envelope)
    assert original['host_interpretation']['mapping_raw_action']==action
    assert original['host_interpretation']['mapping_receipt'] is None
    from ada.state.gate_a_delivery import _owner_receipt
    observed=dict(observation,plan_id=plan['id']) if plan else observation
    replayed=_owner_receipt(source,{'tool':tool,'parameters':{'questions':questions}},
        observed,plan,0,LEGACY,c.model.original_request_reader,c.store.run_id,GROUPED)
    assert replayed['id']==rid
    assert c.transport.calls==1


def test_grouped_with_legacy_audit_full_owner_handoff_and_restore(tmp_path,monkeypatch):
    # Reuse the actual full-route fixture with a different independently bound
    # audit policy; mapping receipt checks still run on the original requests.
    from tests.integration import test_mapping_representation_handoff as handoff
    monkeypatch.setattr(handoff,'SEPARATED',LEGACY)
    handoff.test_grouped_representation_retains_full_downstream_owner_acceptance_route(tmp_path,monkeypatch)
