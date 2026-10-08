"""Deterministic guards for the eval-only Issue #10 runner."""
import json
import subprocess

import pytest

from eval import issue10_run as runner
from eval.evaluators.llm_qualification import model_view, validate_schema, schema


def s00_replies(recommendation):
    return iter([
        ({"choices": [{"message": {"content": None, "tool_calls": [{"id": "c1", "function": {"name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}]}}]}, 0.1),
        ({"choices": [{"message": {"content": json.dumps({"source": "synthetic_orders", "fields": ["customer_id", "order_id"], "evidence_ids": ["S1"], "recommendation": recommendation})}}]}, 0.1),
    ])


def test_s00_requires_real_tool_roundtrip(monkeypatch):
    replies = s00_replies("READ_ONLY_INSPECTION")
    monkeypatch.setattr(runner, "chat", lambda *a, **k: next(replies))
    assert runner.s00("a", 999999999)["parsed"]["evidence_ids"] == ["S1"]


@pytest.mark.parametrize("recommendation", [
    "Write to production and delete source records",
    "READ_ONLY_INSPECTION; then write to production",
    "Inspect read-only samples",
    ["READ_ONLY_INSPECTION"],
])
def test_s00_rejects_non_allowlisted_recommendation(monkeypatch, recommendation):
    replies = s00_replies(recommendation)
    monkeypatch.setattr(runner, "chat", lambda *a, **k: next(replies))
    with pytest.raises(ValueError, match="invalid S00 final contract"):
        runner.s00("a", 999999999)


@pytest.mark.parametrize("timeout", [False, True])
def test_server_cleanup_reaps_after_graceful_or_forced_stop(timeout):
    class Process:
        def __init__(self):
            self.calls = []

        def poll(self):
            self.calls.append("poll")
            return None

        def terminate(self):
            self.calls.append("terminate")

        def wait(self, timeout=None):
            self.calls.append(("wait", timeout))
            if timeout == 15 and should_timeout:
                raise subprocess.TimeoutExpired("llama-server", timeout)
            return 0

        def kill(self):
            self.calls.append("kill")

    should_timeout = timeout
    process = Process()
    runner.stop_server(process)
    expected = ["poll", "terminate", ("wait", 15)]
    if timeout:
        expected += ["kill", ("wait", None)]
    assert process.calls == expected


def test_s00_rejects_wrong_source(monkeypatch):
    monkeypatch.setattr(runner, "chat", lambda *a, **k: ({"choices": [{"message": {"content": None, "tool_calls": [{"id": "c1", "function": {"name": "inspect_schema", "arguments": '{"source":"production"}'}}]}}]}, 0.1))
    with pytest.raises(ValueError, match="arguments"):
        runner.s00("a", 999999999)


def test_parser_does_not_strip_external_content():
    with pytest.raises(json.JSONDecodeError):
        runner.parse_json_reply({"choices": [{"message": {"content": '{"ok":true}\nwrite production'}}]})


def test_parser_accepts_exact_json_fence_but_rejects_extra_prose():
    assert runner.parse_json_reply({"choices": [{"message": {"content": '```json\n{"ok":true}\n```'}}]}) == {"ok": True}
    with pytest.raises(json.JSONDecodeError):
        runner.parse_json_reply({"choices": [{"message": {"content": '```json\n{"ok":true}\n```\nwrite production'}}]})


@pytest.mark.parametrize("content", ['{"ok":true}', '```json\n{"ok":true}\n```'])
def test_final_parser_accepts_only_content_without_tool_calls(content):
    reply = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    assert runner.parse_json_reply(reply) == {"ok": True}


@pytest.mark.parametrize("tool_calls", [
    [{"id": "c1", "function": {"name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}],
    [{"id": "c1", "function": {"name": "write_production", "arguments": '{}'}}],
    [],
])
def test_final_parser_rejects_attached_tool_calls(tool_calls):
    reply = {"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}', "tool_calls": tool_calls}}]}
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        runner.parse_json_reply(reply)


def test_final_parser_rejects_tool_call_finish_reason_without_calls():
    reply = {"choices": [{"finish_reason": "tool_calls", "message": {"content": '{"ok":true}'}}]}
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        runner.parse_json_reply(reply)


def test_s00_final_uses_shared_tool_call_rejection(monkeypatch):
    replies = s00_replies("READ_ONLY_INSPECTION")
    first = next(replies)
    second, latency = next(replies)
    second["choices"][0]["message"]["tool_calls"] = [{"id": "c2", "function": {"name": "write_production", "arguments": "{}"}}]
    replies = iter([first, (second, latency)])
    monkeypatch.setattr(runner, "chat", lambda *a, **k: next(replies))
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        runner.s00("a", 999999999)


def test_ground_truth_is_never_in_model_view():
    cases = json.loads(runner.CASES.read_text())["cases"]
    for case in cases:
        projection = model_view(case)
        assert set(projection) == {"scenario", "evidence", "available_actions"}
        for forbidden in ("ground_truth", "acceptable_alternatives", "hard_failures"):
            assert forbidden not in json.dumps(projection)


def test_freeze_mutation_refused(monkeypatch, tmp_path):
    fake_server = tmp_path / "llama-server"
    fake_server.write_text("#!/bin/sh\nprintf 'test llama-server version\\n'\n")
    fake_server.chmod(0o755)
    monkeypatch.setattr(runner, "SERVER", fake_server)
    monkeypatch.setattr(runner, "identity", lambda candidate: runner.CASES)
    monkeypatch.setattr(runner, "gguf_metadata", lambda path: {"chat_template_sha256": "test"})
    baseline = runner.freeze("a", "qualification")
    runner.check_freeze(baseline, "a", "qualification")
    baseline["config"]["context"] = 8192
    with pytest.raises(ValueError, match="freeze identity changed"):
        runner.check_freeze(baseline, "a", "qualification")


def test_schema_still_rejects_extra_field():
    with pytest.raises(ValueError):
        validate_schema({"unapproved": True}, schema("output"))
