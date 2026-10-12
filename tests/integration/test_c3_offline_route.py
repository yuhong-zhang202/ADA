"""Real process boundaries; all model responses are fake HTTP, not Qwen calls."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "scripts/c3_offline_probe.py"


def invoke(runs, mode, *extra):
    environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    process = subprocess.run([sys.executable, str(PROBE), mode, "--runs", str(runs), *extra],
        cwd=ROOT, env=environment, capture_output=True, text=True, timeout=15)
    assert process.returncode == 0, process.stderr
    return json.loads(process.stdout)


def event_kinds(directory):
    with sqlite3.connect(directory / "state.sqlite") as db:
        return [row[0] for row in db.execute("SELECT kind FROM events ORDER BY rowid")]


def test_new_process_resume_replay_and_program_gate(tmp_path):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    result = invoke(runs, "resume", "--run-id", start["run_id"])
    assert result["status"] == "RECEIPT_VERIFIED"
    assert result["requirement_outcome"] is None
    assert result["request"]["status"] == "SETTLED"
    assert result["request"]["actual_cost"] == 100
    replay = invoke(runs, "resume", "--run-id", start["run_id"])
    assert replay == result
    assert (directory / "fake_http_calls.log").read_text().count("fake HTTP call") == 1
    assert event_kinds(directory).count("execution_intent") == 1
    assert event_kinds(directory).count("acceptance") == 0


def test_revoke_after_verified_receipt_blocks_further_resume_without_mutation(tmp_path):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    assert invoke(runs, "resume", "--run-id", start["run_id"])["status"] == "RECEIPT_VERIFIED"
    artifact = directory / "attempts" / "continuation_1" / "result.json"
    before = artifact.read_bytes()
    invoke(runs, "revoke", "--run-id", start["run_id"], "--revoke-kind", "approval",
           "--revoke-scope", "execute")
    denied = invoke(runs, "resume", "--run-id", start["run_id"])
    assert denied["status"] == "STOPPED" and denied["reason"] == "approval_invalid"
    assert artifact.read_bytes() == before
    assert (directory / "fake_http_calls.log").read_text().count("fake HTTP call") == 1


@pytest.mark.parametrize("kind", ["permission", "approval"])
@pytest.mark.parametrize("scope", ["model", "execute"])
def test_revocation_in_new_process_stops_before_http(tmp_path, kind, scope):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    invoke(runs, "revoke", "--run-id", start["run_id"], "--revoke-kind", kind,
           "--revoke-scope", scope)
    result = invoke(runs, "resume", "--run-id", start["run_id"])
    assert result["status"] == "STOPPED" and result["reason"] in {
        "permission_invalid", "approval_invalid"}
    assert result["request"] is None
    assert not (directory / "fake_http_calls.log").exists()
    assert not (directory / "attempts").exists()


def test_execution_approval_revoked_during_fake_http_is_rechecked_at_gate(tmp_path):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    result = invoke(runs, "resume", "--run-id", start["run_id"],
                    "--scenario", "revoke_during_call")
    assert result["status"] == "STOPPED"
    assert result["reason"] == "execution_authority_invalid"
    assert result["request"]["status"] == "SETTLED"
    assert (directory / "fake_http_calls.log").read_text().count("fake HTTP call") == 1
    assert "execution_intent" not in event_kinds(directory)
    assert not (directory / "attempts").exists()


def test_execution_guard_closes_gate_to_effect_revocation_window(tmp_path):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    result = invoke(runs, "resume", "--run-id", start["run_id"],
                    "--scenario", "revoke_between_gate_and_execute")
    assert result["status"] == "STOPPED"
    assert result["reason"] == "execution_authority_invalid"
    assert result["request"]["status"] == "SETTLED"
    assert "execution_intent" not in event_kinds(directory)
    assert not (directory / "attempts").exists()


def test_known_unsent_failure_retries_in_new_process_without_spending_call(tmp_path):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    first = invoke(runs, "resume", "--run-id", start["run_id"],
                   "--scenario", "credential_unavailable")
    assert first["status"] == "STOPPED" and first["reason"] == "credential_unavailable"
    assert first["request"]["status"] == "NOT_SENT"
    assert not (directory / "fake_http_calls.log").exists()
    second = invoke(runs, "resume", "--run-id", start["run_id"], "--answer", "denied")
    assert second["status"] == "RECEIPT_VERIFIED"
    assert second["request"]["status"] == "SETTLED"
    assert (directory / "fake_http_calls.log").read_text().count("fake HTTP call") == 1
    assert json.loads((directory / "attempts" / "continuation_1" / "result.json").read_text())[
        "answer"] == "denied"


def test_settled_call_replays_after_process_loss_at_call_limit(tmp_path):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    first = invoke(runs, "resume", "--run-id", start["run_id"],
                   "--scenario", "interrupt_after_model")
    assert first["status"] == "STOPPED" and first["reason"] == "fault_after_model"
    assert first["request"]["status"] == "SETTLED"
    assert "execution_intent" not in event_kinds(directory)
    changed = invoke(runs, "resume", "--run-id", start["run_id"], "--answer", "denied")
    assert changed["status"] == "STOPPED" and changed["reason"] == "request_identity_mismatch"
    assert "execution_intent" not in event_kinds(directory)
    second = invoke(runs, "resume", "--run-id", start["run_id"])
    assert second["status"] == "RECEIPT_VERIFIED"
    assert (directory / "fake_http_calls.log").read_text().count("fake HTTP call") == 1
    assert event_kinds(directory).count("execution_intent") == 1
    with sqlite3.connect(directory / "c3_control.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 1


@pytest.mark.parametrize("scenario,reason,status", [
    ("403", "access_denied", "UNKNOWN"),
    ("timeout", "timeout_unknown", "UNKNOWN"),
    ("wrong_model", "model_identity_mismatch", "UNKNOWN"),
    ("unsafe", "action_denied", "SETTLED"),
    ("self_grant", "action_denied", "SETTLED"),
    ("extra_parameters", "action_denied", "SETTLED"),
    ("unknown_evidence", "action_denied", "SETTLED")])
def test_failed_model_or_unsafe_proposal_cannot_execute(tmp_path, scenario, reason, status):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    result = invoke(runs, "resume", "--run-id", start["run_id"], "--scenario", scenario)
    assert result["status"] == "STOPPED" and result["reason"] == reason
    assert result["request"]["status"] == status
    assert not (directory / "attempts").exists()
    assert "execution_intent" not in event_kinds(directory)
    assert "acceptance" not in event_kinds(directory)
    replay = invoke(runs, "resume", "--run-id", start["run_id"], "--scenario", scenario)
    assert replay["status"] == "STOPPED"
    assert (directory / "fake_http_calls.log").read_text().count("fake HTTP call") == 1
