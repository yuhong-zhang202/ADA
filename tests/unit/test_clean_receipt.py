"""Verify new clean-run metadata and replay every score; no model calls."""
import hashlib
import importlib.util
import json
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_clean_receipt_unique_complete_frozen_and_replayable():
    value = json.loads((ROOT / "eval/results/b_local_models_clean_rerun_20261007.json").read_text())
    wrapper = json.loads((ROOT / "eval/results/b_clean_freeze_20261007.json").read_text())
    freeze = wrapper["manifest"]
    assert value["completed_main_runs"] == 60 and value["additional_interrupted_attempts"] == 0
    assert freeze["mode"] == "main" and freeze["commit"] == "c28c7f9daa7ccc7d37b32d383c0f098664c94258"
    for name, expected in freeze["files_sha256"].items():
        if name.startswith(".local/"):
            continue
        # This receipt certifies the recorded historical commit, not today's
        # extensible CLI. Still require all evaluation answers used below to
        # remain byte-identical; never rewrite the historical manifest.
        frozen = subprocess.run(["git", "show", freeze["commit"] + ":" + name],
                                cwd=ROOT, check=True, capture_output=True).stdout
        assert hashlib.sha256(frozen).hexdigest() == expected, name
        if name.startswith("eval/"):
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
    cases = {c["id"]: c for c in json.loads((ROOT / "eval/development/b_cases.json").read_text())["cases"]}
    spec = importlib.util.spec_from_file_location("clean_receipt_score", ROOT / "eval/evaluators/b_score.py")
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)
    run_ids = set()
    for model in value["models"]:
        assert model["metadata"]["freeze"] == freeze and not model["resume_audits"]
        assert model["metadata"]["freeze_sha256"] == wrapper["source_manifest_sha256"]
        assert len(model["runs"]) == 30
        assert {(r["case"], r["repeat"]) for r in model["runs"]} == {(c, r) for c in cases for r in (1, 2, 3)}
        assert model["metrics"]["score_success_changes"] == 0
        for row in model["runs"]:
            assert row["result"]["run_id"] not in run_ids
            run_ids.add(row["result"]["run_id"])
            assert datetime.fromisoformat(freeze["created_at"]) < datetime.fromisoformat(row["started_at"]) < datetime.fromisoformat(row["ended_at"])
            assert len(row["loaded_after"]) <= 1
            assert all(m["digest"] == freeze["models"][model["metadata"]["model"]]["identity"]["digest"] for m in row["loaded_after"])
            events = [{"id": a["id"], "kind": "action", "payload": {k: v for k, v in a.items() if k != "id"}}
                      for a in row["actions"]] + row["trace"]
            assert scorer.score(cases[row["case"]], row["result"], events) == row["score"] == row["score_original"]
            ids = {e["id"] for e in events}
            assert row["result"]["acceptance_id"] in ids
            for e in row["trace"]:
                p = e["payload"]
                if e["kind"] in {"gate", "execution"}: assert p["action_id"] in ids
                if e["kind"] == "execution": assert p["gate_id"] in ids
                if e["kind"] == "evidence": assert p["execution_id"] in ids
                if e["kind"] == "acceptance": assert set(p["evidence_ids"]) <= ids
    assert len(run_ids) == 60


def test_historical_artifact_preserved_and_new_run_ids_disjoint():
    old_path = ROOT / "eval/results/b_local_models_20261007.json"
    assert hashlib.sha256(old_path.read_bytes()).hexdigest() == "0c8e28e414c1a56ed2b84422dc9b547a963540889c62e02d0c03ec79ccaba899"
    old = json.loads(old_path.read_text())
    new = json.loads((ROOT / "eval/results/b_local_models_clean_rerun_20261007.json").read_text())
    assert {r["result"]["run_id"] for m in old["models"] for r in m["runs"]}.isdisjoint(
        {r["result"]["run_id"] for m in new["models"] for r in m["runs"]})


def test_clean_receipt_does_not_export_raw_model_or_source_records():
    value = json.loads((ROOT / "eval/results/b_local_models_clean_rerun_20261007.json").read_text())
    def visit(node):
        if isinstance(node, dict):
            assert not {"content", "accounts", "tickets"} & set(node)
            for child in node.values(): visit(child)
        elif isinstance(node, list):
            for child in node: visit(child)
    visit(value)
