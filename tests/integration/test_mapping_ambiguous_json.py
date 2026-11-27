"""Ambiguous raw grouping replies fail before any edge can be discarded.

Only fake transport and temporary ledger rows are used. The settled mutation
cases simulate untrusted stored text; rejection must not resend or rewrite it.
"""
import copy
import json

import pytest

from ada.adapters.cloud import ModelCallError
from ada.adapters.mapping_representation import parse_raw_action
from ada.domain.action_audit import LEGACY
from ada.domain.mapping_representation import STRICT
from tests.integration.test_mapping_representation_adapter import mapping_run


def encoded(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def ambiguous(action,kind):
    original=encoded(action)
    if kind in {'NaN','Infinity','-Infinity'}:
        assert '"updates":[]' in original
        return original.replace('"updates":[]','"updates":['+kind+']',1)
    key,sameness=kind.split(':')
    value=(action['parameters']['mappings'][0]['targets'] if key=='targets'
           else action['parameters']['mappings'] if key=='mappings' else action['parameters'])
    first=copy.deepcopy(value)
    if sameness=='different':
        extra={'requirement_id':'REQ-A','field':'description','index':None}
        if key=='targets':first.append(extra)
        elif key=='mappings':first[0]['targets'].append(extra)
        else:first['mappings'][0]['targets'].append(extra)
    needle=encoded(key)+':'+encoded(value)
    assert needle in original
    return original.replace(needle,encoded(key)+':'+encoded(first)+','+needle,1)


KINDS=[key+':'+sameness for key in ('targets','mappings','parameters')
       for sameness in ('same','different')]+['NaN','Infinity','-Infinity']


def transport_for(c,raw):
    c.adapter.interface_version=None
    class Transport:
        calls=0
        def post(self,config,payload):
            self.calls+=1
            return {'model':config.model_id,'usage':{'prompt_tokens':100,'completion_tokens':50},
                    'choices':[{'finish_reason':'stop','message':{'content':raw}}]}
    result=Transport();c.adapter.transport=result
    return result


@pytest.mark.parametrize('kind',KINDS)
def test_grouped_initial_reply_preserves_raw_charge_and_rejects_ambiguous_json(mapping_run,kind):
    c=mapping_run;raw=ambiguous(c.action,kind);transport=transport_for(c,raw)
    # This temporary legacy plan permits format repair, but ambiguous original
    # semantics must reject before that optional second request can be sent.
    assert c.ledger.plan['format_repairs']>0
    with pytest.raises(ModelCallError,match='format_repair_unverifiable_action'):
        c.model.propose(c.envelope,c.request_id,'requirements')
    row=c.ledger.request(c.request_id)
    assert row['status']=='SETTLED' and row['error']=='invalid_proposal'
    assert row['response']==raw and row['actual_input']==100 and row['actual_output']==50
    assert row['actual_cost']==c.adapter.config.estimated_cost_micros(100,50)
    assert c.ledger.usage()[0]==1 and not c.store.events()
    before=list(c.ledger.db.iterdump())
    with pytest.raises(ModelCallError):c.model.propose(c.envelope,c.request_id,'requirements')
    with pytest.raises(ModelCallError):c.model.original_request_reader(c.request_id,c.envelope)
    assert transport.calls==1 and before==list(c.ledger.db.iterdump())


@pytest.mark.parametrize('kind',KINDS)
def test_grouped_settled_reply_and_original_reader_reject_without_network_or_writes(mapping_run,kind):
    c=mapping_run;transport=transport_for(c,encoded(c.action))
    c.model.propose(c.envelope,c.request_id,'requirements')
    raw=ambiguous(c.action,kind)
    c.ledger.db.execute('UPDATE requests SET response=? WHERE id=?',(raw,c.request_id))
    before=list(c.ledger.db.iterdump())
    with pytest.raises(ModelCallError,match='mapping_(duplicate_json_key|non_json_constant)'):
        c.model.propose(c.envelope,c.request_id,'requirements')
    with pytest.raises(ModelCallError,match='original_request_invalid_host_interpretation'):
        c.model.original_request_reader(c.request_id,c.envelope)
    assert transport.calls==1 and before==list(c.ledger.db.iterdump())


@pytest.mark.parametrize('kind',KINDS)
def test_historical_strict_mapping_legacy_parser_is_unchanged(mapping_run,kind):
    raw=ambiguous(mapping_run.action,kind)
    actual=parse_raw_action(raw,audit_policy=LEGACY,mapping_policy=STRICT)
    assert encoded(actual)==encoded(json.loads(raw))
    assert mapping_run.transport.calls==0


@pytest.mark.parametrize('fault',['mapping_group_target_limit','mapping_group_duplicate_target'])
def test_valid_action_with_invalid_group_stays_settled_and_stops_without_format_retry(mapping_run,fault):
    c=mapping_run;action=copy.deepcopy(c.action)
    if fault=='mapping_group_target_limit':
        action['parameters']['mappings']=[{'item_id':'OP-A','targets':[
            {'requirement_id':'REQ-A','field':'information','index':i}]} for i in range(9)]
    else:action['parameters']['mappings'][2]['targets'][0]['index']=0
    raw=encoded(action);transport=transport_for(c,raw)
    assert c.ledger.plan['format_repairs']>0
    with pytest.raises(ModelCallError,match=fault):
        c.model.propose(c.envelope,c.request_id,'requirements')
    row=c.ledger.request(c.request_id)
    # Parsing/metering succeeded; host grouping failed after known settlement.
    assert row['status']=='SETTLED' and row['error'] is None and row['response']==raw
    assert row['actual_cost']==c.adapter.config.estimated_cost_micros(100,50)
    assert c.ledger.usage()[0]==1
    before=list(c.ledger.db.iterdump())
    with pytest.raises(ModelCallError,match=fault):c.model.propose(c.envelope,c.request_id,'requirements')
    with pytest.raises(ModelCallError):c.model.original_request_reader(c.request_id,c.envelope)
    assert transport.calls==1 and before==list(c.ledger.db.iterdump())
