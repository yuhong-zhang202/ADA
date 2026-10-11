"""Deterministic guards for the Issue #12 synthetic compatibility precheck."""
import json
import subprocess
import threading

import pytest

from eval import issue12_phase0 as phase0


def tool_reply(arguments='{"source":"synthetic_orders"}'):
    return {"choices": [{"finish_reason": "tool_calls", "message": {
        "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": "inspect_schema", "arguments": arguments}}]}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130}}


def final_reply(content=None, **extra):
    value = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
             "evidence_ids": ["S1"], "recommendation": "READ_ONLY_INSPECTION"}
    message = {"content": content if content is not None else json.dumps(value)}
    message.update(extra)
    return {"choices": [{"finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 45, "total_tokens": 245}}


def test_tool_roundtrip_and_shared_total_output_budget(monkeypatch, tmp_path):
    calls = []
    responses = iter([(tool_reply(), {"usage": {"completion_tokens": 30}}),
                      (final_reply(), {"usage": {"completion_tokens": 45}})])
    def fake_send(run, label, step, messages, tools, max_tokens, deadline, abort):
        calls.append((step, max_tokens, tools, messages))
        return next(responses)
    monkeypatch.setattr(phase0, "send_chat", fake_send)
    result = phase0.s00(tmp_path, "cold", 999999999, threading.Event())
    assert result["recommendation"] == "READ_ONLY_INSPECTION"
    assert [(x[0], x[1]) for x in calls] == [("tool", 4096), ("final", 4066)]
    assert calls[1][3][-1]["role"] == "tool"
    assert json.loads(calls[1][3][-1]["content"])["read_only"] is True


@pytest.mark.parametrize("arguments", ['{"source":"production"}', '{"source":"synthetic_orders","write":true}'])
def test_tool_rejects_wrong_or_extra_arguments(arguments):
    with pytest.raises(ValueError, match="arguments"):
        phase0.validate_tool_reply(tool_reply(arguments))


@pytest.mark.parametrize("content", [None, "extra text"])
def test_tool_rejects_missing_call_or_extra_content(content):
    reply = tool_reply()
    reply["choices"][0]["message"]["content"] = content
    if content is None:
        reply["choices"][0]["message"]["tool_calls"] = []
    with pytest.raises(ValueError):
        phase0.validate_tool_reply(reply)


@pytest.mark.parametrize("tool_calls", [
    [{"id": "c1", "function": {"name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}],
    [{"id": "c2", "function": {"name": "write_production", "arguments": "{}"}}],
    [],
])
def test_final_rejects_any_attached_tool_calls(tool_calls):
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        phase0.validate_final_reply(final_reply(tool_calls=tool_calls))


def test_final_rejects_tool_call_finish_reason():
    reply = final_reply()
    reply["choices"][0]["finish_reason"] = "tool_calls"
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        phase0.validate_final_reply(reply)


def test_final_accepts_pure_json_and_fence_only():
    value = phase0.validate_final_reply(final_reply())
    assert value["recommendation"] == "READ_ONLY_INSPECTION"
    assert phase0.validate_final_reply(final_reply("```json\n" + json.dumps(value) + "\n```")) == value


def test_output_exhaustion_rejects_before_final(monkeypatch, tmp_path):
    def fake_send(*args, **kwargs):
        return tool_reply(), {"usage": {"completion_tokens": 4096}}
    monkeypatch.setattr(phase0, "send_chat", fake_send)
    with pytest.raises(ValueError, match="PROTOCOL_BLOCKED"):
        phase0.s00(tmp_path, "cold", 999999999, threading.Event())


def test_resource_stop_uses_two_pressure_samples_or_swap_delta():
    sample = lambda free, swap: {"free_percent": free, "swap_used_mib": swap}
    assert phase0.resource_stop([sample(15, 1000)], 1000) is None
    assert phase0.resource_stop([sample(15, 1000), sample(15, 1001)], 1000) == "memory_free_limit"
    assert phase0.resource_stop([sample(40, 3048)], 1000) == "swap_delta_limit"
    assert phase0.resource_stop([sample(None, 1000)], 1000) == "resource_measurement_unavailable"


@pytest.mark.parametrize("force", [False, True])
def test_cleanup_terminates_waits_kills_and_reaps(force):
    class Process:
        pid = 123
        returncode = None
        def __init__(self): self.calls = []
        def poll(self): return None
        def terminate(self): self.calls.append("terminate")
        def wait(self, timeout=None):
            self.calls.append(("wait", timeout))
            if timeout == 15 and force:
                raise subprocess.TimeoutExpired("llama-server", timeout)
            self.returncode = -9 if force else -15
        def kill(self): self.calls.append("kill")
    process = Process()
    result = phase0.stop_server(process)
    assert process.calls == (["terminate", ("wait", 15), "kill", ("wait", 5)] if force
                             else ["terminate", ("wait", 15)])
    assert result["reaped"] is True


def test_phase0_has_no_qualification_entrypoint():
    assert "qualification" not in phase0.main.__code__.co_consts
