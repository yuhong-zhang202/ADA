"""Actual Graph/adapter/ledger contract correction with a fake transport only.

These are software safety/provenance checks, not requirement quality evidence.
No provider traffic, original ledger, or original credentials are accessed.
"""
import copy
import json
from hashlib import sha256

import pytest

from ada.adapters.catalog import digest
from ada.agent.readiness import run, context
from ada.state import gate_a_delivery as delivery
from ada.state.contract_repair_session import SESSION_KEY, OUTCOME_KEY
from tests.integration.test_gate_a_delivery import case, register
from tests.integration.test_thin_delivery_ledger import accounted


class Crash(BaseException):
    pass


def setup(c, monkeypatch, *, enabled=True, mutate_child=None, mutate_parent=None):
    c.manifest['contract_repair'] = 'contract-repair-v1'
    ledger, transport = accounted(c, monkeypatch)
    c.model.allow_contract_repair_send = enabled
    original = transport.post
    transport.sent = []
    transport.valid = None

    def post(config, payload):
        rid = transport.adapter._thin_request_id
        transport.sent.append((rid, copy.deepcopy(payload)))
        if rid.endswith(':contract:1'):
            transport.calls += 1
            value = copy.deepcopy(transport.valid)
            if mutate_child: mutate_child(value)
            return {'model': config.model_id, 'usage': {'prompt_tokens': 3, 'completion_tokens': 4},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(value)}}]}
        response = original(config, payload)
        if rid.endswith(':ada:0'):
            value = json.loads(response['choices'][0]['message']['content'])
            transport.valid = copy.deepcopy(value)
            if mutate_parent: mutate_parent(value)
            else:
                refs = value['parameters']['plan']['operations'][0]['clause_refs']
                assert len(refs) == 1
                value['parameters']['plan']['operations'][0]['clause_refs'] = refs[0]
            response['choices'][0]['message']['content'] = json.dumps(value)
        return response

    transport.post = post
    return ledger, transport


def test_actual_child_wire_original_reader_and_complete_graph_handoff(case, monkeypatch):
    ledger, transport = setup(case, monkeypatch)
    try:
        result = run(case.source, case.model, case.tools, case.store, case.manifest)
        assert result['stop_reason'] == delivery.WAITING, result['stop_reason']
        assert ledger.usage()[0] == transport.calls == 12  # 11 proposals + one bounded repair
        parent_id = case.store.run_id + ':ada:0'; child_id = parent_id + ':contract:1'
        parent, child = ledger.request(parent_id), ledger.request(child_id)
        assert parent['status'] == child['status'] == 'SETTLED'
        assert isinstance(json.loads(parent['response'])['parameters']['plan']['operations'][0]['clause_refs'], str)
        assert json.loads(child['response']) == transport.valid
        assert parent['projection'] == digest(transport.sent[0][1])
        assert child['projection'] == digest(transport.sent[1][1]) != parent['projection']
        assert transport.sent[1][1]['messages'][:-1] == transport.sent[0][1]['messages']
        responses = [e for e in case.store.events() if e['kind'] == 'model_response']
        first = responses[0]['payload']
        assert first['request_id'] == child_id
        assert first['raw_wire_sha256'] == sha256(child['response'].encode()).hexdigest()
        assert first['projection_sha256'] == child['projection']
        assert case.store.load()[OUTCOME_KEY]['formal_acceptance'] is False
        state = case.store.load()
        model_context = context(case.source, state)
        for key in ('contract_repair_once', SESSION_KEY, OUTCOME_KEY): state.pop(key)
        assert context(case.source, state) == model_context
        assert len([e for e in case.store.events() if e['kind'] == 'contract_repair_rejected']) == 1
        before = digest(ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall())
        original = case.model.original_request_reader(child_id, first['envelope'])
        assert original['response'] == child['response']
        assert original['host_interpretation']['thin_binding'] == first['thin_binding']
        assert 'tool' in json.loads(original['host_interpretation']['raw'])
        delivery.verify(case.source, case.store.load(), case.store, case.knowledge, case.model.original_request_reader)
        register(case)
        assert run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=12)['stop_reason'] == 'PAUSED_CHECKPOINT'
        assert transport.calls == 13
        # Historical binding remains verifiable after business state advances.
        case.model.original_request_reader(child_id, first['envelope'])
        assert ledger.request(parent_id) == parent
        assert ledger.request(child_id) == child
        assert before != digest(ledger.db.execute('SELECT * FROM requests ORDER BY id').fetchall())
    finally: ledger.close()


def test_correction_is_disabled_by_default_and_never_consumes_extra_request(case, monkeypatch):
    ledger, transport = setup(case, monkeypatch, enabled=False)
    try:
        result = run(case.source, case.model, case.tools, case.store, case.manifest)
        assert result['stop_reason'].startswith('INCOMPLETE_MODEL_')
        assert ledger.usage()[0] == transport.calls == 1
        assert SESSION_KEY not in case.store.load()
        assert case.store.load()['tool_calls'] == 0
    finally: ledger.close()


@pytest.mark.parametrize('mutation', ['semantic_change', 'missing_definition', 'host_semantics'])
def test_semantic_or_unlocatable_errors_never_commit_or_trigger_extra_repairs(case, monkeypatch, mutation):
    def child(value):
        value['parameters']['plan']['operations'][0]['action'] += ' unauthorized rewrite'
    def parent(value):
        if mutation == 'missing_definition': del value['parameters']['plan']['operations'][0]['action']
        else: value['parameters']['plan']['operations'][0]['action'] = ''
    ledger, transport = setup(case, monkeypatch,
        mutate_child=child if mutation == 'semantic_change' else None,
        mutate_parent=parent if mutation != 'semantic_change' else None)
    try:
        result = run(case.source, case.model, case.tools, case.store, case.manifest)
        assert result['stop_reason'].startswith('INCOMPLETE_MODEL_')
        assert transport.calls == (2 if mutation == 'semantic_change' else 1)
        assert ledger.usage()[0] == transport.calls
        state = case.store.load()
        assert state['tool_calls'] == state['model_calls'] == 0
        assert not state.get('relation_plan')
        assert not [e for e in case.store.events() if e['kind'] == 'model_action_bound']
    finally: ledger.close()


@pytest.mark.parametrize('point', ['after_claim', 'after_settle'])
def test_crash_recovery_has_no_additional_child_send(case, monkeypatch, point):
    ledger, transport = setup(case, monkeypatch)
    original_settle = ledger.settle
    original_authority = case.model.authority
    def settle(rid, *args):
        result = original_settle(rid, *args)
        if rid.endswith(':contract:1'): raise Crash()
        return result
    def authority():
        if ledger.usage()[0] == 1: raise Crash()
    if point == 'after_settle': ledger.settle = settle
    else: case.model.authority = authority
    try:
        with pytest.raises(Crash):run(case.source, case.model, case.tools, case.store, case.manifest)
        count = transport.calls
        assert SESSION_KEY in case.store.load()
        ledger.settle = original_settle; case.model.authority = original_authority
        result = run(case.source, case.model, case.tools, case.store, case.manifest, pause_after=1)
        if point == 'after_settle':
            assert result['stop_reason'] == 'PAUSED_CHECKPOINT'
            assert case.store.load()['model_calls'] == case.store.load()['tool_calls'] == 1
            assert case.store.load()[OUTCOME_KEY]['repair_request_id'].endswith(':contract:1')
        else:
            assert result['stop_reason'].startswith('INCOMPLETE_MODEL_')
            assert case.store.load()['tool_calls'] == 0
        assert transport.calls == count
        assert len([r for r, _ in transport.sent if r.endswith(':contract:1')]) == int(point == 'after_settle')
    finally: ledger.close()


@pytest.mark.parametrize('tamper', ['parent_raw', 'child_projection', 'claim_event', 'child_usage'])
def test_historical_child_provenance_rejects_tampering(case, monkeypatch, tamper):
    ledger, transport = setup(case, monkeypatch)
    try:
        assert run(case.source, case.model, case.tools, case.store, case.manifest)['stop_reason'] == delivery.WAITING
        first = next(e['payload'] for e in case.store.events() if e['kind'] == 'model_response')
        child = first['request_id']; parent = child.removesuffix(':contract:1')
        if tamper == 'parent_raw': ledger.db.execute('UPDATE requests SET response=? WHERE id=?', ('{}', parent))
        elif tamper == 'child_projection': ledger.db.execute('UPDATE requests SET projection=? WHERE id=?', ('0'*64, child))
        elif tamper == 'child_usage': ledger.db.execute('UPDATE requests SET actual_input=999 WHERE id=?', (child,))
        else:
            state = case.store.load(); state[SESSION_KEY]['claim_event_id'] = 'forged'; case.store.save(state)
        with pytest.raises(Exception): case.model.original_request_reader(child, first['envelope'])
        assert transport.calls == 12
    finally: ledger.close()
