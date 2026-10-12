"""Produce local synthetic C1 cross-process receipt without provider calls."""
import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def invoke(runs, mode, *extra):
    environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    process = subprocess.run([sys.executable, str(ROOT / "scripts/c1_recovery_probe.py"),
        mode, "--runs", str(runs), *extra], cwd=ROOT, env=environment,
        capture_output=True, text=True, check=True, timeout=15)
    return json.loads(process.stdout)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=False)
    runs = args.root / "runs"
    start = invoke(runs, "start")
    directory = runs / start["run_id"]
    evidence = directory / (start["evidence_id"] + ".json")
    evidence_before = sha(evidence)
    result = invoke(runs, "resume", "--run-id", start["run_id"])
    output = directory / "attempts/continuation_1/result.json"
    output_before = sha(output)
    repeated = invoke(runs, "resume", "--run-id", start["run_id"])
    with sqlite3.connect(directory / "state.sqlite") as database:
        kinds = [row[0] for row in database.execute("SELECT kind FROM events ORDER BY rowid")]
    assert result == repeated and evidence_before == sha(evidence) and output_before == sha(output)
    assert kinds.count("execution_intent") == kinds.count("artifact_validation") == kinds.count("model_call_started") == 1
    assert kinds.count("acceptance") == 0
    receipt = {"run_id": start["run_id"], "requirement_id": start["requirement_id"],
        "evidence_id": start["evidence_id"], "evidence_sha256": evidence_before,
        "artifact_sha256": output_before, "status": result["status"],
        "execution_intents": kinds.count("execution_intent"),
        "artifact_validations": kinds.count("artifact_validation"),
        "requirement_acceptances": kinds.count("acceptance"),
        "model_calls": kinds.count("model_call_started"),
        "separate_processes": 3, "model": "deterministic-c1-v1"}
    (args.root / "receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2))
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
