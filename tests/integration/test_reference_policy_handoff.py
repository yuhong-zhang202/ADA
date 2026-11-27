"""New contract across the real adapter, SQLite, graph and read-only export.

All model text is neutral software fixture material. No provider or evaluation.
"""
import copy
import json

import pytest

from ada.adapters.catalog import digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import run
from ada.domain.reference_policy import ANCHORED, LEGACY
from ada.state import gate_a_delivery as delivery
from tests.integration.test_gate_a_delivery import case
from tests.integration.test_mapping_representation_handoff import mapping_case, frozen, reopen


def anchor_action(action,envelope):
    if action['tool']=='critique_relations':
        req=envelope['state']['requirements'][0]
        action['parameters']['critique']['findings']=[{
            'id':'NEUTRAL-ISSUE','kind':'missing_relation',
            'basis':{'source_ids':[req['specification_refs'][0]]},
            'requirement_anchors':[req['id']], 'requirement_targets':[],
            'missing_or_unsupported':'Synthetic missing relation used only to test reference transport.',
            'admissible_situation':'Neutral software boundary fixture, not a business finding.',
            'affected_scope':'The explicitly selected complete candidate requirement.'}]
    elif action['tool']=='repair_relations':
        for disposition,finding in zip(action['parameters']['dispositions'],
                                       envelope['state']['relation_critique']['findings']):
            disposition['affected_requirement_ids']=list(finding['requirement_anchors'])


def test_anchors_ledger_graph_receipt_and_readonly_export(mapping_case):
    c=mapping_case(reference_policy=ANCHORED,action_transform=anchor_action)
    packet=frozen(c)
    state=c.case.store.load()
    receipt=state['relation_critique_receipt']
    assert receipt['reference_policy']==ANCHORED
    assert state['relation_critique']['findings'][0]['requirement_targets']==[]
    assert receipt['findings'][0]['anchors'][0]['requirement_id']==state['requirements'][0]['id']
    assert receipt==state['relation_versions'][0]['critique_receipt']
    before=(list(c.ledger.db.iterdump()),list(c.case.store.connection.iterdump()))
    for event in c.case.store.events():
        if event['kind']!='model_response':continue
        p=event['payload'];original=c.model.original_request_reader(p['request_id'],p['envelope'])
        assert p['reference_policy']==ANCHORED
        assert delivery.canonical_settled_usage(original)['reference_policy']==ANCHORED
        assert json.loads(original['host_interpretation']['thin_binding']['fields_json'])['reference_policy']==ANCHORED
    assert before==(list(c.ledger.db.iterdump()),list(c.case.store.connection.iterdump()))
    reopen(c,readonly=True)
    assert delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)==packet
    reopen(c,readonly=False)
    calls=len(c.transport.calls)
    assert run(c.case.source,c.model,c.case.tools,c.case.store,c.manifest)['stop_reason']==delivery.WAITING
    assert len(c.transport.calls)==calls


@pytest.mark.parametrize('tamper',['model','ledger','response','receipt','envelope'])
def test_new_policy_tampering_cannot_replay_or_rebind(mapping_case,tamper):
    c=mapping_case(reference_policy=ANCHORED,action_transform=anchor_action);frozen(c)
    event=next(e for e in c.case.store.events() if e['kind']=='model_response')
    p=copy.deepcopy(event['payload']);calls=len(c.transport.calls)
    if tamper=='model':
        with pytest.raises(ModelCallError,match='reference_policy_rebind_denied'):
            c.adapter.bind_reference_policy(LEGACY)
        c.adapter._reference_policy=LEGACY
    elif tamper=='ledger':
        row=c.ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(c.case.store.run_id,)).fetchone()
        manifest=json.loads(row[0]);manifest.pop('reference_policy')
        c.ledger.db.execute('UPDATE runs SET manifest=? WHERE id=?',(json.dumps(manifest),c.case.store.run_id));c.ledger.db.commit()
    elif tamper=='response':
        p.pop('reference_policy')
        c.case.store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(p),event['id']))
        c.case.store.connection.commit()
    elif tamper=='receipt':
        s=c.case.store.load();s['relation_versions'][0]['critique_receipt']['findings'][0]['anchors'][0]['requirement_id']='unknown'
        c.case.store.save(s)
    else:
        p['envelope']['state']['reference_policy']=LEGACY
        with pytest.raises(ModelCallError):c.model.original_request_reader(p['request_id'],p['envelope'])
        assert len(c.transport.calls)==calls
        return
    with pytest.raises((ValueError,ModelCallError)):
        delivery.review_packet(c.case.source,c.case.store,c.case.knowledge,c.model.original_request_reader)
    assert len(c.transport.calls)==calls


def test_thin_binding_requires_explicit_matching_reference_policy(mapping_case):
    c=mapping_case(reference_policy=ANCHORED,action_transform=anchor_action);frozen(c)
    event=next(e for e in c.case.store.events() if e['kind']=='model_response')
    p=event['payload'];binding=c.adapter._thin_bindings[p['request_id']]
    raw=c.ledger.request(p['request_id'])['response']
    with pytest.raises(ValueError,match='thin_reference_policy_mismatch'):
        interpret(raw,binding,p['envelope'],request_id=p['request_id'],audit_policy=c.adapter.audit_policy,
                  mapping_policy=c.adapter.mapping_policy)
    host,_=interpret(raw,binding,p['envelope'],request_id=p['request_id'],audit_policy=c.adapter.audit_policy,
                     mapping_policy=c.adapter.mapping_policy,reference_policy=ANCHORED)
    assert isinstance(json.loads(host),dict)


@pytest.mark.parametrize('failure',[None,'counter_rollback','approval_changed','sandbox','artifact_tamper'])
def test_reference_full_route_and_downstream_failures(tmp_path,failure):
    from docs.audits.gate_a_reference_full_route import probe
    if failure=='counter_rollback':
        with pytest.raises(ValueError,match='delivery_checkpoint_tool_calls_changed'):
            probe(tmp_path/'route',failure=failure)
        return
    result=probe(tmp_path/'route',failure=failure)
    assert result['api_calls']==0 and result['real_business_acceptance'] is False
    assert result['reference_policy']==ANCHORED
    assert result['anchor_review_receipts'][0]['full_anchor_receipt_retained']
    assert result['owner_responses']==1 and result['original_source_unchanged']
    if failure is None:assert result['external_data_checks']['passed']
    else:assert result['stop_reason']!='COMPLETE'
