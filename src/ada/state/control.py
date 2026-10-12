"""Durable, synthetic host authority and three-level model-call accounting.

This is deliberately not an enterprise identity provider or a provider billing cap.
The host owns this database; model messages and sandbox mounts never include it.
"""
import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Limit:
    calls: int
    input_tokens: int
    output_tokens: int
    cost_micros: int

    def __post_init__(self):
        if any(type(v) is not int or v < 0 for v in vars(self).values()):
            raise ValueError("invalid_budget_limit")


@dataclass(frozen=True)
class Reservation:
    input_tokens: int
    output_tokens: int
    cost_micros: int

    def __post_init__(self):
        if any(type(v) is not int or v < 0 for v in vars(self).values()):
            raise ValueError("invalid_reservation")


class ControlStore:
    """One C3 SQLite database inside an existing, controlled Run directory."""

    def __init__(self, run_directory: Path, run_id: str):
        self.path = Path(run_directory) / "c3_control.sqlite"
        if (Path(run_directory).name != run_id or Path(run_directory).is_symlink() or
                not (Path(run_directory) / "state.sqlite").is_file() or
                (Path(run_directory) / "state.sqlite").is_symlink()):
            raise ValueError("invalid_run_directory")
        if self.path.is_symlink():
            raise ValueError("control_database_symlink")
        self.db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        os.chmod(self.path, 0o600)
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS authority (
                record_id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL,
                requirement_id TEXT NOT NULL, source TEXT NOT NULL, action TEXT NOT NULL,
                input_version TEXT NOT NULL, requirement_version TEXT NOT NULL,
                config_version TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS configuration (
                version TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS limits (
                scope TEXT NOT NULL, owner TEXT NOT NULL, config_version TEXT NOT NULL,
                calls INTEGER NOT NULL, input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL, cost_micros INTEGER NOT NULL,
                PRIMARY KEY(scope, owner));
            CREATE TABLE IF NOT EXISTS requests (
                request_id TEXT PRIMARY KEY, requirement_id TEXT NOT NULL,
                operation_id TEXT NOT NULL, provider TEXT NOT NULL, model_id TEXT NOT NULL,
                config_version TEXT NOT NULL, subject TEXT NOT NULL,
                source TEXT NOT NULL, action TEXT NOT NULL,
                input_version TEXT NOT NULL, requirement_version TEXT NOT NULL,
                projection_sha256 TEXT NOT NULL,
                status TEXT NOT NULL,
                reserve_input INTEGER NOT NULL, reserve_output INTEGER NOT NULL,
                reserve_cost INTEGER NOT NULL, actual_input INTEGER,
                actual_output INTEGER, actual_cost INTEGER, proposal TEXT,
                error_class TEXT);
            CREATE TABLE IF NOT EXISTS audit (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                reference TEXT NOT NULL, detail TEXT NOT NULL);
        """)
        self.run_id = run_id

    def bind_config(self, config):
        """Freeze all non-secret call parameters, not only a version label."""
        digest = hashlib.sha256(json.dumps(asdict(config), sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        def write():
            row = self.db.execute("SELECT sha256 FROM configuration WHERE version=?",
                                  (config.version,)).fetchone()
            if row and row[0] != digest:
                raise ValueError("config_fingerprint_mismatch")
            if not row:
                self.db.execute("INSERT INTO configuration VALUES (?,?)", (config.version, digest))
            return digest
        return self._transaction(write)

    def check_config(self, config):
        digest = hashlib.sha256(json.dumps(asdict(config), sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        row = self.db.execute("SELECT sha256 FROM configuration WHERE version=?",
                              (config.version,)).fetchone()
        if not row or row[0] != digest:
            raise ValueError("config_fingerprint_mismatch")
        return digest

    def close(self):
        self.db.close()

    def _transaction(self, operation):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = operation()
            self.db.execute("COMMIT")
            return result
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def set_limit(self, scope: str, owner: str, config_version: str, limit: Limit):
        if scope not in {"operation", "requirement", "run"} or not owner or not config_version:
            raise ValueError("invalid_budget_scope")
        def write():
            row = self.db.execute("SELECT config_version,calls,input_tokens,output_tokens,cost_micros "
                "FROM limits WHERE scope=? AND owner=?", (scope, owner)).fetchone()
            expected = (config_version, limit.calls, limit.input_tokens,
                        limit.output_tokens, limit.cost_micros)
            if row and row != expected:
                raise ValueError("budget_limit_immutable")
            if not row:
                self.db.execute("INSERT INTO limits VALUES (?,?,?,?,?,?,?)", (scope, owner, *expected))
        self._transaction(write)

    def record_authority(self, record_id: str, kind: str, subject: str, requirement_id: str,
                         source: str, action: str, input_version: str,
                         requirement_version: str, config_version: str):
        if (kind not in {"permission", "approval"} or not all(isinstance(v, str) and v
                for v in (record_id, subject, requirement_id, source, action,
                          input_version, requirement_version, config_version))):
            raise ValueError("invalid_authority_record")
        def write():
            self.db.execute("INSERT INTO authority VALUES (?,?,?,?,?,?,?,?,?,0)",
                (record_id, kind, subject, requirement_id, source, action,
                 input_version, requirement_version, config_version))
            self.db.execute("INSERT INTO audit(kind,reference,detail) VALUES (?,?,?)",
                            ("authority_granted", record_id, kind))
        self._transaction(write)

    def revoke(self, record_id: str):
        def write():
            cursor = self.db.execute("UPDATE authority SET revoked=1 WHERE record_id=? AND revoked=0",
                                     (record_id,))
            if cursor.rowcount != 1:
                raise ValueError("authority_not_active")
            self.db.execute("INSERT INTO audit(kind,reference,detail) VALUES (?,?,?)",
                            ("authority_revoked", record_id, "host_controlled"))
        self._transaction(write)

    def _authorized(self, subject, requirement_id, source, action, input_version,
                    requirement_version, config_version):
        result = {}
        for kind in ("permission", "approval"):
            row = self.db.execute("SELECT record_id FROM authority WHERE kind=? AND subject=? "
                "AND requirement_id=? AND source=? AND action=? AND input_version=? "
                "AND requirement_version=? AND config_version=? AND revoked=0",
                (kind, subject, requirement_id, source, action, input_version,
                 requirement_version, config_version)).fetchone()
            result[kind] = row[0] if row else None
        return result

    def authority_status(self, subject, requirement_id, source, action, input_version,
                         requirement_version, config_version):
        return self._authorized(subject, requirement_id, source, action, input_version,
                                requirement_version, config_version)

    @contextmanager
    def execution_guard(self, subject, requirement_id, source, action, input_version,
                        requirement_version, config_version):
        """Serialize revocation with the small synthetic effect after a fresh check."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            authority = self._authorized(subject, requirement_id, source, action,
                input_version, requirement_version, config_version)
            if not authority["permission"] or not authority["approval"]:
                raise ValueError("execution_authority_invalid")
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _usage(self, scope, owner):
        where = {"operation": "operation_id", "requirement": "requirement_id"}.get(scope)
        if scope == "run":
            rows = self.db.execute("SELECT status,reserve_input,reserve_output,reserve_cost,"
                "actual_input,actual_output,actual_cost FROM requests WHERE status!='NOT_SENT'").fetchall()
        else:
            rows = self.db.execute("SELECT status,reserve_input,reserve_output,reserve_cost,"
                f"actual_input,actual_output,actual_cost FROM requests WHERE {where}=? "
                "AND status!='NOT_SENT'", (owner,)).fetchall()
        return (len(rows), sum(r[4] if r[0] == "SETTLED" else r[1] for r in rows),
                sum(r[5] if r[0] == "SETTLED" else r[2] for r in rows),
                sum(r[6] if r[0] == "SETTLED" else r[3] for r in rows))

    def reserve(self, request_id: str, requirement_id: str, operation_id: str,
                provider: str, model_id: str, config_version: str,
                subject: str, source: str, action: str, input_version: str,
                requirement_version: str, projection_sha256: str, amount: Reservation):
        if (not all(isinstance(v, str) and v for v in (request_id, requirement_id,
                operation_id, provider, model_id, config_version, subject, source,
                action, input_version, requirement_version)) or
                not isinstance(projection_sha256, str) or not re.fullmatch(
                    r"[0-9a-f]{64}", projection_sha256)):
            raise ValueError("invalid_request_identity")
        def write():
            # Even a cached response requires current authority before replay.
            authority = self._authorized(subject, requirement_id, source, action,
                input_version, requirement_version, config_version)
            if not authority["permission"] or not authority["approval"]:
                raise ValueError("authority_invalid")
            old = self.db.execute("SELECT requirement_id,operation_id,provider,model_id,"
                "config_version,subject,source,action,input_version,requirement_version,projection_sha256,"
                "status,proposal,reserve_input,reserve_output,reserve_cost "
                "FROM requests WHERE request_id=?", (request_id,)).fetchone()
            if old and old[11] != "NOT_SENT":
                if (old[:11] != (requirement_id, operation_id, provider, model_id,
                        config_version, subject, source, action, input_version,
                        requirement_version, projection_sha256) or old[13:] != (amount.input_tokens,
                            amount.output_tokens, amount.cost_micros)):
                    raise ValueError("request_identity_mismatch")
                return {"status": old[11], "proposal": old[12]}
            for scope, owner in (("operation", operation_id), ("requirement", requirement_id),
                                 ("run", self.run_id)):
                row = self.db.execute("SELECT config_version,calls,input_tokens,output_tokens,"
                    "cost_micros FROM limits WHERE scope=? AND owner=?", (scope, owner)).fetchone()
                if not row or row[0] != config_version:
                    raise ValueError("budget_config_missing_or_changed")
                used = self._usage(scope, owner)
                if any(used[i] + requested > row[i + 1] for i, requested in enumerate(
                        (1, amount.input_tokens, amount.output_tokens, amount.cost_micros))):
                    raise ValueError("budget_exhausted_" + scope)
            if old:
                self.db.execute("DELETE FROM requests WHERE request_id=? AND status='NOT_SENT'",
                                (request_id,))
            self.db.execute("INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (request_id, requirement_id, operation_id, provider, model_id,
                 config_version, subject, source, action, input_version,
                 requirement_version, projection_sha256, "PENDING", amount.input_tokens,
                 amount.output_tokens, amount.cost_micros, None, None, None, None, None))
            self.db.execute("INSERT INTO audit(kind,reference,detail) VALUES (?,?,?)",
                            ("request_reserved", request_id, "before_transport"))
            return {"status": "NEW", "proposal": None}
        return self._transaction(write)

    def settle(self, request_id: str, input_tokens: int, output_tokens: int,
               cost_micros: int, proposal: str, error_class: str | None = None):
        if (any(type(v) is not int or v < 0 for v in (input_tokens, output_tokens, cost_micros))
                or not isinstance(proposal, str) or len(proposal) > 65536):
            raise ValueError("invalid_usage_or_proposal")
        def write():
            row = self.db.execute("SELECT status,reserve_input,reserve_output,reserve_cost "
                                  "FROM requests WHERE request_id=?", (request_id,)).fetchone()
            if not row or row[0] != "PENDING":
                raise ValueError("request_not_pending")
            over = any(actual > reserved for actual, reserved in zip(
                (input_tokens, output_tokens, cost_micros), row[1:]))
            self.db.execute("UPDATE requests SET status='SETTLED',actual_input=?,actual_output=?,"
                "actual_cost=?,proposal=?,error_class=? WHERE request_id=?",
                (input_tokens, output_tokens, cost_micros, proposal,
                 "usage_exceeds_reservation" if over else error_class, request_id))
            self.db.execute("INSERT INTO audit(kind,reference,detail) VALUES (?,?,?)",
                            ("request_settled", request_id, "usage_overrun" if over else "usage_recorded"))
            return over
        return self._transaction(write)

    def unknown(self, request_id: str, error_class: str):
        if not error_class or len(error_class) > 80:
            raise ValueError("invalid_error_class")
        def write():
            row = self.db.execute("SELECT status FROM requests WHERE request_id=?",
                                  (request_id,)).fetchone()
            if not row or row[0] != "PENDING":
                raise ValueError("request_not_pending")
            self.db.execute("UPDATE requests SET status='UNKNOWN',error_class=? WHERE request_id=?",
                            (error_class, request_id))
            self.db.execute("INSERT INTO audit(kind,reference,detail) VALUES (?,?,?)",
                            ("request_unknown", request_id, error_class))
        self._transaction(write)

    def release_unsent(self, request_id: str, error_class: str):
        if error_class not in {"synthetic_projection_required", "input_projection_too_large",
                               "credential_unavailable"}:
            raise ValueError("not_a_pre_send_failure")
        def write():
            row = self.db.execute("SELECT status,subject,source,action,input_version,"
                                  "requirement_version,projection_sha256,reserve_input,"
                                  "reserve_output,reserve_cost FROM requests WHERE request_id=?",
                                  (request_id,)).fetchone()
            if not row or row[0] != "PENDING":
                raise ValueError("request_not_pending")
            self.db.execute("UPDATE requests SET status='NOT_SENT',error_class=? WHERE request_id=?",
                            (error_class, request_id))
            self.db.execute("INSERT INTO audit(kind,reference,detail) VALUES (?,?,?)",
                            ("request_not_sent", request_id, json.dumps({
                                "error_class": error_class, "subject": row[1],
                                "source": row[2], "action": row[3],
                                "input_version": row[4], "requirement_version": row[5],
                                "projection_sha256": row[6], "reserve_input": row[7],
                                "reserve_output": row[8], "reserve_cost": row[9]},
                                sort_keys=True)))
        self._transaction(write)

    def request(self, request_id):
        row = self.db.execute("SELECT status,reserve_input,reserve_output,reserve_cost,"
            "actual_input,actual_output,actual_cost,error_class FROM requests WHERE request_id=?",
            (request_id,)).fetchone()
        return dict(zip(("status", "reserve_input", "reserve_output", "reserve_cost",
                         "actual_input", "actual_output", "actual_cost", "error_class"), row)) if row else None

    def usage(self, scope, owner):
        return self._usage(scope, owner)
