"""Whole-wire and distinct byte/character limits, entirely local transports."""
import json
from unittest.mock import patch

import pytest

from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import HTTPSJSONTransport, ModelCallError
from ada.adapters.public_contract_checks import diagnose
from scripts import audit_text_capacity_preflight as audit
from scripts.priority_interface_preflight import build, _seed_plan


@pytest.fixture
def neutral_case(monkeypatch):
    monkeypatch.setattr(audit.socket.socket, 'connect', audit.never_connect)
    monkeypatch.setattr(audit.socket, 'create_connection', audit.never_connect)
    case = build('priority-interface-plan')
    case.host_state['manifest']['audit_policy'] = audit.SEPARATED
    return case


def action(reason='Neutral audit explanation'):
    return {'tool':'plan_relations', 'parameters':{'plan':_seed_plan()},
            'reason':reason, 'evidence_ids':[]}


def test_complete_parent_candidate_and_correction_fit_with_long_chinese_and_english(neutral_case, monkeypatch):
    # Both languages exceed the historical audit ceiling. All parent fields,
    # complete candidate and diagnostics are retained by the real builder.
    monkeypatch.setattr(audit, 'REASONS', {k:v for k,v in audit.REASONS.items() if k.endswith('2048')})
    rows = audit.correction_rows(neutral_case.envelope, None, 'neutral-plan', 20000,
                                action(), neutral_case.host_state)
    assert len(rows) == 2 and all(r['admitted'] for r in rows)
    assert all(r['reason_characters'] == 2048 and r['corrected_full_host_valid'] for r in rows)
    assert all(r['whole_candidate_retained'] and r['whole_parent_payload_retained'] for r in rows)
    assert rows[1]['reason_utf8_bytes'] > rows[0]['reason_utf8_bytes']
    assert all(r['diagnostic_error_codes'] for r in rows)


def test_long_audit_text_does_not_hide_nonrepairable_business_error(neutral_case):
    _, _, _, binding = audit.measure(neutral_case.envelope, None, 'invalid-business', 20000)
    value = audit.wire_action(action(audit.REASONS['chinese_2048']), binding)
    value['parameters']['plan']['operations'][0]['input_facts'] = []
    report = diagnose(value, json.loads(binding.schema_json))
    assert report.errors and any(e.code == 'minItems_violated' for e in report.errors)
    assert all(e.path != ('reason',) for e in report.errors)


def test_oversized_complete_correction_is_refused_not_shortened(neutral_case):
    _, model, parent, binding = audit.measure(neutral_case.envelope, None, 'oversized', 20000)
    candidate, _ = audit.invalid_reference(audit.wire_action(action('中' * 65000), binding))
    report = diagnose(candidate, json.loads(binding.schema_json))
    plan = audit.prepare_plan(run_id='offline', parent_request_id=binding.request_id,
        parent_status='SETTLED', parent_raw=canonical(candidate).decode(),
        snapshot_sha256=digest(neutral_case.envelope), report=report)
    payload = audit.build_repair_payload(parent, plan)
    assert payload['messages'][:-1] == parent['messages']
    assert json.loads(payload['messages'][-1]['content'])['original_candidate'] == candidate
    model.config = audit.offline_config(190000)
    from dataclasses import replace
    changed = replace(binding, wire_payload_sha256=digest(payload))
    with patch.object(model, '_thin_projection', lambda e,r:(payload,changed)):
        with pytest.raises(ModelCallError, match='input_projection_too_large|input_token_reservation_insufficient'):
            model.project(neutral_case.envelope)
    assert len(candidate['reason']) == 65000


def test_owner_input_with_twenty_full_length_chinese_questions_fits(monkeypatch):
    monkeypatch.setattr(audit.socket.socket,'connect',audit.never_connect)
    case=build('priority-interface-owner')
    case.envelope['state']['questions']=[(str(i)+'中性容量问题，不推断业务规则。'*60)[:800] for i in range(20)]
    row,_,payload,_=audit.measure(case.envelope,None,'owner-question-pressure',160000)
    assert row['admitted'] and row['ten_percent_margin']
    content=json.loads(payload['messages'][1]['content'])
    assert content['context']['state']['questions']==case.envelope['state']['questions']


def test_capacity_metadata_pins_transitive_implementations_and_test_source():
    hashes=audit.implementation_hashes()
    assert {'src/ada/adapters/readiness_model.py','src/ada/adapters/audit_text_policy.py',
        'src/ada/adapters/thin_contract.py','src/ada/adapters/relation_contract_v2.py',
        'scripts/relation_reasoning_preflight.py','scripts/rag_pilot_preflight.py',
        'docs/audits/gate_a_priority_capacity_audit.py','tests/unit/test_audit_text_capacity.py'}<=hashes.keys()
    assert all(len(value)==64 for value in hashes.values())


class ResponseTransport:
    def __init__(self, raw, finish='stop'):
        self.raw, self.finish, self.calls = raw, finish, 0

    def post(self, config, payload):
        self.calls += 1
        return {'model':config.model_id, 'usage':{'prompt_tokens':1, 'completion_tokens':1},
                'choices':[{'finish_reason':self.finish, 'message':{'content':self.raw}}]}


@pytest.mark.parametrize('length,valid', [(65536,True),(65537,False)])
def test_response_character_limit_is_not_silently_relaxed(neutral_case, length, valid):
    _, model, payload, binding = audit.measure(neutral_case.envelope, None, 'response-limit', 20000)
    value = audit.wire_action(action('x'), binding)
    raw = canonical(value).decode()
    value['reason'] += 'x' * (length - len(raw))
    raw = canonical(value).decode()
    assert len(raw) == length
    model.transport = ResponseTransport(raw)
    returned, usage = model.propose_projected(payload)
    assert model.transport.calls == 1  # A local software call, not a provider.
    assert ('error' not in usage) is valid
    assert returned == (raw if valid else '')


@pytest.mark.parametrize('raw,finish', [('null','stop'),('not JSON','stop'),
    ('{"reason":"a","reason":"b","parameters":{}}','stop'),
    ('{"reason":"a","parameters":{}}','length')])
def test_malformed_duplicate_or_truncated_response_stays_failure(neutral_case, raw, finish):
    _, model, payload, _ = audit.measure(neutral_case.envelope, None, 'bad-output', 20000)
    model.transport = ResponseTransport(raw, finish)
    _, usage = model.propose_projected(payload)
    assert usage.get('error') in {'invalid_proposal','incomplete_or_unsupported_finish'}


@pytest.mark.parametrize('length,allowed', [(131072,True),(131073,False)])
def test_http_byte_limit_is_separate_from_model_character_limit(monkeypatch, length, allowed):
    config = audit.offline_config(20000)
    raw = b'{"padding":"' + b'x' * (length - len(b'{"padding":""}')) + b'"}'
    assert len(raw) == length
    class Response:
        def __enter__(self):return self
        def __exit__(self,*unused):pass
        def geturl(self):return config.endpoint
        def read(self, count):
            assert count == 131073
            return raw[:count]
    class Opener:
        def open(self, request, timeout):return Response()
    monkeypatch.setenv(audit.FAKE_REF[4:], 'OFFLINE-FAKE-NOT-A-PROVIDER-KEY')
    monkeypatch.setattr('ada.adapters.cloud.build_opener', lambda *args:Opener())
    monkeypatch.setattr(audit.socket.socket, 'connect', audit.never_connect)
    if allowed:
        assert HTTPSJSONTransport().post(config,{})['padding']
    else:
        with pytest.raises(ModelCallError, match='response_too_large'):
            HTTPSJSONTransport().post(config,{})
