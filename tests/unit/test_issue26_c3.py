"""No paid requests: future C3 contract and one-call preparation."""
import json
import sqlite3

import pytest

from eval import issue26_c3 as c3
from ada.state.control import ControlStore, Reservation


ENDPOINT = "https://dashscope.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"


def setup_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(c3, "LOCAL", tmp_path / ".local" / "issue26_c3")
    monkeypatch.setattr(c3, "endpoint", lambda: ENDPOINT)
    monkeypatch.setattr(c3, "code_identity", lambda: {"commit": "test", "tree": "test", "files": {}})
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    result = c3.prepare()
    return c3.LOCAL / result["batch"], result


def test_contract_discloses_exact_parameter_mapping():
    payload = c3.projection(c3.config(ENDPOINT), "a" * 32)
    system = payload["messages"][0]["content"]
    assert "parameters must contain exactly one field: answer" in system
    assert "source is context only" in system
    assert "top-level evidence_ids array" in system
    assert "do not put evidence_id in parameters" in system
    assert json.loads(payload["messages"][1]["content"]) == {
        "answer": "confirmed", "evidence_id": "a" * 32, "source": "synthetic_orders"}
    assert payload["model"] == c3.MODEL and payload["max_completion_tokens"] == 4096


def test_offline_prepare_freezes_exact_projection_without_key(tmp_path, monkeypatch):
    run, result = setup_batch(tmp_path, monkeypatch)
    frozen = c3.verify(run)
    assert result["api_requests"] == 0
    assert result["authorization"] == "PENDING_GITHUB_ISSUE26_COMMENT"
    assert frozen["request_sha256"] == c3.digest(c3.canonical(frozen["request"]))
    assert frozen["policy"]["max_requests"] == 1
    assert frozen["policy"]["budget_micro_cny"] == 50000
    assert frozen["policy"]["reserved_micro_cny"] == 42064
    assert run.stat().st_mode & 0o777 == 0o700
    assert (run / "freeze.json").stat().st_mode & 0o777 == 0o400
    assert not (run / "c3-1.request.json").exists()
    assert "DASHSCOPE_API_KEY" not in (run / "freeze.json").read_text()
    assert c3.replay(run.name)["request_status"] == "NOT_STARTED"
    with pytest.raises(c3.Stop, match="FREEZE_HASH_MISMATCH"):
        (run / "freeze.json").chmod(0o600)
        frozen["request"]["messages"][0]["content"] = "altered"
        (run / "freeze.json").write_bytes(c3.canonical(frozen))
        (run / "freeze.json").chmod(0o400)
        c3.verify(run)


def test_execute_without_verified_owner_authorization_never_reserves(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    monkeypatch.setattr(c3, "authorization", lambda *_: (_ for _ in ()).throw(
        c3.Stop("PAID_AUTHORIZATION_UNVERIFIED")))
    with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_UNVERIFIED"):
        c3.execute(run.name, "123")
    assert not (run / "authorization.json").exists()
    assert not (run / "c3-1.request.json").exists()


def test_readonly_replay_does_not_create_missing_control_database(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    control = run / "runs" / c3.freeze_read(run)["run_id"] / "c3_control.sqlite"
    control.unlink()
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_EVIDENCE_INVALID"):
        c3.replay(run.name)
    assert not control.exists()


@pytest.mark.parametrize("name", ["c3_control.sqlite-wal", "state.sqlite-journal"])
def test_replay_rejects_dangling_sqlite_sidecars(tmp_path, monkeypatch, name):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    (run / "runs" / frozen["run_id"] / name).symlink_to(tmp_path / "missing-sidecar")
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_EVIDENCE_INVALID"):
        c3.replay(run.name)


@pytest.mark.parametrize("prior_work", ["model_call_started", "model_usage",
    "resume.lock", "dangling_lock", "dangling_attempts", "dangling_request",
    "dangling_response"])
def test_missing_request_row_cannot_hide_prior_work(tmp_path, monkeypatch, prior_work):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    directory = run / "runs" / frozen["run_id"]
    if prior_work == "resume.lock":
        (directory / prior_work).touch()
    elif prior_work.startswith("dangling_"):
        name = {"dangling_lock": directory / "resume.lock",
                "dangling_attempts": directory / "attempts",
                "dangling_request": run / "c3-1.request.json",
                "dangling_response": run / "c3-1.response.json"}[prior_work]
        name.symlink_to(tmp_path / "missing-target")
    else:
        store = c3.RecoveryStore.open(run / "runs", frozen["run_id"])
        try:
            store.append(c3.REQ, prior_work, {"call": 1})
        finally:
            store.close()
    control = directory / "c3_control.sqlite"
    state = directory / "state.sqlite"
    before = (control.read_bytes(), state.read_bytes())
    monkeypatch.setattr(c3, "authorization", lambda *_: pytest.fail(
        "prior work evidence must stop before authorization"))
    with pytest.raises(c3.Stop, match="REPLAY_PRIOR_WORK_EVIDENCE"):
        c3.execute(run.name, "123")
    assert (control.read_bytes(), state.read_bytes()) == before
    assert not (run / "c3-1.request.json").exists()


def test_orphaned_response_digest_cannot_hide_prior_call(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    control = run / "runs" / c3.freeze_read(run)["run_id"] / "c3_control.sqlite"
    with sqlite3.connect(control) as db:
        db.execute("INSERT INTO response_evidence VALUES (?,?)", ("damaged-request-id", "a" * 64))
    before = control.read_bytes()
    monkeypatch.setattr(c3, "authorization", lambda *_: pytest.fail(
        "orphaned response must stop before authorization"))
    with pytest.raises(c3.Stop, match="REPLAY_RESPONSE_EVIDENCE_IDENTITY"):
        c3.execute(run.name, "123")
    assert control.read_bytes() == before


@pytest.mark.parametrize("link_component", ["runs", "run_id"])
def test_replay_rejects_symlinked_run_ancestor_before_authorization(tmp_path, monkeypatch,
                                                                     link_component):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    path = (run / "runs" if link_component == "runs" else
            run / "runs" / frozen["run_id"])
    relocated = tmp_path / ("relocated_" + link_component)
    path.rename(relocated)
    path.symlink_to(relocated, target_is_directory=True)
    monkeypatch.setattr(c3, "authorization", lambda *_: pytest.fail(
        "symlinked run tree must stop before authorization"))
    with pytest.raises(c3.Stop, match="REPLAY_RUN_DIRECTORY_INVALID"):
        c3.execute(run.name, "123")
    assert not (run / "c3-1.request.json").exists()


def test_replay_rejects_missing_manifest_or_changed_input_without_repair(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    state = run / "runs" / frozen["run_id"] / "state.sqlite"
    with sqlite3.connect(state) as db:
        db.execute("DELETE FROM events WHERE kind='manifest'")
    before = state.read_bytes()
    with pytest.raises(c3.Stop, match="REPLAY_RUN_HISTORY_INVALID"):
        c3.replay(run.name)
    assert state.read_bytes() == before

    (tmp_path / "second").mkdir()
    other, _ = setup_batch(tmp_path / "second", monkeypatch)
    other_frozen = c3.freeze_read(other)
    evidence = other / "runs" / other_frozen["run_id"] / (
        other_frozen["evidence_id"] + ".json")
    evidence.write_text('{"synthetic_orders": []}')
    with pytest.raises(c3.Stop, match="REPLAY_RUN_HISTORY_INVALID"):
        c3.replay(other.name)


def test_execute_and_replay_refuse_missing_control_table_without_repair(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    control = run / "runs" / c3.freeze_read(run)["run_id"] / "c3_control.sqlite"
    with sqlite3.connect(control) as db:
        db.execute("DROP TABLE authority")
    before = control.read_bytes()
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_EVIDENCE_INVALID"):
        c3.execute(run.name, "123")
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_EVIDENCE_INVALID"):
        c3.replay(run.name)
    assert control.read_bytes() == before


@pytest.mark.parametrize("damage", ["configuration", "limits", "authority", "audit"])
def test_damaged_preflight_ledger_stops_before_authorization_or_http(tmp_path, monkeypatch,
                                                                      damage):
    run, _ = setup_batch(tmp_path, monkeypatch)
    control = run / "runs" / c3.freeze_read(run)["run_id"] / "c3_control.sqlite"
    command = {"configuration": "DELETE FROM configuration",
               "limits": "DELETE FROM limits WHERE scope='run'",
               "authority": "DELETE FROM authority WHERE record_id='permission-model-c3'",
               "audit": "DELETE FROM audit WHERE kind='authority_granted'"}[damage]
    with sqlite3.connect(control) as db:
        db.execute(command)
    before = control.read_bytes()
    monkeypatch.setattr(c3, "authorization", lambda *_: pytest.fail(
        "authorization must not run after corrupt control evidence"))
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_LEDGER_INVALID"):
        c3.execute(run.name, "123")
    assert control.read_bytes() == before
    assert not (run / "c3-1.request.json").exists()


@pytest.mark.parametrize("status", ["PENDING", "UNKNOWN", "NOT_SENT"])
def test_incomplete_request_never_reaches_a_second_transport(tmp_path, monkeypatch, status):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    directory = run / "runs" / frozen["run_id"]
    control = ControlStore(directory, frozen["run_id"])
    try:
        control.reserve("continuation_1", c3.REQ.id, "continuation_1",
            "openai_compatible", c3.MODEL, c3.config(ENDPOINT).version,
            "synthetic-owner", "synthetic_orders", "model:propose", "input-v1",
            c3.REQ.version, frozen["request_sha256"], Reservation(4608, 4106, 42064))
        if status == "UNKNOWN":
            control.unknown("continuation_1", "network_unknown")
        elif status == "NOT_SENT":
            control.release_unsent("continuation_1", "credential_unavailable")
    finally:
        control.close()
    assert c3.replay(run.name)["request_status"] == status
    monkeypatch.setattr(c3, "authorization", lambda *_: pytest.fail(
        "authorization must not run for an incomplete request"))
    with pytest.raises(c3.Stop, match="REQUEST_INCOMPLETE_NO_RETRY"):
        c3.execute(run.name, "123")
    assert not (run / "c3-1.request.json").exists()


def test_recorded_transport_persists_original_response_digest(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "FAKE-SENTINEL-ONLY")
    response = {"model": c3.MODEL, "choices": [{"finish_reason": "stop",
        "message": {"content": "{}", "reasoning_content": "synthetic thinking"}}],
        "usage": {"prompt_tokens": 105, "completion_tokens": 100,
                  "total_tokens": 205}}
    raw = c3.canonical(response)

    class HTTPReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return raw

    class Opener:
        def open(self, request, timeout):
            assert request.full_url == ENDPOINT and timeout == 30
            return HTTPReply()

    monkeypatch.setattr(c3, "build_opener", lambda *handlers: Opener())
    assert c3.RecordedTransport(run, frozen).post(c3.config(ENDPOINT),
        frozen["request"]) == response
    assert (run / "c3-1.response.json").read_bytes() == raw
    assert b"FAKE-SENTINEL-ONLY" not in (run / "c3-1.request.json").read_bytes()
    control = run / "runs" / frozen["run_id"] / "c3_control.sqlite"
    with sqlite3.connect(control) as db:
        assert db.execute("SELECT response_sha256 FROM response_evidence").fetchone() == (
            c3.digest(raw),)


@pytest.mark.parametrize("crash_after", ["model_usage", "gate", "human_answer"])
def test_aborted_pre_intent_prefix_replays_settled_request_without_http(tmp_path, monkeypatch,
                                                                         crash_after):
    run, _ = setup_batch(tmp_path, monkeypatch)
    monkeypatch.setattr(c3, "authorization", lambda *_: {"comment_id": 123,
        "comment_sha256": "a" * 64})
    calls = []

    class FakeTransport:
        def __init__(self, run, frozen):
            self.run, self.frozen = run, frozen

        def post(self, cfg, payload):
            calls.append(payload)
            item = json.loads(payload["messages"][1]["content"])
            action = {"tool": "write_synthetic_receipt",
                "parameters": {"answer": item["answer"]}, "reason": "synthetic",
                "evidence_ids": [item["evidence_id"]]}
            response = {"model": cfg.model_id, "choices": [{"finish_reason": "stop",
                "message": {"content": json.dumps(action)}}],
                "usage": {"prompt_tokens": 105, "completion_tokens": 100,
                          "total_tokens": 205}}
            c3.save_once(self.run / "c3-1.request.json", c3.canonical(payload))
            raw = c3.canonical(response)
            c3.save_once(self.run / "c3-1.response.json", raw)
            path = self.run / "runs" / self.frozen["run_id"] / "c3_control.sqlite"
            with sqlite3.connect(path) as db:
                db.execute("INSERT INTO response_evidence VALUES (?,?)",
                           ("continuation_1", c3.digest(raw)))
            return response

    monkeypatch.setattr(c3, "RecordedTransport", FakeTransport)
    original_append = c3.RecoveryStore.append
    tripped = []

    def crash_after_append(self, requirement, kind, payload):
        event_id = original_append(self, requirement, kind, payload)
        if kind == crash_after and not tripped:
            tripped.append(kind)
            raise RuntimeError("synthetic_process_interruption")
        return event_id

    monkeypatch.setattr(c3.RecoveryStore, "append", crash_after_append)
    with pytest.raises(RuntimeError, match="synthetic_process_interruption"):
        c3.execute(run.name, "123")
    monkeypatch.setattr(c3.RecoveryStore, "append", original_append)
    assert c3.execute(run.name, "123")["result"]["status"] == "RECEIPT_VERIFIED"
    assert len(calls) == 1
    assert c3.replay(run.name)["synthetic_artifact_verified"] is True


def test_legal_proposal_verifies_synthetic_artifact_and_replays_without_http(tmp_path, monkeypatch):
    run, _ = setup_batch(tmp_path, monkeypatch)
    frozen = c3.freeze_read(run)
    comment = {"id": 123,
        "issue_url": "https://api.github.com/repos/yuhong-zhang202/ADA/issues/26",
        "user": {"login": "yuhong-zhang202"},
        "body": c3.authorization_line(frozen),
        "created_at": "2026-10-12T20:00:00Z",
        "updated_at": "2026-10-12T20:00:00Z"}
    c3.save_once(run / "authorization_comment.json", c3.canonical(comment))
    calls = []

    class FakeTransport:
        def __init__(self, run, frozen):
            self.run, self.frozen = run, frozen

        def post(self, cfg, payload):
            calls.append(payload)
            item = json.loads(payload["messages"][1]["content"])
            action = {"tool": "write_synthetic_receipt",
                "parameters": {"answer": item["answer"]},
                "reason": "synthetic", "evidence_ids": [item["evidence_id"]]}
            response = {"model": cfg.model_id, "choices": [{"finish_reason": "stop",
                "message": {"content": json.dumps(action)}}],
                "usage": {"prompt_tokens": 105, "completion_tokens": 100,
                          "total_tokens": 205}}
            c3.save_once(self.run / "c3-1.request.json", c3.canonical(payload))
            raw_response = c3.canonical(response)
            c3.save_once(self.run / "c3-1.response.json", raw_response)
            control_path = self.run / "runs" / self.frozen["run_id"] / "c3_control.sqlite"
            with sqlite3.connect(control_path) as db:
                db.execute("INSERT INTO response_evidence VALUES (?,?)",
                           ("continuation_1", c3.digest(raw_response)))
            return response

    monkeypatch.setattr(c3, "RecordedTransport", FakeTransport)
    first = c3.execute(run.name, "123", connector_receipt=True)
    second = c3.execute(run.name, "123", connector_receipt=True)
    assert first["result"]["status"] == second["result"]["status"] == "RECEIPT_VERIFIED"
    assert first["request_status"] == "SETTLED"
    assert first["requirement_acceptance"] == "NOT_PERFORMED"
    assert len(calls) == 1
    replay = c3.replay(run.name)
    assert replay["api_requests"] == 1 and replay["proposal_legal"] is True
    assert replay["program_gate"] is True
    assert replay["synthetic_artifact_verified"] is True
    assert replay["requirement_acceptance"] is False
    state_path = run / "runs" / c3.freeze_read(run)["run_id"] / "state.sqlite"
    for kind in ("model_call_started", "model_usage", "human_answer"):
        with sqlite3.connect(state_path) as db:
            row_id = db.execute("SELECT id FROM events WHERE kind=?", (kind,)).fetchone()[0]
            db.execute("UPDATE events SET kind='damaged' WHERE id=?", (row_id,))
        with pytest.raises(c3.Stop, match="REPLAY_VERIFIED_EVENT_HISTORY_INVALID"):
            c3.replay(run.name)
        with sqlite3.connect(state_path) as db:
            db.execute("UPDATE events SET kind=? WHERE id=?", (kind, row_id))
    with sqlite3.connect(state_path) as db:
        gate_id, gate_payload = db.execute("SELECT id,payload FROM events WHERE kind='gate' ")\
            .fetchone()
        damaged_gate = json.loads(gate_payload)
        damaged_gate["reason"] = "tampered"
        db.execute("UPDATE events SET payload=? WHERE id=?",
                   (json.dumps(damaged_gate), gate_id))
    with pytest.raises(c3.Stop, match="REPLAY_VERIFIED_EVENT_HISTORY_INVALID"):
        c3.replay(run.name)
    with sqlite3.connect(state_path) as db:
        db.execute("UPDATE events SET payload=? WHERE id=?", (gate_payload, gate_id))
    attempts = run / "runs" / c3.freeze_read(run)["run_id"] / "attempts"
    for name, path in (("attempts", attempts),
                       ("attempt", attempts / "continuation_1")):
        relocated = tmp_path / ("relocated_" + name)
        path.rename(relocated)
        path.symlink_to(relocated, target_is_directory=True)
        with pytest.raises(c3.Stop, match="REPLAY_ARTIFACT_INVALID"):
            c3.replay(run.name)
        path.unlink()
        relocated.rename(path)
    assert c3.replay(run.name)["synthetic_artifact_verified"] is True
    control_path = run / "runs" / c3.freeze_read(run)["run_id"] / "c3_control.sqlite"
    request_raw = (run / "c3-1.request.json").read_bytes()
    response_raw = (run / "c3-1.response.json").read_bytes()
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE requests SET status='NOT_SENT'")
    (run / "c3-1.request.json").unlink()
    (run / "c3-1.response.json").unlink()
    real_authorization = c3.authorization
    monkeypatch.setattr(c3, "authorization", lambda *_: pytest.fail(
        "corrupt settled history must stop before authorization"))
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_LEDGER_INVALID"):
        c3.execute(run.name, "123")
    monkeypatch.setattr(c3, "authorization", real_authorization)
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE requests SET status='SETTLED'")
    c3.save_once(run / "c3-1.request.json", request_raw)
    c3.save_once(run / "c3-1.response.json", response_raw)
    with sqlite3.connect(control_path) as db:
        reserved_seq = db.execute("SELECT seq FROM audit WHERE kind='request_reserved'").fetchone()[0]
        db.execute("UPDATE audit SET seq=0 WHERE kind='request_reserved'")
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_LEDGER_INVALID"):
        c3.replay(run.name)
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE audit SET seq=? WHERE kind='request_reserved'", (reserved_seq,))
    assert c3.replay(run.name)["synthetic_artifact_verified"] is True
    for table, column, where in (("configuration", "sha256", ""),
                                  ("limits", "cost_micros", "WHERE scope='run'"),
                                  ("authority", "subject",
                                   "WHERE record_id='permission-model-c3'")):
        with sqlite3.connect(control_path) as db:
            original_value = db.execute(f"SELECT {column} FROM {table} {where}").fetchone()[0]
            db.execute(f"UPDATE {table} SET {column}=? {where}",
                       ("0" * 64 if column == "sha256" else 1 if column == "cost_micros"
                        else "wrong-owner",))
        with pytest.raises(c3.Stop, match="REPLAY_CONTROL_LEDGER_INVALID"):
            c3.replay(run.name)
        with sqlite3.connect(control_path) as db:
            db.execute(f"UPDATE {table} SET {column}=? {where}", (original_value,))
    with sqlite3.connect(control_path) as db:
        audit_row = db.execute("SELECT * FROM audit WHERE kind='request_settled'").fetchone()
        db.execute("DELETE FROM audit WHERE seq=?", (audit_row[0],))
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_LEDGER_INVALID"):
        c3.replay(run.name)
    with sqlite3.connect(control_path) as db:
        db.execute("INSERT INTO audit VALUES (?,?,?,?)", audit_row)
    assert c3.revoke(run.name)["execution_approval"] == "REVOKED"
    assert c3.replay(run.name)["synthetic_artifact_verified"] is True
    with sqlite3.connect(control_path) as db:
        settled_seq = db.execute("SELECT seq FROM audit WHERE kind='request_settled'").fetchone()[0]
        revoked_seq = db.execute("SELECT seq FROM audit WHERE kind='authority_revoked'").fetchone()[0]
        db.execute("UPDATE audit SET seq=? WHERE kind='request_settled'", (revoked_seq + 1,))
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_LEDGER_INVALID"):
        c3.replay(run.name)
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE audit SET seq=? WHERE kind='request_settled'", (settled_seq,))
    denied = c3.execute(run.name, "123", connector_receipt=True)
    assert denied["result"] == {"status": "STOPPED", "reason": "approval_invalid"}
    assert len(calls) == 1
    response_path = run / "c3-1.response.json"
    original = response_path.read_bytes()
    changed = json.loads(original)
    changed["choices"][0]["message"]["reasoning_content"] = "tampered"
    response_path.write_bytes(c3.canonical(changed))
    with pytest.raises(c3.Stop, match="REPLAY_RAW_EVIDENCE_INVALID"):
        c3.replay(run.name)
    response_path.write_bytes(original)
    control_path = run / "runs" / c3.freeze_read(run)["run_id"] / "c3_control.sqlite"
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE requests SET projection_sha256=?", ("0" * 64,))
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_REQUEST_IDENTITY"):
        c3.replay(run.name)
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE requests SET projection_sha256=?",
                   (c3.freeze_read(run)["request_sha256"],))
        db.execute("UPDATE requests SET subject=?", ("wrong-owner",))
    with pytest.raises(c3.Stop, match="REPLAY_CONTROL_REQUEST_IDENTITY"):
        c3.replay(run.name)
    with sqlite3.connect(control_path) as db:
        db.execute("UPDATE requests SET subject=?", ("synthetic-owner",))
    state_path = run / "runs" / c3.freeze_read(run)["run_id"] / "state.sqlite"
    with sqlite3.connect(state_path) as db:
        row = db.execute("SELECT id,run_id,requirement_id,version,time,payload FROM events "
                         "WHERE kind='gate' AND json_extract(payload,'$.allowed')=1").fetchone()
        db.execute("UPDATE events SET kind='ignored_gate' WHERE id=?", (row[0],))
        db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                   ("late-gate", row[1], row[2], row[3], "gate", row[4], row[5]))
    with pytest.raises(c3.Stop, match="REPLAY_EXECUTION_CHAIN_INVALID"):
        c3.replay(run.name)
    artifact = run / "runs" / c3.freeze_read(run)["run_id"] / "attempts" / "continuation_1" / "result.json"
    assert artifact.is_file() and json.loads(artifact.read_text())["answer"] == "confirmed"


def test_one_call_budget_and_identity_settings():
    cfg = c3.config(ENDPOINT)
    assert cfg.estimated_cost_micros(cfg.max_input_tokens, cfg.output_reservation_tokens) == 42064
    assert cfg.retry_limit == 0 and cfg.timeout_seconds == 30
    assert cfg.model_id == c3.MODEL
    assert cfg.provider_parameters == (("enable_thinking", True),
        ("preserve_thinking", False), ("thinking_budget", 2048), ("seed", 1729))


def test_github_authorization_requires_owner_issue_and_exact_limit(monkeypatch):
    frozen = {"batch": "batch-1", "sha256": "a" * 64}
    item = {"id": 123,
        "issue_url": "https://api.github.com/repos/yuhong-zhang202/ADA/issues/26",
        "user": {"login": "yuhong-zhang202"},
        "body": c3.authorization_line(frozen),
        "created_at": "2026-10-12T18:00:00Z", "updated_at": "2026-10-12T18:00:00Z"}

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return c3.canonical(item)

    monkeypatch.setattr(c3, "urlopen", lambda request, timeout: Reply())
    assert c3.authorization("123", frozen)["comment_id"] == 123
    for field, wrong in (("body", "max_requests=2 max_cny=0.05"),
                         ("issue_url", "https://api.github.com/repos/yuhong-zhang202/ADA/issues/24"),
                         ("user", {"login": "someone-else"})):
        valid = item[field]
        item[field] = wrong
        with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_UNVERIFIED"):
            c3.authorization("123", frozen)
        item[field] = valid
    other = {"batch": "batch-2", "sha256": "b" * 64}
    with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_UNVERIFIED"):
        c3.authorization("123", other)
    item["body"] += "\n" + c3.authorization_line(other)
    with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_UNVERIFIED"):
        c3.authorization("123", frozen)
    item["body"] = c3.authorization_line(other)
    item["updated_at"] = "2026-10-12T18:01:00Z"
    with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_UNVERIFIED"):
        c3.authorization("123", other)


def test_private_repo_connector_receipt_is_explicit_and_strict(tmp_path, monkeypatch):
    frozen = {"batch": "new-batch", "sha256": "b" * 64}
    item = {"id": 456,
        "issue_url": "https://api.github.com/repos/yuhong-zhang202/ADA/issues/26",
        "user": {"login": "yuhong-zhang202"},
        "body": c3.authorization_line(frozen),
        "created_at": "2026-10-12T20:00:00Z",
        "updated_at": "2026-10-12T20:00:00Z"}
    receipt = tmp_path / "authorization_comment.json"
    receipt.write_bytes(c3.canonical(item))
    receipt.chmod(0o600)
    monkeypatch.setattr(c3, "urlopen", lambda *_args, **_kwargs: pytest.fail(
        "explicit connector receipt must not make an anonymous request"))
    assert c3.authorization("456", frozen, receipt)["comment_id"] == 456
    for key, bad in (("id", 457), ("body", "max_requests=2 max_cny=0.05"),
                     ("updated_at", "2026-10-12T20:01:00Z")):
        prior = item[key]
        item[key] = bad
        receipt.write_bytes(c3.canonical(item))
        with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_UNVERIFIED"):
            c3.authorization("456", frozen, receipt)
        item[key] = prior
    receipt.write_bytes(c3.canonical(item))
    receipt.chmod(0o644)
    with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_RECEIPT_UNSAFE"):
        c3.authorization("456", frozen, receipt)
    receipt.unlink()
    receipt.symlink_to(tmp_path / "missing")
    with pytest.raises(c3.Stop, match="PAID_AUTHORIZATION_RECEIPT_UNSAFE"):
        c3.authorization("456", frozen, receipt)
