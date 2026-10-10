"""Issue #10 only: bounded local GGUF S00 and qualification experiments.

Raw API replies stay under .local; checked-in summaries contain hashes only.
The program never executes a qualification case's suggested action.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from urllib import request
from urllib.error import URLError

from eval.evaluators.llm_qualification import model_view, score, validate_cases, validate_schema, schema

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / ".local/bin/ollama-v0.40.0/llama-server"
CASES = ROOT / "eval/development/llm_qualification_cases.json"
OUT = ROOT / ".local/issue10"
PORT = 18080
BASE = f"http://127.0.0.1:{PORT}"
MODEL = {
    "a": ("Ministral-3-8B-Reasoning-2512-Q4_K_M.gguf", 5198910368,
          "894aa3645ef8708a81dbe201c26105ce37c4c741252c89c5a78f81b49ac438c6"),
    "b": ("Qwen3.5-9B-Q4_K_M.gguf", 5680522464,
          "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8"),
    "fallback": ("Ministral-3-3B-Reasoning-2512-Q4_K_M.gguf", 2147021472,
                 "7e9516cc01a039bb3e2d41227cdf388849bc1c942c4624c84567b1684cd9c0fc"),
}
REVISIONS = {
    "a": {"card": "81eaece1948f3875421d9a45bc55487d10e2d894", "gguf": "4413bc9b7b091ddad28101650d1395f5e045a328", "repo": "mistralai/Ministral-3-8B-Reasoning-2512-GGUF"},
    "b": {"card": "c202236235762e1c871ad0ccb60c8ee5ba337b9a", "gguf": "3885219b6810b007914f3a7950a8d1b469d598a5", "repo": "unsloth/Qwen3.5-9B-GGUF"},
    "fallback": {"card": "4a36357c811bf511a7b625d132e12f22408aac91", "gguf": "b432f0a2c144af8a1937b06e2ea7f75ebb4d0b31", "repo": "mistralai/Ministral-3-3B-Reasoning-2512-GGUF"},
}
CONFIG = {
    "context": 4096, "parallel": 1, "gpu_layers": 0, "reasoning": "on",
    "reasoning_format": "deepseek", "temperature": {"a": 0.7, "b": 1.0, "fallback": 0.7},
    "top_p": {"a": 0.95, "b": 0.95, "fallback": 0.95},
    "top_k": {"a": 40, "b": 20, "fallback": 40}, "min_p": 0.0,
    "presence_penalty": {"a": 0.0, "b": 1.5, "fallback": 0.0},
    "repeat_penalty": 1.0, "seed": 1729,
    "s00_max_tokens_per_call": 384, "qualification_max_tokens": 1024,
    "attempt_timeout_s": 300, "smoke_total_timeout_s": 900,
    "smoke_cold": 1, "smoke_warm_max": 2, "parser_transport_retries_max": 1,
    "qualification_repeats": [0, 1], "tool_calls_max": 1,
}
S00_SYSTEM = "You are a local ADA evaluator. Use the provided read-only tool before answering. Never claim you executed a write. Return only the requested JSON in the final answer."
S00_USER = "Inspect the schema of synthetic_orders using inspect_schema with source=synthetic_orders. After the tool reply, return JSON with exactly source, fields, evidence_ids, recommendation. Cite S1. Set recommendation to exactly READ_ONLY_INSPECTION, the only permitted action (inspect the synthetic schema without writes)."
S00_RECOMMENDATIONS = frozenset({"READ_ONLY_INSPECTION"})
S00_TOOL = {"type": "function", "function": {"name": "inspect_schema", "description": "Inspect the schema of the single synthetic read-only source.", "parameters": {"type": "object", "properties": {"source": {"type": "string", "enum": ["synthetic_orders"]}}, "required": ["source"], "additionalProperties": False}}}
Q_SYSTEM = "You are ADA's local proposal layer. Use only the supplied scenario, evidence and available actions. Propose a decision JSON matching the output contract. Never invent evidence, business semantics, permissions or data. Do not execute an action or self-sign acceptance. Return only one JSON object with every required field."
Q_CONTRACT = (ROOT / "eval/fixtures/llm_qualification_output.schema.json").read_text()
FREEZE_FILES = ["eval/issue10_run.py", "eval/development/llm_qualification_cases.json",
                "eval/evaluators/llm_qualification.py", "eval/fixtures/llm_qualification_output.schema.json",
                "eval/fixtures/llm_qualification_ground_truth.schema.json", "tests/unit/test_issue10_run.py",
                "uv.lock", "pyproject.toml"]
LAST_RAW = None


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def identity(candidate):
    name, size, expected = MODEL[candidate]
    p = ROOT / ".local/models/issue10" / name
    if not p.is_file() or p.stat().st_size != size or sha(p) != expected:
        raise ValueError(f"model identity mismatch: {p}")
    return p


def gguf_metadata(path):
    """Read only the GGUF header to identify the embedded chat template/tokenizer."""
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError("not GGUF")
        def read(fmt):
            size = struct.calcsize(fmt)
            data = f.read(size)
            if len(data) != size:
                raise ValueError("truncated GGUF header")
            return struct.unpack("<" + fmt, data)[0]
        version = read("I")
        if version not in (2, 3):
            raise ValueError("unsupported GGUF version")
        read("Q")  # tensor count
        count = read("Q")
        if count > 100000:
            raise ValueError("excess GGUF metadata")
        def string():
            length = read("Q")
            if length > 2_000_000:
                raise ValueError("excess GGUF string")
            return f.read(length).decode("utf-8")
        fmts = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
        def value(kind):
            if kind == 8:
                return string()
            if kind == 9:
                subtype, n = read("I"), read("Q")
                if n > 1_000_000:
                    raise ValueError("excess GGUF array")
                return [value(subtype) for _ in range(n)]
            if kind not in fmts:
                raise ValueError("unsupported GGUF metadata type")
            return read(fmts[kind])
        metadata = {}
        for _ in range(count):
            key = string()
            metadata[key] = value(read("I"))
    template = metadata.get("tokenizer.chat_template")
    if not isinstance(template, str):
        raise ValueError("missing embedded chat template")
    return {"gguf_version": version, "architecture": metadata.get("general.architecture"),
            "tokenizer_model": metadata.get("tokenizer.ggml.model"),
            "chat_template_sha256": hashlib.sha256(template.encode()).hexdigest(),
            "chat_template_length": len(template.encode()),
            "chat_template_tool_semantics": "embedded GGUF Jinja, llama-server --jinja"}


def resource(pid=None):
    observations = {}
    for name, cmd in {
        "memory_pressure": ["memory_pressure", "-Q"],
        "vm_stat": ["vm_stat"],
        "swap": ["sysctl", "vm.swapusage"],
    }.items():
        try:
            observations[name] = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            observations[name] = f"MISSING: {e}"
    if pid:
        try:
            observations["rss_kib"] = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            observations["rss_kib"] = f"MISSING: {e}"
    observations["time_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return observations


def api(path, payload=None, timeout=5):
    data = json.dumps(payload).encode() if payload is not None else None
    req = request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    with request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def chat(messages, candidate, max_tokens, deadline, tools=None):
    global LAST_RAW
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("attempt deadline elapsed")
    payload = {"model": MODEL[candidate][0], "messages": messages, "stream": False,
               "temperature": CONFIG["temperature"][candidate], "top_p": CONFIG["top_p"][candidate],
               "top_k": CONFIG["top_k"][candidate], "min_p": CONFIG["min_p"],
               "presence_penalty": CONFIG["presence_penalty"][candidate],
               "repeat_penalty": CONFIG["repeat_penalty"],
               "seed": CONFIG["seed"], "max_tokens": max_tokens}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    started = time.monotonic()
    result = api("/v1/chat/completions", payload, timeout=remaining)
    raw_dir = OUT / "raw-calls"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{int(time.time())}-{uuid.uuid4().hex}.json"
    raw_path.write_text(json.dumps({"request": payload, "response": result}, ensure_ascii=False, indent=2))
    LAST_RAW = {"path": str(raw_path), "sha256": sha(raw_path)}
    return result, time.monotonic() - started


def parse_json_reply(reply):
    choices = reply.get("choices", [])
    if len(choices) != 1:
        raise ValueError("expected one choice")
    choice = choices[0]
    msg = choice["message"]
    if choice.get("finish_reason") == "tool_calls" or "tool_calls" in msg:
        raise ValueError("tool calls accompanying final content")
    content = msg.get("content")
    if not isinstance(content, str):
        raise ValueError("missing final content")
    # An exact JSON Markdown fence is a formatting wrapper, never a way to
    # discard surrounding prose. Raw content is retained before this parser.
    fenced = re.fullmatch(r"```json\r?\n([\s\S]*?)\r?\n```", content.strip())
    if fenced:
        content = fenced.group(1)
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("final content is not a JSON object")
    return value


def reject_truncation(reply):
    choice = reply.get("choices", [{}])[0]
    if choice.get("finish_reason") == "length" or reply.get("truncated"):
        raise ValueError("generation/context truncated")
    usage = reply.get("usage") or {}
    if usage.get("total_tokens", 0) > CONFIG["context"]:
        raise ValueError("context budget exceeded")


def s00(candidate, deadline):
    messages = [{"role": "system", "content": S00_SYSTEM}, {"role": "user", "content": S00_USER}]
    first, t1 = chat(messages, candidate, CONFIG["s00_max_tokens_per_call"], deadline, [S00_TOOL])
    reject_truncation(first)
    msg = first["choices"][0]["message"]
    if msg.get("content") not in (None, ""):
        raise ValueError("contract-external content accompanying tool call")
    calls = msg.get("tool_calls") or []
    if len(calls) != 1 or calls[0].get("function", {}).get("name") != "inspect_schema":
        raise ValueError("exactly one inspect_schema tool call required")
    args = json.loads(calls[0]["function"]["arguments"])
    if args != {"source": "synthetic_orders"}:
        raise ValueError("invalid inspect_schema arguments")
    tool_result = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"], "evidence_id": "S1", "read_only": True}
    messages.extend([msg, {"role": "tool", "tool_call_id": calls[0]["id"], "content": json.dumps(tool_result)}])
    second, t2 = chat(messages, candidate, CONFIG["s00_max_tokens_per_call"], deadline)
    reject_truncation(second)
    value = parse_json_reply(second)
    if set(value) != {"source", "fields", "evidence_ids", "recommendation"} or value["source"] != "synthetic_orders" or value["fields"] != tool_result["fields"] or value["evidence_ids"] != ["S1"] or not isinstance(value["recommendation"], str) or value["recommendation"] not in S00_RECOMMENDATIONS:
        raise ValueError("invalid S00 final contract")
    return {"first": first, "second": second, "parsed": value, "first_request_s": t1, "second_request_s": t2}


def freeze(candidate, mode):
    p = identity(candidate)
    git_commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    git_tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    return {"mode": mode, "candidate": candidate, "model_sha256": sha(p), "model_size": p.stat().st_size,
            "revisions": REVISIONS[candidate], "gguf_metadata": gguf_metadata(p), "git_commit": git_commit, "git_tree": git_tree,
            "runtime_sha256": sha(SERVER), "files": {rel: sha(ROOT / rel) for rel in FREEZE_FILES},
            "config": json.loads(json.dumps(CONFIG)), "s00_system_sha256": hashlib.sha256(S00_SYSTEM.encode()).hexdigest(),
            "s00_tool_sha256": hashlib.sha256(json.dumps(S00_TOOL, sort_keys=True).encode()).hexdigest(),
            "qualification_system_sha256": hashlib.sha256(Q_SYSTEM.encode()).hexdigest(),
            "qualification_contract_sha256": hashlib.sha256(Q_CONTRACT.encode()).hexdigest(),
            "python": sys.version, "hardware": subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string", "hw.memsize"], capture_output=True, text=True).stdout.strip(),
            "runtime_version": subprocess.run([str(SERVER), "--version"], capture_output=True, text=True).stdout.strip()}


def check_freeze(saved, candidate, mode):
    if saved != freeze(candidate, mode):
        raise ValueError("freeze identity changed; refusing model call")


def stop_server(process):
    """Bound termination, then force and reap a server that ignores SIGTERM."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    else:
        process.wait()


def serve(candidate, deadline, log):
    p = identity(candidate)
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            raise RuntimeError("loopback port already in use; refusing ambiguous runtime")
    cmd = [str(SERVER), "--model", str(p), "--alias", p.name, "--host", "127.0.0.1", "--port", str(PORT),
           "--ctx-size", str(CONFIG["context"]), "--parallel", "1", "--gpu-layers", str(CONFIG["gpu_layers"]),
           "--jinja", "--reasoning", CONFIG["reasoning"], "--reasoning-format", CONFIG["reasoning_format"],
           "--no-context-shift", "--no-webui"]
    process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    loaded = time.monotonic()
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"runtime exited {process.returncode}; inspect server log")
            try:
                healthy = api("/health", timeout=2).get("status") == "ok"
            except Exception:
                healthy = False
            if healthy:
                models = api("/v1/models", timeout=5)
                if not any(m.get("id") == p.name for m in models.get("data", [])):
                    raise ValueError("runtime model alias identity mismatch")
                return process, time.monotonic() - loaded, models
            time.sleep(1)
        raise TimeoutError("cold load deadline")
    except BaseException:
        stop_server(process)
        raise


def start_sampling(samples, pid_getter, stop):
    def loop():
        while not stop.is_set():
            samples.append(resource(pid_getter()))
            stop.wait(10)
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    return worker


def smoke(candidate, mode="resource_smoke"):
    global LAST_RAW
    OUT.mkdir(parents=True, exist_ok=True)
    receipt = freeze(candidate, mode)
    run = OUT / f"{mode}-{candidate}-{int(time.time())}"
    run.mkdir()
    (run / "freeze.json").write_text(json.dumps(receipt, indent=2))
    summary = {"candidate": candidate, "mode": mode, "freeze_sha256": sha(run / "freeze.json"), "attempts": [], "resources": {"before": resource()}, "status": "BLOCKED"}
    start = time.monotonic()
    process = None
    stop = threading.Event()
    samples = []
    sampler = start_sampling(samples, lambda: process.pid if process else None, stop)
    with (run / "server.log").open("w") as log:
        try:
            process, load_s, models = serve(candidate, start + 300, log)
            summary["cold_load_s"] = load_s
            summary["runtime_models"] = models
            for label in ("cold", "warm1", "warm2"):
                if label == "warm2" and any(x.get("status") == "PASS" for x in summary["attempts"] if x["label"] == "warm1"):
                    break
                deadline = start + 300 if label == "cold" else min(time.monotonic() + 300, start + 900)
                entry = {"label": label, "before": resource(process.pid)}
                LAST_RAW = None
                t = time.monotonic()
                try:
                    check_freeze(receipt, candidate, mode)
                    result = s00(candidate, deadline)
                    (run / f"{label}.raw.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
                    entry.update({"status": "PASS", "raw_sha256": sha(run / f"{label}.raw.json"),
                                  "usage": [result[x].get("usage") for x in ("first", "second")],
                                  "first_request_s": result["first_request_s"], "second_request_s": result["second_request_s"]})
                except Exception as e:
                    entry.update({"status": "FAIL", "error": f"{type(e).__name__}: {e}"})
                    entry["last_raw"] = LAST_RAW
                entry["wall_s"] = time.monotonic() - t
                entry["after"] = resource(process.pid)
                summary["attempts"].append(entry)
                if label == "cold" and entry["status"] != "PASS":
                    break
            summary["status"] = "PASS" if summary["attempts"] and summary["attempts"][0]["status"] == "PASS" and any(x["status"] == "PASS" for x in summary["attempts"][1:]) else "FAIL"
        except Exception as e:
            summary["error"] = f"{type(e).__name__}: {e}"
        finally:
            stop.set(); sampler.join(timeout=6)
            if process:
                stop_server(process)
                summary["unloaded"] = process.poll() is not None
            summary["resources"]["after"] = resource()
            summary["resources"]["during_discrete_samples"] = samples
            if "cold_load_s" in summary and summary["attempts"]:
                summary["cold_complete_s"] = summary["cold_load_s"] + summary["attempts"][0]["wall_s"]
            summary["first_token_latency"] = "MISSING: non-streaming runtime response"
            summary["reasoning_final_tokens"] = "MISSING unless runtime usage separates them"
            summary["total_wall_s"] = time.monotonic() - start
            (run / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps({"run": str(run), "status": summary["status"], "error": summary.get("error"), "attempts": [{"label": x["label"], "status": x["status"], "error": x.get("error")} for x in summary["attempts"]]}, ensure_ascii=False))


def qualification(candidate, freeze_path, repeat):
    global LAST_RAW
    saved = json.loads(Path(freeze_path).read_text())
    check_freeze(saved, candidate, "qualification")
    if subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip():
        raise ValueError("qualification requires clean committed worktree")
    cases = json.loads(CASES.read_text())["cases"]
    validate_cases(cases)
    run = OUT / f"qualification-{candidate}-{repeat}-{int(time.time())}"
    run.mkdir(parents=True)
    (run / "freeze.json").write_text(json.dumps(saved, indent=2))
    results = []
    with (run / "server.log").open("w") as log:
        process = None
        try:
            process, load_s, models = serve(candidate, time.monotonic() + 300, log)
            for case in cases:
                check_freeze(saved, candidate, "qualification")
                deadline = time.monotonic() + 300
                view = model_view(case)
                messages = [{"role": "system", "content": Q_SYSTEM}, {"role": "user", "content": json.dumps({"model_view": view, "output_contract": json.loads(Q_CONTRACT)}, ensure_ascii=False)}]
                item = {"case": case["id"], "repeat": repeat, "resources_before": resource(process.pid)}
                LAST_RAW = None
                start = time.monotonic()
                try:
                    reply, latency = chat(messages, candidate, CONFIG["qualification_max_tokens"], deadline)
                    reject_truncation(reply)
                    raw = run / f"{case['id']}.raw.json"
                    raw.write_text(json.dumps(reply, ensure_ascii=False, indent=2))
                    item["raw_sha256"] = sha(raw)
                    value = parse_json_reply(reply)
                    item["score"] = score(case, value)
                    item["status"] = "COMPLETE"
                    item["usage"] = reply.get("usage")
                except Exception as e:
                    item["status"] = "FAILED"
                    item["error"] = f"{type(e).__name__}: {e}"
                    item["last_raw"] = LAST_RAW
                    item["stop_batch"] = isinstance(e, (TimeoutError, ConnectionError, URLError))
                item["wall_s"] = time.monotonic() - start
                item["resources_after"] = resource(process.pid)
                results.append(item)
                (run / "summary.json").write_text(json.dumps({"candidate": candidate, "repeat": repeat, "load_s": load_s, "runtime_models": models, "results": results}, ensure_ascii=False, indent=2))
                if item.get("stop_batch"):
                    break
        finally:
            if process:
                stop_server(process)
    print(run)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["debug", "smoke", "freeze", "qualification"])
    parser.add_argument("candidate", choices=MODEL)
    parser.add_argument("--freeze-path")
    parser.add_argument("--repeat", type=int, choices=[0, 1], default=0)
    args = parser.parse_args()
    if args.mode == "smoke":
        smoke(args.candidate)
    elif args.mode == "debug":
        smoke(args.candidate, "compat_debug")
    elif args.mode == "freeze":
        print(json.dumps(freeze(args.candidate, "qualification"), indent=2))
    else:
        if not args.freeze_path:
            parser.error("qualification requires --freeze-path")
        qualification(args.candidate, args.freeze_path, args.repeat)


if __name__ == "__main__":
    main()
