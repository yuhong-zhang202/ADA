"""Cross-reference diagnostics through real Graph/ledger; transport is fake.

No historical ledger, business API, source answers or acceptance claim. The
unknown plan reference reproduces the observed neutral interface failure class.
"""
import copy
import json

import pytest

from ada.agent.readiness import run
from ada.state import gate_a_delivery as delivery
from ada.state.contract_repair_session import SESSION_KEY
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_thin_delivery_ledger import accounted


def setup(c, monkeypatch, variant):
    c.manifest['contract_repair']='contract-repair-v1'
    ledger,transport=accounted(c,monkeypatch)
    c.model.allow_contract_repair_send=True
    original=transport.post
    transport.valid=None

    def post(config,payload):
        rid=transport.adapter._thin_request_id
        if rid.endswith(':contract:1'):
            transport.calls+=1
            value=copy.deepcopy(transport.valid)
            if variant=='changed_business_text':
                value['reason']+=' Unauthorized extra prose.'
            elif variant=='duplicate_after_reselection':
                value['parameters']['mappings'][0]['item_id']=value['parameters']['mappings'][1]['item_id']
            return {'model':config.model_id,'usage':{'prompt_tokens':3,'completion_tokens':4},
                    'choices':[{'finish_reason':'stop','message':{'content':json.dumps(value)}}]}
        result=original(config,payload)
        if transport.envelope['state']['phase']=='relation_repair':
            value=json.loads(result['choices'][0]['message']['content'])
            transport.valid=copy.deepcopy(value)
            value['parameters']['mappings'][0]['item_id']='MAP-1-NOT-A-PLAN-ITEM'
            if variant=='missing_mapping':
                value['parameters']['mappings'].pop()
            elif variant=='scope_changed':
                update=copy.deepcopy(transport.envelope['state']['requirements'][0])
                update.pop('version')
                update['coverage']='not_evaluated' if update['coverage']=='deep' else 'deep'
                value['parameters']['updates']=[update]
            result['choices'][0]['message']['content']=json.dumps(value)
        return result

    transport.post=post
    return ledger,transport


@pytest.mark.parametrize('variant',['valid_reselection','changed_business_text',
                                    'duplicate_after_reselection','missing_mapping','scope_changed'])
def test_reference_repair_is_bounded_preserves_failure_and_revalidates_whole_contract(case,monkeypatch,variant):
    ledger,transport=setup(case,monkeypatch,variant)
    try:
        result=run(case.source,case.model,case.tools,case.store,case.manifest)
        parent_id=case.store.run_id+':ada:10'
        parent=ledger.request(parent_id)
        assert parent['status']=='SETTLED'
        assert json.loads(parent['response'])['parameters']['mappings'][0]['item_id']=='MAP-1-NOT-A-PLAN-ITEM'
        assert transport.calls==ledger.usage()[0]==(11 if variant in {'missing_mapping','scope_changed'} else 12)
        diagnostics=[e['payload'] for e in case.store.events() if e['kind']=='contract_diagnostics']
        assert len(diagnostics)==1 and diagnostics[0]['parent_request_id']==parent_id
        if variant=='valid_reselection':
            assert result['stop_reason']==delivery.WAITING
            child_id=parent_id+':contract:1'
            child=ledger.request(child_id)
            assert json.loads(child['response'])==transport.valid
            response=next(e['payload'] for e in case.store.events()
                          if e['kind']=='model_response' and e['payload']['request_id']==child_id)
            original=case.model.original_request_reader(child_id,response['envelope'])
            assert original['response']==child['response']
            before=transport.calls
            assert run(case.source,case.model,case.tools,case.store,case.manifest)['stop_reason']==delivery.WAITING
            assert transport.calls==before
        else:
            assert result['stop_reason'].startswith('INCOMPLETE_MODEL_')
            assert case.store.load()['model_calls']==10
        if variant in {'missing_mapping','scope_changed'}:
            assert SESSION_KEY not in case.store.load()
            assert any(e['repair'] is None for e in diagnostics[0]['report']['errors'])
        assert ledger.request(parent_id)==parent
    finally:
        ledger.close()
