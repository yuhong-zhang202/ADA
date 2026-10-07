"""Check the published metadata receipt, independently replaying all stored scoring inputs."""
import hashlib
import importlib.util
import json
import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_receipt_complete_consistent_and_replayable():
    receipt = json.loads((ROOT/"eval/results/b_local_models_20261007.json").read_text())
    cases = {c["id"]:c for c in json.loads((ROOT/"eval/development/b_cases.json").read_text())["cases"]}
    spec = importlib.util.spec_from_file_location("receipt_scorer", ROOT/"eval/evaluators/b_score.py")
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)
    assert receipt["completed_main_runs"] == 60 and receipt["additional_interrupted_attempts"] == 1
    assert len(receipt["models"]) == 2
    changes = []
    for model in receipt["models"]:
        assert model["metadata"]["cases_sha256"] == hashlib.sha256((ROOT/"eval/development/b_cases.json").read_bytes()).hexdigest()
        assert len(model["runs"]) == 30
        assert {(r["case"],r["repeat"]) for r in model["runs"]} == {(c,r) for c in cases for r in (1,2,3)}
        assert model["rescore"]["scorer_sha256"] == hashlib.sha256((ROOT/"eval/evaluators/b_score.py").read_bytes()).hexdigest()
        for row in model["runs"]:
            events = [{"id":a["id"],"kind":"action","payload":{k:v for k,v in a.items() if k != "id"}} for a in row["actions"]] + row["trace"]
            assert scorer.score(cases[row["case"]],row["result"],events) == row["score"]
            assert len(row["loaded_after"]) <= 1
            ids = {e["id"] for e in events}
            assert row["result"]["acceptance_id"] in ids
            for e in row["trace"]:
                if e["kind"] in {"gate","execution"}: assert e["payload"]["action_id"] in ids
                if e["kind"] == "execution": assert e["payload"]["gate_id"] in ids
                if e["kind"] == "evidence": assert e["payload"]["execution_id"] in ids
            if row["score"]["success"] != row["score_original"]["success"]:
                changes.append((model["metadata"]["model"],row["case"],row["repeat"]))
        assert sum(r["score"]["success"] for r in model["runs"]) == model["metrics"]["success"]
    assert set(changes) == {("qwen3.5:4b-q4_K_M","B05",1),("qwen3:4b-instruct-2507-q4_K_M","B05",3)}


def test_receipt_contains_metadata_not_raw_response_content():
    value = json.loads((ROOT/"eval/results/b_local_models_20261007.json").read_text())
    def visit(node):
        if isinstance(node,dict):
            assert not {"content","thinking","accounts","tickets"} & set(node)
            for child in node.values(): visit(child)
        elif isinstance(node,list):
            for child in node: visit(child)
    visit(value)


def test_export_rejects_changed_expectations_before_loading_scorer(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("changed_case_export", ROOT/"scripts/summarize_b_comparison.py")
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    monkeypatch.setattr(exporter,"__file__",str(tmp_path/"scripts/summarize_b_comparison.py"))
    cases = tmp_path/"eval/development/b_cases.json"
    cases.parent.mkdir(parents=True)
    cases.write_text('{"cases":[]}')
    batch = tmp_path/"batch"
    batch.mkdir()
    (batch/"summary.json").write_text('{"cases_sha256":"original_frozen_hash"}')
    with pytest.raises(ValueError,match="frozen case definitions changed"):
        exporter.summarize(batch)
