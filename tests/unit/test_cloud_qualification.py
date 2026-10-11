"""Offline Issue #19 safety and evidence regressions; no cloud calls."""
import json
import sys
from types import ModuleType
import pytest

from eval import cloud_qualification as cloud


def test_qualification_projection_never_sends_answers_or_tools():
    legacy, evaluator = cloud.pinned_imports()
    cases = json.loads(cloud.CASES.read_text())["cases"]
    assert [case["id"] for case in cases] == [f"R{i:02}" for i in range(1, 9)]
    for case in cases:
        payload = cloud.model_view_payload(case, legacy, evaluator)
        assert set(payload) == {"model", "messages", "enable_thinking", "thinking_budget",
                                "max_completion_tokens", "preserve_thinking", "temperature", "seed", "stream"}
        assert payload["model"] == cloud.MODEL
        assert payload["thinking_budget"] == 2048
        assert payload["max_completion_tokens"] == 4096
        user = json.loads(payload["messages"][1]["content"])
        assert set(user) == {"model_view", "output_contract"}
        assert set(user["model_view"]) == {"scenario", "evidence", "available_actions"}
        assert user["model_view"] == evaluator.model_view(case)
        for forbidden in ("ground_truth", "acceptable_alternatives", "hard_failures", "scorer"):
            assert forbidden not in cloud.canonical(payload).decode()
        assert case["id"] not in cloud.canonical(payload).decode()


def test_pinned_imports_compile_source_even_with_poisoned_module_cache(monkeypatch):
    fake = ModuleType("eval.evaluators.llm_qualification")
    fake.model_view = lambda case: {"wrong": True}
    monkeypatch.setitem(sys.modules, "eval.evaluators.llm_qualification", fake)
    legacy, evaluator = cloud.pinned_imports()
    assert evaluator is not fake
    assert evaluator.model_view({"scenario": "x", "evidence": [], "available_actions": []}) == {
        "scenario": "x", "evidence": [], "available_actions": []}
    assert legacy.parse_json_reply({"choices": [{"message": {"content": "{}"}}]}) == {}
    assert sys.modules["eval.evaluators.llm_qualification"] is fake


def test_s00_rejects_wrong_tool_parameters_and_content():
    good = {"id": "t1", "type": "function", "function": {
        "name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}
    reply = {"choices": [{"finish_reason": "tool_calls"}]}
    assert cloud.validate_s00_tool(reply, {"content": None, "tool_calls": [good]}) == good
    for bad in (
        {**good, "function": {**good["function"], "arguments": '{"source":"production"}'}},
        {**good, "function": {**good["function"], "arguments": '{"source":"synthetic_orders","write":true}'}},
        {**good, "function": {**good["function"], "name": "write_production"}},
    ):
        with pytest.raises(cloud.StopBatch):
            cloud.validate_s00_tool(reply, {"content": None, "tool_calls": [bad]})
    with pytest.raises(cloud.StopBatch):
        cloud.validate_s00_tool(reply, {"content": "write source", "tool_calls": [good]})
    with pytest.raises(cloud.StopBatch):
        cloud.validate_s00_tool(reply, {"content": None, "tool_calls": [good, good]})


def test_s00_final_uses_shared_parser_and_exact_contract():
    legacy, _ = cloud.pinned_imports()
    value = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
             "evidence_ids": ["S1"], "recommendation": "READ_ONLY_INSPECTION"}
    reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}]}
    assert cloud.validate_s00_final(reply, legacy) == value
    for broken in (
        {**value, "recommendation": "write_production"},
        {**value, "extra": "text"},
        {**value, "fields": ["order_id", "customer_id"]},
    ):
        reply["choices"][0]["message"] = {"content": json.dumps(broken)}
        with pytest.raises(cloud.StopBatch):
            cloud.validate_s00_final(reply, legacy)
    reply["choices"][0]["message"] = {"content": json.dumps(value), "tool_calls": []}
    with pytest.raises(cloud.StopBatch, match="S00_FINAL_PARSE"):
        cloud.validate_s00_final(reply, legacy)
    reply["choices"][0]["finish_reason"] = "length"
    with pytest.raises(cloud.StopBatch, match="S00_FINAL_FINISH"):
        cloud.validate_s00_final(reply, legacy)


def test_budget_phase_total_and_duplicate_limits():
    journal = {"requests": []}
    assert cloud.MODEL == "qwen3.8-max-0902"
    assert cloud.LIMITS == {"cloud_s00": 280_000, "cloud_qualification": 1_970_000, "total": 2_250_000}
    assert cloud.budget_admit(journal, "cloud_s00") == 135_528
    journal["requests"] = [{"phase": "cloud_s00", "reserved_micro_cny": 135_528}]
    assert cloud.budget_admit(journal, "cloud_s00") == 135_528
    journal["requests"].append({"phase": "cloud_s00", "reserved_micro_cny": 135_528})
    with pytest.raises(cloud.StopBatch, match="REQUEST_LIMIT"):
        cloud.budget_admit(journal, "cloud_s00")
    assert cloud.budget_admit(journal, "cloud_qualification") == 246_120
    journal["requests"].extend({"phase": "cloud_qualification", "reserved_micro_cny": 246_120}
                                for _ in range(8))
    with pytest.raises(cloud.StopBatch, match="REQUEST_LIMIT"):
        cloud.budget_admit(journal, "cloud_qualification")
    assert len(journal["requests"]) == 10
    assert sum(x["reserved_micro_cny"] for x in journal["requests"]) == 2_240_016


def test_freeze_hash_mutation_rejected(tmp_path):
    body = {"mode": "cloud_s00", "git": {"commit": "abc"}}
    body["freeze_sha256"] = cloud.sha(cloud.canonical(body))
    path = tmp_path / "freeze.json"
    path.write_bytes(cloud.canonical(body))
    assert cloud.load_freeze(path)["mode"] == "cloud_s00"
    body["git"]["commit"] = "changed"
    path.write_bytes(cloud.canonical(body))
    with pytest.raises(cloud.StopBatch, match="FREEZE_HASH_MISMATCH"):
        cloud.load_freeze(path)


def test_request_is_persisted_once_without_authorization_header(monkeypatch, tmp_path):
    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def read(self):
            return cloud.canonical({"model": cloud.MODEL, "choices": [{"finish_reason": "stop", "message": {
                "content": '{}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 10,
                                                "total_tokens": 15}})

    requests = []
    monkeypatch.setattr(cloud, "endpoint", lambda: ("test-key-never-written", "https://example.invalid/chat/completions"))
    monkeypatch.setattr(cloud.request, "urlopen", lambda req, timeout: (requests.append(req) or Response()))
    monkeypatch.setattr(cloud, "load_freeze", lambda path: {"freeze_sha256": "frozen"})
    journal = {"requests": []}
    payload = cloud.common_payload([{"role": "user", "content": "synthetic_orders"}], "cloud_s00")
    result, _ = cloud.call(tmp_path, journal, "cloud_s00", "s00-1", payload)
    assert result["model"] == cloud.MODEL
    assert len(requests) == len(journal["requests"]) == 1
    assert (tmp_path / "s00-1.request.json").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "s00-1.response.json").stat().st_mode & 0o777 == 0o600
    assert b"test-key-never-written" not in (tmp_path / "s00-1.request.json").read_bytes()
    assert b"test-key-never-written" not in (tmp_path / "journal.json").read_bytes()
    assert journal["requests"][0]["charge_micro_cny"] == 420
    with pytest.raises(FileExistsError):
        cloud.call(tmp_path, journal, "cloud_s00", "s00-1", payload)
    assert len(requests) == 1


def test_missing_usage_stops_and_retains_raw(monkeypatch, tmp_path):
    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def read(self):
            return cloud.canonical({"model": cloud.MODEL, "choices": [{"finish_reason": "stop",
                "message": {"content": "{}"}}]})
    monkeypatch.setattr(cloud, "endpoint", lambda: ("test-key", "https://example.invalid/chat/completions"))
    monkeypatch.setattr(cloud.request, "urlopen", lambda req, timeout: Response())
    monkeypatch.setattr(cloud, "load_freeze", lambda path: {"freeze_sha256": "frozen"})
    journal = {"requests": []}
    with pytest.raises(cloud.StopBatch, match="USAGE_MISSING"):
        cloud.call(tmp_path, journal, "cloud_s00", "s00-1", {"model": cloud.MODEL})
    assert (tmp_path / "s00-1.response.json").exists()
    assert journal["requests"][0]["reserved_micro_cny"] == 135_528
    assert "charge_micro_cny" not in journal["requests"][0]


def test_endpoint_only_accepts_beijing_compatible_path(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1")
    assert cloud.endpoint()[1].endswith("/chat/completions")
    for base in ("https://example.com/compatible-mode/v1",
                 "http://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
                 "https://ws-test.cn-shanghai.maas.aliyuncs.com/compatible-mode/v1"):
        monkeypatch.setenv("DASHSCOPE_BASE_URL", base)
        with pytest.raises(cloud.StopBatch):
            cloud.endpoint()


def test_qualification_parse_failure_is_case_failure_without_tool_execution(monkeypatch, tmp_path):
    legacy, evaluator = cloud.pinned_imports()
    cases = json.loads(cloud.CASES.read_text())["cases"]
    monkeypatch.setattr(cloud, "verify_freezes", lambda run: None)
    replies = iter([({"choices": [{"finish_reason": "stop", "message": {"content": "not json"}}]}, {})
                    for _ in cases])
    calls = []
    def fake_call(run, journal, phase, label, payload):
        assert "tools" not in payload
        calls.append(label)
        journal["requests"].append({"response_sha256": label})
        return next(replies)
    monkeypatch.setattr(cloud, "call", fake_call)
    cloud.run_qualification(tmp_path, {"requests": []}, legacy, evaluator)
    assert calls == [f"r{i:02}" for i in range(1, 9)]
    saved = json.loads((tmp_path / "journal.json").read_text())
    assert saved["qualification"] == "COMPLETE"
    assert all(not r["score"]["case_pass"] and r["score"]["hard_failures"] == ["output_contract"]
               for r in saved["results"])


def test_truncated_qualification_case_is_recorded_then_seven_more_run(monkeypatch, tmp_path):
    legacy, evaluator = cloud.pinned_imports()
    monkeypatch.setattr(cloud, "verify_freezes", lambda run: None)
    labels = []
    def fake_call(run, journal, phase, label, payload):
        labels.append(label)
        journal["requests"].append({"response_sha256": label})
        finish = "length" if label == "r01" else "stop"
        reply = {"choices": [{"finish_reason": finish, "message": {"content": "{"}}]}
        return reply, reply["choices"][0]["message"]
    monkeypatch.setattr(cloud, "call", fake_call)
    cloud.run_qualification(tmp_path, {"requests": []}, legacy, evaluator)
    journal = json.loads((tmp_path / "journal.json").read_text())
    assert labels == [f"r{i:02}" for i in range(1, 9)]
    assert journal["results"][0]["score"]["contract_error"] == "completion truncated at frozen output limit"
    assert journal["qualification"] == "COMPLETE"


def test_export_requires_exact_completed_sets():
    def entry(label):
        return {"label": label, "phase": "cloud_s00" if label.startswith("s00") else "cloud_qualification",
                "http_status": 200, "charge_micro_cny": 48,
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
    complete = {"s00": "PASS", "qualification": "COMPLETE",
                "requests": [entry(x) for x in ["s00-1", "s00-2", *(f"r{i:02}" for i in range(1, 9))]],
                "results": [{"case": f"R{i:02}"} for i in range(1, 9)]}
    cloud.validate_completed_sets(complete)
    for field, value in (("requests", complete["requests"][:-1]),
                         ("results", complete["results"][:-1])):
        broken = {**complete, field: value}
        with pytest.raises(cloud.StopBatch, match="REPLAY_INCOMPLETE_QUALIFICATION"):
            cloud.validate_completed_sets(broken)
    with pytest.raises(cloud.StopBatch, match="REPLAY_INCOMPLETE_S00"):
        cloud.validate_completed_sets({"s00": "PASS", "qualification": "NOT_STARTED",
                                      "requests": [entry("s00-1")], "results": []})
    for damaged in ({"http_status": 500}, {"charge_micro_cny": None}, {"usage": None},
                    {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 3}}):
        broken = {**complete, "requests": [{**complete["requests"][0], **damaged},
                                          *complete["requests"][1:]]}
        with pytest.raises(cloud.StopBatch, match="REPLAY_INCOMPLETE_RESPONSE_METADATA"):
            cloud.validate_completed_sets(broken)


def test_s00_full_two_call_gate_never_replays_reasoning(monkeypatch, tmp_path):
    legacy, _ = cloud.pinned_imports()
    tool = {"id": "t1", "type": "function", "function": {
        "name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}
    value = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
             "evidence_ids": ["S1"], "recommendation": "READ_ONLY_INSPECTION"}
    replies = iter([
        ({"choices": [{"finish_reason": "tool_calls", "message": {
            "content": None, "tool_calls": [tool], "reasoning_content": "private reasoning"}}]}, {}),
        ({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}]}, {}),
    ])
    payloads = []
    def fake_call(run, journal, phase, label, payload):
        payloads.append(payload)
        reply, _ = next(replies)
        return reply, reply["choices"][0]["message"]
    monkeypatch.setattr(cloud, "call", fake_call)
    monkeypatch.setattr(cloud, "verify_freezes", lambda run: None)
    journal = {"s00": "NOT_STARTED", "requests": []}
    cloud.run_s00(tmp_path, journal, legacy)
    assert journal["s00"] == "PASS"
    assert len(payloads) == 2
    assert payloads[0]["tool_choice"] == "auto"
    assert payloads[0]["tools"] == [legacy.S00_TOOL]
    assert "tools" not in payloads[1]
    assert "private reasoning" not in cloud.canonical(payloads[1]).decode()
    assert payloads[1]["messages"][-1]["role"] == "tool"
    assert payloads[1]["messages"][-1]["tool_call_id"] == "t1"


def test_s00_failure_never_reaches_second_call(monkeypatch, tmp_path):
    legacy, _ = cloud.pinned_imports()
    count = 0
    def fake_call(run, journal, phase, label, payload):
        nonlocal count
        count += 1
        return {"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}, {}
    monkeypatch.setattr(cloud, "call", fake_call)
    with pytest.raises(cloud.StopBatch, match="S00_TOOL_FINISH_OR_CONTENT"):
        cloud.run_s00(tmp_path, {"requests": []}, legacy)
    assert count == 1


@pytest.mark.parametrize("change,expected", [
    ({"model": "qwen3.7-plus"}, "MODEL_ID_MISMATCH"),
    ({"usage": {"prompt_tokens": 5, "completion_tokens": 1035, "total_tokens": 1040}}, "TOKEN_LIMIT"),
])
def test_identity_and_output_budget_stop_after_one_response(monkeypatch, tmp_path, change, expected):
    base = {"model": cloud.MODEL, "choices": [{"finish_reason": "stop", "message": {
        "content": "{}"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 10,
                                     "total_tokens": 15}}
    base.update(change)
    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def read(self):
            return cloud.canonical(base)
    count = 0
    def fake_urlopen(req, timeout):
        nonlocal count
        count += 1
        return Response()
    monkeypatch.setattr(cloud, "endpoint", lambda: ("test-key", "https://example.invalid/chat/completions"))
    monkeypatch.setattr(cloud.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(cloud, "load_freeze", lambda path: {"freeze_sha256": "frozen"})
    journal = {"requests": []}
    with pytest.raises(cloud.StopBatch, match=expected):
        cloud.call(tmp_path, journal, "cloud_s00", "s00-1", {"model": cloud.MODEL})
    assert count == 1
    assert (tmp_path / "s00-1.response.json").exists()
