"""Real Python process boundaries and SQLite/file side-effect checks."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "scripts" / "c1_recovery_probe.py"


def call(runs, mode, *args, expected=0):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, str(PROBE), mode, "--runs", str(runs), *args],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == expected, result.stderr
    return json.loads(result.stdout) if result.stdout else None


def events(directory):
    with sqlite3.connect(directory / "state.sqlite") as db:
        return [(kind, json.loads(payload)) for kind, payload in db.execute(
            "SELECT kind,payload FROM events ORDER BY rowid")]


def setup(runs):
    started = call(runs, "start")
    return started, runs / started["run_id"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_process_restart_and_idempotent_side_effect(tmp_path):
    runs = tmp_path / "runs"
    start, directory = setup(runs)
    evidence = directory / (start["evidence_id"] + ".json")
    old_evidence_hash = digest(evidence)
    result = call(runs, "resume", "--run-id", start["run_id"])
    artifact = directory / "attempts" / "continuation_1" / "result.json"
    assert result["status"] == "RECEIPT_VERIFIED" and result["requirement_outcome"] is None
    assert result["evidence_id"] == start["evidence_id"]
    assert result["sha256"] == digest(artifact)
    assert digest(evidence) == old_evidence_hash
    before = artifact.stat().st_mtime_ns
    replay = call(runs, "resume", "--run-id", start["run_id"])
    assert replay == result and artifact.stat().st_mtime_ns == before
    rows = events(directory)
    assert sum(k == "execution_intent" for k, _ in rows) == 1
    assert sum(k == "model_call_started" for k, _ in rows) == 1
    assert sum(k == "artifact_validation" for k, _ in rows) == 1
    assert sum(k == "acceptance" for k, _ in rows) == 0
    assert [p for k, p in rows if k == "state"][-1] == {"lifecycle": "INVESTIGATING", "outcome": None}
    assert next(p for k, p in rows if k == "human_wait")["evidence_id"] == start["evidence_id"]


@pytest.mark.parametrize("denied,reason", [("permission", "permission_invalid"),
    ("approval", "approval_invalid"), ("input", "input_changed"),
    ("requirement", "requirement_changed"), ("budget", "budget_exhausted"),
    ("config", "config_changed")])
def test_current_gate_rechecked_without_budget_reset(tmp_path, denied, reason):
    runs = tmp_path / "runs"
    start, directory = setup(runs)
    result = call(runs, "resume", "--run-id", start["run_id"], "--deny", denied)
    assert result["status"] == "STOPPED" and result["reason"] == reason
    assert not (directory / "attempts").exists()
    assert not any(k == "model_call_started" for k, _ in events(directory))
    assert next(p for k, p in events(directory) if k == "configuration")["model_call_limit"] == 1


@pytest.mark.parametrize("stage,expected", [("after_intent", "UNCERTAIN"),
    ("after_write", "RECEIPT_VERIFIED"), ("after_validation", "RECEIPT_VERIFIED")])
def test_crash_does_not_repeat_uncertain_effect(tmp_path, stage, expected):
    runs = tmp_path / "runs"
    start, directory = setup(runs)
    call(runs, "resume", "--run-id", start["run_id"], "--fault", stage, expected=47)
    result = call(runs, "resume", "--run-id", start["run_id"])
    assert result["status"] == expected
    assert sum(k == "execution_intent" for k, _ in events(directory)) == 1
    assert sum(k == "model_call_started" for k, _ in events(directory)) == 1
    assert sum(k == "artifact_validation" for k, _ in events(directory)) == (1 if expected == "RECEIPT_VERIFIED" else 0)
    assert not any(k == "acceptance" for k, _ in events(directory))
    if expected == "RECEIPT_VERIFIED":
        assert [p for k, p in events(directory) if k == "state"][-1] == {"lifecycle": "INVESTIGATING", "outcome": None}


@pytest.mark.parametrize("damage", ["evidence_missing", "manifest_mismatch", "partial_output", "output_missing"])
def test_incomplete_evidence_or_artifact_never_accepted(tmp_path, damage):
    runs = tmp_path / "runs"
    start, directory = setup(runs)
    if damage.startswith("evidence") or damage.startswith("manifest"):
        evidence = directory / (start["evidence_id"] + ".json")
        if damage == "evidence_missing":
            evidence.unlink()
        else:
            evidence.write_text("{}")
    else:
        call(runs, "resume", "--run-id", start["run_id"], "--fault", "after_write", expected=47)
        output = directory / "attempts" / "continuation_1" / "result.json"
        if damage == "partial_output":
            output.write_text('{"partial":true}')
        else:
            output.unlink()
    if damage.startswith("evidence") or damage.startswith("manifest"):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        result = subprocess.run([sys.executable, str(PROBE), "resume", "--runs", str(runs),
            "--run-id", start["run_id"]], env=env, capture_output=True, text=True, timeout=15)
        assert result.returncode != 0 and "manifest_evidence_mismatch" in result.stderr
    else:
        result = call(runs, "resume", "--run-id", start["run_id"])
        assert result["status"] == "UNCERTAIN"
    assert not any(k in {"acceptance", "artifact_validation"} for k, _ in events(directory))


def test_unauthorized_model_action_never_executes(tmp_path):
    from ada.adapters.mock import MockProposalModel
    from ada.agent.recovery import RecoveryController, ResumeConditions
    from ada.domain.contracts import Requirement
    from ada.state.store import RunStore

    class Unsafe(MockProposalModel):
        def propose(self, _):
            return json.dumps({"tool": "source_write", "parameters": {"target": "source"},
                "reason": "unsafe", "evidence_ids": []}), {"calls": 1}

    req = Requirement("r", "v1", "Synthetic", {"kind": "semantic", "table": "synthetic_orders"})
    store = RunStore(tmp_path / "runs")
    try:
        controller = RecoveryController(store, Unsafe())
        controller.start(req, {"synthetic": True}, "Confirm", "input-v1", {
            "version": "v1", "provider": "mock", "model_id": "deterministic-c1-v1",
            "credential_ref": "none", "data_rule": "synthetic_only", "model_call_limit": 1,
            "operation_timeout_seconds": 5, "retry_limit": 0})
        with pytest.raises(ValueError, match="action_denied"):
            controller.resume(req, "confirmed", "execution_1", ResumeConditions(
                True, True, "input-v1", "v1", 1, "v1"))
        assert not any(e["kind"] == "execution_intent" for e in store.events())
        assert not (store.directory / "attempts").exists()
    finally:
        store.close()


def test_receipt_replay_does_not_rewind_later_lifecycle(tmp_path):
    from ada.domain.contracts import Requirement
    from ada.state.recovery_store import RecoveryStore

    runs = tmp_path / "runs"
    start, directory = setup(runs)
    call(runs, "resume", "--run-id", start["run_id"])
    store = RecoveryStore.open(runs, start["run_id"])
    try:
        req = Requirement("req-c1", "v1", "Synthetic human clarification",
                          {"kind": "semantic", "table": "synthetic_orders"})
        store.append(req, "state", {"lifecycle": "TERMINAL", "outcome": "PASS"})
    finally:
        store.close()
    before = sum(k == "state" for k, _ in events(directory))
    replay = call(runs, "resume", "--run-id", start["run_id"])
    assert replay["status"] == "RECEIPT_VERIFIED"
    assert sum(k == "state" for k, _ in events(directory)) == before
    assert [p for k, p in events(directory) if k == "state"][-1] == {"lifecycle": "TERMINAL", "outcome": "PASS"}


def test_symlinked_attempt_parent_does_not_write_outside_run(tmp_path):
    runs = tmp_path / "runs"
    start, directory = setup(runs)
    outside = tmp_path / "outside"
    outside.mkdir()
    (directory / "attempts").symlink_to(outside)
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    result = subprocess.run([sys.executable, str(PROBE), "resume", "--runs", str(runs),
        "--run-id", start["run_id"]], env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and "unsafe_attempt_directory" in result.stderr
    assert list(outside.iterdir()) == []
    assert not any(k == "artifact_validation" for k, _ in events(directory))
