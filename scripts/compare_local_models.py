"""Development-only explicit finite comparison. Never imported by ADA runtime."""
import argparse
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from ada.domain.contracts import Requirement, Budget
from ada.adapters.tables import TableSource
from ada.adapters.ollama import Ollama, MODELS
from ada.tools.investigation.read_only import ReadOnlyTools
from ada.state.store import RunStore
from ada.agent.orchestrator import run

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ("scripts/compare_local_models.py", "scripts/summarize_b_comparison.py",
              "testbed/fault_injection/readonly.py", "eval/evaluators/b_score.py")
LABEL = "post-review clean rerun under pre-frozen corrected scorer"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def git(*arguments):
    return subprocess.check_output(["git", *arguments], cwd=ROOT, text=True).strip()


def freeze_files(source):
    paths = [ROOT / p for p in (*COMPONENTS, "eval/development/b_cases.json",
             "eval/development/b_config.json", "pyproject.toml", "uv.lock",
             "testbed/enterprise_bench/prepare_b.py")]
    paths += sorted((ROOT / "src/ada").rglob("*.py"))
    paths += [source.resolve(), ROOT / ".local/data/enterprise-bench/data.zip",
              ROOT / ".local/bin/ollama-v0.40.0/ollama"]
    return {str(p.relative_to(ROOT)): sha(p) for p in paths}


def model_identity(adapter, model):
    identity = next(m for m in adapter.request("tags", {})["models"] if m["name"] == model)
    metadata = adapter.request("show", {"model": model})
    return {"identity": identity, "metadata": {k: metadata.get(k) for k in
            ("details", "template", "parameters", "capabilities")},
            "template_sha256": hashlib.sha256((metadata.get("template") or "").encode()).hexdigest()}


def prepare_freeze(path, source, config, adapter):
    from ada.context.build import PROMPT_VERSION
    import importlib.metadata
    if git("status", "--porcelain"):
        raise ValueError("commit preparations before freezing; worktree must be clean")
    if adapter.request("ps", {}).get("models"):
        raise ValueError("freeze requires no loaded model")
    value = {"label": LABEL, "mode": "main", "created_at": now(), "freeze_id": uuid4().hex,
             "commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"),
             "files_sha256": freeze_files(source), "configuration": config,
             "prompt_version": PROMPT_VERSION, "context_builder": "src/ada/context/build.py",
             "source": str(source.resolve().relative_to(ROOT)),
             "models": {model: model_identity(adapter, model) for model in MODELS},
             "ollama_version": adapter.request("version", {}),
             "dependencies": {name: importlib.metadata.version(name) for name in ("langgraph", "langchain-core")},
             "transport": {"host": "127.0.0.1:11434", "parallel": 1, "max_loaded_models": 1,
                           "cloud": False, "keep_alive": "5m", "format": "json"}}
    verify_freeze(value, source, config)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as file:
        json.dump(value, file, indent=2, sort_keys=True)
    print(json.dumps({"freeze": str(path), "sha256": sha(path), "commit": value["commit"], "mode": "main"}), flush=True)


def verify_freeze(value, source, config):
    import importlib.metadata
    if value.get("mode") != "main" or value.get("label") != LABEL:
        raise ValueError("clean freeze must be main")
    if value["commit"] != git("rev-parse", "HEAD") or value["tree"] != git("rev-parse", "HEAD^{tree}"):
        raise ValueError("freeze Git identity changed")
    actual_files = freeze_files(source)
    if value["configuration"] != config or value["files_sha256"] != actual_files:
        changed = sorted(name for name in set(actual_files) | set(value["files_sha256"])
                         if actual_files.get(name) != value["files_sha256"].get(name))
        raise ValueError("freeze component or configuration changed: " + ", ".join(changed))
    if value["dependencies"] != {name: importlib.metadata.version(name) for name in value["dependencies"]}:
        raise ValueError("freeze installed dependencies changed")


class FreezeViolation(BaseException):
    """Bypass runtime's ordinary model-error handling; invalidate and stop the batch."""


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resources():
    return {"swap": subprocess.run(["sysctl", "vm.swapusage"], capture_output=True, text=True).stdout.strip(),
            "pressure": subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True).stdout.strip()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", choices=MODELS)
    p.add_argument("--source", type=Path, default=ROOT / ".local/data/enterprise-bench/b-identifiers.json")
    p.add_argument("--output", type=Path, default=ROOT / ".local/b-comparison")
    p.add_argument("--calibration", action="store_true")
    p.add_argument("--resume", type=Path, help="Resume only unfinished trials of a verified frozen main batch")
    p.add_argument("--prepare-freeze", type=Path, help="Write a complete shared main freeze without model calls")
    p.add_argument("--freeze", type=Path, help="Require this pre-call clean-rerun freeze for both models")
    args = p.parse_args()
    config_path = ROOT / "eval/development/b_config.json"
    cases_path = ROOT / "eval/development/b_cases.json"
    config = json.loads(config_path.read_text())
    cases = json.loads(cases_path.read_text())["cases"]
    if not args.calibration and config["version"] != "b-frozen-v1":
        raise ValueError("freeze comparison config before main runs")
    if args.calibration:
        cases = [{"id":"CAL", "description":"Check whether accounts has any records using a suitable readonly check, then finish.",
                  "criterion":{"kind":"nonempty","table":"accounts"}, "expected":"SATISFIED", "required_tool":"profile", "fault":"none", "mutation":"none"}]
    base = json.loads(args.source.read_text())
    faults = load_module("faults", "testbed/fault_injection/readonly.py")
    scorer = load_module("scorer", "eval/evaluators/b_score.py")
    budget = Budget(**config["budget"])
    adapter = Ollama(args.model, budget)
    if args.prepare_freeze:
        if args.calibration or args.resume or args.freeze:
            raise ValueError("freeze preparation is separate from execution")
        prepare_freeze(args.prepare_freeze, args.source, config, adapter)
        return
    freeze = None
    if args.freeze:
        if args.calibration:
            raise ValueError("main freeze cannot be calibration")
        freeze = json.loads(args.freeze.read_text())
        verify_freeze(freeze, args.source, config)
        actual = model_identity(adapter, args.model)
        if actual != freeze["models"][args.model] or adapter.request("version", {}) != freeze["ollama_version"]:
            raise ValueError("frozen model or server identity changed")
        original_propose = adapter.propose
        def frozen_propose(messages):
            try:
                verify_freeze(freeze, args.source, config)
                if sha(args.freeze) != freeze_hash:
                    raise ValueError("freeze manifest changed")
                if model_identity(adapter, args.model) != freeze["models"][args.model] or adapter.request("version", {}) != freeze["ollama_version"]:
                    raise ValueError("frozen model or server identity changed")
            except ValueError as exc:
                raise FreezeViolation(str(exc)) from None
            return original_propose(messages)
        freeze_hash = sha(args.freeze)
        adapter.propose = frozen_propose
    if adapter.request("ps", {}) .get("models"):
        raise ValueError("unload current model before calibration/comparison cold start")
    metadata = adapter.request("show", {"model": args.model})
    tags = adapter.request("tags", {})["models"]
    identity = next(m for m in tags if m["name"] == args.model)
    batch = args.output / (uuid4().hex + ("-calibration" if args.calibration else "-main"))
    summary = {"model": args.model, "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
               "cases_sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest(),
               "source_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(),
               "identity": identity, "ollama_version": adapter.request("version", {}),
               "runtime_sha256": {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/"src/ada").rglob("*.py"))},
               "comparison_sha256": {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in
                   COMPONENTS},
               "metadata": {k: metadata.get(k) for k in ("details", "template", "parameters", "capabilities")},
               "mode": "calibration" if args.calibration else "main", "runs": []}
    if freeze:
        summary.update({"freeze": freeze, "freeze_sha256": freeze_hash, "created_at": now(), "label": LABEL})
    if args.resume:
        if args.calibration:
            raise ValueError("calibration cannot resume")
        # Preserve every completed failure; resume is not selective retry.
        batch = args.resume.resolve()
        original = json.loads((batch / "manifest.json").read_text())
        if original.get("mode") != "main":
            raise ValueError("only main manifests may resume")
        if original.get("freeze_sha256") != summary.get("freeze_sha256") or original.get("freeze") != summary.get("freeze"):
            raise ValueError("shared freeze identity mismatch")
        for key in ("model", "config_sha256", "cases_sha256", "source_sha256", "runtime_sha256", "comparison_sha256", "metadata", "ollama_version"):
            if key not in original:
                raise ValueError("legacy manifest lacks full freeze identity; no automatic resume")
            if original[key] != summary[key]:
                raise ValueError("frozen batch mismatch: " + key)
        if original["identity"]["digest"] != identity["digest"] or (batch / "summary.json").exists():
            raise ValueError("identity mismatch or already complete")
        summary = original
        summary["runs"] = [json.loads(f.read_text()) for f in sorted(batch.glob("result-*.json"))]
        expected = {(c["id"], r+1) for c in cases for r in range(config["repetitions"])}
        completed = {(r["case"], r["repeat"]) for r in summary["runs"]}
        if len(completed) != len(summary["runs"]) or not completed <= expected:
            raise ValueError("duplicate or unexpected trial")
        # Orphan event streams remain intact; only metadata is copied into the audit.
        import sqlite3
        known = {r["result"]["run_id"] for r in summary["runs"]}
        interruptions = []
        for database in sorted((batch / "runs").glob("*/state.sqlite")):
            if database.parent.name in known:
                continue
            with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
                events = [{"id":id, "kind":kind, "payload":json.loads(payload)}
                          for id,kind,payload in connection.execute("SELECT id,kind,payload FROM events ORDER BY rowid")]
            if any(e["kind"] == "report" for e in events):
                # It is already a completed trial, even without the sidecar. Never replace it.
                raise ValueError("completed SQLite report lacks sidecar; preserve and recover its metadata before resume: " + database.parent.name)
            interruptions.append({"run_id":database.parent.name, "status":"interrupted_without_final_result", "events":events})
        audit = {"completed_preserved":len(completed), "interruptions":interruptions,
                 "reason":"process and native service absent on continuation; original streams preserved; unfinished trials only", "restart_cold":True}
        with (batch / ("resume-" + uuid4().hex + ".json")).open("x") as file:
            json.dump(audit, file, indent=2)
    else:
        batch.mkdir(parents=True, exist_ok=False)
        with (batch / "manifest.json").open("x") as file:
            json.dump(summary, file, indent=2)
    cold_next = True
    try:
        for case in cases:
            for repeat in range(1 if args.calibration else config["repetitions"]):
                if any(r["case"] == case["id"] and r["repeat"] == repeat+1 for r in summary["runs"]):
                    continue
                if freeze:
                    verify_freeze(freeze, args.source, config)
                    if sha(args.freeze) != freeze_hash:
                        raise FreezeViolation("freeze manifest changed")
                # Controlled environment only. No expected answer enters runtime input.
                data = json.loads(json.dumps(base))
                if case["mutation"] == "missing_identifier":
                    data["accounts"][0]["account_id"] = None
                elif case["mutation"] == "empty_tickets":
                    data["tickets"] = []
                source_path = batch / (case["id"] + f"-{repeat}.json")
                if source_path.exists():
                    if not args.resume or json.loads(source_path.read_text()) != data:
                        raise ValueError("existing source mismatch")
                else:
                    with source_path.open("x") as file:
                        json.dump(data, file, sort_keys=True)
                source = TableSource(source_path)
                tools = faults.FaultTools(ReadOnlyTools(source), case["fault"])
                requirement = Requirement("REQ", "1", case["description"], case["criterion"])
                adapter.seed = config["seeds"][repeat]
                store = RunStore(batch / "runs")
                before = resources()
                started_at = now()
                try:
                    result = run(requirement, adapter, tools, store, budget)
                    events = store.events()
                    evaluated = scorer.score(case, result, events)
                    usage = [e["payload"] for e in events if e["kind"] == "model_usage"]
                    row = {"case":case["id"], "repeat":repeat+1, "result":result, "score":evaluated,
                           "usage":usage, "cold":cold_next, "before":before, "after":resources(),
                           "loaded_after":adapter.request("ps", {}).get("models", [])}
                    if freeze:
                        verify_freeze(freeze, args.source, config)
                        if any(m.get("digest") != freeze["models"][args.model]["identity"]["digest"] or m["name"] != args.model for m in row["loaded_after"]):
                            raise FreezeViolation("loaded model identity changed")
                        row.update({"started_at": started_at, "ended_at": now(), "freeze_sha256": freeze_hash})
                    summary["runs"].append(row)
                    cold_next = False
                    with (batch / f"result-{case['id']}-{repeat+1}.json").open("x") as file:
                        json.dump(row, file, indent=2)
                    print(json.dumps({"case":case["id"], "repeat":repeat+1, "acceptance":result["acceptance"],
                                      "success":evaluated["success"], "seconds":round(result["elapsed_seconds"],3), "run":result["run_id"]}), flush=True)
                finally:
                    store.close()
        with (batch / "summary.json").open("x") as file:
            if freeze:
                verify_freeze(freeze, args.source, config)
                summary["completed_at"] = now()
            json.dump(summary, file, indent=2)
    except BaseException as exc:
        with (batch / ("interruption-" + uuid4().hex + ".json")).open("x") as file:
            json.dump({"at": now(), "completed_runs": len(summary["runs"]),
                       "exception_type": type(exc).__name__, "freeze_sha256": summary.get("freeze_sha256"),
                       "reason": str(exc) if isinstance(exc, (FreezeViolation, ValueError)) else "process/service interruption; inspect retained local records",
                       "status": "stopped; preserve all completed and unfinished attempts; no automatic restart"}, file, indent=2)
        raise
    finally:
        adapter.unload()
    print(json.dumps({"batch":str(batch), "runs":len(summary["runs"]), "success":sum(r["score"]["success"] for r in summary["runs"])}), flush=True)


if __name__ == "__main__":
    main()
