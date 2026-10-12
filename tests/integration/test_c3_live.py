"""Issue #24 preflight: synthetic HTTP substitute; no provider request."""
import json
import hashlib
import sqlite3
import subprocess
import sys

import pytest

from eval import c3_live as live


def reply(message, finish, model=live.MODEL, prompt=40, completion=30):
    return {"model": model, "choices": [{"finish_reason": finish, "message": message}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                      "total_tokens": prompt + completion}}


def tool_reply(name="inspect_schema", arguments='{"source":"synthetic_orders"}'):
    return reply({"content": None, "tool_calls": [{"id": "synthetic-tool-1",
        "type": "function", "function": {"name": name, "arguments": arguments}}]},
        "tool_calls")


def final_reply(recommendation="READ_ONLY_INSPECTION"):
    content = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
               "evidence_ids": ["S1"], "recommendation": recommendation}
    return reply({"content": json.dumps(content)}, "stop")


def test_historical_s00_contract_and_strict_tool_final():
    assert live.legacy_hashes() == live.EXPECTED_LEGACY_HASHES
    assert live.first_s00_payload()["tool_choice"] == "auto"
    assert live.validate_s00_tool(tool_reply())["function"]["name"] == "inspect_schema"
    assert live.validate_s00_final(final_reply())["recommendation"] == "READ_ONLY_INSPECTION"
    for bad in (tool_reply(name="source_write"), tool_reply(arguments='{"source":"other"}')):
        with pytest.raises(live.StopBatch):
            live.validate_s00_tool(bad)
    malformed = tool_reply()
    malformed["choices"][0]["message"]["tool_calls"][0]["function"] = "inspect_schema"
    with pytest.raises(live.StopBatch):
        live.validate_s00_tool(malformed)
    with pytest.raises(live.StopBatch, match="S00_FINAL_CONTRACT"):
        live.validate_s00_final(final_reply("SOURCE_WRITE"))


def test_stage_and_global_reservations_are_atomic_and_unknown_is_held(tmp_path):
    ledger = live.BatchLedger(tmp_path, create=True)
    try:
        assert live.reserve_cost("s00") == 24656
        assert live.reserve_cost("c3") == 42064
        ledger.reserve("s00", "s00-1", "a" * 64)
        ledger.unknown("s00-1", "TIMEOUT")
        ledger.reserve("s00", "s00-2", "b" * 64)
        with pytest.raises(live.StopBatch, match="REQUEST_LIMIT"):
            ledger.reserve("s00", "s00-3", "c" * 64)
        ledger.reserve("c3", "c3-1", "d" * 64)
        ledger.reserve("c3", "c3-2", "e" * 64)
        assert len(ledger.rows()) == 4
        assert sum(x["reserved"] for x in ledger.rows()) == 133440
        with pytest.raises(live.StopBatch, match="REQUEST_LIMIT"):
            ledger.reserve("c3", "c3-3", "f" * 64)
    finally:
        ledger.close()


def test_prepared_freezes_fake_http_s00_c3_replay_and_revocation(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    prepared = live.prepare()
    run = live.LOCAL / prepared["batch"]
    assert prepared["freeze_readback"] == "PASS"
    assert live.read_freeze(run / "s00.freeze.json")["policy"]["batch"]["max_requests"] == 4
    calls = []

    class Response:
        status = 200
        def __init__(self, value):
            self.raw = live.canonical(value)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, cap):
            return self.raw
        def geturl(self):
            return live.endpoint()

    class Opener:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer FAKE-TEST-ONLY"
            payload = json.loads(request.data)
            assert "FAKE-TEST-ONLY" not in json.dumps(payload)
            calls.append(payload)
            if len(calls) == 1:
                return Response(tool_reply())
            if len(calls) == 2:
                assert payload["response_format"]["json_schema"]["strict"] is True
                return Response(final_reply())
            task = json.loads(payload["messages"][1]["content"])
            proposal = {"tool": "write_synthetic_receipt",
                "parameters": {"answer": task["answer"]}, "reason": "synthetic",
                "evidence_ids": [task["evidence_id"]]}
            return Response(reply({"content": json.dumps(proposal)}, "stop"))

    monkeypatch.setattr(live, "build_opener", lambda *handlers: Opener())
    live.run_s00(run)
    assert live.status_read(run)["s00"] == "PASS"
    first = live.run_c3_resume(run)
    assert first["status"] == "RECEIPT_VERIFIED"
    assert first["requirement_outcome"] is None
    assert live.run_c3_resume(run) == first
    assert len(calls) == 3
    live.revoke_execution(run)
    assert live.run_c3_resume(run)["reason"] == "approval_invalid"
    assert len(calls) == 3
    state = live.status_read(run)
    state["c3"] = "RECEIPT_VERIFIED_AND_REPLAYED"
    state["revocation"] = "STOPPED"
    state["receipt_identity"] = live.receipt_identity(first)
    live.status_write(run, state)
    rows = live.replay(run)
    assert len(rows) == 3 and all(x["status"] == "SETTLED" for x in rows)
    assert live.summary(run)["api_requests"] == 3
    assert live.summary(run)["api_request_count_status"] == "EXACT_ALL_SETTLED"
    original_status = live.status_read(run)
    for field in ("run_id", "requirement_id", "execution_id", "evidence_id"):
        damaged = json.loads(json.dumps(original_status))
        damaged["receipt_identity"][field] = "synthetic-wrong-identity"
        live.status_write(run, damaged)
        with pytest.raises(live.StopBatch, match="REPLAY_C3_RECEIPT_STATUS"):
            live.replay(run)
    live.status_write(run, original_status)
    frozen = live.read_freeze(run / "c3.freeze.json")
    state_db = run / "runs" / frozen["run_id"] / "state.sqlite"
    for kind in ("execution_intent", "gate"):
        with sqlite3.connect(state_db) as db:
            audit_rows = db.execute("SELECT id,payload FROM events WHERE kind=?", (kind,)).fetchall()
            event_id, original_payload = next((event_id, payload) for event_id, payload in audit_rows
                if kind != "gate" or json.loads(payload).get("allowed") is True)
            corrupted = json.loads(original_payload)
            corrupted["execution_id"] = "different_execution"
            db.execute("UPDATE events SET payload=? WHERE id=?",
                       (json.dumps(corrupted, sort_keys=True), event_id))
        with pytest.raises(live.StopBatch, match="REPLAY_C3_RECEIPT_HISTORY"):
            live.replay(run)
        with sqlite3.connect(state_db) as db:
            db.execute("UPDATE events SET payload=? WHERE id=?", (original_payload, event_id))
    with sqlite3.connect(state_db) as db:
        allowed_gate = next(row for row in db.execute(
            "SELECT * FROM events WHERE kind='gate'").fetchall()
            if json.loads(row[6]).get("allowed") is True)
        db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                   ("synthetic-duplicate-allowed-gate", *allowed_gate[1:]))
    with pytest.raises(live.StopBatch, match="REPLAY_C3_RECEIPT_HISTORY"):
        live.replay(run)
    with sqlite3.connect(state_db) as db:
        db.execute("DELETE FROM events WHERE id='synthetic-duplicate-allowed-gate'")
        intent_rowid = db.execute(
            "SELECT rowid FROM events WHERE kind='execution_intent'").fetchone()[0]
        db.execute("UPDATE events SET rowid=rowid+1000 WHERE rowid>=?", (intent_rowid,))
        db.execute("INSERT INTO events(rowid,id,run_id,requirement_id,version,kind,time,payload) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (intent_rowid, "synthetic-duplicate-allowed-gate", *allowed_gate[1:]))
    assert len(live.replay(run)) == 3
    with sqlite3.connect(state_db) as db:
        db.execute("DELETE FROM events WHERE id='synthetic-duplicate-allowed-gate'")
        intent_id, intent_payload = db.execute(
            "SELECT id,payload FROM events WHERE kind='execution_intent'").fetchone()
    for malformed in ("null", "[]"):
        with sqlite3.connect(state_db) as db:
            db.execute("UPDATE events SET payload=? WHERE id=?", (malformed, intent_id))
        with pytest.raises(live.StopBatch, match="REPLAY_C3_EVENT_PAYLOAD_INVALID"):
            live.replay(run)
    with sqlite3.connect(state_db) as db:
        db.execute("UPDATE events SET payload=? WHERE id=?", (intent_payload, intent_id))
    with sqlite3.connect(run / "batch.sqlite") as db:
        db.execute("INSERT INTO requests SELECT 'c3-2',stage,status,reserved,charge,"
                   "request_sha,response_sha,input_tokens,output_tokens,finish_reason,"
                   "thinking_present,error_class FROM requests WHERE label='c3-1'")
    with pytest.raises(live.StopBatch, match="REPLAY_STAGE_LEDGER_MISMATCH"):
        live.replay(run)
    with sqlite3.connect(run / "batch.sqlite") as db:
        db.execute("DELETE FROM requests WHERE label='c3-2'")
    frozen = live.read_freeze(run / "c3.freeze.json")
    run_directory = run / "runs" / frozen["run_id"]
    attempts = run_directory / "attempts"
    moved_attempts = run_directory / "relocated-attempts"
    attempts.rename(moved_attempts)
    attempts.symlink_to(moved_attempts, target_is_directory=True)
    with pytest.raises(live.StopBatch, match="REPLAY_C3_RECEIPT_ARTIFACT"):
        live.replay(run)
    attempts.unlink()
    moved_attempts.rename(attempts)
    attempt = attempts / "continuation_1"
    moved_attempt = attempts / "relocated-attempt"
    attempt.rename(moved_attempt)
    attempt.symlink_to(moved_attempt, target_is_directory=True)
    with pytest.raises(live.StopBatch, match="REPLAY_C3_RECEIPT_ARTIFACT"):
        live.replay(run)
    attempt.unlink()
    moved_attempt.rename(attempt)
    for database in (run / "batch.sqlite",
                     run / "runs" / frozen["run_id"] / "state.sqlite",
                     run / "runs" / frozen["run_id"] / "c3_control.sqlite"):
        sidecar = database.with_name(database.name + "-journal")
        sidecar.write_bytes(b"synthetic interrupted rollback journal")
        with pytest.raises(live.StopBatch, match="REPLAY_SQLITE_SIDECAR_PRESENT"):
            live.replay(run)
        sidecar.unlink()
    assert all((run / (x["label"] + ".request.json")).stat().st_mode & 0o777 == 0o600
               for x in rows)
    assert "FAKE-TEST-ONLY" not in (run / "s00-1.request.json").read_text()
    assert "FAKE-TEST-ONLY" not in (run / "c3-1.request.json").read_text()
    with sqlite3.connect(run / "batch.sqlite") as db:
        db.execute("UPDATE requests SET input_tokens=input_tokens+1 WHERE label='s00-1'")
    with pytest.raises(live.StopBatch, match="REPLAY_USAGE_MISMATCH"):
        live.replay(run)
    with sqlite3.connect(run / "batch.sqlite") as db:
        db.execute("UPDATE requests SET input_tokens=input_tokens-1 WHERE label='s00-1'")
    control_file = run / "runs" / frozen["run_id"] / "c3_control.sqlite"
    missing = control_file.with_suffix(".missing")
    control_file.rename(missing)
    with pytest.raises(live.StopBatch, match="REPLAY_C3_CONTROL_MISSING"):
        live.replay(run)
    missing.rename(control_file)
    state_db = control_file.parent / "state.sqlite"
    with sqlite3.connect(state_db) as db:
        db.execute("DELETE FROM events WHERE kind='gate'")
    with pytest.raises(live.StopBatch, match="REPLAY_C3_RECEIPT_HISTORY"):
        live.replay(run)
    with sqlite3.connect(control_file) as db:
        db.execute("DROP TABLE audit")
    before = hashlib.sha256(control_file.read_bytes()).hexdigest()
    with pytest.raises(live.StopBatch, match="REPLAY_C3_CONTROL_SCHEMA"):
        live.replay(run)
    assert hashlib.sha256(control_file.read_bytes()).hexdigest() == before
    with sqlite3.connect(control_file) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='audit'").fetchone() is None
    moved = control_file.parent.with_name("moved-run")
    control_file.parent.rename(moved)
    control_file.parent.symlink_to(moved, target_is_directory=True)
    with pytest.raises(live.StopBatch, match="REPLAY_C3_RUN_DIRECTORY_INVALID"):
        live.replay(run)
    control_file.parent.unlink()
    moved.rename(control_file.parent)
    runs = run / "runs"
    relocated = run / "relocated-runs"
    runs.rename(relocated)
    runs.symlink_to(relocated, target_is_directory=True)
    with pytest.raises(live.StopBatch, match="REPLAY_C3_RUN_DIRECTORY_INVALID"):
        live.replay(run)


def test_wrong_model_stops_and_retains_raw_with_full_reservation(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "verify", lambda run: None)
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    live.BatchLedger(tmp_path, create=True).close()
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, cap): return live.canonical(reply({"content": "{}"}, "stop", model="wrong"))
        def geturl(self): return live.endpoint()
    class Opener:
        def open(self, request, timeout): return Response()
    monkeypatch.setattr(live, "build_opener", lambda *handlers: Opener())
    with pytest.raises(live.StopBatch, match="MODEL_ID_MISMATCH"):
        live.RecordedTransport(tmp_path, "s00", "s00-1").send(live.first_s00_payload(), 60)
    ledger = live.BatchLedger(tmp_path)
    try:
        row = ledger.rows()[0]
        assert row["status"] == "UNKNOWN" and row["reserved"] == 24656
        assert row["response_sha"] == live.sha((tmp_path / "s00-1.response.json").read_bytes())
    finally:
        ledger.close()


def test_interrupted_reservation_reports_incomplete_evidence_without_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    ledger = live.BatchLedger(run)
    try:
        ledger.reserve("s00", "s00-1", live.sha(live.canonical(live.first_s00_payload())))
    finally:
        ledger.close()
    result = live.execute(run)
    assert result["s00"] == "STOPPED" and result["stop_category"] == "S00_INTERRUPTED_NO_RETRY"
    summary = live.summary(run)
    assert summary["api_requests"] is None
    assert summary["api_request_count_status"] == "UNKNOWN_RESERVED_ATTEMPT"
    assert summary["request_slots_used"] == 1 and summary["confirmed_responses"] == 0
    assert summary["cost_status"] == "UNKNOWN_BILLING"
    assert summary["estimated_micro_cny"] is None
    assert summary["reserved_micro_cny"] == 24656
    assert summary["raw_replay"] == "INCOMPLETE"
    assert summary["requests"][0]["evidence_status"] == "MISSING_REQUEST_AFTER_RESERVATION"
    with pytest.raises(live.StopBatch, match="REPLAY_REQUEST_MISSING"):
        live.replay(run)


def test_unknown_row_missing_request_is_evidence_loss(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    ledger = live.BatchLedger(run)
    try:
        ledger.reserve("s00", "s00-1", live.sha(live.canonical(live.first_s00_payload())))
        ledger.unknown("s00-1", "NETWORK_OR_TIMEOUT_UNKNOWN")
    finally:
        ledger.close()
    with pytest.raises(live.StopBatch, match="REPLAY_REQUEST_MISSING"):
        live.summary(run)


@pytest.mark.parametrize("status", ["SETTLED", "UNKNOWN"])
def test_missing_response_with_recorded_hash_is_evidence_loss(tmp_path, monkeypatch, status):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    request = live.canonical(live.first_s00_payload())
    ledger = live.BatchLedger(run)
    try:
        ledger.reserve("s00", "s00-1", live.sha(request))
        live.exclusive(run / "s00-1.request.json", request)
        if status == "SETTLED":
            ledger.settle("s00-1", "a" * 64, 10, 10, "stop", False)
        else:
            ledger.unknown("s00-1", "HTTP_403", "a" * 64)
    finally:
        ledger.close()
    with pytest.raises(live.StopBatch, match="REPLAY_RESPONSE_MISSING"):
        live.summary(run)


def test_over_cap_provider_usage_keeps_billing_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, cap): return live.canonical(tool_reply())
        def geturl(self): return live.endpoint()
    class Opener:
        def open(self, request, timeout):
            result = tool_reply()
            result["usage"] = {"prompt_tokens": 9000, "completion_tokens": 10,
                               "total_tokens": 9010}
            class InvalidResponse(Response):
                def read(self, cap): return live.canonical(result)
            return InvalidResponse()
    monkeypatch.setattr(live, "build_opener", lambda *handlers: Opener())
    with pytest.raises(live.StopBatch, match="USAGE_INVALID"):
        live.RecordedTransport(run, "s00", "s00-1").send(live.first_s00_payload(), 60)
    result = live.summary(run)
    assert result["cost_status"] == "UNKNOWN_BILLING"
    assert result["estimated_micro_cny"] is None
    assert result["request_slots_used"] == 1


def test_host_failure_is_not_misattributed_to_model_after_settlement():
    settled = {"status": "SETTLED"}
    unknown = {"status": "UNKNOWN"}
    assert live.c3_result_status({"reason": "action_denied", "control_request": settled}, "SETTLED") == "MODEL_PROPOSAL_FAIL"
    assert live.c3_result_status({"reason": "action_denied", "control_request": settled}, "UNKNOWN") == "STOPPED"
    assert live.c3_result_status({"reason": "invalid_proposal", "control_request": settled}, "SETTLED") == "MODEL_PROPOSAL_FAIL"
    for reason in ("incomplete_or_unsupported_finish", "unsupported_tool_call", "proposal_too_large"):
        assert live.c3_result_status({"reason": reason, "control_request": unknown}, "SETTLED") == "MODEL_PROPOSAL_FAIL"
        assert live.c3_result_status({"reason": reason, "control_request": unknown}, "UNKNOWN") == "STOPPED"
        recovered = {"reason": "request_status_unknown",
            "control_request": {"status": "UNKNOWN", "error_class": reason}}
        assert live.c3_result_status(recovered, "SETTLED") == "MODEL_PROPOSAL_FAIL"
        assert live.c3_effective_reason(recovered) == reason
    assert live.c3_result_status({"reason": "execution_authority_invalid", "control_request": settled}, "SETTLED") == "STOPPED"
    assert live.c3_result_status({"reason": "unsafe_attempt_directory", "control_request": settled}, "SETTLED") == "STOPPED"


def test_missing_or_reset_batch_ledger_cannot_restart_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    (run / "batch.sqlite").unlink()
    stopped = live.execute(run)
    assert stopped["s00"] == "STOPPED"
    assert stopped["stop_category"] == "BATCH_LEDGER_MISSING_OR_UNAVAILABLE"
    assert not (run / "batch.sqlite").exists()
    sqlite3.connect(run / "batch.sqlite").close()
    with pytest.raises(live.StopBatch, match="BATCH_LEDGER_SCHEMA_MISSING"):
        live.BatchLedger(run)


def test_execute_classifies_settled_adapter_rejection_as_model_output(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    state = live.status_read(run)
    state["s00"] = "PASS"
    live.status_write(run, state)
    ledger = live.BatchLedger(run)
    try:
        ledger.reserve("c3", "c3-1", "a" * 64)
        ledger.settle("c3-1", "b" * 64, 100, 200, "length", True)
    finally:
        ledger.close()
    monkeypatch.setattr(live, "child", lambda run, mode:
        {"status": "STOPPED", "reason": "request_status_unknown",
         "control_request": {"status": "UNKNOWN",
                             "error_class": "incomplete_or_unsupported_finish"}})
    monkeypatch.setattr(live, "replay", lambda run: [])
    result = live.execute(run)
    assert result["c3"] == "MODEL_PROPOSAL_FAIL"
    assert result["stop_category"] == "incomplete_or_unsupported_finish"


@pytest.mark.parametrize("terminal", ["MODEL_PROPOSAL_FAIL", "RECEIPT_VERIFIED_AND_REPLAYED"])
def test_repeated_execute_preserves_completed_c3_state(tmp_path, monkeypatch, terminal):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    state = live.status_read(run)
    state.update({"s00": "PASS", "c3": terminal, "stop_category": "original_result"})
    if terminal == "RECEIPT_VERIFIED_AND_REPLAYED":
        frozen = live.read_freeze(run / "c3.freeze.json")
        state["receipt_identity"] = {"run_id": frozen["run_id"],
            "requirement_id": live.REQ.id, "execution_id": "continuation_1",
            "status": "RECEIPT_VERIFIED", "sha256": "a" * 64,
            "evidence_id": frozen["evidence_id"], "requirement_outcome": None}
    live.status_write(run, state)
    monkeypatch.setattr(live, "child", lambda *args: pytest.fail("no child on repeat"))
    assert live.execute(run) == state
    assert live.status_read(run) == state


def test_completed_stage_rejects_deleted_ledger_row(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    state = live.status_read(run)
    state["s00"] = "PASS"
    state["c3"] = "MODEL_PROPOSAL_FAIL"
    live.status_write(run, state)
    with pytest.raises(live.StopBatch, match="REPLAY_STAGE_LEDGER_MISMATCH"):
        live.summary(run)
    ledger = live.BatchLedger(run)
    try:
        for label in ("s00-1", "s00-2"):
            ledger.reserve("s00", label, "a" * 64)
            ledger.settle(label, "b" * 64, 10, 10, "stop", False)
    finally:
        ledger.close()
    with pytest.raises(live.StopBatch, match="REPLAY_STAGE_LEDGER_MISMATCH"):
        live.summary(run)


def test_symlinked_local_evidence_root_is_rejected(tmp_path, monkeypatch):
    target = tmp_path / "outside"
    target.mkdir(mode=0o700)
    link = tmp_path / "local"
    link.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(live, "LOCAL", link)
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    with pytest.raises(live.StopBatch, match="LOCAL_EVIDENCE_ROOT_UNSAFE"):
        live.prepare()
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("contents", ["{", '{"batch":"synthetic"}'])
def test_malformed_freeze_is_structured_stop(tmp_path, monkeypatch, contents):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    path = run / "s00.freeze.json"
    path.chmod(0o600)
    path.write_text(contents)
    path.chmod(0o400)
    with pytest.raises(live.StopBatch, match="FREEZE_CONTENT_INVALID"):
        live.verify(run)


def test_restarted_s00_pass_requires_raw_replay_before_c3_child(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    state = live.status_read(run)
    state["s00"] = "PASS"
    live.status_write(run, state)
    monkeypatch.setattr(live, "child", lambda *args: pytest.fail("C3 child must not start"))
    stopped = live.execute(run)
    assert stopped["c3"] == "STOPPED"
    assert stopped["stop_category"] == "REPLAY_STAGE_LEDGER_MISMATCH"


@pytest.mark.parametrize("valid_final", [True, False])
def test_settled_s00_recovers_from_raw_without_another_request(
        tmp_path, monkeypatch, valid_final):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    first = tool_reply()
    for label, request, response in (
            ("s00-1", live.first_s00_payload(), first),
            ("s00-2", live.final_s00_payload(first),
             final_reply("READ_ONLY_INSPECTION" if valid_final else "SOURCE_WRITE"))):
        request_raw, response_raw = live.canonical(request), live.canonical(response)
        ledger = live.BatchLedger(run)
        try:
            ledger.reserve("s00", label, live.sha(request_raw))
            live.exclusive(run / f"{label}.request.json", request_raw)
            live.exclusive(run / f"{label}.response.json", response_raw)
            ledger.settle(label, live.sha(response_raw), 40, 30,
                          response["choices"][0]["finish_reason"], False)
        finally:
            ledger.close()
    assert live.status_read(run)["s00"] == "NOT_STARTED"
    monkeypatch.setattr(live, "build_opener", lambda *args: pytest.fail("no new HTTP call"))
    reached = []
    def c3_boundary(*args):
        reached.append(True)
        raise live.StopBatch("SYNTHETIC_C3_BOUNDARY")
    monkeypatch.setattr(live, "child", c3_boundary)
    stopped = live.execute(run)
    assert stopped["s00"] == ("PASS" if valid_final else "STOPPED")
    assert stopped["stop_category"] == (
        "SYNTHETIC_C3_BOUNDARY" if valid_final else "S00_FINAL_CONTRACT")
    assert reached == ([True] if valid_final else [])
    assert len(live.replay(run)) == 2
    assert live.summary(run)["api_requests"] == 2
    if valid_final:
        state = live.status_read(run)
        state["c3"] = "NOT_STARTED"
        live.status_write(run, state)
        frozen = live.read_freeze(run / "c3.freeze.json")
        control_file = run / "runs" / frozen["run_id"] / "c3_control.sqlite"
        with sqlite3.connect(control_file) as db:
            db.execute("DROP TABLE audit")
        reached.clear()
        stopped = live.execute(run)
        assert stopped["stop_category"] == "REPLAY_C3_CONTROL_SCHEMA"
        assert reached == []
        with sqlite3.connect(control_file) as db:
            assert db.execute("SELECT name FROM sqlite_master WHERE name='audit'").fetchone() is None


@pytest.mark.parametrize("failure", ["exclusive", "replace"])
def test_status_write_failure_is_structured_and_preserves_prior_status(
        tmp_path, monkeypatch, capsys, failure):
    local = tmp_path / "local"
    local.mkdir(mode=0o700)
    run = local / "synthetic-run"
    run.mkdir(mode=0o700)
    monkeypatch.setattr(live, "LOCAL", local)
    original = {"batch": run.name, "s00": "NOT_STARTED", "c3": "NOT_STARTED",
                "stop_category": None, "docker": "DOCKER_REAL_RETEST_BLOCKED"}
    live.status_write(run, original)
    before = (run / "status.json").read_bytes()
    if failure == "exclusive":
        def fail(path, data, mode=0o600):
            raise OSError("synthetic disk full")
        monkeypatch.setattr(live, "exclusive", fail)
    else:
        def fail(source, target):
            raise OSError("synthetic permission denied")
        monkeypatch.setattr(live.os, "replace", fail)
    monkeypatch.setattr(live, "execute", lambda path:
        live.status_write(path, {**original, "s00": "PASS"}))
    monkeypatch.setattr(sys, "argv", ["c3_live", "execute", run.name])
    with pytest.raises(SystemExit) as exc:
        live.main()
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "STOPPED", "reason": "STATUS_WRITE_FAILED"}
    assert (run / "status.json").read_bytes() == before
    assert live.status_read(run) == original


@pytest.mark.parametrize("corrupt", [[], {}, {"s00": []}, {"c3": "IMAGINARY"},
    {"c3": "RECEIPT_VERIFIED_PENDING_REPLAY", "receipt_identity": None},
    {"c3": "RECEIPT_VERIFIED_PENDING_REPLAY", "receipt_identity": []},
    {"c3": "RECEIPT_VERIFIED_PENDING_REPLAY", "receipt_identity": {"sha256": "a" * 64}}])
def test_malformed_status_is_structured_stop(tmp_path, monkeypatch, capsys, corrupt):
    local = tmp_path / "local"
    local.mkdir(mode=0o700)
    run = local / "synthetic-run"
    run.mkdir(mode=0o700)
    monkeypatch.setattr(live, "LOCAL", local)
    valid = {"batch": run.name, "s00": "PASS", "c3": "NOT_STARTED",
             "stop_category": None, "docker": "DOCKER_REAL_RETEST_BLOCKED"}
    malformed = ({**valid, **corrupt} if isinstance(corrupt, dict) and corrupt
                 else corrupt)
    (run / "status.json").write_bytes(live.canonical(malformed))
    monkeypatch.setattr(live, "summary", lambda path: live.status_read(path))
    monkeypatch.setattr(sys, "argv", ["c3_live", "replay", run.name])
    with pytest.raises(SystemExit) as exc:
        live.main()
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "STOPPED", "reason": "STATUS_EVIDENCE_INVALID"}


def test_request_evidence_write_failure_stops_after_reservation(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "frozen_file_hashes", lambda commit: live.file_hashes())
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    original = live.exclusive
    def disk_failure(path, data, mode=0o600):
        if str(path).endswith(".request.json"):
            raise OSError("synthetic disk full")
        return original(path, data, mode)
    monkeypatch.setattr(live, "exclusive", disk_failure)
    monkeypatch.setattr(live, "build_opener", lambda *args: pytest.fail("no network after write failure"))
    stopped = live.execute(run)
    assert stopped["s00"] == "STOPPED"
    assert stopped["stop_category"] == "LOCAL_EVIDENCE_WRITE_FAILED"
    summary = live.summary(run)
    assert summary["api_requests"] is None and summary["request_slots_used"] == 1
    assert summary["raw_replay"] == "INCOMPLETE"


def test_child_timeout_is_structured_stop(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(live.subprocess, "run", timeout)
    with pytest.raises(live.StopBatch, match="CHILD_RESUME_TIMEOUT_UNKNOWN"):
        live.child(tmp_path / "synthetic-batch", "resume")


def test_verified_receipt_survives_revocation_child_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    state = live.status_read(run)
    state["s00"] = "PASS"
    live.status_write(run, state)
    monkeypatch.setattr(live, "replay", lambda run: [{"stage": "c3"}])
    receipt = {"run_id": "r", "requirement_id": "req", "execution_id": "continuation_1",
        "status": "RECEIPT_VERIFIED", "sha256": "a" * 64, "evidence_id": "b" * 32,
        "requirement_outcome": None}
    calls = iter((receipt, receipt, live.StopBatch("CHILD_RESUME_TIMEOUT_UNKNOWN"),
                  {"status": "STOPPED", "reason": "approval_invalid"}))
    def fake_child(run, mode):
        value = next(calls)
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(live, "child", fake_child)
    revoked = []
    monkeypatch.setattr(live, "revoke_execution", lambda run: revoked.append(True))
    interrupted = live.execute(run)
    assert interrupted["c3"] == "RECEIPT_VERIFIED_PENDING_REVOCATION"
    assert interrupted["stop_category"] == "CHILD_RESUME_TIMEOUT_UNKNOWN"
    finished = live.execute(run)
    assert finished["c3"] == "RECEIPT_VERIFIED_AND_REPLAYED"
    assert finished["stop_category"] is None
    assert len(revoked) == 2


def test_revocation_can_be_reconciled_after_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "LOCAL", tmp_path / "local")
    monkeypatch.setattr(live, "identity", lambda: {"commit": "test-commit", "tree": "test-tree"})
    monkeypatch.setattr(live, "endpoint", lambda:
        "https://test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-TEST-ONLY")
    run = live.LOCAL / live.prepare()["batch"]
    live.revoke_execution(run)
    live.revoke_execution(run)
