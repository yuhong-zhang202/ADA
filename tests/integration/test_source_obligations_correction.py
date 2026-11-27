"""New source bookkeeping uses the existing one-shot correction, no new loop."""
import copy
from contextlib import ExitStack,closing
from dataclasses import asdict,replace
import json
import pytest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractRepairError
from ada.adapters.readiness_model import ReadinessModel,StageAccountedModel
from ada.agent.readiness import validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.domain.reference_policy import ANCHORED
from ada.state.readiness_store import ReadinessStore
from ada.state.relation_budget import configuration
from ada.state.stage import StageLedger
from ada.state.relation_reasoning import context
from types import SimpleNamespace
from tests.unit.test_source_obligations import setup,drafted,critique,spec


@pytest.mark.parametrize('phase',['plan','critique'])
@pytest.mark.parametrize('failure',[None,'semantic_rewrite','missing_source'])
@pytest.mark.parametrize('representation',[False,True])
def test_new_rows_correct_once_or_stop_without_changing_candidate(tmp_path,monkeypatch,phase,failure,representation):
    s,action=setup() if phase=='plan' else (drafted(),None)
    if representation:s['manifest']['relation_representation']='shared-context-fields-v1'
    if action is None:action=critique(s)
    s['evidence']=[];valid=vars(action);invalid=copy.deepcopy(valid)
    field='source_obligations' if phase=='plan' else 'source_reviews'
    if failure=='missing_source':invalid['parameters'][field].pop()
    elif phase=='plan':invalid['parameters'][field][0]['operation_ids']='OP1'
    else:invalid['parameters'][field][0]['requirement_targets'][0]['index']=[None]
    monkeypatch.setenv('ADA_SOURCE_TEST_KEY','SOFTWARE-FAKE-NOT-A-PROVIDER-KEY')
    cfg=replace(configuration(190000),credential_ref='env:ADA_SOURCE_TEST_KEY')
    with ExitStack() as stack:
        store=stack.enter_context(closing(ReadinessStore(tmp_path/'runs')));store.save(s)
        ledger=stack.enter_context(closing(StageLedger(tmp_path/'ledger',copy.deepcopy(PLAN_V22))))
        ledger.register_run(store.run_id,dict(s['manifest'],model_config=asdict(cfg)))
        class Transport:
            calls=0
            def post(self,config,payload):
                self.calls+=1;child=adapter._thin_request_id.endswith(':contract:1')
                value=copy.deepcopy(valid if child else invalid)
                if child and failure=='semantic_rewrite':value['parameters'][field][0]['rationale']+=' Changed meaning.'
                binding=json.loads(adapter._thin_bindings[adapter._thin_request_id].fields_json)
                for key in binding['action']:value.pop(key)
                for key in binding['parameters']:value['parameters'].pop(key)
                if representation:
                    from ada.adapters.relation_representation import rename_fields
                    value=rename_fields(value)
                return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                    'choices':[{'finish_reason':'stop','message':{'content':json.dumps(value)}}]}
        transport=Transport();adapter=ReadinessModel(cfg,transport);adapter.interface_version='thin-contract-v1'
        adapter.bind_reference_policy(ANCHORED)
        model=StageAccountedModel(adapter,ledger,store.run_id,lambda:None,allow_contract_repair_send=True)
        model.bind_repair_store(store)
        envelope=context(SimpleNamespace(specification=spec()),s);rid=store.run_id+':ada:0'
        def propose():
            return model.propose_checked(envelope,rid,'requirements',
                host_validate=lambda value:validate_correction_candidate(value,s,spec()),
                live_check=lambda _:True,repair_tools={action.tool})
        if failure:
            for _ in range(2):
                with pytest.raises((ModelCallError,ContractRepairError)):propose()
                assert transport.calls==(1 if failure=='missing_source' else 2)
        else:
            raw,usage=propose();assert json.loads(raw)==valid and transport.calls==2
            assert propose()[0]==raw and transport.calls==2
            assert model.original_request_reader(usage['request_id'],envelope)['host_interpretation']['raw']==raw
        assert store.load()['requirements']==s['requirements']
