"""Development-only explicit finite comparison. Never imported by ADA runtime."""
import argparse
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from uuid import uuid4
from ada.domain.contracts import Requirement, Budget
from ada.adapters.tables import TableSource
from ada.adapters.ollama import Ollama, MODELS
from ada.tools.investigation.read_only import ReadOnlyTools
from ada.state.store import RunStore
from ada.agent.orchestrator import run

ROOT = Path(__file__).resolve().parents[1]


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
                   ("scripts/compare_local_models.py", "testbed/fault_injection/readonly.py", "eval/evaluators/b_score.py")},
               "metadata": {k: metadata.get(k) for k in ("details", "template", "parameters", "capabilities")},
               "mode": "calibration" if args.calibration else "main", "runs": []}
    if args.resume:
        if args.calibration:
            raise ValueError("calibration cannot resume")
        # Preserve every completed failure; resume is not selective retry.
        batch = args.resume.resolve()
        original = json.loads((batch / "manifest.json").read_text())
        if original.get("mode") != "main":
            raise ValueError("only main manifests may resume")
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
                try:
                    result = run(requirement, adapter, tools, store, budget)
                    events = store.events()
                    evaluated = scorer.score(case, result, events)
                    usage = [e["payload"] for e in events if e["kind"] == "model_usage"]
                    row = {"case":case["id"], "repeat":repeat+1, "result":result, "score":evaluated,
                           "usage":usage, "cold":cold_next, "before":before, "after":resources(),
                           "loaded_after":adapter.request("ps", {}).get("models", [])}
                    summary["runs"].append(row)
                    cold_next = False
                    with (batch / f"result-{case['id']}-{repeat+1}.json").open("x") as file:
                        json.dump(row, file, indent=2)
                    print(json.dumps({"case":case["id"], "repeat":repeat+1, "acceptance":result["acceptance"],
                                      "success":evaluated["success"], "seconds":round(result["elapsed_seconds"],3), "run":result["run_id"]}), flush=True)
                finally:
                    store.close()
        with (batch / "summary.json").open("x") as file:
            json.dump(summary, file, indent=2)
    finally:
        adapter.unload()
    print(json.dumps({"batch":str(batch), "runs":len(summary["runs"]), "success":sum(r["score"]["success"] for r in summary["runs"])}), flush=True)


if __name__ == "__main__":
    main()
