"""Issue #12 Phase 0 only: bounded synthetic S00 compatibility precheck.

This runner has no qualification mode. Raw requests, replies and host samples
remain under ignored .local/issue12; only redacted receipts belong in Git.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib import error, request

from eval.issue10_run import (
    S00_RECOMMENDATIONS, S00_SYSTEM, S00_TOOL, S00_USER,
    gguf_metadata, parse_json_reply,
)

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT.parent / "ada-development/.local/bin/ollama-v0.40.0/llama-server"
RUNTIME_SHA256 = "80700a06a9c5d833066e57c6b1d23466c9a25f809f210dce8b2620212ffbb8fc"
MODELS = {
    "qwen": {
        "name": "Qwen3-4B-Thinking-2507-Q4_K_M.gguf",
        "size": 2497281152,
        "sha256": "ddd52e18200baab281c5c46f70d544ce4d4fe4846eab1608f2fff48a64554212",
        "architecture": "qwen3",
        "revision": "f40adb104d4d44aee52f398b60597c5866a973a3",
    },
    "granite": {
        "name": "granite-4.0-micro-Q4_K_M.gguf",
        "size": 2099502528,
        "sha256": "97c417dcc0534b0737c74016fb2af083cb17c3b51eaac621192d23961b7024eb",
        "architecture": "granite",
        "revision": "ec48475f0c811d812fbfb61975717a9c36eeb652",
    },
}
CONFIG = {
    "context": 8192, "output_tokens_total": 4096, "gpu_layers": 0,
    "parallel": 1, "temperature": 0.6, "top_p": 0.95, "top_k": 20,
    "min_p": 0.0, "repeat_penalty": 1.0, "presence_penalty": 0.0,
    "seed": 1729, "attempt_s": 600, "candidate_s": 1800,
    "cleanup_reserve_s": 60,
    "cold": 1, "warm_max": 1, "retry_max": 1, "sample_s": 5,
    "free_stop_percent": 15, "free_stop_consecutive": 2,
    "swap_delta_stop_mib": 2048,
}
PORT = 18082
BASE = f"http://127.0.0.1:{PORT}"
OUT = ROOT / ".local/issue12"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_manifest(run_dir: Path) -> str:
    """Bind all original local evidence after the final summary is closed."""
    target = run_dir / "manifest.json"
    if target.exists():
        raise FileExistsError(f"refusing to replace evidence manifest: {target}")
    files = {p.name: sha(p) for p in sorted(run_dir.iterdir()) if p.is_file()}
    manifest = {"issue": 12, "mode": "phase0_compat", "created_utc":
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files_sha256": files}
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return sha(target)


def identity(candidate: str) -> tuple[Path, dict]:
    spec = MODELS[candidate]
    path = ROOT / ".local/models/issue12" / spec["name"]
    if not path.is_file() or path.stat().st_size != spec["size"] or sha(path) != spec["sha256"]:
        raise ValueError(f"pinned GGUF identity mismatch: {path}")
    metadata = gguf_metadata(path)
    if metadata["architecture"] != spec["architecture"]:
        raise ValueError(f"embedded GGUF architecture mismatch: {metadata['architecture']}")
    return path, metadata


def host_sample(pid: int | None = None) -> dict:
    # Bound the complete probe cycle; a slow command must not silently turn
    # the approved five-second watchdog cadence into several long timeouts.
    deadline = time.monotonic() + CONFIG["sample_s"]
    commands = {
        "memory_pressure": ["memory_pressure", "-Q"],
        "swap": ["sysctl", "vm.swapusage"],
        "vm_stat": ["vm_stat"],
    }
    if pid is not None:
        commands["rss"] = ["ps", "-o", "rss=", "-p", str(pid)]
    output = {"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    for key, command in commands.items():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            output[key] = "MISSING: sample deadline exceeded"
            continue
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=min(4, remaining))
            output[key] = done.stdout.strip() if done.returncode == 0 else f"MISSING: exit {done.returncode}: {done.stderr.strip()}"
        except (OSError, subprocess.TimeoutExpired) as exc:
            output[key] = f"MISSING: {exc}"
    pressure = re.search(r"System-wide memory free percentage:\s*(\d+)%", output["memory_pressure"])
    swap = re.search(r"used\s*=\s*([\d.]+)M", output["swap"])
    output["free_percent"] = int(pressure.group(1)) if pressure else None
    output["swap_used_mib"] = float(swap.group(1)) if swap else None
    rss = output.get("rss", "")
    output["rss_kib"] = int(rss) if rss.isdigit() else None
    return output


def resource_stop(samples: list[dict], baseline_swap: float | None) -> str | None:
    latest = samples[-1]
    if baseline_swap is not None and latest["swap_used_mib"] is not None:
        if latest["swap_used_mib"] - baseline_swap >= CONFIG["swap_delta_stop_mib"]:
            return "swap_delta_limit"
    n = CONFIG["free_stop_consecutive"]
    if len(samples) >= n and all(
        sample["free_percent"] is not None and sample["free_percent"] <= CONFIG["free_stop_percent"]
        for sample in samples[-n:]
    ):
        return "memory_free_limit"
    if latest["free_percent"] is None or latest["swap_used_mib"] is None:
        return "resource_measurement_unavailable"
    return None


def sample_wait_s(sample_started: float, now: float) -> float:
    return max(0.0, CONFIG["sample_s"] - (now - sample_started))


def stop_server(process: subprocess.Popen) -> dict:
    result = {"pid": process.pid, "terminate": False, "kill": False, "reaped": False}
    if process.poll() is None:
        process.terminate()
        result["terminate"] = True
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            result["kill"] = True
            process.wait(timeout=5)
    else:
        process.wait(timeout=5)
    result["reaped"] = True
    result["returncode"] = process.returncode
    return result


def api(path: str, payload: dict | None, timeout: float) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    with request.urlopen(req, timeout=max(0.001, timeout)) as response:
        return json.load(response)


def response_usage(reply: dict) -> dict:
    usage = reply.get("usage") or {}
    choice = (reply.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    details = usage.get("completion_tokens_details") or {}
    return {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "reasoning_tokens": details.get("reasoning_tokens"),
        "reasoning_content_chars": len(msg["reasoning_content"]) if isinstance(msg.get("reasoning_content"), str) else None,
        "finish_reason": choice.get("finish_reason"),
        "message_keys": sorted(msg),
    }


def checked_reply(reply: dict) -> None:
    if len(reply.get("choices") or []) != 1:
        raise ValueError("expected one response choice")
    if reply["choices"][0].get("finish_reason") == "length" or reply.get("truncated"):
        raise ValueError("PROTOCOL_BLOCKED: generation or context truncated")
    usage = reply.get("usage") or {}
    if usage.get("total_tokens", 0) > CONFIG["context"]:
        raise ValueError("PROTOCOL_BLOCKED: context exceeded")


def validate_tool_reply(reply: dict) -> dict:
    checked_reply(reply)
    message = reply["choices"][0]["message"]
    if message.get("content") not in (None, ""):
        raise ValueError("tool call accompanied by contract-external content")
    calls = message.get("tool_calls") or []
    if len(calls) != 1 or calls[0].get("function", {}).get("name") != "inspect_schema":
        raise ValueError("exactly one inspect_schema call required")
    arguments = json.loads(calls[0]["function"]["arguments"])
    if arguments != {"source": "synthetic_orders"}:
        raise ValueError("invalid inspect_schema arguments")
    if not isinstance(calls[0].get("id"), str) or not calls[0]["id"]:
        raise ValueError("missing tool call id")
    return message


def validate_final_reply(reply: dict) -> dict:
    checked_reply(reply)
    value = parse_json_reply(reply)  # Shared final hard gate with Issue #10.
    if (set(value) != {"source", "fields", "evidence_ids", "recommendation"}
        or value["source"] != "synthetic_orders"
        or value["fields"] != ["customer_id", "order_id"]
        or value["evidence_ids"] != ["S1"]
        or not isinstance(value["recommendation"], str)
        or value["recommendation"] not in S00_RECOMMENDATIONS):
        raise ValueError("invalid S00 final contract")
    return value


def send_chat(run: Path, label: str, step: str, messages: list[dict], tools: list[dict] | None,
              max_tokens: int, deadline: float, abort: threading.Event) -> tuple[dict, dict]:
    if abort.is_set() or time.monotonic() >= deadline:
        raise TimeoutError("resource stop or attempt deadline before request")
    payload = {
        "model": run.name.split("-", 1)[0], "messages": messages, "stream": False,
        "temperature": CONFIG["temperature"], "top_p": CONFIG["top_p"],
        "top_k": CONFIG["top_k"], "min_p": CONFIG["min_p"],
        "repeat_penalty": CONFIG["repeat_penalty"],
        "presence_penalty": CONFIG["presence_penalty"], "seed": CONFIG["seed"],
        "max_tokens": max_tokens,
    }
    if tools is not None:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    request_path = run / f"{label}-{step}-request.json"
    response_path = run / f"{label}-{step}-response.json"
    request_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    started = time.monotonic()
    # The HTTP worker is daemonized so a resource stop is observed promptly
    # even when a non-streaming response remains blocked in urlopen.
    outcome: dict = {}
    done = threading.Event()
    def worker() -> None:
        try:
            outcome["reply"] = api("/v1/chat/completions", payload, deadline - started)
        except BaseException as exc:
            outcome["error"] = exc
        finally:
            done.set()
    threading.Thread(target=worker, daemon=True).start()
    while not done.is_set():
        if abort.is_set():
            raise RuntimeError("resource stop during request")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("complete S00 attempt deadline")
        done.wait(min(0.25, remaining))
    if abort.is_set():
        raise RuntimeError("resource stop during request")
    if time.monotonic() > deadline:
        raise TimeoutError("complete S00 attempt deadline")
    if "error" in outcome:
        exc = outcome["error"]
        if isinstance(exc, error.HTTPError):
            (run / f"{label}-{step}-http-error.txt").write_bytes(exc.read())
        raise exc
    reply = outcome["reply"]
    response_path.write_text(json.dumps(reply, ensure_ascii=False, indent=2))
    meta = {"request_sha256": sha(request_path), "response_sha256": sha(response_path),
            "wall_s": time.monotonic() - started, "usage": response_usage(reply)}
    if abort.is_set():
        raise RuntimeError("resource stop during request")
    return reply, meta


def s00(run: Path, label: str, deadline: float, abort: threading.Event) -> dict:
    messages = [{"role": "system", "content": S00_SYSTEM}, {"role": "user", "content": S00_USER}]
    first, first_meta = send_chat(run, label, "tool", messages, [S00_TOOL], CONFIG["output_tokens_total"], deadline, abort)
    first_msg = validate_tool_reply(first)
    first_tokens = first_meta.get("usage", {}).get("completion_tokens")
    if type(first_tokens) is not int or not 0 <= first_tokens < CONFIG["output_tokens_total"]:
        raise ValueError("PROTOCOL_BLOCKED: first call consumed or did not report output budget")
    calls = first_msg["tool_calls"]
    tool_result = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
                   "evidence_id": "S1", "read_only": True}
    messages.extend([first_msg, {"role": "tool", "tool_call_id": calls[0]["id"],
                                 "content": json.dumps(tool_result)}])
    remaining = CONFIG["output_tokens_total"] - first_tokens
    second, second_meta = send_chat(run, label, "final", messages, None, remaining, deadline, abort)
    second_tokens = second_meta.get("usage", {}).get("completion_tokens")
    if type(second_tokens) is not int or not 0 <= second_tokens <= remaining:
        raise ValueError("PROTOCOL_BLOCKED: final output token budget unverified or exceeded")
    value = validate_final_reply(second)
    return {"tool": first_meta, "final": second_meta, "parsed_sha256": hashlib.sha256(
        json.dumps(value, sort_keys=True).encode()).hexdigest(), "remaining_output_tokens": remaining,
        "recommendation": value["recommendation"]}


def run(candidate: str) -> dict:
    path, metadata = identity(candidate)
    if not SERVER.is_file():
        raise FileNotFoundError(f"approved native runtime missing: {SERVER}")
    runtime_sha = sha(SERVER)
    if runtime_sha != RUNTIME_SHA256:
        raise ValueError(f"approved native runtime SHA256 mismatch: {runtime_sha}")
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            raise RuntimeError("localhost port occupied; refusing ambiguous server")
    OUT.mkdir(parents=True, exist_ok=True)
    run_dir = OUT / f"{candidate}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{uuid.uuid4().hex[:8]}"
    run_dir.mkdir()
    baseline = host_sample()
    summary = {"issue": 12, "mode": "phase0_compat", "candidate": candidate,
               "model": {"name": path.name, "size": path.stat().st_size,
                         "sha256": MODELS[candidate]["sha256"], "revision": MODELS[candidate]["revision"],
                         "gguf_metadata": metadata},
               "runtime_sha256": runtime_sha, "config": CONFIG,
               "baseline": {k: baseline[k] for k in ("utc", "free_percent", "swap_used_mib")},
               "attempts": [], "status": "BLOCKED"}
    (run_dir / "baseline.json").write_text(json.dumps(baseline, indent=2))
    baseline_swap = baseline["swap_used_mib"]
    if baseline["free_percent"] is None or baseline_swap is None:
        summary["error"] = "resource baseline unavailable"
        (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
        write_manifest(run_dir)
        return summary
    abort = threading.Event()
    sampler_done = threading.Event()
    process: subprocess.Popen | None = None
    samples: list[dict] = []
    stop_reason: list[str] = []
    cleanup_lock = threading.Lock()
    cleanup_result: dict = {}
    def cleanup() -> dict | None:
        with cleanup_lock:
            if process is None:
                return None
            if "result" not in cleanup_result:
                cleanup_result["result"] = stop_server(process)
            return cleanup_result["result"]
    def sampler() -> None:
        while not sampler_done.is_set():
            sample_started = time.monotonic()
            sample = host_sample(process.pid if process is not None else None)
            samples.append(sample)
            reason = resource_stop(samples, baseline_swap)
            if reason and not abort.is_set():
                stop_reason.append(reason)
                abort.set()
                if process is not None:
                    try:
                        cleanup()
                    except BaseException as exc:
                        cleanup_result["error"] = f"{type(exc).__name__}: {exc}"
            sampler_done.wait(sample_wait_s(sample_started, time.monotonic()))
    thread = threading.Thread(target=sampler, daemon=True)
    start = time.monotonic()
    total_deadline = start + CONFIG["candidate_s"] - CONFIG["cleanup_reserve_s"]
    thread.start()
    cmd = [str(SERVER), "--model", str(path), "--alias", candidate,
           "--host", "127.0.0.1", "--port", str(PORT),
           "--ctx-size", str(CONFIG["context"]), "--parallel", "1",
           "--gpu-layers", "0", "--jinja", "--no-context-shift", "--no-webui",
           "--reasoning", "on" if candidate == "qwen" else "off"]
    if candidate == "qwen":
        cmd += ["--reasoning-format", "deepseek"]
    summary["server_args"] = cmd[3:]
    try:
        with (run_dir / "server.log").open("w") as log:
            if abort.is_set():
                raise RuntimeError(f"resource stop before server start: {stop_reason[0]}")
            process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            cold_deadline = min(start + CONFIG["attempt_s"] - CONFIG["cleanup_reserve_s"], total_deadline)
            ready = False
            while not abort.is_set():
                remaining = cold_deadline - time.monotonic()
                if remaining <= 0.001:
                    break
                if process.poll() is not None:
                    raise RuntimeError(f"runtime exited {process.returncode}; inspect local server.log")
                try:
                    health = api("/health", None, min(2, remaining))
                    if health.get("status") == "ok":
                        remaining = cold_deadline - time.monotonic()
                        if remaining <= 0.001:
                            break
                        models = api("/v1/models", None, min(5, remaining))
                        if not any(x.get("id") == candidate for x in models.get("data", [])):
                            raise ValueError("runtime model alias mismatch")
                        summary["runtime_model_ids"] = [x.get("id") for x in models.get("data", [])]
                        summary["cold_load_s"] = time.monotonic() - start
                        ready = True
                        break
                except (OSError, error.URLError, TimeoutError):
                    pass
                remaining = cold_deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(1, remaining))
            if not ready:
                raise TimeoutError("cold load deadline or resource stop")
            for label in ("cold", "warm"):
                if label == "warm" and summary["attempts"][0]["status"] != "PASS":
                    break
                deadline = cold_deadline if label == "cold" else min(
                    time.monotonic() + CONFIG["attempt_s"] - CONFIG["cleanup_reserve_s"], total_deadline)
                item = {"label": label}
                attempt_start = time.monotonic()
                try:
                    item.update(s00(run_dir, label, deadline, abort))
                    item["status"] = "PASS"
                except BaseException as exc:
                    item["status"] = "FAIL"
                    item["error"] = f"{type(exc).__name__}: {exc}"
                item["wall_s"] = time.monotonic() - attempt_start
                summary["attempts"].append(item)
                (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
                if item["status"] != "PASS" or abort.is_set():
                    break
            summary["status"] = "PRECHECK_PASS" if not abort.is_set() and len(summary["attempts"]) == 2 and all(
                x["status"] == "PASS" for x in summary["attempts"]) else "FAIL"
    except BaseException as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"
        summary["status"] = "FAIL"
    finally:
        sampler_done.set()
        thread.join(timeout=CONFIG["cleanup_reserve_s"] + CONFIG["sample_s"] + 5)
        if process is not None:
            try:
                summary["unload"] = cleanup()
            except BaseException as exc:
                summary["unload_error"] = f"{type(exc).__name__}: {exc}"
                summary["status"] = "FAIL"
        if "error" in cleanup_result:
            summary["unload_error"] = cleanup_result["error"]
            summary["status"] = "FAIL"
        (run_dir / "samples.json").write_text(json.dumps(samples, ensure_ascii=False, indent=2))
        summary["samples_sha256"] = sha(run_dir / "samples.json")
        summary["server_log_sha256"] = sha(run_dir / "server.log") if (run_dir / "server.log").exists() else None
        summary["raw_file_sha256"] = {
            p.name: sha(p) for p in sorted(run_dir.iterdir())
            if p.name.endswith(("-request.json", "-response.json", "-http-error.txt"))
        }
        summary["resource_stop_reason"] = stop_reason[0] if stop_reason else None
        if stop_reason:
            summary["status"] = "FAIL"
        summary["after"] = {k: v for k, v in host_sample().items() if k in ("utc", "free_percent", "swap_used_mib")}
        summary["sample_count"] = len(samples)
        summary["sampled_free_percent_min"] = min((x["free_percent"] for x in samples if x["free_percent"] is not None), default=None)
        summary["sampled_swap_used_mib_max"] = max((x["swap_used_mib"] for x in samples if x["swap_used_mib"] is not None), default=None)
        summary["sampled_rss_kib_max"] = max((x["rss_kib"] for x in samples if x["rss_kib"] is not None), default=None)
        summary["total_wall_s"] = time.monotonic() - start
        summary["measurement_note"] = "5-second discrete host samples, not continuous peaks; non-streaming API has no first-token latency"
        summary["first_token_latency"] = None
        (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
        write_manifest(run_dir)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["inspect", "run"])
    parser.add_argument("candidate", choices=MODELS)
    args = parser.parse_args()
    if args.mode == "inspect":
        path, metadata = identity(args.candidate)
        print(json.dumps({"path": str(path), "size": path.stat().st_size,
                          "sha256": MODELS[args.candidate]["sha256"], "metadata": metadata}, indent=2))
    else:
        result = run(args.candidate)
        print(json.dumps({k: result.get(k) for k in ("candidate", "status", "error", "resource_stop_reason", "attempts", "total_wall_s")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
