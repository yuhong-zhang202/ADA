"""Deterministic freeze checks; no Ollama/model calls."""
import importlib.util
import importlib.metadata
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("clean_freeze", ROOT / "scripts/compare_local_models.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "git", lambda *args: "" if args[0] == "status" else "commit" if args[-1] == "HEAD" else "tree")
    names = (*runner.COMPONENTS, "eval/development/b_cases.json", "eval/development/b_config.json",
             "pyproject.toml", "uv.lock", "testbed/enterprise_bench/prepare_b.py", "src/ada/context/build.py",
             ".local/data/enterprise-bench/data.zip", ".local/bin/ollama-v0.40.0/ollama", ".local/source.json")
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture")
    source = tmp_path / ".local/source.json"
    config = {"repetitions": 3, "seeds": [42, 43, 44]}
    value = {"mode": "main", "label": runner.LABEL, "commit": "commit", "tree": "tree",
             "configuration": config, "files_sha256": runner.freeze_files(source),
             "dependencies": {"langgraph": importlib.metadata.version("langgraph")}}
    return runner, source, config, value


@pytest.mark.parametrize("name", ["eval/development/b_cases.json", "eval/evaluators/b_score.py",
    "scripts/compare_local_models.py", "scripts/summarize_b_comparison.py", "testbed/fault_injection/readonly.py",
    "src/ada/context/build.py", ".local/source.json"])
def test_frozen_component_changes_refused(frozen, name):
    runner, source, config, value = frozen
    runner.verify_freeze(value, source, config)
    (runner.ROOT / name).write_text("changed")
    with pytest.raises(ValueError, match="component"):
        runner.verify_freeze(value, source, config)


def test_calibration_cannot_use_main_freeze(frozen):
    runner, source, config, value = frozen
    value["mode"] = "calibration"
    with pytest.raises(ValueError, match="main"):
        runner.verify_freeze(value, source, config)


def test_freeze_invalidation_bypasses_runtime_model_exception_handler():
    spec = importlib.util.spec_from_file_location("freeze_stop", ROOT / "scripts/compare_local_models.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    assert not issubclass(runner.FreezeViolation, Exception)


def test_actual_config_matches_unchanged_adapter_parameters():
    from ada.adapters.ollama import Ollama, MODELS
    from ada.domain.contracts import Budget
    config = json.loads((ROOT / "eval/development/b_config.json").read_text())
    for model in MODELS:
        adapter = Ollama(model, Budget(**config["budget"]))
        sent = []
        def request(route, payload):
            if route == "ps":
                return {"models": []}
            sent.append(payload)
            return {"model": model, "done": True, "message": {"content": "{}"}}
        adapter.request = request
        adapter.propose([])
        options = sent[0]["options"]
        assert all(options[key] == config[key] for key in
                   ("temperature", "top_k", "top_p", "repeat_penalty", "presence_penalty", "num_ctx"))
        assert options["num_predict"] == config["budget"]["output_tokens"]


def test_runtime_imports_do_not_reach_ground_truth():
    import ast
    for path in (ROOT / "src/ada").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(("eval", "testbed"))
            if isinstance(node, ast.Import):
                assert all(not name.name.startswith(("eval", "testbed")) for name in node.names)


@pytest.mark.parametrize("name", ["eval/evaluators/b_score.py", "scripts/compare_local_models.py",
    "scripts/summarize_b_comparison.py", "testbed/fault_injection/readonly.py", "src/ada/agent/orchestrator.py"])
def test_clean_export_rejects_changed_component_before_replay(tmp_path, monkeypatch, name):
    spec = importlib.util.spec_from_file_location("clean_export", ROOT / "scripts/summarize_b_comparison.py")
    exporter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(exporter)
    monkeypatch.setattr(exporter, "__file__", str(tmp_path / "scripts/summarize_b_comparison.py"))
    cases = tmp_path / "eval/development/b_cases.json"
    cases.parent.mkdir(parents=True)
    cases.write_text('{"cases":[]}')
    target = tmp_path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("changed")
    batch = tmp_path / "batch"
    batch.mkdir()
    (batch / "summary.json").write_text(json.dumps({"cases_sha256": exporter.sha(cases),
        "freeze": {"files_sha256": {name: "frozen-original"}}}))
    with pytest.raises(ValueError, match="frozen component"):
        exporter.summarize(batch)
