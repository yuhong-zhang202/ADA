"""Harness-only simulated checks; never evidence of actual model quality."""
import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
import pytest


@pytest.fixture
def harness(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[2] / "scripts/compare_local_models.py"
    spec = importlib.util.spec_from_file_location("comparison_resume_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    (tmp_path / "eval/development").mkdir(parents=True)
    (tmp_path / "src/ada").mkdir(parents=True)
    (tmp_path / "src/ada/__init__.py").write_text("")
    for file in ("scripts/compare_local_models.py", "testbed/fault_injection/readonly.py", "eval/evaluators/b_score.py"):
        target = tmp_path / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# simulated frozen harness component")
    cases = [{"id":id, "description":"simulated", "criterion":{"kind":"nonempty","table":"accounts"},
              "expected":"UNKNOWN", "required_tool":None, "fault":"none", "mutation":"none"} for id in ("B01","B02")]
    config = {"version":"b-frozen-v1", "budget":{}, "repetitions":1, "seeds":[42]}
    cp, kp = tmp_path/"eval/development/b_cases.json", tmp_path/"eval/development/b_config.json"
    cp.write_text(json.dumps({"cases":cases}))
    kp.write_text(json.dumps(config))
    source = tmp_path/"source.json"
    source.write_text('{"accounts":[{"id":"fixture"}]}')
    model = module.MODELS[0]
    class Adapter:
        unloaded = False
        def __init__(self, *args): pass
        def request(self, route, _):
            return {"ps":{"models":[]}, "show":{}, "tags":{"models":[{"name":model,"digest":"fixture"}]},
                    "version":{"version":"fixture"}}[route]
        def unload(self): Adapter.unloaded = True
    monkeypatch.setattr(module, "Ollama", Adapter)
    monkeypatch.setattr(module, "resources", lambda: {"simulated":True})
    monkeypatch.setattr(module, "load_module", lambda name, _: SimpleNamespace(
        FaultTools=lambda tools, fault: tools, score=lambda *args: {"success":False,"simulated":True}))
    calls = []
    def simulated_run(req, adapter, tools, store, budget):
        calls.append(req.id)
        return {"run_id":store.run_id,"acceptance":"UNKNOWN","elapsed_seconds":0}
    monkeypatch.setattr(module, "run", simulated_run)
    batch = tmp_path / "batch-main"
    batch.mkdir()
    (batch/"runs/orphan").mkdir(parents=True)
    with sqlite3.connect(batch/"runs/orphan/state.sqlite") as connection:
        connection.execute("CREATE TABLE events (id TEXT, kind TEXT, payload TEXT)")
        connection.execute("INSERT INTO events VALUES ('event','model_error','{}')")
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    manifest = {"model":model,"config_sha256":sha(kp),"cases_sha256":sha(cp),"source_sha256":sha(source),
                "runtime_sha256":{"src/ada/__init__.py":sha(tmp_path/"src/ada/__init__.py")},
                "comparison_sha256":{file:sha(tmp_path/file) for file in
                    ("scripts/compare_local_models.py", "testbed/fault_injection/readonly.py", "eval/evaluators/b_score.py")},
                "identity":{"digest":"fixture"},"metadata":dict.fromkeys(("details","template","parameters","capabilities")),
                "ollama_version":{"version":"fixture"},"mode":"main","runs":[]}
    (batch/"manifest.json").write_text(json.dumps(manifest))
    completed = batch/"result-B01-1.json"
    completed.write_text(json.dumps({"case":"B01","repeat":1,"result":{"run_id":"preserved"},"score":{"success":False}}))
    monkeypatch.setattr(sys, "argv", [str(path),model,"--source",str(source),"--output",str(tmp_path/"output"),"--resume",str(batch)])
    return module, batch, completed, calls, Adapter


def test_resume_preserves_completed_failure_and_orphan(harness):
    module,batch,completed,calls,adapter = harness
    before = completed.read_bytes()
    module.main()
    assert completed.read_bytes() == before and len(calls) == 1
    summary = json.loads((batch/"summary.json").read_text())
    assert len(summary["runs"]) == 2 and not summary["runs"][0]["score"]["success"]
    assert summary["runs"][1]["cold"] and adapter.unloaded
    audit = json.loads(next(batch.glob("resume-*.json")).read_text())
    assert audit["completed_preserved"] == 1 and audit["interruptions"][0]["run_id"] == "orphan"
    assert (batch/"runs/orphan/state.sqlite").exists()


@pytest.mark.parametrize("change", ["runtime", "identity", "completed", "duplicate", "mode", "runner", "scorer", "faults", "report", "legacy"])
def test_resume_refuses_changed_or_ambiguous_batch(harness, change):
    module,batch,completed,calls,_ = harness
    if change == "runtime":
        (module.ROOT/"src/ada/__init__.py").write_text("# changed")
    elif change == "identity":
        manifest = json.loads((batch/"manifest.json").read_text())
        manifest["identity"]["digest"] = "changed"
        (batch/"manifest.json").write_text(json.dumps(manifest))
    elif change == "completed":
        (batch/"summary.json").write_text("{}")
    elif change == "duplicate":
        (batch/"result-duplicate.json").write_bytes(completed.read_bytes())
    elif change == "report":
        with sqlite3.connect(batch/"runs/orphan/state.sqlite") as connection:
            connection.execute("INSERT INTO events VALUES ('report','report','{}')")
    elif change in {"mode", "legacy"}:
        manifest = json.loads((batch/"manifest.json").read_text())
        if change == "mode": manifest["mode"] = "calibration"
        else: manifest.pop("comparison_sha256")
        (batch/"manifest.json").write_text(json.dumps(manifest))
    else:
        path = {"runner":"scripts/compare_local_models.py", "scorer":"eval/evaluators/b_score.py", "faults":"testbed/fault_injection/readonly.py"}[change]
        (module.ROOT/path).write_text("# changed")
    with pytest.raises(ValueError):
        module.main()
    assert not calls
