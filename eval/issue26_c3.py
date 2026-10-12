"""Issue #26: one synthetic C3 call, gated by a fresh GitHub authorization.

`prepare` is offline and never reads the API key. `execute` requires a matching
owner comment on Issue #26, an unchanged committed Freeze, and a 24-hour-old-or-
newer price snapshot. A reserved/unknown request is never sent a second time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen, build_opener, ProxyHandler, HTTPRedirectHandler

from ada.adapters.accounted import AccountedProposalModel, resume_with_host_authority
from ada.adapters.cloud import CloudConfig, ModelCallError, OpenAICompatibleProposalModel
from ada.agent.recovery import RecoveryController
from ada.domain.contracts import Requirement
from ada.state.control import ControlStore, Limit
from ada.state.recovery_store import RecoveryStore
from ada.state.store import RunStore

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local" / "issue26_c3"
MODEL = "qwen3.7-plus-2026-05-26"
REQ = Requirement("req-c3-contract", "v1", "Synthetic human clarification",
                  {"kind": "semantic", "table": "synthetic_orders"})
FILES = ("eval/issue26_c3.py", "src/ada/adapters/cloud.py",
         "src/ada/adapters/accounted.py", "src/ada/agent/recovery.py",
         "src/ada/state/control.py", "src/ada/state/recovery_store.py",
         "src/ada/state/store.py", "src/ada/domain/contracts.py", "pyproject.toml", "uv.lock")
CONTROL_TABLES = {"authority", "configuration", "limits", "requests", "audit",
                  "response_evidence"}


class Stop(Exception):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def endpoint():
    base = os.environ.get("DASHSCOPE_BASE_URL", "").rstrip("/")
    p = urlparse(base)
    if (p.scheme != "https" or not p.hostname or
            not p.hostname.endswith(".cn-beijing.maas.aliyuncs.com") or
            p.path != "/compatible-mode/v1" or p.port or p.username or p.password or
            p.query or p.fragment):
        raise Stop("BEIJING_ENDPOINT_UNCONFIRMED")
    return base + "/chat/completions"


def config(url):
    return CloudConfig("issue26-c3-contract-v1", "openai_compatible", MODEL, url,
        "env:DASHSCOPE_API_KEY", "synthetic_only", 30, 4096, 4608, 4096,
        0.6, 0, 2_000_000, 8_000_000,
        (("enable_thinking", True), ("preserve_thinking", False),
         ("thinking_budget", 2048), ("seed", 1729)))


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def code_identity():
    if git("status", "--porcelain"):
        raise Stop("DIRTY_WORKTREE")
    return {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"),
            "files": {name: digest((ROOT / name).read_bytes()) for name in FILES}}


def private_directory(path):
    if path.is_symlink():
        raise Stop("UNSAFE_EVIDENCE_DIRECTORY")
    path.mkdir(mode=0o700)
    os.chmod(path, 0o700)


def save_once(path, raw, mode=0o600):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as file:
        file.write(raw)
        file.flush()
        os.fsync(file.fileno())


def projection(cfg, evidence_id):
    return OpenAICompatibleProposalModel(cfg, None).project([{"role": "user", "content":
        {"answer": "confirmed", "evidence_id": evidence_id, "source": "synthetic_orders"}}])


def freeze_read(run):
    path = run / "freeze.json"
    if path.is_symlink() or path.stat().st_mode & 0o777 != 0o400:
        raise Stop("FREEZE_PERMISSIONS")
    value = json.loads(path.read_bytes())
    claimed = value.pop("sha256", None)
    if claimed != digest(canonical(value)):
        raise Stop("FREEZE_HASH_MISMATCH")
    value["sha256"] = claimed
    return value


def verify(run):
    if (LOCAL.parent.is_symlink() or LOCAL.is_symlink() or
            not LOCAL.is_dir() or LOCAL.stat().st_mode & 0o077 or
            run.is_symlink() or not run.is_dir() or run.stat().st_mode & 0o077):
        raise Stop("UNSAFE_EVIDENCE_DIRECTORY")
    frozen = freeze_read(run)
    if (frozen["issue"] != 26 or frozen["batch"] != run.name or
            frozen["code"] != code_identity() or frozen["endpoint"] != endpoint() or
            frozen["model"] != MODEL or frozen["request_sha256"] != digest(canonical(
                frozen["request"])) or frozen["request"] != projection(config(endpoint()),
                frozen["evidence_id"]) or frozen["policy"] != policy() or
            frozen["raw_directory"] != f".local/issue26_c3/{run.name}" or
            frozen["stop_rules"] != "one_request_no_retry_unknown_or_missing_evidence_stops" or
            frozen["replay_rules"] != "settled_same_request_id_no_new_http_require_current_authority"):
        raise Stop("FREEZE_DRIFT")
    return frozen


def policy():
    return {"max_requests": 1, "budget_micro_cny": 50000,
            "reserved_micro_cny": 42064, "input_tokens": 4608,
            "max_completion_tokens": 4096, "output_reservation_tokens": 4106,
            "thinking_budget": 2048, "temperature": 0.6, "seed": 1729,
            "timeout_seconds": 30, "retry_limit": 0,
            "price_micro_cny_per_million": {"input": 2_000_000, "output": 8_000_000},
            "price_source": "https://help.aliyun.com/zh/model-studio/model-pricing",
            "data": "synthetic_orders_only"}


def authorization_line(frozen):
    return (f"ADA-ISSUE26-C3-AUTHORIZE batch={frozen['batch']} "
            f"freeze_sha256={frozen['sha256']} model={MODEL} "
            "max_requests=1 max_cny=0.05")


def prepare():
    identity = code_identity()
    url = endpoint()
    if LOCAL.parent.is_symlink() or (LOCAL.parent.exists() and
            (not LOCAL.parent.is_dir() or LOCAL.parent.stat().st_mode & 0o077)):
        raise Stop("UNSAFE_EVIDENCE_DIRECTORY")
    if not LOCAL.parent.exists():
        private_directory(LOCAL.parent)
    if LOCAL.is_symlink() or (LOCAL.exists() and LOCAL.stat().st_mode & 0o077):
        raise Stop("UNSAFE_EVIDENCE_DIRECTORY")
    if not LOCAL.exists():
        private_directory(LOCAL)
    run = LOCAL / (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8])
    private_directory(run)
    private_directory(run / "runs")
    store = RunStore(run / "runs")
    control = ControlStore(store.directory, store.run_id)
    cfg = config(url)
    try:
        control.bind_config(cfg)
        control.db.execute("CREATE TABLE response_evidence ("
            "request_id TEXT PRIMARY KEY, response_sha256 TEXT NOT NULL)")
        inert = AccountedProposalModel(OpenAICompatibleProposalModel(cfg, None), control,
            request_id="continuation_1", operation_id="continuation_1",
            requirement_id=REQ.id, subject="synthetic-owner", source="synthetic_orders",
            input_version="input-v1", requirement_version=REQ.version)
        started = RecoveryController(store, inert).start(REQ,
            {"synthetic_orders": [{"order_id": "SYN-1"}]}, "Confirm synthetic meaning",
            "input-v1", {"version": cfg.version, "provider": cfg.provider,
                "model_id": cfg.model_id, "credential_ref": cfg.credential_ref,
                "data_rule": cfg.data_rule, "model_call_limit": 1,
                "operation_timeout_seconds": cfg.timeout_seconds, "retry_limit": 0})
        limit = Limit(1, 4608, 4106, 42064)
        for scope, owner in (("operation", "continuation_1"),
                             ("requirement", REQ.id), ("run", store.run_id)):
            control.set_limit(scope, owner, cfg.version, limit)
        for kind in ("permission", "approval"):
            for scope, action in (("model", "model:propose"),
                                  ("execute", "write_synthetic_receipt")):
                control.record_authority(kind + "-" + scope + "-c3", kind,
                    "synthetic-owner", REQ.id, "synthetic_orders", action,
                    "input-v1", REQ.version, cfg.version)
        body = {"issue": 26, "batch": run.name, "created_unix": int(time.time()),
                "code": identity, "endpoint": url, "model": MODEL, "policy": policy(),
                "run_id": started["run_id"], "requirement_id": REQ.id,
                "evidence_id": started["evidence_id"],
                "raw_directory": f".local/issue26_c3/{run.name}",
                "stop_rules": "one_request_no_retry_unknown_or_missing_evidence_stops",
                "replay_rules": "settled_same_request_id_no_new_http_require_current_authority",
                "request": projection(cfg, started["evidence_id"])}
        body["request_sha256"] = digest(canonical(body["request"]))
        body["sha256"] = digest(canonical(body))
        save_once(run / "freeze.json", canonical(body) + b"\n", 0o400)
        os.chmod(run / "freeze.json", 0o400)
    finally:
        control.close()
        store.close()
    verify(run)
    return {"batch": run.name, "freeze_sha256": body["sha256"],
            "request_sha256": body["request_sha256"], "api_requests": 0,
            "authorization": "PENDING_GITHUB_ISSUE26_COMMENT",
            "authorization_line": authorization_line(body)}


def authorization(comment_id, frozen, receipt_path=None):
    if not re.fullmatch(r"[1-9][0-9]*", comment_id):
        raise Stop("PAID_AUTHORIZATION_MISSING")
    if receipt_path is None:
        request = Request("https://api.github.com/repos/yuhong-zhang202/ADA/issues/"
                          f"comments/{comment_id}", headers={"Accept": "application/vnd.github+json"})
        try:
            with urlopen(request, timeout=10) as response:
                item = json.loads(response.read(32769))
        except (OSError, ValueError, HTTPError, URLError):
            raise Stop("PAID_AUTHORIZATION_UNVERIFIED") from None
    else:
        # Private GitHub repositories can be read through the authenticated
        # connector even when the local CLI has no GitHub token. The operator
        # exports only the comment identity fields into this owner-only file.
        # This route explicitly trusts that connector export; the file is not
        # a cryptographic substitute for a live GitHub API read.
        try:
            meta = receipt_path.lstat()
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid() or
                    meta.st_mode & 0o777 != 0o600 or meta.st_size > 8192):
                raise Stop("PAID_AUTHORIZATION_RECEIPT_UNSAFE")
            item = json.loads(receipt_path.read_bytes())
        except (OSError, ValueError, TypeError):
            raise Stop("PAID_AUTHORIZATION_RECEIPT_UNSAFE") from None
    if (not isinstance(item, dict) or not isinstance(item.get("body"), str) or
            not isinstance(item.get("user"), dict)):
        raise Stop("PAID_AUTHORIZATION_UNVERIFIED")
    directives = [line for line in item.get("body", "").splitlines()
                  if line.startswith("ADA-ISSUE26-C3-AUTHORIZE ")]
    if (item.get("id") != int(comment_id) or
            item.get("issue_url") != "https://api.github.com/repos/yuhong-zhang202/ADA/issues/26" or
            item.get("user", {}).get("login") != "yuhong-zhang202" or
            not isinstance(item.get("created_at"), str) or
            item.get("created_at") != item.get("updated_at") or
            directives != [authorization_line(frozen)]):
        raise Stop("PAID_AUTHORIZATION_UNVERIFIED")
    return {"comment_id": int(comment_id), "comment_sha256": digest(canonical(item))}


class RecordedTransport:
    def __init__(self, run, frozen):
        self.run, self.frozen = run, frozen

    def post(self, cfg, payload):
        raw_request = canonical(payload)
        if raw_request != canonical(self.frozen["request"]):
            raise ModelCallError("request_projection_drift")
        if len(raw_request) + 512 > cfg.max_input_tokens:
            raise ModelCallError("input_precheck_over_cap")
        secret = os.environ.get("DASHSCOPE_API_KEY")
        if not secret:
            raise ModelCallError("credential_unavailable")
        if secret.encode() in raw_request:
            raise ModelCallError("key_in_request_body")
        try:
            save_once(self.run / "c3-1.request.json", raw_request)
        except OSError:
            raise ModelCallError("request_evidence_write_failed") from None
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        req = Request(cfg.endpoint, data=raw_request, method="POST",
                      headers={"Content-Type": "application/json",
                               "Authorization": "Bearer " + secret})
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(
                    req, timeout=cfg.timeout_seconds) as response:
                raw = response.read(131073)
        except HTTPError as error:
            raise ModelCallError({401: "authentication_denied", 403: "access_denied",
                429: "rate_limited"}.get(error.code, "http_failure")) from None
        except (TimeoutError, URLError, OSError):
            raise ModelCallError("network_unknown") from None
        if len(raw) > 131072 or secret.encode() in raw:
            raise ModelCallError("response_unsafe_or_too_large")
        try:
            save_once(self.run / "c3-1.response.json", raw)
        except OSError:
            raise ModelCallError("response_evidence_write_failed") from None
        control_path = self.run / "runs" / self.frozen["run_id"] / "c3_control.sqlite"
        try:
            with sqlite3.connect(control_path, timeout=5) as db:
                db.execute("INSERT INTO response_evidence VALUES (?,?)",
                           ("continuation_1", digest(raw)))
        except sqlite3.Error:
            raise ModelCallError("response_digest_persist_failed") from None
        try:
            item = json.loads(raw)
            usage = item["usage"]
            p, c, total = (usage[x] for x in
                           ("prompt_tokens", "completion_tokens", "total_tokens"))
            if (item["model"] != MODEL or any(type(x) is not int or x < 0
                    for x in (p, c, total)) or p + c != total or
                    p > 4608 or c > 4106 or
                    item["choices"][0]["finish_reason"] not in {"stop", "tool_calls", "length"}):
                raise ValueError("invalid_response")
            return item
        except (KeyError, IndexError, TypeError, ValueError):
            raise ModelCallError("response_identity_or_usage_invalid") from None


def read_control_status(run, frozen):
    """Inspect existing control schema without creating or repairing anything."""
    control_path = run / "runs" / frozen["run_id"] / "c3_control.sqlite"
    if (control_path.is_symlink() or not control_path.is_file() or
            any(Path(str(control_path) + suffix).is_symlink() or
                Path(str(control_path) + suffix).exists()
                for suffix in ("-journal", "-wal"))):
        raise Stop("CONTROL_EVIDENCE_MISSING")
    try:
        with sqlite3.connect(f"file:{control_path}?mode=ro&immutable=1", uri=True) as readonly:
            tables = {row[0] for row in readonly.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if not CONTROL_TABLES <= tables:
                raise Stop("CONTROL_SCHEMA_MISSING")
            ids = [row[0] for row in readonly.execute("SELECT request_id FROM requests")]
            if any(value != "continuation_1" for value in ids) or len(ids) > 1:
                raise Stop("CONTROL_REQUEST_IDENTITY_INVALID")
            return readonly.execute("SELECT status FROM requests WHERE "
                                    "request_id='continuation_1'").fetchone()
    except sqlite3.Error:
        raise Stop("CONTROL_EVIDENCE_INVALID") from None


def execute(batch, comment_id, *, connector_receipt=False):
    run = LOCAL / batch
    frozen = verify(run)
    replay(batch)
    prior = read_control_status(run, frozen)
    if prior is not None and prior != ("SETTLED",):
        raise Stop("REQUEST_INCOMPLETE_NO_RETRY")
    if time.time() - frozen["created_unix"] > 86400 and prior != ("SETTLED",):
        raise Stop("FREEZE_PRICE_SNAPSHOT_STALE")
    auth = authorization(comment_id, frozen,
        run / "authorization_comment.json" if connector_receipt else None)
    marker = run / "authorization.json"
    if marker.exists():
        if json.loads(marker.read_bytes()) != auth:
            raise Stop("AUTHORIZATION_CHANGED")
    else:
        save_once(marker, canonical(auth) + b"\n")
    store = RecoveryStore.open(run / "runs", frozen["run_id"])
    control = ControlStore(store.directory, store.run_id)
    try:
        cfg = config(endpoint())
        model = AccountedProposalModel(OpenAICompatibleProposalModel(cfg,
            RecordedTransport(run, frozen)), control,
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
        row = control.request("continuation_1")
        return {"result": result, "request_status": row["status"] if row else None,
                "estimated_micro_cny": row["actual_cost"] if row and row["status"] == "SETTLED" else None,
                "requirement_acceptance": "NOT_PERFORMED"}
    finally:
        control.close()
        store.close()


def revoke(batch):
    run = LOCAL / batch
    frozen = verify(run)
    replay(batch)
    read_control_status(run, frozen)
    store = RecoveryStore.open(run / "runs", frozen["run_id"])
    control = ControlStore(store.directory, store.run_id)
    try:
        row = control.request("continuation_1")
        if not row or row["status"] != "SETTLED":
            raise Stop("REVOKE_REQUIRES_SETTLED_REQUEST")
        record = control.db.execute("SELECT revoked FROM authority WHERE record_id=?",
                                    ("approval-execute-c3",)).fetchone()
        if record == (0,):
            control.revoke("approval-execute-c3")
        elif record != (1,):
            raise Stop("EXECUTION_APPROVAL_RECORD_INVALID")
        return {"batch": batch, "execution_approval": "REVOKED", "api_requests_added": 0}
    finally:
        control.close()
        store.close()


def verify_initial_history(records, frozen, directory):
    """Validate the original Run/Requirement/Evidence chain without opening a writer."""
    if not records or any(row[1:4] != (frozen["run_id"], REQ.id, REQ.version)
                          or not isinstance(row[5], dict) for row in records):
        raise Stop("REPLAY_RUN_HISTORY_INVALID")
    one = lambda kind: [row for row in records if row[4] == kind]
    expected_config = {"version": "issue26-c3-contract-v1",
        "provider": "openai_compatible", "model_id": MODEL,
        "credential_ref": "env:DASHSCOPE_API_KEY", "data_rule": "synthetic_only",
        "model_call_limit": 1, "operation_timeout_seconds": 30, "retry_limit": 0}
    required = {"use_case", "requirement", "configuration", "evidence",
                "manifest", "human_wait"}
    if ([row[4] for row in records[:7]] != ["use_case", "requirement",
            "configuration", "evidence", "manifest", "human_wait", "state"] or
            any(len(one(kind)) != 1 for kind in required) or
            one("requirement")[0][5] != json.loads(canonical(REQ.record())) or
            one("configuration")[0][5] != expected_config or
            one("evidence")[0][0] != frozen["evidence_id"] or
            one("evidence")[0][5] != {"input_version": "input-v1", "synthetic": True} or
            one("human_wait")[0][5] != {"question": "Confirm synthetic meaning",
                                         "evidence_id": frozen["evidence_id"]} or
            one("use_case")[0][5] != {"task": REQ.description,
                                      "scope": "C1_synthetic_only"}):
        raise Stop("REPLAY_RUN_HISTORY_INVALID")
    manifest = one("manifest")[0][5]
    if not isinstance(manifest, dict) or manifest != {"evidence_id": frozen["evidence_id"],
                    "evidence_file": frozen["evidence_id"] + ".json",
                    "sha256": manifest.get("sha256"), "input_version": "input-v1"}:
        raise Stop("REPLAY_RUN_HISTORY_INVALID")
    path = directory / manifest["evidence_file"]
    try:
        if (path.is_symlink() or not path.is_file() or
                digest(path.read_bytes()) != manifest["sha256"] or
                json.loads(path.read_bytes()) !=
                    {"synthetic_orders": [{"order_id": "SYN-1"}]}):
            raise Stop("REPLAY_RUN_HISTORY_INVALID")
    except (OSError, ValueError, TypeError):
        raise Stop("REPLAY_RUN_HISTORY_INVALID") from None
    states = one("state")
    if not states or states[0][5] != {"lifecycle": "WAITING_HUMAN", "outcome": None}:
        raise Stop("REPLAY_RUN_HISTORY_INVALID")


def verify_control_ledger(snapshot, frozen, status, error_class=None):
    """Check host authority, immutable config/limits, and request audit evidence."""
    configurations, limits, authority, audit = snapshot
    cfg = config(frozen["endpoint"])
    fingerprint = digest(json.dumps(asdict(cfg), sort_keys=True,
        separators=(",", ":")).encode())
    if configurations != [(cfg.version, fingerprint)]:
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    expected_limits = sorted((scope, owner, cfg.version, 1, 4608, 4106, 42064)
        for scope, owner in (("operation", "continuation_1"),
                             ("requirement", REQ.id), ("run", frozen["run_id"])))
    if sorted(limits) != expected_limits:
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    expected_authority = {
        f"{kind}-{scope}-c3": (kind, "synthetic-owner", REQ.id,
            "synthetic_orders", action, "input-v1", REQ.version, cfg.version)
        for kind in ("permission", "approval")
        for scope, action in (("model", "model:propose"),
                              ("execute", "write_synthetic_receipt"))}
    if len(authority) != 4 or {row[0] for row in authority} != set(expected_authority):
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    for row in authority:
        if row[1:9] != expected_authority[row[0]] or row[9] not in (0, 1):
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    grants = [(seq, kind, reference, detail) for seq, kind, reference, detail in audit
              if kind == "authority_granted"]
    if grants != [(seq, "authority_granted", key, expected_authority[key][0])
                  for seq, key in enumerate(expected_authority, start=1)]:
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    revocations = [(seq, kind, reference, detail) for seq, kind, reference, detail in audit
                   if kind == "authority_revoked"]
    expected_revocations = [("authority_revoked", row[0], "host_controlled")
                            for row in authority if row[9] == 1]
    if (sorted((kind, reference, detail) for _, kind, reference, detail in revocations)
            != sorted(expected_revocations) or
            any(seq <= next(grant[0] for grant in grants if grant[2] == reference)
                for seq, _, reference, _ in revocations)):
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    allowed_audit = {"authority_granted", "authority_revoked", "request_reserved",
                     "request_settled", "request_unknown", "request_not_sent"}
    if any(kind not in allowed_audit for _, kind, _, _ in audit):
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    reserved = [(seq, reference, detail) for seq, kind, reference, detail in audit
                if kind == "request_reserved"]
    closed = [(seq, reference, detail) for seq, kind, reference, detail in audit
              if kind == "request_settled"]
    unknown = [(seq, reference, detail) for seq, kind, reference, detail in audit
               if kind == "request_unknown"]
    not_sent = [(seq, reference, detail) for seq, kind, reference, detail in audit
                if kind == "request_not_sent"]
    if status is None:
        if reserved or closed or unknown or not_sent:
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
        return
    if (len(reserved) != 1 or
            reserved[0][1:] != ("continuation_1", "before_transport") or
            any(grant[0] >= reserved[0][0] for grant in grants) or
            any(seq <= reserved[0][0] for seq, _, _, _ in revocations)):
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    if status == "SETTLED":
        if (len(closed) != 1 or unknown or not_sent or
                closed[0][1:] != ("continuation_1", "usage_recorded") or
                reserved[0][0] >= closed[0][0] or
                any(seq <= closed[0][0] for seq, _, _, _ in revocations)):
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    elif status == "PENDING":
        if closed or unknown or not_sent or error_class is not None:
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    elif status == "UNKNOWN":
        if (closed or not_sent or len(unknown) != 1 or not error_class or
                unknown[0][1:] != ("continuation_1", error_class) or
                unknown[0][0] <= reserved[0][0]):
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
    elif status == "NOT_SENT":
        expected_detail = {"error_class": error_class, "subject": "synthetic-owner",
            "source": "synthetic_orders", "action": "model:propose",
            "input_version": "input-v1", "requirement_version": REQ.version,
            "projection_sha256": frozen["request_sha256"], "reserve_input": 4608,
            "reserve_output": 4106, "reserve_cost": 42064}
        if (closed or unknown or len(not_sent) != 1 or
                error_class not in {"synthetic_projection_required",
                    "input_projection_too_large", "credential_unavailable"} or
                not_sent[0][1] != "continuation_1" or
                not_sent[0][0] <= reserved[0][0]):
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
        try:
            if json.loads(not_sent[0][2]) != expected_detail:
                raise Stop("REPLAY_CONTROL_LEDGER_INVALID")
        except (TypeError, ValueError):
            raise Stop("REPLAY_CONTROL_LEDGER_INVALID") from None
    else:
        raise Stop("REPLAY_CONTROL_LEDGER_INVALID")


def verify_verified_event_history(records, frozen, input_tokens, output_tokens, artifact_sha):
    """Match the deterministic successful continuation before trusting its artifact."""
    tail = [(record[4], record[5]) for record in records[7:]]
    cursor = 0
    attempts = 0
    kind = lambda: tail[cursor][0] if cursor < len(tail) else None
    while True:
        replayed = attempts > 0
        expected_start = {"call": 1, "model_id": MODEL,
            "provider": "openai_compatible", "config_version": "issue26-c3-contract-v1",
            "replay": replayed}
        if kind() != "model_call_started" or tail[cursor][1] != expected_start:
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        cursor += 1
        attempts += 1
        if kind() != "model_usage":
            if kind() == "model_call_started":
                continue  # Crash after the durable start, before usage was appended.
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        usage = {"input_tokens": input_tokens, "output_tokens": output_tokens}
        if replayed:
            usage["replayed"] = True
        if tail[cursor][1] != {"call": 1, "usage": usage}:
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        cursor += 1
        if kind() != "gate":
            if kind() == "model_call_started":
                continue  # Crash after usage, before the Gate.
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        if tail[cursor][1] != {"execution_id": "continuation_1", "allowed": True,
                               "reason": "synthetic_only"}:
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        cursor += 1
        if kind() != "human_answer":
            if kind() == "model_call_started":
                continue  # Crash after the Gate, before the answer event.
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        if tail[cursor][1] != {"answer": "confirmed", "execution_id": "continuation_1"}:
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        cursor += 1
        if kind() == "execution_intent":
            break
        if kind() != "model_call_started":
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        # Crash after the answer event, before the durable execution intent.
    required = [
        ("execution_intent", {"execution_id": "continuation_1", "answer": "confirmed",
                              "effect": "verifiable_synthetic_file"}),
        ("execution_complete", {"execution_id": "continuation_1",
                                "artifact": "attempts/continuation_1/result.json",
                                "sha256": artifact_sha}),
        ("artifact_validation", {"execution_id": "continuation_1", "status": "VERIFIED",
                                 "validator": "C1_SYNTHETIC_V1", "sha256": artifact_sha,
                                 "evidence_ids": [frozen["evidence_id"]]}),
    ]
    if tail[cursor:cursor + len(required)] != required:
        raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
    cursor += len(required)
    if cursor < len(tail) and tail[cursor][0] == "state":
        if tail[cursor][1] != {"lifecycle": "INVESTIGATING", "outcome": None}:
            raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")
        cursor += 1
    if any(item != ("resume_denied", {"reason": "approval_invalid",
                 "execution_id": "continuation_1"}) for item in tail[cursor:]):
        raise Stop("REPLAY_VERIFIED_EVENT_HISTORY_INVALID")


def replay(batch):
    """Read only; never opens ControlStore or repairs a missing SQLite table."""
    run = LOCAL / batch
    frozen = verify(run)
    runs_directory = run / "runs"
    directory = runs_directory / frozen["run_id"]
    if (runs_directory.is_symlink() or directory.is_symlink() or
            not runs_directory.is_dir() or not directory.is_dir()):
        raise Stop("REPLAY_RUN_DIRECTORY_INVALID")
    for name in ("c3_control.sqlite", "state.sqlite"):
        path = directory / name
        if (path.is_symlink() or not path.is_file() or
                any(Path(str(path) + suffix).is_symlink() or
                    Path(str(path) + suffix).exists()
                    for suffix in ("-journal", "-wal"))):
            raise Stop("REPLAY_CONTROL_EVIDENCE_INVALID")
    db = sqlite3.connect(f"file:{directory / 'c3_control.sqlite'}?mode=ro&immutable=1",
                         uri=True)
    state = sqlite3.connect(f"file:{directory / 'state.sqlite'}?mode=ro&immutable=1",
                            uri=True)
    try:
        db.execute("PRAGMA query_only=ON")
        state.execute("PRAGMA query_only=ON")
        tables = {entry[0] for entry in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not CONTROL_TABLES <= tables:
            raise Stop("REPLAY_CONTROL_EVIDENCE_INVALID")
        rows = db.execute("SELECT request_id,status,actual_input,actual_output,actual_cost,"
            "proposal,error_class,projection_sha256,provider,model_id,config_version,"
            "requirement_id,operation_id,reserve_input,reserve_output,reserve_cost,"
            "subject,source,action,input_version,requirement_version "
            "FROM requests").fetchall()
        if any(entry[0] != "continuation_1" for entry in rows) or len(rows) > 1:
            raise Stop("REPLAY_CONTROL_REQUEST_IDENTITY")
        row = rows[0][1:] if rows else None
        response_rows = list(db.execute("SELECT request_id,response_sha256 "
            "FROM response_evidence"))
        if (len(response_rows) > 1 or
                any(request_id != "continuation_1" for request_id, _ in response_rows)):
            raise Stop("REPLAY_RESPONSE_EVIDENCE_IDENTITY")
        stored_response_hash = (response_rows[0][1],) if response_rows else None
        ledger = (list(db.execute("SELECT version,sha256 FROM configuration")),
            list(db.execute("SELECT scope,owner,config_version,calls,input_tokens,"
                            "output_tokens,cost_micros FROM limits")),
            list(db.execute("SELECT record_id,kind,subject,requirement_id,source,"
                "action,input_version,requirement_version,config_version,revoked "
                "FROM authority")),
            list(db.execute("SELECT seq,kind,reference,detail FROM audit ORDER BY seq")))
        records = [(id, run_id, requirement_id, version, kind, json.loads(payload))
            for id, run_id, requirement_id, version, kind, payload in state.execute(
                "SELECT id,run_id,requirement_id,version,kind,payload "
                "FROM events ORDER BY rowid")]
    except (sqlite3.Error, ValueError, TypeError):
        raise Stop("REPLAY_CONTROL_EVIDENCE_INVALID") from None
    finally:
        db.close()
        state.close()
    verify_initial_history(records, frozen, directory)
    events = [(row[4], row[5]) for row in records]
    if row is None:
        verify_control_ledger(ledger, frozen, None)
        if (len(records) != 7 or stored_response_hash or
                any((run / f"c3-1.{part}.json").is_symlink() or
                    (run / f"c3-1.{part}.json").exists()
                    for part in ("request", "response")) or
                any((directory / name).is_symlink() or (directory / name).exists()
                    for name in ("resume.lock", "attempts"))):
            raise Stop("REPLAY_PRIOR_WORK_EVIDENCE")
        return {"batch": batch, "request_status": "NOT_STARTED", "api_requests": 0,
                "proposal_legal": None, "program_gate": None,
                "synthetic_artifact_verified": False, "requirement_acceptance": False}
    request_path = run / "c3-1.request.json"
    response_path = run / "c3-1.response.json"
    if (row[6:12] != (frozen["request_sha256"], "openai_compatible", MODEL,
                      "issue26-c3-contract-v1", REQ.id, "continuation_1") or
            row[12:15] != (4608, 4106, 42064) or
            row[15:20] != ("synthetic-owner", "synthetic_orders", "model:propose",
                           "input-v1", REQ.version)):
        raise Stop("REPLAY_CONTROL_REQUEST_IDENTITY")
    verify_control_ledger(ledger, frozen, row[0], row[5])
    if row[0] != "SETTLED":
        if (any(value is not None for value in row[1:5]) or
                (row[0] == "NOT_SENT" and (stored_response_hash or
                    request_path.exists() or response_path.exists()))):
            raise Stop("REPLAY_CONTROL_EVIDENCE_INVALID")
        return {"batch": batch, "request_status": row[0], "api_requests": None,
                "estimated_micro_cny": None, "evidence": "INCOMPLETE_UNKNOWN_NO_RETRY"}
    if (row[1] is None or row[2] is None or row[3] is None or
            row[1] > 4608 or row[2] > 4106 or row[3] > 42064):
        raise Stop("REPLAY_CONTROL_REQUEST_IDENTITY")
    if (request_path.is_symlink() or response_path.is_symlink() or
            not request_path.is_file() or not response_path.is_file() or
            request_path.read_bytes() != canonical(frozen["request"]) or
            not stored_response_hash or
            digest(response_path.read_bytes()) != stored_response_hash[0]):
        raise Stop("REPLAY_RAW_EVIDENCE_INVALID")
    try:
        response = json.loads(response_path.read_bytes())
        usage = response["usage"]
        p, c, total = (usage[x] for x in ("prompt_tokens", "completion_tokens", "total_tokens"))
        if (response["model"] != MODEL or any(type(x) is not int or x < 0
                for x in (p, c, total)) or p + c != total or
                (p, c, config(endpoint()).estimated_cost_micros(p, c)) != row[1:4]):
            raise ValueError("response_usage_mismatch")
        class Cached:
            def post(self, cfg, payload):
                return response
        proposal, _ = OpenAICompatibleProposalModel(config(endpoint()), Cached()).propose_projected(
            frozen["request"])
        if proposal != row[4]:
            raise ValueError("proposal_mismatch")
        if row[5] == "invalid_proposal":
            legal = False
        else:
            action = json.loads(proposal)
            legal = (isinstance(action, dict) and
                set(action) == {"tool", "parameters", "reason", "evidence_ids"} and
                action["tool"] == "write_synthetic_receipt" and
                action["parameters"] == {"answer": "confirmed"} and
                action["evidence_ids"] == [frozen["evidence_id"]])
    except (KeyError, IndexError, TypeError, ValueError, ModelCallError):
        raise Stop("REPLAY_RAW_EVIDENCE_INVALID") from None
    gates = [(i, e) for i, (kind, e) in enumerate(events) if kind == "gate" and
             e.get("execution_id") == "continuation_1"]
    allowed_positions = [i for i, e in gates if e.get("allowed") is True]
    if allowed_positions and not legal:
        raise Stop("REPLAY_GATE_PROPOSAL_MISMATCH")
    intents = [(i, e) for i, (kind, e) in enumerate(events) if kind == "execution_intent"]
    completes = [(i, e) for i, (kind, e) in enumerate(events) if kind == "execution_complete"]
    validations = [(i, e) for i, (kind, e) in enumerate(events) if kind == "artifact_validation"]
    if (intents or completes or validations) and (
            len(intents) != 1 or not allowed_positions or
            any(i >= intents[0][0] for i in allowed_positions) or
            intents[0][1].get("execution_id") != "continuation_1" or
            intents[0][1].get("answer") != "confirmed" or
            intents[0][1].get("effect") != "verifiable_synthetic_file" or
            (completes and (len(completes) != 1 or completes[0][0] <= intents[0][0] or
                completes[0][1].get("execution_id") != "continuation_1" or
                completes[0][1].get("artifact") !=
                    "attempts/continuation_1/result.json"))):
        raise Stop("REPLAY_EXECUTION_CHAIN_INVALID")
    if completes and not validations:
        raise Stop("REPLAY_EXECUTION_CHAIN_INCOMPLETE")
    if any(kind == "acceptance" for kind, _ in events):
        raise Stop("UNEXPECTED_REQUIREMENT_ACCEPTANCE")
    artifact_verified = False
    if validations:
        if (len(completes) != 1 or len(validations) != 1 or
                not allowed_positions or completes[0][0] >= validations[0][0] or
                validations[0][1].get("execution_id") != "continuation_1" or
                completes[0][1].get("sha256") != validations[0][1].get("sha256") or
                validations[0][1].get("validator") != "C1_SYNTHETIC_V1" or
                validations[0][1].get("evidence_ids") != [frozen["evidence_id"]]):
            raise Stop("REPLAY_EXECUTION_CHAIN_INVALID")
        verify_verified_event_history(records, frozen, p, c,
                                      validations[0][1].get("sha256"))
        attempts = directory / "attempts"
        attempt = attempts / "continuation_1"
        path = attempt / "result.json"
        expected = {"run_id": frozen["run_id"], "requirement_id": REQ.id,
                    "evidence_id": frozen["evidence_id"], "answer": "confirmed",
                    "execution_id": "continuation_1", "schema_version": "C1_SYNTHETIC_V1"}
        try:
            artifact_verified = (not attempts.is_symlink() and attempts.is_dir() and
                not attempt.is_symlink() and attempt.is_dir() and
                not path.is_symlink() and path.is_file() and
                json.loads(path.read_bytes()) == expected and
                validations[0][1].get("sha256") == digest(path.read_bytes()) and
                validations[0][1].get("status") == "VERIFIED")
        except (OSError, ValueError):
            artifact_verified = False
        if not artifact_verified:
            raise Stop("REPLAY_ARTIFACT_INVALID")
    return {"batch": batch, "request_status": row[0], "api_requests": 1,
            "request_sha256": digest(request_path.read_bytes()),
            "response_sha256": digest(response_path.read_bytes()),
            "input_tokens": p, "output_tokens": c, "estimated_micro_cny": row[3],
            "proposal_legal": legal, "program_gate": bool(allowed_positions),
            "synthetic_artifact_verified": artifact_verified,
            "requirement_acceptance": False}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "execute", "replay", "revoke"))
    p.add_argument("batch", nargs="?")
    p.add_argument("--authorization-comment-id")
    p.add_argument("--connector-receipt", action="store_true")
    args = p.parse_args()
    try:
        if args.mode == "prepare":
            result = prepare()
        elif args.batch and re.fullmatch(r"[0-9A-Za-z-]+", args.batch) and args.mode == "replay":
            result = replay(args.batch)
        elif args.batch and re.fullmatch(r"[0-9A-Za-z-]+", args.batch) and args.mode == "revoke":
            result = revoke(args.batch)
        elif (args.batch and re.fullmatch(r"[0-9A-Za-z-]+", args.batch) and
              args.authorization_comment_id):
            result = execute(args.batch, args.authorization_comment_id,
                             connector_receipt=args.connector_receipt)
        else:
            raise Stop("PAID_AUTHORIZATION_MISSING")
        print(json.dumps(result, sort_keys=True))
    except (Stop, ModelCallError, OSError, KeyError, ValueError, sqlite3.Error) as error:
        reason = str(error) if isinstance(error, (Stop, ModelCallError)) else "LOCAL_EVIDENCE_OR_STATE_ERROR"
        print(json.dumps({"status": "STOPPED", "reason": reason}))
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
