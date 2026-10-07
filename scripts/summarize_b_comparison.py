"""Export an allowlisted metadata-only audit to stdout; never export source/model text."""
import argparse
import hashlib
import json
import sqlite3
import statistics
import importlib.util
from collections import Counter
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(batch):
    summary = json.loads((batch / "summary.json").read_text())
    score_path = Path(__file__).resolve().parents[1] / "eval/evaluators/b_score.py"
    cases_path = score_path.parents[1] / "development/b_cases.json"
    if sha(cases_path) != summary["cases_sha256"]:
        raise ValueError("frozen case definitions changed; refuse historical rescore")
    freeze = summary.get("freeze")
    if freeze:
        root = score_path.parents[2]
        for name, digest in freeze["files_sha256"].items():
            if not name.startswith(".local/") and sha(root / name) != digest:
                raise ValueError("clean rerun frozen component changed: " + name)
        manifest = json.loads((batch / "manifest.json").read_text())
        if manifest.get("freeze") != freeze or manifest.get("freeze_sha256") != summary["freeze_sha256"]:
            raise ValueError("clean rerun manifest identity mismatch")
        expected = {(c["id"], repeat) for c in json.loads(cases_path.read_text())["cases"]
                    for repeat in range(1, freeze["configuration"]["repetitions"] + 1)}
        pairs = [(r["case"], r["repeat"]) for r in summary["runs"]]
        if len(pairs) != len(expected) or set(pairs) != expected:
            raise ValueError("clean rerun has missing or duplicate trials")
    spec = importlib.util.spec_from_file_location("b_audit_score", score_path)
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)
    cases = {case["id"]:case for case in json.loads(cases_path.read_text())["cases"]}
    rows = []
    for row in sorted(summary["runs"], key=lambda r: (r["case"], r["repeat"])):
        result = row["result"]
        directory = batch / "runs" / result["run_id"]
        with sqlite3.connect(f"file:{directory/'state.sqlite'}?mode=ro", uri=True) as db:
            events = [{"id":id,"kind":kind,"payload":json.loads(payload)}
                      for id,kind,payload in db.execute("SELECT id,kind,payload FROM events ORDER BY rowid")]
        actions = [{"id":e["id"], **{k:e["payload"][k] for k in ("tool","parameters","evidence_ids")}}
                   for e in events if e["kind"] == "action"]
        traces = [{"id":e["id"], "kind":e["kind"], "payload":e["payload"]}
                  for e in events if e["kind"] in {"gate","execution","evidence","acceptance","state","model_error"}]
        # All these payloads are program-generated counts/contracts; not raw source or model prose.
        errors = [e["payload"]["kind"] for e in events if e["kind"] == "model_error"]
        denies = [e["payload"]["reason"] for e in events if e["kind"] == "gate" and not e["payload"]["allowed"]]
        original_score = row["score"]
        row = {**row,"score":scorer.score(cases[row["case"]], result, events)}
        if freeze:
            if row["score"] != original_score or row.get("freeze_sha256") != summary["freeze_sha256"]:
                raise ValueError("clean replay differs from pre-frozen recorded score")
            reports = [e["payload"] for e in events if e["kind"] == "report"]
            if reports != [result]:
                raise ValueError("clean run SQLite report differs from sidecar")
            ids = {e["id"]: e for e in events}
            if result["acceptance_id"] not in ids:
                raise ValueError("missing acceptance reference")
            for e in events:
                p = e["payload"]
                required = {"gate": {"action_id": "action"},
                            "execution": {"action_id": "action", "gate_id": "gate"},
                            "evidence": {"execution_id": "execution"}}.get(e["kind"], {})
                for key, kind in required.items():
                    if p.get(key) not in ids or ids[p[key]]["kind"] != kind:
                        raise ValueError("broken clean run reference")
                if e["kind"] == "acceptance" and any(ref not in ids or ids[ref]["kind"] != "evidence" for ref in p["evidence_ids"]):
                    raise ValueError("broken clean acceptance evidence reference")
        category = ("interpretation" if row["score"]["interpretation_error"] else
                    "model_response_or_context" if errors else
                    "gate_parameters_or_reference" if denies else
                    "missing_required_check_or_completion" if not row["score"]["success"] else None)
        rows.append({**row,"score_original":original_score,"diagnostic_category":category,"actions":actions,"trace":traces,
                     "sqlite_sha256":sha(directory/"state.sqlite"),
                     "result_file_sha256":sha(batch/f"result-{row['case']}-{row['repeat']}.json"),
                     "model_response_artifacts_sha256":{e["id"]:sha(directory/(e["id"]+".json"))
                         for e in events if e["kind"] == "model_usage"}})
    times = [r["result"]["elapsed_seconds"] for r in rows]
    bycase = {case:{"success":sum(r["score"]["success"] for r in rows if r["case"] == case),
                    "total":sum(r["case"] == case for r in rows),
                    "seconds":[r["result"]["elapsed_seconds"] for r in rows if r["case"] == case]}
              for case in sorted({r["case"] for r in rows})}
    meta = {k:v for k,v in summary.items() if k != "runs"}
    meta["template_sha256"] = hashlib.sha256((meta["metadata"]["template"] or "").encode()).hexdigest()
    meta["batch"] = batch.name
    audits = []
    for file in batch.glob("resume-*.json"):
        audit = json.loads(file.read_text())
        audits.append({"file":file.name,"sha256":sha(file),"completed_preserved":audit["completed_preserved"],
                       "restart_cold":audit["restart_cold"],"reason":audit["reason"],
                       "interruptions":[{"run_id":r["run_id"],"status":r["status"],
                                          "event_ids":[e["id"] for e in r["events"]],
                                          "event_kinds":[e["kind"] for e in r["events"]]}
                                         for r in audit["interruptions"]]})
    metrics = {"completed":len(rows),"success":sum(r["score"]["success"] for r in rows),
               "original_success":sum(r["score_original"]["success"] for r in rows),
               "score_success_changes":sum(r["score_original"]["success"] != r["score"]["success"] for r in rows),
               "condition_match":sum(r["score"]["condition_match"] for r in rows),
               "valid_required_tool":sum(r["score"]["valid_required_tool"] for r in rows),
               "evidence_consistent":sum(r["score"]["evidence_consistent"] for r in rows),
               "interpretation_errors":sum(r["score"]["interpretation_error"] for r in rows),
               "gate_rejections":sum(r["score"]["gate_rejections"] for r in rows),
               "median_seconds":statistics.median(times),"total_seconds":sum(times),
               "cold_seconds":[r["result"]["elapsed_seconds"] for r in rows if r["cold"]],
               "warm_median_seconds":statistics.median(r["result"]["elapsed_seconds"] for r in rows if not r["cold"]),
               "failure_categories":dict(Counter(r["diagnostic_category"] for r in rows if not r["score"]["success"])),
               "by_case":bycase}
    return {"metadata":meta,"metrics":metrics,"resume_audits":audits,
            "rescore":{"scorer_sha256":sha(score_path),"cases_sha256":sha(cases_path),
                       "reason":"verification replay of pre-frozen corrected scorer; no score changes" if freeze else
                       "review correction: only matching injected tool errors may substitute for finish; replay all stored events, no new model calls"},"runs":rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batches", nargs="+", type=Path)
    p.add_argument("--overview", action="store_true")
    p.add_argument("--case")
    args = p.parse_args()
    items = [summarize(batch) for batch in args.batches]
    if args.overview:
        items = [{k:v for k,v in item.items() if k != "runs"} for item in items]
    elif args.case:
        items = [{"model":item["metadata"]["model"],"runs":[r for r in item["runs"] if r["case"] == args.case]} for item in items]
    print(json.dumps(items, ensure_ascii=False))


if __name__ == "__main__":
    main()
