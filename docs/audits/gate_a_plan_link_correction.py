"""Replay an actual parent through the planning adapter, in a private software ledger."""
import argparse
import copy
import hashlib
import json
import os
import socket
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ada import cli_gate_a_priority as entry
from ada.adapters.contract_repair import (CLAIM_KEY, ContractRepairError, build_repair_payload, prepare_plan, validate_replacement)
from ada.adapters.catalog import canonical, digest
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import context, validate_correction_candidate
from ada.cli_gate_a import PLAN_V22
from ada.state.contract_repair_session import validated_record
from ada.state.priority_delivery_budget import QUALIFICATION, correction_cap
from ada.state.readiness_store import ReadinessStore, ReadOnlyReadinessStore
from ada.state.stage import StageLedger


def replay(stage, runs, freeze_path, receipt, tmp):
    run_id = receipt['run_id']
    with closing(entry.ReadOnlyLedger(stage)) as original:
        parent = original.request(run_id + ':ada:0')
        cap = correction_cap(original.plan['priority_policy'])
        usage = original.usage()
    with closing(ReadOnlyReadinessStore(runs, run_id)) as journal:
        state = journal.load()
    raw = parent['response']
    assert hashlib.sha256(raw.encode()).hexdigest() == receipt['response_sha256']
    source, knowledge, _ = entry.materials(json.loads(freeze_path.read_bytes()), QUALIFICATION)
    envelope = context(source, state)
    manifest = state['manifest']
    configuration = replace(entry.configuration(QUALIFICATION),credential_ref='env:OFFLINE_LINK_FIXTURE')
    calls = []

    class Fixture:
        def post(self, config, payload):
            calls.append(payload)
            if len(calls) == 1:
                assert digest(payload) == parent['projection']
                response = raw
            else:
                assert len(calls) == 2
                msg = json.loads(payload['messages'][-1]['content'])
                assert payload['messages'][:-1] == calls[0]['messages']
                candidate = msg['original_candidate']
                assert candidate == json.loads(raw)
                # Simulated model decisions, confined to this audit.
                for target in msg['allowed_targets']:
                    source_id, = target['values']
                    candidate['parameters']['plan']['operations'][-1]['basis']['sources'][source_id] = 1
                response = json.dumps(candidate,ensure_ascii=False)
            return dict(model=config.model_id,usage=dict(prompt_tokens=100,completion_tokens=50),
                        choices=[dict(finish_reason='stop',message=dict(content=response))])

    with closing(StageLedger(tmp/'stage',copy.deepcopy(PLAN_V22))) as ledger:
        store = ReadinessStore(tmp/'runs')
        try:
            store.save(state)
            ledger.register_run(store.run_id,dict(manifest, model_config=asdict(configuration)))
            rid = store.run_id + ':ada:0'
            adapter = ReadinessModel(configuration,Fixture())
            adapter.interface_version='thin-contract-v1'
            adapter.bind_knowledge(knowledge)
            adapter.bind_audit_policy(manifest['audit_policy'])
            adapter.bind_mapping_policy(manifest['mapping_policy'])
            adapter.bind_reference_policy(manifest['reference_policy'])
            model = StageAccountedModel(adapter,ledger,store.run_id,lambda:None,allow_contract_repair_send=True,
                                        contract_repair_config=replace(configuration,max_input_tokens=cap))
            model.bind_repair_store(store)
            _, outcome = model.propose_checked(envelope,rid,'requirements',
                host_validate=lambda v:validate_correction_candidate(v,state,source.specification,source=source),
                live_check=lambda _:source.check_unchanged(),repair_tools={'plan_relations'})
            child_id=rid+':contract:1'
            simulated_usage=ledger.usage()
            store.close()
            store=ReadinessStore(tmp/'runs', resume=model.run_id)
            plan,_,_,record=validated_record(store,ledger,child_id,envelope)
            assert record['formal_acceptance'] is False and len(calls)==2 and ledger.usage()==simulated_usage
            msg=json.loads(calls[1]['messages'][-1]['content'])
            original_wire = json.loads(raw)
            def validate_mask(value):
                return validate_replacement(plan,json.dumps(value),claim=store.load()[CLAIM_KEY],
                    current_snapshot_sha256=digest(envelope),full_validate=lambda _:[])
            def choice(index):
                proposal=copy.deepcopy(original_wire)
                for target in msg['allowed_targets']:
                    proposal['parameters']['plan']['operations'][index]['basis']['sources'][target['values'][0]]=1
                return proposal
            assert validate_mask(choice(0)) != validate_mask(choice(-1))
            mutations = {
                'business_text': lambda v:v.update(reason='other'),
                'wrong_source': lambda v:v['parameters']['plan']['operations'][0]['basis']['sources'].update(other=1),
                'delete_coverage': lambda v:v['parameters']['plan']['operations'][0].update(clause_refs={}),
                'change_applicability': lambda v:v['parameters']['obligations'][0].update(applicability='uncertain'),
                'boolean_role': lambda v:v['parameters']['plan']['operations'][0]['basis']['sources'].update(
                    {msg['allowed_targets'][0]['values'][0]: True}),
                'reorder_operations': lambda v:v['parameters']['plan']['operations'].reverse(),
            }
            rejected={}
            for name,mutate in mutations.items():
                candidate=choice(0);mutate(candidate)
                try:validate_mask(candidate)
                except ContractRepairError as error:rejected[name]=str(error)
                else:raise AssertionError(name)
            # Re-enter the actual planning adapter on the persisted parent/child.
            model.bind_repair_store(store)
            model.allow_contract_repair_send=False
            _, replay_usage=model.propose_checked(envelope,rid,'requirements',
                host_validate=lambda v:validate_correction_candidate(v,state,source.specification,source=source),
                live_check=lambda _:source.check_unchanged(),repair_tools={'plan_relations'})
            assert replay_usage['contract_repair']['replayed'] and len(calls)==2 and ledger.usage()==simulated_usage
            # Exercise simultaneous missing selections, including basis-only sources,
            # at the production maximum of 32 operations for this same normal input.
            from ada.adapters.public_contract_checks import diagnose
            from ada.adapters.relation_representation import SOURCE_EDGES_VERSION, wire_diagnostics
            from ada.adapters.thin_contract import interpret
            binding=adapter._thin_bindings[rid]
            def host_feedback(value):
                host, receipt=interpret(canonical(value).decode(),binding,envelope,request_id=rid,
                    audit_policy=adapter.audit_policy,mapping_policy=adapter.mapping_policy,
                    reference_policy=adapter.reference_policy)
                return wire_diagnostics(validate_correction_candidate(json.loads(host),state,
                    source.specification,source=source),receipt,binding,value,envelope=envelope)
            pressure=copy.deepcopy(original_wire)
            operations=pressure['parameters']['plan']['operations']
            while len(operations)<32:
                op=copy.deepcopy(operations[0]);op['id']=f"extra-{len(operations)}";operations.append(op)
            for op in operations:
                op['basis']['sources']=dict.fromkeys(envelope['state']['normal_source_ids'],0)
                op['clause_refs']={c['id']:True for c in source.specification['clauses']}
            pressure_report=diagnose(pressure,json.loads(binding.schema_json),host_validate=host_feedback,
                reference_policy=adapter.reference_policy,representation=SOURCE_EDGES_VERSION)
            assert len(pressure_report.errors)==len(envelope['state']['normal_source_ids'])
            pressure_plan=prepare_plan(run_id=model.run_id,parent_request_id=rid,parent_status='SETTLED',
                parent_raw=canonical(pressure).decode(),snapshot_sha256=digest(envelope),
                report=pressure_report,allow_source_roles=True)
            pressure_payload=build_repair_payload(calls[0],pressure_plan)
            pressure_sizes=dict(conservative_input=len(canonical(pressure_payload))+512,
                wire_bytes=len(json.dumps(pressure_payload,separators=(',',':')).encode()),
                parent_characters=len(canonical(pressure).decode()),feedback_bytes=len(pressure_report.feedback_json.encode()))
            assert pressure_sizes['conservative_input']*10<=cap*9
            assert pressure_sizes['wire_bytes']*10<=configuration.max_input_bytes*9
            assert pressure_sizes['parent_characters']<=65536
            return dict(run_id=run_id,dense_32_operation_10_source_stress=pressure_sizes,original_projection_matched=True,parent_raw_sha256=receipt['response_sha256'],
                two_distinct_model_choices_permitted=True,rejected_mask_changes=rejected,
                recovered_without_second_send_or_charge=True,model_visible_errors=msg['errors'],instruction=msg['instruction'],api_calls=0,
                simulated_child_passed_full_host_validation=True,reopened_child_record_verified=True,
                child_input_conservative=len(canonical(calls[1]))+512,child_input_cap=cap,
                child_wire_bytes=len(json.dumps(calls[1],separators=(',',':')).encode()),
                child_wire_cap=configuration.max_input_bytes,raw_characters=len(raw),
                original_usage=usage,repair_version=plan.version)
        finally:
            store.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('stage','runs','freeze','receipt'):
        parser.add_argument('--'+name,required=True,type=Path)
    a=parser.parse_args()
    with TemporaryDirectory() as tmp, patch.dict(os.environ,OFFLINE_LINK_FIXTURE='simulation'), patch.object(
            socket.socket,'connect',side_effect=AssertionError('offline_only')):
        print(json.dumps(replay(a.stage,a.runs,a.freeze,json.loads(a.receipt.read_bytes()),Path(tmp)),indent=2))
