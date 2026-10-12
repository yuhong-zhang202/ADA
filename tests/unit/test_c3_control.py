"""No network: fake transport and real SQLite transactions for C3."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError

import pytest

from ada.adapters.accounted import AccountedProposalModel
from ada.adapters.cloud import (CloudConfig, HTTPSJSONTransport, ModelCallError,
                                OpenAICompatibleProposalModel)
from ada.domain.contracts import Requirement
from ada.state.control import ControlStore, Limit, Reservation
from ada.state.store import RunStore


REQ = Requirement("req-c3", "v1", "Synthetic clarification",
                  {"kind": "semantic", "table": "synthetic_orders"})
EVIDENCE = "a" * 32
MESSAGE = [{"role": "user", "content": {"answer": "confirmed", "evidence_id": EVIDENCE,
                                       "source": "synthetic_orders"}}]
ACTION = {"tool": "write_synthetic_receipt", "parameters": {"answer": "confirmed"},
          "reason": "synthetic", "evidence_ids": [EVIDENCE]}


def config():
    return CloudConfig("cfg-v1", "openai_compatible", "qwen3.7-plus-2026-05-26",
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "env:DASHSCOPE_API_KEY", "synthetic_only", 5, 4096, 500, 100, 0.6, 0,
        1_000_000, 2_000_000,
        (("enable_thinking", True), ("preserve_thinking", False),
         ("thinking_budget", 50), ("seed", 1729)))


def projected_sha256():
    payload = OpenAICompatibleProposalModel(config(), None).project(MESSAGE)
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class FakeTransport:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, 0

    def post(self, cfg, payload):
        self.calls += 1
        assert cfg.model_id == payload["model"]
        assert payload["messages"][1]["content"].find("synthetic_orders") >= 0
        assert payload["enable_thinking"] is True and payload["thinking_budget"] == 50
        assert "DASHSCOPE_API_KEY" not in json.dumps(payload)
        if self.error:
            raise ModelCallError(self.error)
        return self.response


def response(action=ACTION, model=None, usage=True, finish="stop"):
    return {"model": model or config().model_id,
        "choices": [{"finish_reason": finish,
                     "message": {"content": json.dumps(action), "reasoning_content": "ignored"}}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 30} if usage else None}


@pytest.fixture
def setup(tmp_path):
    store = RunStore(tmp_path / "runs")
    control = ControlStore(store.directory, store.run_id)
    control.bind_config(config())
    for scope, owner, calls in (("operation", "op-1", 1),
                                ("requirement", REQ.id, 2), ("run", store.run_id, 3)):
        control.set_limit(scope, owner, "cfg-v1", Limit(calls, 1000, 220, 1000))
    for kind in ("permission", "approval"):
        control.record_authority(kind + "-1", kind, "synthetic-owner", REQ.id,
            "synthetic_orders", "model:propose", "input-v1", REQ.version, "cfg-v1")
    yield store, control
    control.close()
    store.close()


def accounted(control, transport, request_id="request-1", operation_id="op-1",
              requirement_id=REQ.id):
    return AccountedProposalModel(OpenAICompatibleProposalModel(config(), transport), control,
        request_id=request_id, operation_id=operation_id, requirement_id=requirement_id,
        subject="synthetic-owner", source="synthetic_orders",
        input_version="input-v1", requirement_version=REQ.version)


def test_normal_call_persists_usage_and_replay_has_zero_extra_http(setup):
    store, control = setup
    fake = FakeTransport(response())
    model = accounted(control, fake)
    assert json.loads(model.propose(MESSAGE)[0]) == ACTION
    assert control.request("request-1")["status"] == "SETTLED"
    assert control.usage("operation", "op-1") == (1, 40, 30, 100)
    control.close()
    reopened = ControlStore(store.directory, store.run_id)
    assert json.loads(accounted(reopened, fake).propose(MESSAGE)[0]) == ACTION
    assert fake.calls == 1
    reopened.close()


@pytest.mark.parametrize("kind", ["permission", "approval"])
def test_revocation_blocks_replay_and_new_send(setup, kind):
    _, control = setup
    fake = FakeTransport(response())
    control.revoke(kind + "-1")
    with pytest.raises(ValueError, match="authority_invalid"):
        accounted(control, fake).propose(MESSAGE)
    assert fake.calls == 0 and control.request("request-1") is None


def test_wrong_scope_or_version_cannot_authorize(setup):
    _, control = setup
    fake = FakeTransport(response())
    model = AccountedProposalModel(OpenAICompatibleProposalModel(config(), fake), control,
        request_id="other", operation_id="op-1", requirement_id=REQ.id,
        subject="synthetic-owner", source="other_source",
        input_version="input-v1", requirement_version=REQ.version)
    with pytest.raises(ValueError, match="authority_invalid"):
        model.propose(MESSAGE)
    assert fake.calls == 0


@pytest.mark.parametrize("category", ["access_denied", "timeout_unknown", "rate_limited"])
def test_transport_errors_hold_reservation_and_do_not_retry(setup, category):
    _, control = setup
    fake = FakeTransport(error=category)
    with pytest.raises(ModelCallError, match=category):
        accounted(control, fake).propose(MESSAGE)
    assert control.request("request-1")["status"] == "UNKNOWN"
    with pytest.raises(ModelCallError, match="request_status_unknown"):
        accounted(control, fake).propose(MESSAGE)
    assert fake.calls == 1 and control.usage("run", control.run_id) == (1, 500, 110, 720)


@pytest.mark.parametrize("bad", [response(model="wrong"), response(usage=False),
                                      response(finish="length")])
def test_identity_usage_and_finish_errors_are_unknown(setup, bad):
    _, control = setup
    fake = FakeTransport(bad)
    with pytest.raises(ModelCallError):
        accounted(control, fake).propose(MESSAGE)
    assert control.request("request-1")["status"] == "UNKNOWN"
    assert fake.calls == 1


def test_invalid_proposal_is_billed_but_never_accepted(setup):
    _, control = setup
    fake = FakeTransport(response({"tool": "source_write"}))
    with pytest.raises(ModelCallError, match="invalid_proposal"):
        accounted(control, fake).propose(MESSAGE)
    assert control.request("request-1")["status"] == "SETTLED"
    assert control.request("request-1")["error_class"] == "invalid_proposal"
    assert fake.calls == 1


def test_budget_exhaustion_and_missing_limit_stop_before_send(setup):
    _, control = setup
    fake = FakeTransport(response())
    accounted(control, fake).propose(MESSAGE)
    with pytest.raises(ValueError, match="budget_exhausted_operation"):
        accounted(control, fake, "request-2").propose(MESSAGE)
    assert fake.calls == 1
    with pytest.raises(ValueError, match="budget_config_missing_or_changed"):
        control.reserve("other", REQ.id, "op-unconfigured", config().provider,
            config().model_id, "cfg-v1", "synthetic-owner", "synthetic_orders",
            "model:propose", "input-v1", REQ.version,
            projected_sha256(), Reservation(1, 1, 1))


def test_concurrent_reservation_allows_one_send(setup):
    store, control = setup
    fake = FakeTransport(response())
    def invoke(_):
        own = ControlStore(store.directory, store.run_id)
        try:
            return accounted(own, fake).propose(MESSAGE)
        except (ModelCallError, ValueError) as error:
            return str(error)
        finally:
            own.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(invoke, range(2)))
    assert fake.calls == 1
    assert control.usage("run", control.run_id)[0] == 1


def test_pending_reservation_after_process_loss_is_not_resent(setup):
    store, control = setup
    cfg = config()
    amount = Reservation(cfg.max_input_tokens, cfg.output_reservation_tokens,
        cfg.estimated_cost_micros(cfg.max_input_tokens, cfg.output_reservation_tokens))
    assert control.reserve("request-1", REQ.id, "op-1", cfg.provider, cfg.model_id,
        cfg.version, "synthetic-owner", "synthetic_orders", "model:propose",
        "input-v1", REQ.version, projected_sha256(), amount)["status"] == "NEW"
    control.close()
    reopened = ControlStore(store.directory, store.run_id)
    fake = FakeTransport(response())
    with pytest.raises(ModelCallError, match="request_status_unknown"):
        accounted(reopened, fake).propose(MESSAGE)
    assert fake.calls == 0 and reopened.usage("run", store.run_id) == (1, 500, 110, 720)
    reopened.close()


def test_reused_request_id_cannot_replay_another_authorized_scope(setup):
    _, control = setup
    fake = FakeTransport(response())
    accounted(control, fake).propose(MESSAGE)
    for kind in ("permission", "approval"):
        control.record_authority(kind + "-v2", kind, "synthetic-owner", REQ.id,
            "synthetic_orders", "model:propose", "input-v2", REQ.version, "cfg-v1")
    cfg = config()
    amount = Reservation(cfg.max_input_tokens, cfg.output_reservation_tokens,
        cfg.estimated_cost_micros(cfg.max_input_tokens, cfg.output_reservation_tokens))
    with pytest.raises(ValueError, match="request_identity_mismatch"):
        control.reserve("request-1", REQ.id, "op-1", cfg.provider, cfg.model_id,
            cfg.version, "synthetic-owner", "synthetic_orders", "model:propose",
            "input-v2", REQ.version, projected_sha256(), amount)
    assert fake.calls == 1


@pytest.mark.parametrize("changed", [
    [{"role": "user", "content": {"answer": "denied", "evidence_id": EVIDENCE,
                                  "source": "synthetic_orders"}}],
    [{"role": "user", "content": {"answer": "confirmed", "evidence_id": "b" * 32,
                                  "source": "synthetic_orders"}}],
])
def test_replay_rejects_changed_projected_input(setup, changed):
    _, control = setup
    fake = FakeTransport(response())
    accounted(control, fake).propose(MESSAGE)
    with pytest.raises(ValueError, match="request_identity_mismatch"):
        accounted(control, fake).propose(changed)
    assert fake.calls == 1


def test_replay_rejects_changed_system_projection_with_same_human_input(setup):
    _, control = setup
    fake = FakeTransport(response())
    accounted(control, fake).propose(MESSAGE)
    class DifferentPrompt(OpenAICompatibleProposalModel):
        def project(self, messages):
            payload = super().project(messages)
            payload["messages"][0]["content"] += " altered"
            return payload
    changed = AccountedProposalModel(DifferentPrompt(config(), fake), control,
        request_id="request-1", operation_id="op-1", requirement_id=REQ.id,
        subject="synthetic-owner", source="synthetic_orders",
        input_version="input-v1", requirement_version=REQ.version)
    with pytest.raises(ValueError, match="request_identity_mismatch"):
        changed.propose(MESSAGE)
    assert fake.calls == 1


def test_known_unsent_invalid_projection_releases_budget_for_same_request(setup):
    _, control = setup
    fake = FakeTransport(response())
    with pytest.raises(ModelCallError, match="synthetic_projection_required"):
        accounted(control, fake).propose([{"role": "user", "content": {"source": "other"}}])
    assert control.request("request-1") is None
    assert control.usage("operation", "op-1") == (0, 0, 0, 0)
    assert fake.calls == 0
    accounted(control, fake).propose(MESSAGE)
    assert fake.calls == 1 and control.usage("operation", "op-1")[0] == 1


def test_missing_credential_is_unsent_and_can_retry_without_budget_reset(setup, monkeypatch):
    _, control = setup
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    class MustNotOpen:
        def open(self, request, timeout):
            raise AssertionError("network_started_without_credential")
    monkeypatch.setattr("ada.adapters.cloud.build_opener", lambda *handlers: MustNotOpen())
    no_credential = OpenAICompatibleProposalModel(config(), HTTPSJSONTransport())
    model = AccountedProposalModel(no_credential, control, request_id="request-1",
        operation_id="op-1", requirement_id=REQ.id, subject="synthetic-owner",
        source="synthetic_orders", input_version="input-v1", requirement_version=REQ.version)
    with pytest.raises(ModelCallError, match="credential_unavailable"):
        model.propose(MESSAGE)
    assert control.request("request-1")["status"] == "NOT_SENT"
    assert model.calls_used() == 0
    audit = control.db.execute("SELECT detail FROM audit WHERE kind='request_not_sent'").fetchone()
    assert json.loads(audit[0])["projection_sha256"] == projected_sha256()
    fake = FakeTransport(response())
    accounted(control, fake).propose(MESSAGE)
    assert fake.calls == 1 and control.usage("run", control.run_id)[0] == 1


def test_requirement_and_run_limits_are_cumulative(setup):
    store, control = setup
    fake = FakeTransport(response())
    accounted(control, fake).propose(MESSAGE)
    control.set_limit("operation", "op-2", "cfg-v1", Limit(1, 500, 110, 720))
    accounted(control, fake, "request-2", "op-2").propose(MESSAGE)
    control.set_limit("operation", "op-3", "cfg-v1", Limit(1, 500, 110, 720))
    with pytest.raises(ValueError, match="budget_exhausted_requirement"):
        accounted(control, fake, "request-3", "op-3").propose(MESSAGE)
    second = "req-other"
    control.set_limit("requirement", second, "cfg-v1", Limit(1, 500, 110, 720))
    control.set_limit("operation", "op-4", "cfg-v1", Limit(1, 500, 110, 720))
    for kind in ("permission", "approval"):
        control.record_authority(kind + "-other", kind, "synthetic-owner", second,
            "synthetic_orders", "model:propose", "input-v1", REQ.version, "cfg-v1")
    accounted(control, fake, "request-4", "op-4", second).propose(MESSAGE)
    control.set_limit("operation", "op-5", "cfg-v1", Limit(1, 500, 110, 720))
    control.set_limit("requirement", "req-third", "cfg-v1", Limit(1, 500, 110, 720))
    for kind in ("permission", "approval"):
        control.record_authority(kind + "-third", kind, "synthetic-owner", "req-third",
            "synthetic_orders", "model:propose", "input-v1", REQ.version, "cfg-v1")
    with pytest.raises(ValueError, match="budget_exhausted_run"):
        accounted(control, fake, "request-5", "op-5", "req-third").propose(MESSAGE)
    assert fake.calls == 3 and control.usage("run", store.run_id)[0] == 3


def test_config_fingerprint_and_usage_overrun_stop(setup):
    _, control = setup
    from dataclasses import replace
    changed = replace(config(), endpoint="https://example.org/v1/chat/completions")
    with pytest.raises(ValueError, match="config_fingerprint_mismatch"):
        control.check_config(changed)
    fake = FakeTransport(response())
    fake.response["usage"]["prompt_tokens"] = 501
    with pytest.raises(ModelCallError, match="usage_exceeds_reservation"):
        accounted(control, fake).propose(MESSAGE)
    row = control.request("request-1")
    assert row["status"] == "SETTLED" and row["actual_input"] == 501
    assert row["error_class"] == "usage_exceeds_reservation"


def test_tool_call_is_only_a_proposal_and_thinking_is_ignored():
    cfg = config()
    value = {"model": cfg.model_id, "choices": [{"finish_reason": "tool_calls",
        "message": {"tool_calls": [{"type": "function", "function": {
            "name": "submit_action_proposal", "arguments": json.dumps(ACTION)}}],
            "reasoning_content": "private vendor field"}}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 30}}
    fake = FakeTransport(value)
    proposal, usage = OpenAICompatibleProposalModel(cfg, fake).propose(MESSAGE)
    assert json.loads(proposal) == ACTION and usage == {"input_tokens": 40, "output_tokens": 30}
    assert fake.calls == 1


@pytest.mark.parametrize("error,category", [
    (HTTPError(config().endpoint, 403, "forbidden", {}, None), "access_denied"),
    (HTTPError(config().endpoint, 429, "limited", {}, None), "rate_limited"),
    (URLError(TimeoutError("timed out")), "timeout_unknown")])
def test_real_transport_maps_fake_http_failures_without_leaking_secret(monkeypatch, error, category):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-KEY-FOR-TEST-ONLY")
    class FakeOpener:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer FAKE-KEY-FOR-TEST-ONLY"
            raise error
    monkeypatch.setattr("ada.adapters.cloud.build_opener", lambda *handlers: FakeOpener())
    with pytest.raises(ModelCallError, match=category) as caught:
        HTTPSJSONTransport().post(config(), {"model": config().model_id})
    assert "FAKE-KEY" not in str(caught.value)
