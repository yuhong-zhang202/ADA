"""Deterministic guards for the eval-only Issue #10 runner."""
import json

import pytest

from eval import issue10_run as runner
from eval.evaluators.llm_qualification import model_view, validate_schema, schema


def test_s00_requires_real_tool_roundtrip(monkeypatch):
    replies = iter([
        ({"choices": [{"message": {"content": None, "tool_calls": [{"id": "c1", "function": {"name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}]}}]}, 0.1),
        ({"choices": [{"message": {"content": json.dumps({"source": "synthetic_orders", "fields": ["customer_id", "order_id"], "evidence_ids": ["S1"], "recommendation": "Inspect read-only samples"})}}]}, 0.1),
    ])
    monkeypatch.setattr(runner, "chat", lambda *a, **k: next(replies))
    assert runner.s00("a", 999999999)["parsed"]["evidence_ids"] == ["S1"]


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


def test_ground_truth_is_never_in_model_view():
    cases = json.loads(runner.CASES.read_text())["cases"]
    for case in cases:
        projection = model_view(case)
        assert set(projection) == {"scenario", "evidence", "available_actions"}
        for forbidden in ("ground_truth", "acceptable_alternatives", "hard_failures"):
            assert forbidden not in json.dumps(projection)


def test_freeze_mutation_refused(monkeypatch):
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
