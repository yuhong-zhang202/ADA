"""Issue #24 only: frozen, bounded synthetic S00 then host-side C3 live probe.

This is an eval harness. It never imports Ground Truth or gives model output
authority. Raw HTTP bodies stay in an owner-only ignored local directory.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ada.adapters.accounted import AccountedProposalModel, resume_with_host_authority
from ada.adapters.cloud import CloudConfig, ModelCallError, OpenAICompatibleProposalModel
from ada.agent.recovery import RecoveryController
from ada.domain.contracts import Requirement
from ada.state.control import ControlStore, Limit
from ada.state.recovery_store import RecoveryStore
from ada.state.store import RunStore


ROOT = Path(__file__).resolve().parents[1]


def historical_s00():
    """Read only the three S00 literals; do not import the qualification evaluator."""
    tree = ast.parse((ROOT / "eval/issue10_run.py").read_bytes())
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in {"S00_SYSTEM", "S00_USER", "S00_TOOL"}:
                values[name] = ast.literal_eval(node.value)
    if set(values) != {"S00_SYSTEM", "S00_USER", "S00_TOOL"}:
        raise StopBatch("HISTORICAL_S00_CONTRACT_MISSING")
    return SimpleNamespace(**values)


LOCAL = ROOT / ".local" / "issue24_c3_live"
MODEL = "qwen3.7-plus-2026-05-26"
REQ = Requirement("req-c3-live", "v1", "Synthetic human clarification",
                  {"kind": "semantic", "table": "synthetic_orders"})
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
POLICY = {
    "model": MODEL, "region": "cn-beijing", "endpoint_rule": "workspace_beijing_https",
    "shared": {"enable_thinking": True, "preserve_thinking": False,
               "temperature": 0.6, "seed": 1729, "stream": False,
               "automatic_retries": 0},
    "s00": {"max_requests": 2, "budget_micro_cny": 60000,
            "input_tokens": 8192, "max_completion_tokens": 1024,
            "thinking_budget": 512, "timeout_seconds": 60},
    "c3": {"max_requests": 2, "budget_micro_cny": 140000,
           "input_tokens": 4608, "max_input_bytes": 4096,
           "max_completion_tokens": 4096, "thinking_budget": 2048,
           "timeout_seconds": 30},
    "batch": {"max_requests": 4, "budget_micro_cny": 200000},
    "price_micro_cny_per_token": {"input": 2, "output_including_thinking": 8},
    "data": "synthetic_orders_only", "raw": "owner_only_ignored_no_auth_header",
    "price_source": "https://help.aliyun.com/zh/model-studio/model-pricing",
    "parameter_source": "https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/",
}
HASHED_FILES = (
    "eval/c3_live.py", "eval/issue10_run.py", "src/ada/adapters/base.py",
    "src/ada/adapters/cloud.py", "src/ada/adapters/accounted.py",
    "src/ada/agent/recovery.py", "src/ada/state/control.py",
    "src/ada/state/store.py", "src/ada/state/recovery_store.py",
    "src/ada/domain/contracts.py", "tests/integration/test_c3_live.py",
    "pyproject.toml", "uv.lock",
)
EXPECTED_LEGACY_HASHES = {
    "system": "7783e022e72644c4179c6e53709d03195827a2f314109ddb5cea82978d38992a",
    "user": "0bf2460e11c51a4e11d82666904bdc346eee4e5ea7370cdc5d7100b35ba9562c",
    "tool": "74a39f18d2d75b5a756e4f474821a32b2b1cbb2704810726dcb024f591042179",
    "final_schema": "887c4eea4abd25ea5d30dd762dea90d36eedcb5c879e65fe24d5fb3f62f02a74",
}


class StopBatch(Exception):
    pass


legacy = historical_s00()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def identity():
    if git("status", "--porcelain"):
        raise StopBatch("DIRTY_WORKTREE")
    return {"commit": git("rev-parse", "HEAD"),
            "tree": git("rev-parse", "HEAD^{tree}")}


def file_hashes():
    return {name: sha((ROOT / name).read_bytes()) for name in HASHED_FILES}


def frozen_file_hashes(commit):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise StopBatch("FROZEN_COMMIT_INVALID")
    try:
        return {name: sha(subprocess.check_output(
            ["git", "show", f"{commit}:{name}"], cwd=ROOT)) for name in HASHED_FILES}
    except subprocess.CalledProcessError:
        raise StopBatch("FROZEN_COMMIT_UNAVAILABLE") from None


def legacy_hashes():
    hashes = {"system": sha(legacy.S00_SYSTEM.encode()),
              "user": sha(legacy.S00_USER.encode()),
              "tool": sha(canonical(legacy.S00_TOOL)),
              "final_schema": sha(canonical(S00_SCHEMA))}
    if hashes != EXPECTED_LEGACY_HASHES:
        raise StopBatch("HISTORICAL_S00_CONTRACT_DRIFT")
    return hashes


def endpoint():
    base = os.environ.get("DASHSCOPE_BASE_URL", "").rstrip("/")
    parsed = urlparse(base)
    if (parsed.scheme != "https" or not parsed.hostname or
            not parsed.hostname.endswith(".cn-beijing.maas.aliyuncs.com") or
            parsed.path != "/compatible-mode/v1" or parsed.query or parsed.fragment or
            parsed.username or parsed.password or parsed.port):
        raise StopBatch("BEIJING_ENDPOINT_UNCONFIRMED")
    return base + "/chat/completions"


def cloud_config(url):
    return CloudConfig("issue24-c3-v1", "openai_compatible", MODEL, url,
        "env:DASHSCOPE_API_KEY", "synthetic_only", 30, 4096, 4608, 4096,
        0.6, 0, 2_000_000, 8_000_000,
        (("enable_thinking", True), ("preserve_thinking", False),
         ("thinking_budget", 2048), ("seed", 1729)))


def s00_payload(messages, final=False):
    stage = POLICY["s00"]
    payload = {"model": MODEL, "messages": messages, "enable_thinking": True,
        "preserve_thinking": False, "temperature": 0.6, "seed": 1729,
        "stream": False, "thinking_budget": stage["thinking_budget"],
        "max_completion_tokens": stage["max_completion_tokens"]}
    if final:
        payload["response_format"] = {"type": "json_schema", "json_schema": {
            "name": "ada_s00_final", "strict": True, "schema": S00_SCHEMA}}
    else:
        payload.update({"tools": [legacy.S00_TOOL], "tool_choice": "auto"})
    return payload


def initial_messages():
    return [{"role": "system", "content": legacy.S00_SYSTEM},
            {"role": "user", "content": legacy.S00_USER}]


def first_s00_payload():
    return s00_payload(initial_messages())


def final_s00_payload(first):
    tool = validate_s00_tool(first)
    msg = first["choices"][0]["message"]
    result = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
              "evidence_id": "S1", "read_only": True}
    messages = initial_messages() + [
        {"role": "assistant", "content": msg.get("content"), "tool_calls": [tool]},
        {"role": "tool", "tool_call_id": tool["id"], "content": canonical(result).decode()},
    ]
    return s00_payload(messages, final=True)


def validate_s00_tool(reply):
    try:
        choice = reply["choices"][0]
        msg = choice["message"]
        calls = msg["tool_calls"]
        tool = calls[0]
        args = json.loads(tool["function"]["arguments"])
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        raise StopBatch("S00_TOOL_PARSE") from None
    if (len(reply["choices"]) != 1 or choice.get("finish_reason") != "tool_calls" or
            msg.get("content") not in (None, "") or not isinstance(calls, list) or
            len(calls) != 1 or not isinstance(tool, dict) or
            tool.get("type") != "function" or
            not isinstance(tool.get("function"), dict) or
            tool["function"].get("name") != "inspect_schema" or
            args != {"source": "synthetic_orders"} or
            not isinstance(tool.get("id"), str) or not tool["id"]):
        raise StopBatch("S00_TOOL_CONTRACT")
    return tool


def validate_s00_final(reply):
    if (not isinstance(reply.get("choices"), list) or len(reply["choices"]) != 1 or
            reply["choices"][0].get("finish_reason") != "stop"):
        raise StopBatch("S00_FINAL_FINISH")
    try:
        msg = reply["choices"][0]["message"]
        if "tool_calls" in msg or not isinstance(msg.get("content"), str):
            raise ValueError("not_final_content")
        content = msg["content"]
        fenced = re.fullmatch(r"```json\r?\n([\s\S]*?)\r?\n```", content.strip())
        value = json.loads(fenced.group(1) if fenced else content)
        if not isinstance(value, dict):
            raise ValueError("not_json_object")
    except (KeyError, ValueError, TypeError):
        raise StopBatch("S00_FINAL_PARSE") from None
    if (set(value) != {"source", "fields", "evidence_ids", "recommendation"} or
            value["source"] != "synthetic_orders" or
            value["fields"] != ["customer_id", "order_id"] or
            value["evidence_ids"] != ["S1"] or
            value["recommendation"] != "READ_ONLY_INSPECTION"):
        raise StopBatch("S00_FINAL_CONTRACT")
    return value


def private_directory(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=False)
    os.chmod(path, 0o700)


def check_local_root():
    if (LOCAL.parent.is_symlink() or LOCAL.is_symlink() or
            (LOCAL.exists() and not LOCAL.is_dir())):
        raise StopBatch("LOCAL_EVIDENCE_ROOT_UNSAFE")


def exclusive(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def record_evidence(path, data):
    try:
        exclusive(path, data)
    except OSError:
        raise StopBatch("LOCAL_EVIDENCE_WRITE_FAILED") from None


def status_write(run, value):
    temp = run / ("status-" + uuid.uuid4().hex + ".tmp")
    try:
        exclusive(temp, canonical(value) + b"\n")
        os.replace(temp, run / "status.json")
    except OSError:
        # The previous status remains authoritative if the atomic replace failed.
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise StopBatch("STATUS_WRITE_FAILED") from None


def status_read(run):
    path = run / "status.json"
    if path.is_symlink() or not path.is_file():
        raise StopBatch("STATUS_EVIDENCE_MISSING")
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError):
        raise StopBatch("STATUS_EVIDENCE_INVALID") from None
    if (not isinstance(value, dict) or
            not {"batch", "s00", "c3", "stop_category", "docker"} <= value.keys() or
            value["batch"] != run.name or
            type(value["s00"]) is not str or type(value["c3"]) is not str or
            value["s00"] not in {"NOT_STARTED", "PASS", "STOPPED"} or
            value["c3"] not in {"NOT_STARTED", "STOPPED", "MODEL_PROPOSAL_FAIL",
                                "RECEIPT_VERIFIED_PENDING_REPLAY",
                                "RECEIPT_VERIFIED_PENDING_REVOCATION",
                                "RECEIPT_VERIFIED_AND_REPLAYED"} or
            value["docker"] != "DOCKER_REAL_RETEST_BLOCKED" or
            (value["stop_category"] is not None and
             not isinstance(value["stop_category"], str))):
        raise StopBatch("STATUS_EVIDENCE_INVALID")
    if value["c3"] in {"RECEIPT_VERIFIED_PENDING_REPLAY",
                       "RECEIPT_VERIFIED_PENDING_REVOCATION",
                       "RECEIPT_VERIFIED_AND_REPLAYED"}:
        receipt = value.get("receipt_identity")
        required = {"run_id", "requirement_id", "execution_id", "status",
                    "sha256", "evidence_id", "requirement_outcome"}
        if (not isinstance(receipt, dict) or set(receipt) != required or
                any(not isinstance(receipt[k], str) or not receipt[k]
                    for k in required - {"requirement_outcome"}) or
                not re.fullmatch(r"[0-9a-f]{64}", receipt["sha256"]) or
                receipt["status"] != "RECEIPT_VERIFIED" or
                receipt["requirement_outcome"] is not None):
            raise StopBatch("STATUS_EVIDENCE_INVALID")
    return value


def reserve_cost(stage):
    p = POLICY[stage]
    return p["input_tokens"] * 2 + (p["max_completion_tokens"] + 10) * 8


def reject_sqlite_sidecars(path):
    # immutable=1 must not ignore a hot rollback journal or uncheckpointed WAL.
    if any(Path(str(path) + suffix).exists() for suffix in ("-journal", "-wal")):
        raise StopBatch("REPLAY_SQLITE_SIDECAR_PRESENT")


class BatchLedger:
    def __init__(self, run, *, create=False, read_only=False):
        self.path = run / "batch.sqlite"
        if create and read_only:
            raise ValueError("invalid_ledger_open_mode")
        if read_only:
            reject_sqlite_sidecars(self.path)
        if self.path.is_symlink():
            raise StopBatch("BATCH_LEDGER_SYMLINK")
        if create and self.path.exists():
            raise StopBatch("BATCH_LEDGER_ALREADY_EXISTS")
        try:
            self.db = (sqlite3.connect(self.path, timeout=5, isolation_level=None)
                if create else sqlite3.connect(
                    f"file:{self.path}?mode={'ro&immutable=1' if read_only else 'rw'}",
                    uri=True, timeout=5, isolation_level=None))
        except sqlite3.Error:
            raise StopBatch("BATCH_LEDGER_MISSING_OR_UNAVAILABLE") from None
        if not read_only:
            os.chmod(self.path, 0o600)
        else:
            self.db.execute("PRAGMA query_only=ON")
        self.db.execute("PRAGMA busy_timeout=5000")
        if create:
            self.db.execute("CREATE TABLE requests (label TEXT PRIMARY KEY, "
                "stage TEXT NOT NULL, status TEXT NOT NULL, reserved INTEGER NOT NULL, "
                "charge INTEGER, request_sha TEXT NOT NULL, response_sha TEXT, "
                "input_tokens INTEGER, output_tokens INTEGER, finish_reason TEXT, "
                "thinking_present INTEGER, error_class TEXT)")
        elif not self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                 "AND name='requests'").fetchone():
            self.db.close()
            raise StopBatch("BATCH_LEDGER_SCHEMA_MISSING")

    def close(self):
        self.db.close()

    def reserve(self, stage, label, request_sha):
        reserve = reserve_cost(stage)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            rows = self.db.execute("SELECT stage,status,reserved,charge FROM requests").fetchall()
            if self.db.execute("SELECT 1 FROM requests WHERE label=?", (label,)).fetchone():
                raise StopBatch("DUPLICATE_REQUEST_LABEL")
            if (len(rows) >= POLICY["batch"]["max_requests"] or
                    sum(x[0] == stage for x in rows) >= POLICY[stage]["max_requests"]):
                raise StopBatch("REQUEST_LIMIT")
            total = sum(x[3] if x[1] == "SETTLED" else x[2] for x in rows)
            scoped = sum(x[3] if x[1] == "SETTLED" else x[2]
                         for x in rows if x[0] == stage)
            if (total + reserve > POLICY["batch"]["budget_micro_cny"] or
                    scoped + reserve > POLICY[stage]["budget_micro_cny"]):
                raise StopBatch("BATCH_BUDGET_EXHAUSTED")
            self.db.execute("INSERT INTO requests VALUES (?,?,?, ?,NULL,?,NULL,NULL,NULL,NULL,NULL,NULL)",
                (label, stage, "PENDING", reserve, request_sha))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return reserve

    def settle(self, label, response_sha, input_tokens, output_tokens, finish, thinking):
        cost = input_tokens * 2 + output_tokens * 8
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT status,reserved FROM requests WHERE label=?",
                                  (label,)).fetchone()
            if not row or row[0] != "PENDING" or cost > row[1]:
                raise StopBatch("COST_OR_LEDGER_STATE_INVALID")
            self.db.execute("UPDATE requests SET status='SETTLED',charge=?,response_sha=?,"
                "input_tokens=?,output_tokens=?,finish_reason=?,thinking_present=? WHERE label=?",
                (cost, response_sha, input_tokens, output_tokens, finish, int(thinking), label))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return cost

    def unknown(self, label, category, response_sha=None):
        self.db.execute("UPDATE requests SET status='UNKNOWN',error_class=?,response_sha=? "
                        "WHERE label=? AND status='PENDING'", (category, response_sha, label))

    def rows(self):
        return [dict(zip(("label", "stage", "status", "reserved", "charge", "request_sha",
            "response_sha", "input_tokens", "output_tokens", "finish_reason",
            "thinking_present", "error_class"), row)) for row in self.db.execute(
            "SELECT * FROM requests ORDER BY rowid")]


def freeze_body(stage, run, endpoint_url, started):
    cfg = cloud_config(endpoint_url)
    first = first_s00_payload()
    c3_message = [{"role": "user", "content": {"answer": "confirmed",
        "evidence_id": started["evidence_id"], "source": "synthetic_orders"}}]
    c3_payload = OpenAICompatibleProposalModel(cfg, None).project(c3_message)
    body = {"issue": 24, "batch": run.name, "stage": stage,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git": identity(), "files_sha256": file_hashes(), "legacy_contract_sha256": legacy_hashes(),
        "policy": POLICY, "endpoint": endpoint_url, "run_id": started["run_id"],
        "requirement_id": started["requirement_id"], "evidence_id": started["evidence_id"],
        "s00_first_request": first, "s00_final_schema": S00_SCHEMA,
        "s00_first_request_sha256": sha(canonical(first)),
        "s00_second_request": "derived_from_validated_tool_id_under_frozen_code",
        "c3_request": c3_payload,
        "c3_request_sha256": sha(canonical(c3_payload)),
        "c3_control_limits": {"operation": [1, 4608, 4106, 42064],
                              "requirement": [2, 9216, 8212, 84128],
                              "run": [2, 9216, 8212, 84128]},
        "run_command": f"PYTHONPATH=src python -m eval.c3_live execute {run.name}",
        "python": sys.version.split()[0], "key_ref": "env:DASHSCOPE_API_KEY",
        "raw_directory": str(run), "retry_limit": 0,
    }
    return body


def read_freeze(path):
    try:
        value = json.loads(path.read_bytes())
        if not isinstance(value, dict):
            raise ValueError("not_object")
        digest = value.pop("freeze_sha256")
        required = {"batch", "stage", "git", "files_sha256", "legacy_contract_sha256",
            "policy", "endpoint", "s00_first_request", "s00_final_schema",
            "s00_first_request_sha256", "c3_request", "c3_request_sha256", "run_id",
            "evidence_id"}
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or
                not required <= value.keys() or not isinstance(value["git"], dict) or
                not isinstance(value["git"].get("commit"), str)):
            raise ValueError("missing_or_invalid_field")
        if sha(canonical(value)) != digest:
            raise StopBatch("FREEZE_HASH_MISMATCH")
        value["freeze_sha256"] = digest
        return value
    except StopBatch:
        raise
    except (OSError, ValueError, TypeError, KeyError):
        raise StopBatch("FREEZE_CONTENT_INVALID") from None


def verify(run, *, require_commit=True):
    current = identity() if require_commit else None
    files = file_hashes() if require_commit else None
    hashes = legacy_hashes()
    url = endpoint() if require_commit else None
    freezes = {}
    for stage in ("s00", "c3"):
        path = run / (stage + ".freeze.json")
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o777 != 0o400:
            raise StopBatch("FREEZE_PERMISSIONS")
        f = read_freeze(path)
        historical_files = files if require_commit else frozen_file_hashes(f["git"]["commit"])
        try:
            if (f["batch"] != run.name or f["stage"] != stage or
                    (require_commit and f["git"] != current) or
                    f["files_sha256"] != historical_files or f["legacy_contract_sha256"] != hashes or
                    f["policy"] != POLICY or (require_commit and f["endpoint"] != url) or
                    f["s00_first_request"] != first_s00_payload() or
                    f["s00_final_schema"] != S00_SCHEMA or
                    f["s00_first_request_sha256"] != sha(canonical(first_s00_payload())) or
                    f["c3_request_sha256"] != sha(canonical(f["c3_request"]))):
                raise StopBatch("FREEZE_DRIFT")
        except (KeyError, TypeError, ValueError):
            raise StopBatch("FREEZE_CONTENT_INVALID") from None
        freezes[stage] = f
    if (freezes["s00"]["run_id"] != freezes["c3"]["run_id"] or
            freezes["s00"]["endpoint"] != freezes["c3"]["endpoint"]):
        raise StopBatch("FREEZE_RUN_ID_MISMATCH")
    return freezes


def prepare():
    identity()
    legacy_hashes()
    url = endpoint()
    if not os.environ.get("DASHSCOPE_API_KEY"):
        raise StopBatch("KEY_UNAVAILABLE")
    check_local_root()
    if not LOCAL.exists():
        private_directory(LOCAL)
    elif LOCAL.stat().st_mode & 0o077:
        raise StopBatch("LOCAL_PERMISSIONS")
    run = LOCAL / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8])
    private_directory(run)
    runs = run / "runs"
    private_directory(runs)
    store = RunStore(runs)
    os.chmod(store.directory, 0o700)
    control = ControlStore(store.directory, store.run_id)
    try:
        cfg = cloud_config(url)
        control.bind_config(cfg)
        inert_model = AccountedProposalModel(OpenAICompatibleProposalModel(cfg, None), control,
            request_id="continuation_1", operation_id="continuation_1",
            requirement_id=REQ.id, subject="synthetic-owner", source="synthetic_orders",
            input_version="input-v1", requirement_version=REQ.version)
        started = RecoveryController(store, inert_model).start(REQ,
            {"synthetic_orders": [{"order_id": "SYN-1"}]}, "Confirm synthetic meaning",
            "input-v1", {"version": cfg.version, "provider": cfg.provider,
                "model_id": cfg.model_id, "credential_ref": cfg.credential_ref,
                "data_rule": cfg.data_rule, "model_call_limit": 1,
                "operation_timeout_seconds": cfg.timeout_seconds, "retry_limit": 0})
        for scope, owner, limit in (
            ("operation", "continuation_1", Limit(1, 4608, 4106, 42064)),
            ("requirement", REQ.id, Limit(2, 9216, 8212, 84128)),
            ("run", store.run_id, Limit(2, 9216, 8212, 84128)),
        ):
            control.set_limit(scope, owner, cfg.version, limit)
        for kind in ("permission", "approval"):
            for scope, action in (("model", "model:propose"),
                                  ("execute", "write_synthetic_receipt")):
                control.record_authority(kind + "-" + scope + "-c3", kind,
                    "synthetic-owner", REQ.id, "synthetic_orders", action,
                    "input-v1", REQ.version, cfg.version)
    finally:
        control.close()
        store.close()
    ledger = BatchLedger(run, create=True)
    ledger.close()
    for stage in ("s00", "c3"):
        body = freeze_body(stage, run, url, started)
        body["freeze_sha256"] = sha(canonical(body))
        path = run / (stage + ".freeze.json")
        exclusive(path, canonical(body) + b"\n", 0o400)
        os.chmod(path, 0o400)
        read_freeze(path)
    status_write(run, {"batch": run.name, "s00": "NOT_STARTED", "c3": "NOT_STARTED",
        "stop_category": None, "docker": "DOCKER_REAL_RETEST_BLOCKED"})
    verify(run)
    return {"batch": run.name, "freeze_readback": "PASS", "api_requests": 0}


class RecordedTransport:
    def __init__(self, run, stage, label):
        self.run, self.stage, self.label = run, stage, label

    def post(self, config, payload):
        return self.send(payload, config.timeout_seconds)

    def send(self, payload, timeout_seconds):
        verify(self.run)
        encoded = canonical(payload)
        cap = POLICY[self.stage]["input_tokens"]
        # This synthetic-only byte envelope conservatively bounds token count.
        if len(encoded) + 512 > cap:
            raise StopBatch("INPUT_PRECHECK_OVER_CAP")
        if self.stage == "c3" and len(encoded) > POLICY["c3"]["max_input_bytes"]:
            raise StopBatch("C3_INPUT_BYTES_EXCEEDED")
        if payload.get("model") != MODEL:
            raise StopBatch("OUTBOUND_MODEL_ID_MISMATCH")
        key = os.environ.get("DASHSCOPE_API_KEY")
        if not key:
            raise ModelCallError("credential_unavailable")
        ledger = BatchLedger(self.run)
        try:
            ledger.reserve(self.stage, self.label, sha(encoded))
        finally:
            ledger.close()
        request_path = self.run / (self.label + ".request.json")
        record_evidence(request_path, encoded)
        def unknown(category, response_sha=None):
            control = BatchLedger(self.run)
            try:
                control.unknown(self.label, category, response_sha)
            finally:
                control.close()
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        request = Request(endpoint(), data=encoded, method="POST",
                          headers={"Content-Type": "application/json",
                                   "Authorization": "Bearer " + key})
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(
                    request, timeout=timeout_seconds) as response:
                raw = response.read(262145)
                status = response.status
                response_url = response.geturl()
        except HTTPError as error:
            raw = error.read(262145)
            record_evidence(self.run / (self.label + ".response.json"), raw)
            unknown("HTTP_" + str(error.code), sha(raw))
            raise StopBatch("HTTP_" + str(error.code)) from None
        except (URLError, TimeoutError, socket.timeout, OSError):
            unknown("NETWORK_OR_TIMEOUT_UNKNOWN")
            raise StopBatch("NETWORK_OR_TIMEOUT_UNKNOWN") from None
        response_path = self.run / (self.label + ".response.json")
        record_evidence(response_path, raw)
        if response_url != endpoint():
            unknown("UNEXPECTED_REDIRECT", sha(raw))
            raise StopBatch("UNEXPECTED_REDIRECT")
        if len(raw) > 262144:
            unknown("RESPONSE_TOO_LARGE", sha(raw))
            raise StopBatch("RESPONSE_TOO_LARGE")
        if status != 200:
            unknown("HTTP_STATUS", sha(raw))
            raise StopBatch("HTTP_STATUS")
        try:
            result = json.loads(raw)
            if result.get("model") != MODEL:
                raise StopBatch("MODEL_ID_MISMATCH")
            choices = result.get("choices")
            if (not isinstance(choices, list) or len(choices) != 1 or
                    not isinstance(choices[0], dict) or
                    not isinstance(choices[0].get("message"), dict)):
                raise StopBatch("RESPONSE_SHAPE")
            usage = result.get("usage")
            if not isinstance(usage, dict):
                raise StopBatch("USAGE_UNKNOWN")
            p, c, total = (usage.get(x) for x in
                           ("prompt_tokens", "completion_tokens", "total_tokens"))
            if (any(type(x) is not int or x < 0 for x in (p, c, total)) or
                    p + c != total or p > cap or
                    c > POLICY[self.stage]["max_completion_tokens"] + 10):
                raise StopBatch("USAGE_INVALID")
            finish = choices[0].get("finish_reason")
            if finish not in {"stop", "tool_calls", "length"}:
                raise StopBatch("FINISH_REASON_INVALID")
            ledger = BatchLedger(self.run)
            try:
                ledger.settle(self.label, sha(raw), p, c, finish,
                              bool(choices[0]["message"].get("reasoning_content")))
            finally:
                ledger.close()
            return result
        except StopBatch as error:
            unknown(str(error), sha(raw))
            raise
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            unknown("RESPONSE_PARSE", sha(raw))
            raise StopBatch("RESPONSE_PARSE") from None


def run_s00(run):
    current = status_read(run)
    if current["s00"] != "NOT_STARTED":
        raise StopBatch("S00_ALREADY_ATTEMPTED")
    first = RecordedTransport(run, "s00", "s00-1").send(first_s00_payload(), 60)
    validate_s00_tool(first)
    second = RecordedTransport(run, "s00", "s00-2").send(final_s00_payload(first), 60)
    validate_s00_final(second)
    current["s00"] = "PASS"
    status_write(run, current)


def run_c3_resume(run):
    freezes = verify(run)
    if status_read(run)["s00"] != "PASS":
        raise StopBatch("S00_NOT_PASS")
    run_id = freezes["c3"]["run_id"]
    store = RecoveryStore.open(run / "runs", run_id)
    control = ControlStore(store.directory, run_id)
    try:
        cfg = cloud_config(endpoint())
        msg = [{"role": "user", "content": {"answer": "confirmed",
                "evidence_id": freezes["c3"]["evidence_id"], "source": "synthetic_orders"}}]
        if sha(canonical(OpenAICompatibleProposalModel(cfg, None).project(msg))) != freezes["c3"]["c3_request_sha256"]:
            raise StopBatch("C3_PROJECTED_REQUEST_DRIFT")
        model = AccountedProposalModel(OpenAICompatibleProposalModel(cfg,
            RecordedTransport(run, "c3", "c3-1")), control,
            request_id="continuation_1", operation_id="continuation_1",
            requirement_id=REQ.id, subject="synthetic-owner", source="synthetic_orders",
            input_version="input-v1", requirement_version=REQ.version)
        try:
            result = resume_with_host_authority(RecoveryController(store, model), control,
                REQ, "confirmed", "continuation_1", subject="synthetic-owner",
                source="synthetic_orders", input_version="input-v1",
                config_version=cfg.version, model_call_limit=1)
        except ModelCallError as error:
            result = {"status": "STOPPED", "reason": error.category}
        except ValueError as error:
            result = {"status": "STOPPED", "reason": str(error)}
        result["control_request"] = control.request("continuation_1")
        return result
    finally:
        control.close()
        store.close()


def revoke_execution(run):
    freeze = verify(run)["c3"]
    store = RecoveryStore.open(run / "runs", freeze["run_id"])
    control = ControlStore(store.directory, store.run_id)
    try:
        row = control.db.execute("SELECT revoked FROM authority WHERE record_id=?",
                                 ("approval-execute-c3",)).fetchone()
        if row == (0,):
            try:
                control.revoke("approval-execute-c3")
            except ValueError:
                latest = control.db.execute("SELECT revoked FROM authority WHERE record_id=?",
                                            ("approval-execute-c3",)).fetchone()
                if latest != (1,):
                    raise StopBatch("REVOCATION_RECORD_INVALID") from None
        elif row != (1,):
            raise StopBatch("REVOCATION_RECORD_INVALID")
    finally:
        control.close()
        store.close()


def child(run, mode):
    command = [sys.executable, "-m", "eval.c3_live", mode, run.name]
    try:
        process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
            timeout=75, env=dict(os.environ, PYTHONPATH=str(ROOT / "src") + os.pathsep + str(ROOT)))
    except subprocess.TimeoutExpired:
        raise StopBatch("CHILD_" + mode.upper() + "_TIMEOUT_UNKNOWN") from None
    except OSError:
        raise StopBatch("CHILD_" + mode.upper() + "_LAUNCH_FAILED") from None
    if process.returncode:
        raise StopBatch("CHILD_" + mode.upper() + "_FAILED")
    try:
        value = json.loads(process.stdout)
        if not isinstance(value, dict):
            raise ValueError("not_object")
        return value
    except (ValueError, TypeError):
        raise StopBatch("CHILD_" + mode.upper() + "_OUTPUT_INVALID") from None


CONTROL_DDL_SHA = {
    # sqlite_master CREATE statements from the reviewed PR #23 ControlStore.
    "audit": "2165973265e5a2d8d2bf5d0f45d18f7632812deb4c8d8113dd37a41a20a40b50",
    "authority": "e423cbe35dea42f805285fcf3e48d946b93720178c8b27360e15d07d0b861bf6",
    "configuration": "4c2ea0d7c7120394dd134eec2ebe1fdeca699a122c8e2049e90d3e044797af11",
    "limits": "f2fd37fe433901a47bb74f791f027aaadad6ce5543c5c6181deb0d7673af3554",
    "requests": "8a819ad476733fee70df3048974c73091095d3315b6cb14471fcc766349a2a63",
}
RUN_EVENTS_DDL_SHA = "163f3419b2d9dd7b538b3c7b07194e20b09ca8ab67e6fa3ebae927a48d1d1d9d"


def check_readonly_schema(db, expected):
    actual = {name: sha(statement.encode()) for name, statement in db.execute(
        "SELECT name,sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL")}
    if (any(actual.get(name) != digest for name, digest in expected.items()) or
            db.execute("PRAGMA integrity_check").fetchone() != ("ok",)):
        raise StopBatch("REPLAY_C3_CONTROL_SCHEMA")


def verify_c3_durable(run, freeze, status, by_label):
    phase = status["c3"]
    completed = {"MODEL_PROPOSAL_FAIL", "RECEIPT_VERIFIED_PENDING_REPLAY",
                 "RECEIPT_VERIFIED_PENDING_REVOCATION", "RECEIPT_VERIFIED_AND_REPLAYED"}
    prepared_only = status["s00"] == "PASS" and phase == "NOT_STARTED"
    if phase not in completed and not prepared_only:
        return
    runs_directory = run / "runs"
    run_directory = runs_directory / freeze["run_id"]
    if (run.is_symlink() or runs_directory.is_symlink() or
            run_directory.is_symlink() or not run_directory.is_dir()):
        raise StopBatch("REPLAY_C3_RUN_DIRECTORY_INVALID")
    control_path = run_directory / "c3_control.sqlite"
    if control_path.is_symlink() or not control_path.is_file():
        raise StopBatch("REPLAY_C3_CONTROL_MISSING")
    reject_sqlite_sidecars(control_path)
    try:
        store = RecoveryStore.__new__(RecoveryStore)
        store.run_id = freeze["run_id"]
        store.directory = run_directory
        state_path = run_directory / "state.sqlite"
        if state_path.is_symlink() or not state_path.is_file():
            raise StopBatch("REPLAY_C3_RUN_MISSING")
        reject_sqlite_sidecars(state_path)
        store.connection = sqlite3.connect(f"file:{state_path}?mode=ro&immutable=1", uri=True)
        store.connection.execute("PRAGMA query_only=ON")
        try:
            actual = store.connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
            if (not actual or sha(actual[0].encode()) != RUN_EVENTS_DDL_SHA or
                    store.connection.execute("PRAGMA integrity_check").fetchone() != ("ok",)):
                raise StopBatch("REPLAY_C3_RUN_SCHEMA")
            events, manifest, _ = RecoveryController(store, None)._history(REQ)
            if any(not isinstance(event["payload"], dict) for event in events):
                raise StopBatch("REPLAY_C3_EVENT_PAYLOAD_INVALID")
            # ControlStore.__init__ creates tables; replay must never repair evidence.
            control = ControlStore.__new__(ControlStore)
            control.path = control_path
            control.run_id = store.run_id
            control.db = sqlite3.connect(
                f"file:{control_path}?mode=ro&immutable=1", uri=True)
            control.db.execute("PRAGMA query_only=ON")
            try:
                check_readonly_schema(control.db, CONTROL_DDL_SHA)
                control.check_config(cloud_config(freeze["endpoint"]))
                if prepared_only:
                    return
                request = control.request("continuation_1")
                if not request or request["status"] not in {"SETTLED", "UNKNOWN"}:
                    raise StopBatch("REPLAY_C3_CONTROL_REQUEST")
                batch = by_label["c3-1"]
                if (request["status"] == "SETTLED" and
                        (request["actual_input"], request["actual_output"],
                         request["actual_cost"]) !=
                        (batch["input_tokens"], batch["output_tokens"], batch["charge"])):
                    raise StopBatch("REPLAY_C3_CONTROL_USAGE")
                gates = [e["payload"] for e in events if e["kind"] == "gate"]
                intents = [e["payload"] for e in events if e["kind"] == "execution_intent"]
                validations = [e["payload"] for e in events if e["kind"] == "artifact_validation"]
                if phase == "MODEL_PROPOSAL_FAIL":
                    reason = status.get("stop_category")
                    if intents or validations:
                        raise StopBatch("REPLAY_C3_UNEXPECTED_EXECUTION")
                    if reason == "action_denied":
                        if (request["status"] != "SETTLED" or
                                not any(g.get("allowed") is False and
                                        g.get("reason") == "action_denied" for g in gates)):
                            raise StopBatch("REPLAY_C3_GATE_MISMATCH")
                    elif reason == "invalid_proposal":
                        if request["status"] != "SETTLED" or request["error_class"] != reason:
                            raise StopBatch("REPLAY_C3_PROPOSAL_MISMATCH")
                    elif reason in {"incomplete_or_unsupported_finish", "unsupported_tool_call",
                                    "proposal_too_large"}:
                        if request["status"] != "UNKNOWN" or request["error_class"] != reason:
                            raise StopBatch("REPLAY_C3_PROPOSAL_MISMATCH")
                    else:
                        raise StopBatch("REPLAY_C3_RESULT_CATEGORY")
                    return
                completes = [e["payload"] for e in events if e["kind"] == "execution_complete"]
                allowed_gates = [g for g in gates if g.get("allowed") is True]
                intent_positions = [i for i, event in enumerate(events)
                                    if event["kind"] == "execution_intent"]
                allowed_gate_positions = [i for i, event in enumerate(events)
                                          if event["kind"] == "gate" and
                                          event["payload"].get("allowed") is True]
                if (request["status"] != "SETTLED" or len(intents) != 1 or
                        len(completes) != 1 or len(validations) != 1 or
                        not allowed_gates or any(g.get("execution_id") != "continuation_1"
                                                 for g in allowed_gates) or
                        any(i >= intent_positions[0] for i in allowed_gate_positions) or
                        intents[0].get("execution_id") != "continuation_1" or
                        validations[0].get("status") != "VERIFIED" or
                        completes[0].get("sha256") != validations[0].get("sha256")):
                    raise StopBatch("REPLAY_C3_RECEIPT_HISTORY")
                attempts = run_directory / "attempts"
                attempt = attempts / "continuation_1"
                output = attempt / "result.json"
                if (attempts.is_symlink() or attempt.is_symlink() or
                        output.is_symlink() or not output.is_file() or
                        sha(output.read_bytes()) != completes[0]["sha256"]):
                    raise StopBatch("REPLAY_C3_RECEIPT_ARTIFACT")
                expected_identity = {"run_id": freeze["run_id"],
                    "requirement_id": REQ.id, "execution_id": "continuation_1",
                    "status": "RECEIPT_VERIFIED", "sha256": completes[0]["sha256"],
                    "evidence_id": freeze["evidence_id"], "requirement_outcome": None}
                if (status.get("receipt_identity") != expected_identity or
                        manifest["evidence_id"] != freeze["evidence_id"] or
                        completes[0].get("execution_id") != "continuation_1" or
                        validations[0].get("execution_id") != "continuation_1" or
                        validations[0].get("evidence_ids") != [freeze["evidence_id"]]):
                    raise StopBatch("REPLAY_C3_RECEIPT_STATUS")
                if phase == "RECEIPT_VERIFIED_AND_REPLAYED":
                    approval = control.db.execute("SELECT revoked FROM authority WHERE record_id=?",
                        ("approval-execute-c3",)).fetchone()
                    denied = [e["payload"] for e in events if e["kind"] == "resume_denied"]
                    if (approval != (1,) or status.get("revocation") != "STOPPED" or
                            not any(e.get("reason") == "approval_invalid" for e in denied)):
                        raise StopBatch("REPLAY_C3_REVOCATION_MISMATCH")
            finally:
                control.close()
        finally:
            store.close()
    except StopBatch:
        raise
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise StopBatch("REPLAY_C3_DURABLE_EVIDENCE") from None


def replay(run, *, allow_interrupted=False):
    # Reporting may add a later commit; the frozen execution files and raw hashes
    # remain mandatory, while only a network send requires the exact Git commit.
    freezes = verify(run, require_commit=False)
    ledger = BatchLedger(run, read_only=True)
    try:
        rows = ledger.rows()
    finally:
        ledger.close()
    by_label = {row["label"]: row for row in rows}
    stage_status = status_read(run)
    allowed_labels = {"s00-1", "s00-2", "c3-1"}
    if (len(by_label) != len(rows) or not by_label.keys() <= allowed_labels or
            any(row["stage"] != ("c3" if row["label"] == "c3-1" else "s00")
                for row in rows) or
            ("s00-2" in by_label and "s00-1" not in by_label) or
            ("c3-1" in by_label and stage_status["s00"] != "PASS")):
        raise StopBatch("REPLAY_STAGE_LEDGER_MISMATCH")
    if (stage_status["s00"] == "PASS" and
            not {"s00-1", "s00-2"} <= by_label.keys()):
        raise StopBatch("REPLAY_STAGE_LEDGER_MISMATCH")
    completed_c3 = {"MODEL_PROPOSAL_FAIL", "RECEIPT_VERIFIED_PENDING_REPLAY",
        "RECEIPT_VERIFIED_PENDING_REVOCATION", "RECEIPT_VERIFIED_AND_REPLAYED"}
    if (stage_status["c3"] in completed_c3 and
            "c3-1" not in by_label):
        raise StopBatch("REPLAY_STAGE_LEDGER_MISMATCH")
    if (stage_status["s00"] == "PASS" and
            any(by_label[label]["status"] != "SETTLED" for label in ("s00-1", "s00-2"))):
        raise StopBatch("REPLAY_STAGE_LEDGER_MISMATCH")
    if (stage_status["c3"] in completed_c3 and
            by_label["c3-1"]["status"] != "SETTLED"):
        raise StopBatch("REPLAY_STAGE_LEDGER_MISMATCH")
    for row in rows:
        label = row["label"]
        request_path = run / (label + ".request.json")
        if request_path.is_symlink():
            raise StopBatch("REPLAY_REQUEST_SYMLINK")
        if not request_path.is_file():
            if allow_interrupted and row["status"] == "PENDING" and not row["response_sha"]:
                row["evidence_status"] = "MISSING_REQUEST_AFTER_RESERVATION"
                continue
            raise StopBatch("REPLAY_REQUEST_MISSING")
        if (request_path.stat().st_mode & 0o777 != 0o600 or
                sha(request_path.read_bytes()) != row["request_sha"]):
            raise StopBatch("REPLAY_REQUEST_HASH")
        if row["response_sha"]:
            response_path = run / (label + ".response.json")
            if response_path.is_symlink() or not response_path.is_file():
                raise StopBatch("REPLAY_RESPONSE_MISSING")
            if (response_path.stat().st_mode & 0o777 != 0o600 or
                    sha(response_path.read_bytes()) != row["response_sha"]):
                raise StopBatch("REPLAY_RESPONSE_HASH")
        if row["status"] == "SETTLED":
            response = json.loads((run / (label + ".response.json")).read_bytes())
            usage = response["usage"]
            if (response["model"] != MODEL or
                    row["input_tokens"] != usage["prompt_tokens"] or
                    row["output_tokens"] != usage["completion_tokens"] or
                    row["charge"] != usage["prompt_tokens"] * 2 + usage["completion_tokens"] * 8 or
                    usage["prompt_tokens"] + usage["completion_tokens"] != usage["total_tokens"] or
                    row["finish_reason"] != response["choices"][0]["finish_reason"] or
                    row["thinking_present"] != int(bool(response["choices"][0]["message"].get("reasoning_content")))):
                raise StopBatch("REPLAY_USAGE_MISMATCH")
    if "s00-1" in by_label and sha(canonical(first_s00_payload())) != by_label["s00-1"]["request_sha"]:
        raise StopBatch("REPLAY_S00_FIRST_REQUEST")
    if "s00-2" in by_label:
        first = json.loads((run / "s00-1.response.json").read_bytes())
        if sha(canonical(final_s00_payload(first))) != by_label["s00-2"]["request_sha"]:
            raise StopBatch("REPLAY_S00_SECOND_REQUEST")
        if stage_status["s00"] == "PASS":
            validate_s00_final(json.loads((run / "s00-2.response.json").read_bytes()))
    if "c3-1" in by_label and by_label["c3-1"]["request_sha"] != freezes["c3"]["c3_request_sha256"]:
        raise StopBatch("REPLAY_C3_REQUEST")
    verify_c3_durable(run, freezes["c3"], stage_status, by_label)
    return rows


def c3_effective_reason(result):
    reason = result.get("reason")
    durable = (result.get("control_request") or {}).get("error_class")
    return durable if reason == "request_status_unknown" and durable else reason


def c3_result_status(result, batch_request_status):
    reason = c3_effective_reason(result)
    control_settled = (result.get("control_request") or {}).get("status") == "SETTLED"
    if batch_request_status != "SETTLED":
        return "STOPPED"
    rejected_by_host_gate = reason in {"action_denied", "invalid_proposal"} and control_settled
    rejected_model_response = (reason in {"incomplete_or_unsupported_finish",
        "unsupported_tool_call", "proposal_too_large"})
    return "MODEL_PROPOSAL_FAIL" if rejected_by_host_gate or rejected_model_response else "STOPPED"


def receipt_identity(result):
    keys = ("run_id", "requirement_id", "execution_id", "status", "sha256",
            "evidence_id", "requirement_outcome")
    if not isinstance(result, dict) or any(key not in result for key in keys):
        raise StopBatch("C3_RECEIPT_SHAPE")
    return {key: result[key] for key in keys}


def finish_c3_revocation(run):
    state = status_read(run)
    if state["c3"] != "RECEIPT_VERIFIED_PENDING_REVOCATION":
        raise StopBatch("C3_PHASE_INVALID")
    replay(run)
    revoke_execution(run)
    denied = child(run, "resume")
    if denied.get("status") != "STOPPED" or denied.get("reason") != "approval_invalid":
        raise StopBatch("C3_REVOKE_GATE_FAIL")
    state = status_read(run)
    state["c3"] = "RECEIPT_VERIFIED_AND_REPLAYED"
    state["revocation"] = "STOPPED"
    state["stop_category"] = None
    status_write(run, state)
    replay(run)
    return state


def finish_c3_replay(run):
    state = status_read(run)
    if state["c3"] != "RECEIPT_VERIFIED_PENDING_REPLAY":
        raise StopBatch("C3_PHASE_INVALID")
    rows = replay(run)
    second = child(run, "resume")
    if (receipt_identity(second) != state.get("receipt_identity") or
            len([x for x in rows if x["stage"] == "c3"]) != 1):
        raise StopBatch("C3_REPLAY_MISMATCH")
    state = status_read(run)
    state["c3"] = "RECEIPT_VERIFIED_PENDING_REVOCATION"
    status_write(run, state)
    return finish_c3_revocation(run)


def execute(run):
    verify(run)
    try:
        state = status_read(run)
        if state["s00"] == "NOT_STARTED":
            ledger = BatchLedger(run)
            try:
                existing = ledger.rows()
            finally:
                ledger.close()
            if existing:
                # Only two fully settled, contract-valid responses can restore PASS.
                if ({x["label"] for x in existing} != {"s00-1", "s00-2"} or
                        any(x["stage"] != "s00" or x["status"] != "SETTLED"
                            for x in existing)):
                    raise StopBatch("S00_INTERRUPTED_NO_RETRY")
                replay(run)
                validate_s00_final(json.loads((run / "s00-2.response.json").read_bytes()))
                state["s00"] = "PASS"
                status_write(run, state)
            else:
                run_s00(run)
        elif state["s00"] != "PASS":
            return state
        c3_phase = status_read(run)["c3"]
        if c3_phase == "RECEIPT_VERIFIED_PENDING_REPLAY":
            return finish_c3_replay(run)
        if c3_phase == "RECEIPT_VERIFIED_PENDING_REVOCATION":
            return finish_c3_revocation(run)
        if c3_phase != "NOT_STARTED":
            return status_read(run)
        # A restored PASS marker alone cannot authorize the next paid stage.
        replay(run)
        first = child(run, "resume")
        if first.get("status") != "RECEIPT_VERIFIED":
            ledger = BatchLedger(run)
            try:
                c3_rows = [x for x in ledger.rows() if x["label"] == "c3-1"]
                batch_status = c3_rows[0]["status"] if len(c3_rows) == 1 else None
            finally:
                ledger.close()
            state = status_read(run)
            state["c3"] = c3_result_status(first, batch_status)
            state["stop_category"] = c3_effective_reason(first) or "C3_NOT_VERIFIED"
            status_write(run, state)
            return state
        state = status_read(run)
        state["receipt_identity"] = receipt_identity(first)
        state["c3"] = "RECEIPT_VERIFIED_PENDING_REPLAY"
        status_write(run, state)
        return finish_c3_replay(run)
    except (StopBatch, ModelCallError) as error:
        if str(error) == "STATUS_WRITE_FAILED":
            # Do not overwrite the last durable phase after a failed status write.
            raise
        state = status_read(run)
        state["stop_category"] = str(error)
        if state["s00"] != "PASS":
            state["s00"] = "STOPPED"
        elif state["c3"] not in {"RECEIPT_VERIFIED_PENDING_REPLAY",
                                  "RECEIPT_VERIFIED_PENDING_REVOCATION"}:
            state["c3"] = "STOPPED"
        status_write(run, state)
        return state


def summary(run):
    rows = replay(run, allow_interrupted=True)
    status = status_read(run)
    all_settled = all(x["status"] == "SETTLED" for x in rows)
    return {"batch": run.name, "status": status,
        "raw_replay": "VERIFIED" if all_settled else "INCOMPLETE",
        "api_requests": len(rows) if all_settled else None,
        "api_request_count_status": "EXACT_ALL_SETTLED" if all_settled else "UNKNOWN_RESERVED_ATTEMPT",
        "request_slots_used": len(rows),
        "confirmed_responses": sum(bool(x["response_sha"]) for x in rows),
        "cost_status": "USAGE_SETTLED_ESTIMATE" if all_settled else "UNKNOWN_BILLING",
        "estimated_micro_cny": sum(x["charge"] for x in rows) if all_settled else None,
        "reserved_micro_cny": sum(x["reserved"] for x in rows),
        "requests": [{k: x[k] for k in ("label", "stage", "status", "reserved", "charge",
            "request_sha", "response_sha", "input_tokens", "output_tokens",
            "finish_reason", "thinking_present", "error_class")}
            | {"evidence_status": x.get("evidence_status", "PRESENT")} for x in rows]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "execute", "resume", "revoke", "replay"))
    parser.add_argument("batch", nargs="?")
    args = parser.parse_args()
    try:
        if args.mode == "prepare":
            result = prepare()
        else:
            if not args.batch or not args.batch.replace("-", "").isalnum():
                raise StopBatch("INVALID_BATCH_ID")
            check_local_root()
            run = LOCAL / args.batch
            if not run.is_dir() or run.is_symlink() or run.stat().st_mode & 0o077:
                raise StopBatch("INVALID_BATCH_DIRECTORY")
            if args.mode == "execute":
                execute(run)
                result = summary(run)
            elif args.mode == "resume":
                result = run_c3_resume(run)
            elif args.mode == "revoke":
                revoke_execution(run)
                result = {"status": "REVOKED"}
            else:
                result = summary(run)
        print(json.dumps(result, sort_keys=True))
    except (StopBatch, ModelCallError) as error:
        print(json.dumps({"status": "STOPPED", "reason": str(error)}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
