"""Cross-role/run/process budget, with atomic reservation before transport.

The caller supplies the one project-level directory, never a per-run directory.
Unknown requests retain their full reservation and stop all new stage calls.
Prices are estimates, not provider invoices. No implicit retries.
"""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ada.state.control import Limit, Reservation


class StageLedger:
    def __init__(self, directory: Path, plan: dict):
        directory = Path(directory)
        if directory.is_symlink():
            raise ValueError("stage_directory_symlink")
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = directory / "gate-a-issue30.sqlite"
        if path.is_symlink():
            raise ValueError("stage_database_symlink")
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        os.chmod(path, 0o600)
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS plan (singleton INTEGER PRIMARY KEY, body TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, manifest TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS requests (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL, requirement_id TEXT NOT NULL,
            role TEXT NOT NULL, projection TEXT NOT NULL, status TEXT NOT NULL,
            reserve_input INTEGER NOT NULL, reserve_output INTEGER NOT NULL,
            reserve_cost INTEGER NOT NULL, actual_input INTEGER, actual_output INTEGER,
            actual_cost INTEGER, response TEXT, error TEXT);
        """)
        encoded = json.dumps(plan, sort_keys=True)
        with self.transaction():
            row = self.db.execute("SELECT body FROM plan WHERE singleton=1").fetchone()
            if row and row[0] != encoded:
                raise ValueError("stage_plan_immutable")
            if not row:
                self.db.execute("INSERT INTO plan VALUES(1,?)", (encoded,))
        self.plan = plan

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def register_run(self, run_id, manifest):
        encoded = json.dumps(manifest, sort_keys=True)
        with self.transaction():
            row = self.db.execute("SELECT manifest FROM runs WHERE id=?", (run_id,)).fetchone()
            if row:
                if row[0] != encoded:
                    raise ValueError("run_manifest_changed")
                return
            if self.db.execute("SELECT count(*) FROM runs").fetchone()[0] >= self.plan["max_runs"]:
                raise ValueError("stage_run_limit")
            self.db.execute("INSERT INTO runs VALUES(?,?)", (run_id, encoded))

    def usage(self, scope="stage", run_id=None, requirement_id=None):
        where, args = "", ()
        if scope == "run":
            where, args = "WHERE run_id=?", (run_id,)
        elif scope == "requirement":
            where, args = "WHERE run_id=? AND requirement_id=?", (run_id, requirement_id)
        elif scope != "stage":
            raise ValueError("invalid_scope")
        rows = self.db.execute(
            "SELECT status,reserve_input,reserve_output,reserve_cost,"
            "actual_input,actual_output,actual_cost FROM requests " + where, args).fetchall()
        return (len(rows),
                sum(r[4] if r[0] == "SETTLED" else max(r[1], r[4] or 0) for r in rows),
                sum(r[5] if r[0] == "SETTLED" else max(r[2], r[5] or 0) for r in rows),
                sum(r[6] if r[0] == "SETTLED" else max(r[3], r[6] or 0) for r in rows))

    def request(self, request_id):
        self.db.row_factory = sqlite3.Row
        row = self.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
        self.db.row_factory = None
        return dict(row) if row else None

    def reserve(self, request_id, run_id, requirement_id, role, projection,
                amount: Reservation):
        with self.transaction():
            old = self.request(request_id)
            if old:
                if any(old[k] != v for k, v in {
                        "run_id": run_id, "requirement_id": requirement_id,
                        "role": role, "projection": projection,
                        "reserve_input": amount.input_tokens,
                        "reserve_output": amount.output_tokens,
                        "reserve_cost": amount.cost_micros}.items()):
                    raise ValueError("request_identity_changed")
                if old["status"] != "SETTLED":
                    raise ValueError("request_billing_unknown")
                return old
            if not self.db.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
                raise ValueError("run_unregistered")
            if self.db.execute("SELECT 1 FROM requests WHERE status!='SETTLED'").fetchone():
                raise ValueError("stage_billing_unknown")
            for scope in ("stage", "run", "requirement"):
                limit = Limit(**self.plan["limits"][scope])
                usage = self.usage(scope, run_id, requirement_id)
                delta = (1, amount.input_tokens, amount.output_tokens, amount.cost_micros)
                if any(a+b > c for a, b, c in zip(usage, delta, vars(limit).values())):
                    raise ValueError(scope + "_budget_exhausted")
            self.db.execute("INSERT INTO requests VALUES(?,?,?,?,?,'PENDING',?,?,?,NULL,NULL,NULL,NULL,NULL)",
                            (request_id, run_id, requirement_id, role, projection,
                             amount.input_tokens, amount.output_tokens, amount.cost_micros))
        return None

    def settle(self, request_id, usage, cost, response):
        with self.transaction():
            row = self.request(request_id)
            if not row or row["status"] != "PENDING":
                raise ValueError("request_not_pending")
            i, o = usage["input_tokens"], usage["output_tokens"]
            if any(type(x) is not int or x < 0 for x in (i, o, cost)):
                raise ValueError("invalid_usage")
            if (i > row["reserve_input"] or o > row["reserve_output"] or cost > row["reserve_cost"]):
                self.db.execute("UPDATE requests SET status='UNKNOWN',error='usage_overrun',"
                                "actual_input=?,actual_output=?,actual_cost=? WHERE id=?",
                                (i, o, cost, request_id))
                return False
            self.db.execute("UPDATE requests SET status='SETTLED',actual_input=?,actual_output=?,"
                            "actual_cost=?,response=?,error=? WHERE id=?",
                            (i, o, cost, response, usage.get('error'), request_id))
        return True

    def unknown(self, request_id, category):
        with self.transaction():
            self.db.execute("UPDATE requests SET status='UNKNOWN',error=? WHERE id=? AND status='PENDING'",
                            (category, request_id))

    def close(self):
        self.db.close()
