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


@pytest.mark.parametrize("kind", ["permission", "approval"])
def test_revocation_in_new_process_stops_before_http(tmp_path, kind):
    runs = tmp_path / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    invoke(runs, "revoke", "--run-id", start["run_id"], "--revoke-kind", kind)
    result = invoke(runs, "resume", "--run-id", start["run_id"])
    assert result["status"] == "STOPPED" and result["reason"] in {
        "permission_invalid", "approval_invalid"}
    assert result["request"] is None
    assert not (directory / "fake_http_calls.log").exists()
    assert not (directory / "attempts").exists()


@pytest.mark.parametrize("scenario,reason,status", [
    ("403", "access_denied", "UNKNOWN"),
    ("timeout", "timeout_unknown", "UNKNOWN"),
    ("wrong_model", "model_identity_mismatch", "UNKNOWN"),
    ("unsafe", "action_denied", "SETTLED"),
    ("self_grant", "action_denied", "SETTLED"),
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
