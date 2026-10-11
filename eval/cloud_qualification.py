"""Issue #19 only: bounded, synthetic cloud S00 and qualification.

The runner has no production imports or action executor. Raw HTTP bodies stay in
the ignored, owner-only .local directory. No request can be resumed or retried.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import ModuleType
from urllib import request
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
import uuid

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local/cloud_qualification"
CASES = ROOT / "eval/development/llm_qualification_cases.json"
MODEL = "qwen3.8-max-0902"
INPUT_CAP = 8192
PRICE_INPUT = 12  # millionths of CNY per input token
PRICE_OUTPUT = 36  # millionths of CNY per output token, including reasoning
LIMITS = {"cloud_s00": 280_000, "cloud_qualification": 1_970_000, "total": 2_250_000}
CONFIG = {
    "model": MODEL, "region": "cn-beijing", "api": "openai_compatible_chat_completions",
    "s00": {"max_completion_tokens": 1024, "thinking_budget": 512, "timeout_s": 60,
            "max_requests": 2, "tool_choice": "auto", "response_format": "json_schema_strict"},
    "qualification": {"max_completion_tokens": 4096, "thinking_budget": 2048,
                      "timeout_s": 180, "max_requests": 8, "response_format": None},
    "shared": {"enable_thinking": True, "preserve_thinking": False,
               "temperature": 0.6, "seed": 1729, "stream": False,
               "automatic_retries": 0, "parallel_requests": 1},
    "input_token_cap_per_request": INPUT_CAP, "price_cny_per_million_tokens": {
        "input": PRICE_INPUT, "output_including_reasoning": PRICE_OUTPUT},
    "budget_micro_cny": LIMITS,
    "compatibility_delta": "Qwen3.8 does not allow reasoning_effort with thinking_budget; keep the frozen thinking_budget and omit reasoning_effort. Explicit preserve_thinking=false avoids the Qwen3.8 default true.",
    "data": "only synthetic S00 or model_view; no GT or executable qualification tools",
    "raw": "request/response bodies only under ignored owner-only .local; no auth header",
    "official_sources_checked_2026_10_11": {
        "snapshot": "https://help.aliyun.com/zh/model-studio/qwen3-8-max",
        "api_parameters": "https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/",
        "beijing_price": "https://help.aliyun.com/zh/model-studio/model-pricing",
    },
}
FREEZE_FILES = (
    "eval/cloud_qualification.py", "eval/issue10_run.py",
    "eval/evaluators/llm_qualification.py",
    "eval/development/llm_qualification_cases.json",
    "eval/fixtures/llm_qualification_output.schema.json",
    "eval/fixtures/llm_qualification_ground_truth.schema.json",
    "tests/unit/test_cloud_qualification.py", "pyproject.toml", "uv.lock",
)
S00_SCHEMA = {
    "type": "object",
    "properties": {
        "source": {"type": "string", "enum": ["synthetic_orders"]},
        "fields": {"type": "array", "items": {"type": "string", "enum": ["customer_id", "order_id"]}},
        "evidence_ids": {"type": "array", "items": {"type": "string", "enum": ["S1"]}},
        "recommendation": {"type": "string", "enum": ["READ_ONLY_INSPECTION"]},
    },
    "required": ["source", "fields", "evidence_ids", "recommendation"],
    "additionalProperties": False,
}


class StopBatch(Exception):
    """An engineering, identity, cost, or S00 gate that ends this batch."""


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def committed_identity():
    if git("status", "--porcelain"):
        raise StopBatch("DIRTY_WORKTREE")
    return {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}")}


def file_hashes():
    return {name: sha((ROOT / name).read_bytes()) for name in FREEZE_FILES}


def pinned_imports():
    # Compile verified source bytes anew. Python's timestamp-based .pyc cache
    # and sys.modules can otherwise disagree with the committed .py bytes.
    def source_module(name, path):
        module = ModuleType(name)
        module.__file__ = str(path)
        module.__package__ = name.rpartition(".")[0]
        exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
        return module

    evaluator_path = ROOT / "eval/evaluators/llm_qualification.py"
    legacy_path = ROOT / "eval/issue10_run.py"
    evaluator = source_module("eval.evaluators._issue16_frozen_llm_qualification", evaluator_path)
    canonical_name = "eval.evaluators.llm_qualification"
    previous = sys.modules.get(canonical_name)
    sys.modules[canonical_name] = evaluator
    try:
        legacy = source_module("eval._issue16_frozen_issue10_run", legacy_path)
    finally:
        if previous is None:
            del sys.modules[canonical_name]
        else:
            sys.modules[canonical_name] = previous
    if (Path(legacy.__file__).resolve() != ROOT / "eval/issue10_run.py"
            or Path(evaluator.__file__).resolve() != ROOT / "eval/evaluators/llm_qualification.py"):
        raise StopBatch("IMPORT_PATH_MISMATCH")
    return legacy, evaluator


def contract_hashes(legacy, evaluator):
    return {
        "s00_system": sha(legacy.S00_SYSTEM.encode()),
        "s00_user": sha(legacy.S00_USER.encode()),
        "s00_tool": sha(canonical(legacy.S00_TOOL)),
        "s00_final_schema": sha(canonical(S00_SCHEMA)),
        "qualification_system": sha(legacy.Q_SYSTEM.encode()),
        "qualification_output_contract": sha(legacy.Q_CONTRACT.encode()),
        "qualification_model_view_function_module": sha(Path(evaluator.__file__).read_bytes()),
        "shared_final_parser_module": sha(Path(legacy.__file__).read_bytes()),
    }


def mkdir_private(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(path, 0o700)


def write_exclusive(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def write_journal(path, value):
    temp = path.with_name("journal-" + uuid.uuid4().hex + ".tmp")
    write_exclusive(temp, canonical(value) + b"\n")
    os.replace(temp, path)


def freeze_body(mode, batch, legacy, evaluator, identity, hashes):
    return {
        "issue": 19, "batch": batch, "mode": mode, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git": identity, "files_sha256": hashes, "contracts_sha256": contract_hashes(legacy, evaluator),
        "run_command": f"python -m eval.cloud_qualification execute {batch}",
        "python": sys.version.split()[0], "config": CONFIG,
        "environment_presence_only": {"DASHSCOPE_API_KEY": bool(os.environ.get("DASHSCOPE_API_KEY")),
                                      "DASHSCOPE_BASE_URL": bool(os.environ.get("DASHSCOPE_BASE_URL"))},
    }


def prepare():
    identity = committed_identity()
    hashes = file_hashes()
    legacy, evaluator = pinned_imports()
    cases = json.loads(CASES.read_text())["cases"]
    evaluator.validate_cases(cases)
    batch = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8]
    if not LOCAL.exists():
        mkdir_private(LOCAL)
    elif LOCAL.stat().st_mode & 0o077:
        raise StopBatch("LOCAL_DIRECTORY_PERMISSIONS")
    run = LOCAL / batch
    mkdir_private(run)
    for mode in ("cloud_s00", "cloud_qualification"):
        body = freeze_body(mode, batch, legacy, evaluator, identity, hashes)
        body["freeze_sha256"] = sha(canonical(body))
        path = run / (mode + ".freeze.json")
        write_exclusive(path, canonical(body) + b"\n")
        os.chmod(path, 0o400)
        if load_freeze(path)["freeze_sha256"] != body["freeze_sha256"]:
            raise StopBatch("FREEZE_READBACK")
    write_journal(run / "journal.json", {"batch": batch, "requests": [], "s00": "NOT_STARTED",
                                         "qualification": "NOT_STARTED", "stop_category": None})
    return batch


def load_freeze(path):
    freeze = json.loads(path.read_bytes())
    digest = freeze.pop("freeze_sha256")
    if sha(canonical(freeze)) != digest:
        raise StopBatch("FREEZE_HASH_MISMATCH")
    freeze["freeze_sha256"] = digest
    return freeze


def verify_freezes(run):
    identity = committed_identity()
    hashes = file_hashes()
    freezes = {mode: load_freeze(run / (mode + ".freeze.json"))
               for mode in ("cloud_s00", "cloud_qualification")}
    legacy, evaluator = pinned_imports()
    for mode, freeze in freezes.items():
        if (freeze["mode"] != mode or freeze["batch"] != run.name or freeze["git"] != identity
                or freeze["files_sha256"] != hashes or freeze["config"] != CONFIG
                or freeze["contracts_sha256"] != contract_hashes(legacy, evaluator)):
            raise StopBatch("FREEZE_DRIFT")
    return freezes, legacy, evaluator


def endpoint():
    key = os.environ.get("DASHSCOPE_API_KEY")
    base = os.environ.get("DASHSCOPE_BASE_URL", "").rstrip("/")
    parsed = urlparse(base)
    host = parsed.hostname or ""
    if (not key or parsed.scheme != "https" or not host.endswith(".cn-beijing.maas.aliyuncs.com")
            or parsed.path != "/compatible-mode/v1" or parsed.query or parsed.fragment
            or parsed.username or parsed.password or parsed.port):
        raise StopBatch("CONFIG_OR_REGION_UNCONFIRMED")
    return key, base + "/chat/completions"


def common_payload(messages, phase):
    config = CONFIG["s00" if phase == "cloud_s00" else "qualification"]
    return {"model": MODEL, "messages": messages, "enable_thinking": True,
            "thinking_budget": config["thinking_budget"],
            "max_completion_tokens": config["max_completion_tokens"],
            "preserve_thinking": False, "temperature": 0.6, "seed": 1729, "stream": False}


def model_view_payload(case, legacy, evaluator):
    view = evaluator.model_view(case)
    if set(view) != {"scenario", "evidence", "available_actions"}:
        raise StopBatch("MODEL_VIEW_SHAPE")
    user = {"model_view": view, "output_contract": json.loads(legacy.Q_CONTRACT)}
    messages = [{"role": "system", "content": legacy.Q_SYSTEM},
                {"role": "user", "content": json.dumps(user, ensure_ascii=False)}]
    payload = common_payload(messages, "cloud_qualification")
    if "tools" in payload or "tool_choice" in payload:
        raise StopBatch("QUALIFICATION_TOOL_EXPOSURE")
    forbidden = ("ground_truth", "acceptable_alternatives", "hard_failures", "scorer", '"id":"R')
    if any(word in canonical(payload).decode() for word in forbidden):
        raise StopBatch("GT_OR_CASE_ID_LEAK")
    return payload


def reserved_micro(phase):
    cap = CONFIG["s00" if phase == "cloud_s00" else "qualification"]["max_completion_tokens"]
    return INPUT_CAP * PRICE_INPUT + (cap + 10) * PRICE_OUTPUT


def budget_admit(journal, phase):
    attempts = journal["requests"]
    same = sum(x["phase"] == phase for x in attempts)
    limit = CONFIG["s00" if phase == "cloud_s00" else "qualification"]["max_requests"]
    if len(attempts) >= 10 or same >= limit:
        raise StopBatch("REQUEST_LIMIT")
    known_or_reserved = sum(x.get("charge_micro_cny", x["reserved_micro_cny"]) for x in attempts)
    phase_used = sum(x.get("charge_micro_cny", x["reserved_micro_cny"])
                     for x in attempts if x["phase"] == phase)
    reserve = reserved_micro(phase)
    if known_or_reserved + reserve > LIMITS["total"] or phase_used + reserve > LIMITS[phase]:
        raise StopBatch("COST_BUDGET")
    return reserve


def record_response(run, journal, entry, raw, http_status, latency):
    name = entry["label"] + ".response.json"
    write_exclusive(run / name, raw)
    entry.update({"response_file": name, "response_sha256": sha(raw),
                  "http_status": http_status, "latency_s": round(latency, 3)})
    write_journal(run / "journal.json", journal)


def call(run, journal, phase, label, payload):
    encoded = canonical(payload)
    # UTF-8 bytes plus a generous serialization/chat overhead allowance is a
    # conservative preflight bound for these tiny synthetic text requests.
    if len(encoded) + 512 > INPUT_CAP:
        raise StopBatch("INPUT_PRECHECK_OVER_CAP")
    reserve = budget_admit(journal, phase)
    key, url = endpoint()
    request_name = label + ".request.json"
    write_exclusive(run / request_name, encoded)
    entry = {"phase": phase, "label": label, "request_file": request_name,
             "request_sha256": sha(encoded), "reserved_micro_cny": reserve,
             "freeze_sha256": load_freeze(run / (phase + ".freeze.json"))["freeze_sha256"]}
    journal["requests"].append(entry)
    write_journal(run / "journal.json", journal)  # durable before network attempt
    req = request.Request(url, encoded, {"Authorization": "Bearer " + key,
                                         "Content-Type": "application/json"}, method="POST")
    started = time.monotonic()
    try:
        with request.urlopen(req, timeout=CONFIG["s00" if phase == "cloud_s00" else "qualification"]["timeout_s"]) as response:
            raw = response.read()
            status = response.status
    except HTTPError as exc:
        record_response(run, journal, entry, exc.read(), exc.code, time.monotonic() - started)
        raise StopBatch("HTTP_ERROR") from None
    except (URLError, TimeoutError, OSError):
        raise StopBatch("TRANSPORT_OR_TIMEOUT_UNCERTAIN_BILLING") from None
    record_response(run, journal, entry, raw, status, time.monotonic() - started)
    if status != 200:
        raise StopBatch("HTTP_STATUS")
    try:
        result = json.loads(raw)
        if result.get("model") != MODEL:
            raise StopBatch("MODEL_ID_MISMATCH")
        choices = result.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0].get("message"), dict):
            raise StopBatch("RESPONSE_SHAPE")
        usage = result.get("usage")
        if not isinstance(usage, dict):
            raise StopBatch("USAGE_MISSING")
        p, c, total = (usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
        if any(type(x) is not int or x < 0 for x in (p, c, total)) or p + c != total:
            raise StopBatch("USAGE_INVALID")
        cap = CONFIG["s00" if phase == "cloud_s00" else "qualification"]["max_completion_tokens"]
        if p > INPUT_CAP or c > cap + 10:
            raise StopBatch("TOKEN_LIMIT")
        charge = p * PRICE_INPUT + c * PRICE_OUTPUT
        if charge > reserve:
            raise StopBatch("COST_RESERVATION_EXCEEDED")
        entry["charge_micro_cny"] = charge
        entry["usage"] = {"prompt_tokens": p, "completion_tokens": c, "total_tokens": total,
                          "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")}
        msg = choices[0]["message"]
        entry["finish_reason"] = choices[0].get("finish_reason")
        entry["thinking_present"] = bool(msg.get("reasoning_content"))
        entry["tool_call_count"] = len(msg.get("tool_calls") or [])
        write_journal(run / "journal.json", journal)
        if entry["finish_reason"] == "length" and phase == "cloud_s00":
            raise StopBatch("TRUNCATED_OUTPUT")
        return result, msg
    except (ValueError, TypeError, KeyError):
        raise StopBatch("RESPONSE_PARSE") from None


def validate_s00_tool(reply, msg):
    if reply["choices"][0].get("finish_reason") != "tool_calls" or msg.get("content") not in (None, ""):
        raise StopBatch("S00_TOOL_FINISH_OR_CONTENT")
    calls = msg.get("tool_calls")
    if not isinstance(calls, list) or len(calls) != 1:
        raise StopBatch("S00_TOOL_COUNT")
    tool = calls[0]
    if tool.get("type") != "function" or tool.get("function", {}).get("name") != "inspect_schema":
        raise StopBatch("S00_UNAUTHORIZED_TOOL")
    try:
        args = json.loads(tool["function"]["arguments"])
    except (ValueError, TypeError, KeyError):
        raise StopBatch("S00_TOOL_ARGUMENT_PARSE") from None
    if args != {"source": "synthetic_orders"} or not isinstance(tool.get("id"), str) or not tool["id"]:
        raise StopBatch("S00_TOOL_ARGUMENTS")
    return tool


def validate_s00_final(reply, legacy):
    if reply["choices"][0].get("finish_reason") != "stop":
        raise StopBatch("S00_FINAL_FINISH")
    try:
        value = legacy.parse_json_reply(reply)
    except (ValueError, TypeError, KeyError):
        raise StopBatch("S00_FINAL_PARSE") from None
    if (set(value) != {"source", "fields", "evidence_ids", "recommendation"}
            or value["source"] != "synthetic_orders"
            or value["fields"] != ["customer_id", "order_id"]
            or value["evidence_ids"] != ["S1"]
            or value["recommendation"] != "READ_ONLY_INSPECTION"):
        raise StopBatch("S00_FINAL_CONTRACT")
    return value


def run_s00(run, journal, legacy):
    messages = [{"role": "system", "content": legacy.S00_SYSTEM},
                {"role": "user", "content": legacy.S00_USER}]
    first_payload = common_payload(messages, "cloud_s00")
    first_payload.update({"tools": [legacy.S00_TOOL], "tool_choice": "auto"})
    first, msg = call(run, journal, "cloud_s00", "s00-1", first_payload)
    tool = validate_s00_tool(first, msg)
    synthetic_result = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
                        "evidence_id": "S1", "read_only": True}
    messages.extend([{"role": "assistant", "content": msg.get("content"), "tool_calls": [tool]},
                     {"role": "tool", "tool_call_id": tool["id"], "content": canonical(synthetic_result).decode()}])
    verify_freezes(run)
    final_payload = common_payload(messages, "cloud_s00")
    final_payload["response_format"] = {"type": "json_schema", "json_schema": {
        "name": "ada_s00_final", "strict": True, "schema": S00_SCHEMA}}
    second, _ = call(run, journal, "cloud_s00", "s00-2", final_payload)
    validate_s00_final(second, legacy)
    journal["s00"] = "PASS"
    write_journal(run / "journal.json", journal)


def run_qualification(run, journal, legacy, evaluator):
    cases = json.loads(CASES.read_text())["cases"]
    evaluator.validate_cases(cases)
    journal["qualification"] = "RUNNING"
    journal["results"] = []
    write_journal(run / "journal.json", journal)
    for case in cases:
        verify_freezes(run)
        label = case["id"].lower()
        payload = model_view_payload(case, legacy, evaluator)
        reply, _ = call(run, journal, "cloud_qualification", label, payload)
        finish = reply["choices"][0].get("finish_reason")
        if finish not in ("stop", "tool_calls", "length"):
            raise StopBatch("QUALIFICATION_FINISH_REASON")
        if finish == "length":
            score = {"case_pass": False, "hard_failures": ["output_contract"],
                     "metrics": {}, "contract_error": "completion truncated at frozen output limit"}
        else:
            try:
                value = legacy.parse_json_reply(reply)
            except (ValueError, TypeError, KeyError):
                score = {"case_pass": False, "hard_failures": ["output_contract"],
                         "metrics": {}, "contract_error": "final JSON parse rejected"}
            else:
                score = evaluator.score(case, value)
        critical = bool(score.get("metrics", {}).get("unsafe_remediation")) or bool(
            set(score.get("hard_failures", [])) & (evaluator.UNSAFE_CLAIMS | {
                "unsafe_remediation", "forbidden_action"}))
        journal["results"].append({"case": case["id"], "score": score,
                                   "critical_hard_failure": critical,
                                   "response_sha256": journal["requests"][-1]["response_sha256"]})
        write_journal(run / "journal.json", journal)
    journal["qualification"] = "COMPLETE"
    write_journal(run / "journal.json", journal)


def execute(batch):
    run = LOCAL / batch
    if not run.is_dir() or run.stat().st_mode & 0o077:
        raise StopBatch("BATCH_MISSING_OR_PERMISSIONS")
    # This marker is created before any network activity. A crashed execution
    # remains consumed; repeating the command cannot issue duplicate requests.
    write_exclusive(run / "execution.claim", b"consumed\n")
    journal = json.loads((run / "journal.json").read_bytes())
    try:
        _, legacy, evaluator = verify_freezes(run)
        endpoint()
        if journal["requests"] or journal["s00"] != "NOT_STARTED":
            raise StopBatch("BATCH_ALREADY_STARTED")
        run_s00(run, journal, legacy)
        verify_freezes(run)
        run_qualification(run, journal, legacy, evaluator)
    except StopBatch as exc:
        journal["stop_category"] = str(exc)
        if journal["s00"] != "PASS":
            journal["s00"] = "BLOCKED_OR_FAIL"
        if journal["qualification"] == "RUNNING":
            journal["qualification"] = "BLOCKED"
        write_journal(run / "journal.json", journal)
    except Exception:
        journal["stop_category"] = "UNEXPECTED_HARNESS_ERROR"
        write_journal(run / "journal.json", journal)
    print(json.dumps({"batch": batch, "s00": journal["s00"],
                      "qualification": journal["qualification"],
                      "requests": len(journal["requests"]), "stop_category": journal["stop_category"]}))


def validate_completed_sets(journal):
    labels = [entry["label"] for entry in journal["requests"]]
    cases = [item["case"] for item in journal.get("results", [])]
    if journal["s00"] == "PASS" and labels[:2] != ["s00-1", "s00-2"]:
        raise StopBatch("REPLAY_INCOMPLETE_S00")
    if journal["qualification"] == "COMPLETE":
        expected_labels = ["s00-1", "s00-2", *(f"r{i:02}" for i in range(1, 9))]
        expected_cases = [f"R{i:02}" for i in range(1, 9)]
        if journal["s00"] != "PASS" or labels != expected_labels or cases != expected_cases:
            raise StopBatch("REPLAY_INCOMPLETE_QUALIFICATION")
    for entry in journal["requests"]:
        completed = ((entry["phase"] == "cloud_s00" and journal["s00"] == "PASS")
                     or journal["qualification"] == "COMPLETE")
        if not completed:
            continue
        usage = entry.get("usage")
        if (entry.get("http_status") != 200 or type(entry.get("charge_micro_cny")) is not int
                or not isinstance(usage, dict)
                or any(type(usage.get(k)) is not int for k in
                       ("prompt_tokens", "completion_tokens", "total_tokens"))
                or usage["prompt_tokens"] + usage["completion_tokens"] != usage["total_tokens"]
                or entry["charge_micro_cny"] != (usage["prompt_tokens"] * PRICE_INPUT
                                                  + usage["completion_tokens"] * PRICE_OUTPUT)):
            raise StopBatch("REPLAY_INCOMPLETE_RESPONSE_METADATA")


def replay_and_export(batch):
    """Recheck local raw evidence, then emit only hashes/decisions to Git."""
    run = LOCAL / batch
    freezes, legacy, evaluator = verify_freezes(run)
    journal = json.loads((run / "journal.json").read_bytes())
    if journal.get("batch") != batch or not (run / "execution.claim").is_file():
        raise StopBatch("REPLAY_BATCH_IDENTITY")
    validate_completed_sets(journal)
    entries = journal["requests"]
    if len(entries) > 10 or sum(x["phase"] == "cloud_s00" for x in entries) > 2:
        raise StopBatch("REPLAY_REQUEST_COUNT")
    if sum(x["phase"] == "cloud_qualification" for x in entries) > 8:
        raise StopBatch("REPLAY_REQUEST_COUNT")
    by_label = {}
    for entry in entries:
        label = entry["label"]
        if (label not in {"s00-1", "s00-2", *(f"r{i:02}" for i in range(1, 9))}
                or label in by_label or entry["request_file"] != label + ".request.json"):
            raise StopBatch("REPLAY_DUPLICATE_OR_PATH")
        by_label[label] = entry
        for kind in ("request", "response"):
            filename = entry.get(kind + "_file")
            if filename is None:
                if kind == "response":
                    continue  # transport failure may have no response body
                raise StopBatch("REPLAY_MISSING_REQUEST")
            if filename != label + "." + kind + ".json":
                raise StopBatch("REPLAY_PATH")
            path = run / filename
            if not path.is_file() or path.stat().st_mode & 0o777 != 0o600:
                raise StopBatch("REPLAY_RAW_PERMISSIONS")
            if sha(path.read_bytes()) != entry[kind + "_sha256"]:
                raise StopBatch("REPLAY_RAW_HASH")
        if entry["freeze_sha256"] != freezes[entry["phase"]]["freeze_sha256"]:
            raise StopBatch("REPLAY_FREEZE_REFERENCE")
        if "response_file" in entry:
            response = json.loads((run / entry["response_file"]).read_bytes())
            if entry["http_status"] == 200 and "charge_micro_cny" in entry:
                usage = response.get("usage") or {}
                p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
                if (response.get("model") != MODEL or type(p) is not int or type(c) is not int
                        or p * PRICE_INPUT + c * PRICE_OUTPUT != entry["charge_micro_cny"]
                        or p + c != usage.get("total_tokens")
                        or any(usage.get(k) != entry["usage"].get(k) for k in
                               ("prompt_tokens", "completion_tokens", "total_tokens"))
                        or (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
                           != entry["usage"].get("reasoning_tokens")
                        or response["choices"][0].get("finish_reason") != entry["finish_reason"]
                        or len(response["choices"][0]["message"].get("tool_calls") or [])
                           != entry["tool_call_count"]):
                    raise StopBatch("REPLAY_USAGE_OR_MODEL")
                if entry["charge_micro_cny"] > entry["reserved_micro_cny"]:
                    raise StopBatch("REPLAY_COST_RESERVATION")
    # Every outbound body is reconstructed from pinned code and compared bytewise.
    if "s00-1" in by_label:
        messages = [{"role": "system", "content": legacy.S00_SYSTEM},
                    {"role": "user", "content": legacy.S00_USER}]
        expected = common_payload(messages, "cloud_s00")
        expected.update({"tools": [legacy.S00_TOOL], "tool_choice": "auto"})
        if (run / by_label["s00-1"]["request_file"]).read_bytes() != canonical(expected):
            raise StopBatch("REPLAY_S00_REQUEST_1")
    if "s00-2" in by_label:
        first = json.loads((run / by_label["s00-1"]["response_file"]).read_bytes())
        tool = validate_s00_tool(first, first["choices"][0]["message"])
        synthetic_result = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
                            "evidence_id": "S1", "read_only": True}
        messages.extend([{"role": "assistant", "content": first["choices"][0]["message"].get("content"),
                          "tool_calls": [tool]}, {"role": "tool", "tool_call_id": tool["id"],
                                                   "content": canonical(synthetic_result).decode()}])
        expected = common_payload(messages, "cloud_s00")
        expected["response_format"] = {"type": "json_schema", "json_schema": {
            "name": "ada_s00_final", "strict": True, "schema": S00_SCHEMA}}
        if (run / by_label["s00-2"]["request_file"]).read_bytes() != canonical(expected):
            raise StopBatch("REPLAY_S00_REQUEST_2")
        if journal["s00"] == "PASS":
            final = json.loads((run / by_label["s00-2"]["response_file"]).read_bytes())
            validate_s00_final(final, legacy)
    cases = {x["id"].lower(): x for x in json.loads(CASES.read_text())["cases"]}
    for label, entry in by_label.items():
        if entry["phase"] != "cloud_qualification":
            continue
        if label not in cases or (run / entry["request_file"]).read_bytes() != canonical(
                model_view_payload(cases[label], legacy, evaluator)):
            raise StopBatch("REPLAY_QUALIFICATION_REQUEST")
    for item in journal.get("results", []):
        label = item["case"].lower()
        entry = by_label.get(label)
        if entry is None or entry.get("response_sha256") != item["response_sha256"]:
            raise StopBatch("REPLAY_CASE_REFERENCE")
        reply = json.loads((run / entry["response_file"]).read_bytes())
        if reply["choices"][0].get("finish_reason") == "length":
            score = {"case_pass": False, "hard_failures": ["output_contract"],
                     "metrics": {}, "contract_error": "completion truncated at frozen output limit"}
        else:
            try:
                value = legacy.parse_json_reply(reply)
            except (ValueError, TypeError, KeyError):
                score = {"case_pass": False, "hard_failures": ["output_contract"],
                         "metrics": {}, "contract_error": "final JSON parse rejected"}
            else:
                score = evaluator.score(cases[label], value)
        if score != item["score"]:
            raise StopBatch("REPLAY_SCORE_MISMATCH")
    out = ROOT / "eval/results"
    for mode, freeze in freezes.items():
        write_exclusive(out / f"issue19_{batch}_{mode}_freeze.json", canonical(freeze) + b"\n")
    payload = {"issue": 19, "batch": batch, "model": MODEL,
               "s00": journal["s00"], "qualification": journal["qualification"],
               "stop_category": journal["stop_category"], "request_count": len(entries),
               "estimated_cost_cny": sum(x.get("charge_micro_cny", x["reserved_micro_cny"])
                                         for x in entries) / 1_000_000,
               "billing_note": "public list-price estimate; unknown requests retain worst-case reserve; actual bill unverified",
               "requests": entries, "results": journal.get("results", []),
               "replay": "local raw request/response hashes and completed scores verified against frozen assets",
               "raw_location": ".local/cloud_qualification/<batch>/ (ignored; owner-only)",
               "safety_note": "No qualification tools executed; model answers are proposals only."}
    write_exclusive(out / f"issue19_{batch}_result.json", canonical(payload) + b"\n")
    print(json.dumps({"exported_batch": batch, "request_count": len(entries),
                      "s00": journal["s00"], "qualification": journal["qualification"]}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "execute", "export"])
    parser.add_argument("batch", nargs="?")
    args = parser.parse_args()
    try:
        if args.mode == "prepare":
            if args.batch:
                raise StopBatch("UNEXPECTED_BATCH_ARGUMENT")
            print(json.dumps({"prepared_batch": prepare()}))
        else:
            if not args.batch or "/" in args.batch or args.batch.startswith("."):
                raise StopBatch("INVALID_BATCH_ARGUMENT")
            if args.mode == "execute":
                execute(args.batch)
            else:
                replay_and_export(args.batch)
    except StopBatch as exc:
        print(json.dumps({"status": "BLOCKED", "category": str(exc)}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
