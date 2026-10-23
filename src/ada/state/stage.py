"""Cross-role/run/process budget, with atomic reservation before transport.

The caller supplies the one project-level directory, never a per-run directory.
Unknown requests retain their full reservation; the versioned plan controls continuation.
Prices are estimates, not provider invoices. No implicit retries.
"""
import json
import fcntl
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ada.state.control import Limit, Reservation


class StageLedger:
    def __init__(self, directory: Path, plan: dict):
        directory = Path(directory)
        if directory.is_symlink():
            raise ValueError("stage_directory_symlink")
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory=directory
        self._sender_guard_active=False
        path = directory / "gate-a-issue30.sqlite"
        if path.is_symlink():
            raise ValueError("stage_database_symlink")
        self.db = sqlite3.connect(path, isolation_level=None, timeout=10)
        os.chmod(path, 0o600)
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS plan (singleton INTEGER PRIMARY KEY, body TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS plan_amendments (
            id INTEGER PRIMARY KEY, previous_plan TEXT NOT NULL, new_plan TEXT NOT NULL,
            evidence TEXT NOT NULL, recorded_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, manifest TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS requests (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL, requirement_id TEXT NOT NULL,
            role TEXT NOT NULL, projection TEXT NOT NULL, status TEXT NOT NULL,
            reserve_input INTEGER NOT NULL, reserve_output INTEGER NOT NULL,
            reserve_cost INTEGER NOT NULL, actual_input INTEGER, actual_output INTEGER,
            actual_cost INTEGER, response TEXT, error TEXT);
          CREATE TABLE IF NOT EXISTS reconciliations (
            request_id TEXT PRIMARY KEY, evidence TEXT NOT NULL,
            previous_error TEXT, recorded_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS sender_guards (
            request_id TEXT PRIMARY KEY, protocol TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS recovery_events (
            request_id TEXT PRIMARY KEY, previous_status TEXT NOT NULL,
            proof TEXT NOT NULL, recorded_at TEXT NOT NULL);
        """)
        encoded = json.dumps(plan, sort_keys=True)
        with self.transaction():
            row = self.db.execute("SELECT body FROM plan WHERE singleton=1").fetchone()
            if row and row[0] != encoded:
                raise ValueError("stage_plan_immutable")
            if not row:
                self.db.execute("INSERT INTO plan VALUES(1,?)", (encoded,))
        self.plan = plan

    def amend_plan(self, new_plan, evidence):
        """Operator-only revision, under sender lock; never delete request/run history."""
        allowed={'version','max_runs','timeout_seconds','price_checked_date',
                 'unknown_billing_policy','boundary','max_input_bytes','max_input_tokens',
                 'limits','max_reservation_per_call_micros','all_72_reservations_micros',
                 'all_call_reservations_micros','format_repairs','max_proposals_per_run','reservation_policy'}
        if (not isinstance(evidence,dict) or not evidence.get('url') or
            not re.fullmatch('[a-f0-9]{64}',evidence.get('body_sha256','')) or
            (new_plan.get('version')==self.plan.get('version') and new_plan!=self.plan) or
            {k for k in set(self.plan)|set(new_plan) if self.plan.get(k)!=new_plan.get(k)}-allowed or
            new_plan.get('unknown_billing_policy')!='retain_reservation_and_continue' or
            type(new_plan.get('max_runs')) is not int or not 1<=new_plan['max_runs']<=25 or
            type(new_plan.get('timeout_seconds')) is not int or not 1<=new_plan['timeout_seconds']<=180):
            raise ValueError('invalid_plan_amendment')
        if type(new_plan.get('max_proposals_per_run')) is not int or not 1<=new_plan['max_proposals_per_run']<=29:
            raise ValueError('invalid_plan_amendment')
        if type(new_plan.get('format_repairs')) is not int or not 0<=new_plan['format_repairs']<=1:
            raise ValueError('invalid_plan_amendment')
        funding=new_plan.get('reservation_policy','whole_remaining_window')
        if funding not in {'whole_remaining_window','per_request_stage_cap'}:
            raise ValueError('invalid_plan_amendment')
        # The authorized finite continuation may extend the finite stage call window.
        # Currency, per-call output, price, retry and model limits cannot grow.
        for key,ceiling in [('max_input_bytes',60000),('max_input_tokens',65536)]:
            if type(new_plan.get(key)) is not int or not 1<=new_plan[key]<=ceiling:
                raise ValueError('invalid_plan_amendment')
        for scope,limits in self.plan['limits'].items():
            calls=new_plan['limits'].get(scope,{}).get('calls')
            if scope=='stage':
                if type(calls) is not int or not limits['calls']<=calls<=286:
                    raise ValueError('invalid_plan_amendment')
            elif funding=='per_request_stage_cap':
                if type(calls) is not int or not limits['calls']<=calls<=32:
                    raise ValueError('invalid_plan_amendment')
            elif calls!=limits['calls']: raise ValueError('invalid_plan_amendment')
            expected=dict(limits,calls=calls,input_tokens=calls*new_plan['max_input_tokens'],
                          output_tokens=calls*new_plan['output_reservation_tokens'])
            if new_plan['limits'].get(scope)!=expected: raise ValueError('invalid_plan_amendment')
        if set(new_plan['limits'])!=set(self.plan['limits']): raise ValueError('invalid_plan_amendment')
        per_call=new_plan['max_input_tokens']*2+new_plan['output_reservation_tokens']*8
        total=per_call*new_plan['limits']['stage']['calls']
        if (new_plan['max_reservation_per_call_micros']!=per_call or
            new_plan.get('all_call_reservations_micros',new_plan.get('all_72_reservations_micros'))!=total):
            raise ValueError('invalid_plan_amendment')
        encoded=json.dumps(new_plan,sort_keys=True)
        previous=json.dumps(self.plan,sort_keys=True)
        with self.sender_guard(), self.transaction():
            if self.db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0]!=previous:
                raise ValueError('stage_plan_changed')
            if self.db.execute("SELECT 1 FROM requests WHERE status='PENDING'").fetchone():
                raise ValueError('stage_pending_request')
            used=self.usage()
            remaining=new_plan['limits']['stage']['calls']-used[0]
            if funding=='per_request_stage_cap':
                # A finite one-run continuation, never a reset or a promise that
                # all remaining slots are funded. reserve() keeps the same atomic
                # full per-request amount and currency/token/count checks.
                runs=self.db.execute('SELECT count(*) FROM runs').fetchone()[0]
                if not 0<remaining<=32 or new_plan['max_runs']-runs!=1:
                    raise ValueError('amendment_finite_window_required')
                required=per_call
            else:
                required=remaining*per_call
            if remaining<0 or used[3]+required>new_plan['limits']['stage']['cost_micros']:
                raise ValueError('amendment_remaining_budget_insufficient')
            self.db.execute('INSERT INTO plan_amendments VALUES(NULL,?,?,?,?)',
                            (previous,encoded,json.dumps(evidence,sort_keys=True),datetime.now(timezone.utc).isoformat()))
            self.db.execute('UPDATE plan SET body=? WHERE singleton=1',(encoded,))
        self.plan=json.loads(encoded)

    def _check_plan(self):
        if self.db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0]!=json.dumps(self.plan,sort_keys=True):
            raise ValueError('stage_plan_changed')

    @contextmanager
    def sender_guard(self):
        """Held from before reservation until transport settlement; OS releases on death."""
        if self._sender_guard_active: raise ValueError("sender_guard_reentrant")
        fd=os.open(self.directory/"sender.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("stage_sender_active") from None
            self._sender_guard_active=True
            try: yield
            finally: self._sender_guard_active=False
        finally:
            os.close(fd)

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
            self._check_plan()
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
                sum(r[4] if r[0] in {"SETTLED","RECONCILED"} else max(r[1], r[4] or 0) for r in rows),
                sum(r[5] if r[0] in {"SETTLED","RECONCILED"} else max(r[2], r[5] or 0) for r in rows),
                sum(r[6] if r[0] in {"SETTLED","RECONCILED"} else max(r[3], r[6] or 0) for r in rows))

    def request(self, request_id):
        self.db.row_factory = sqlite3.Row
        row = self.db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
        self.db.row_factory = None
        return dict(row) if row else None

    def reserve(self, request_id, run_id, requirement_id, role, projection,
                amount: Reservation):
        with self.transaction():
            self._check_plan()
            old = self.request(request_id)
            if old:
                if any(old[k] != v for k, v in {
                        "run_id": run_id, "requirement_id": requirement_id,
                        "role": role, "projection": projection,
                        "reserve_input": amount.input_tokens,
                        "reserve_output": amount.output_tokens,
                        "reserve_cost": amount.cost_micros}.items()):
                    raise ValueError("request_identity_changed")
                if old["status"] == "RECONCILED":
                    raise ValueError("request_reconciled_without_response")
                if old["status"] != "SETTLED":
                    raise ValueError("request_billing_unknown")
                return old
            if not self.db.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
                raise ValueError("run_unregistered")
            unresolved=self.db.execute("SELECT status,error FROM requests WHERE status NOT IN ('SETTLED','RECONCILED')").fetchall()
            bounded_errors={'timeout_unknown','network_unknown','usage_unknown','http_failure',
                            'rate_limited','malformed_response','response_too_large','invalid_response_shape'}
            if unresolved and (self.plan.get('unknown_billing_policy')!='retain_reservation_and_continue' or
                               any(status!='UNKNOWN' or error not in bounded_errors for status,error in unresolved)):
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
            if self._sender_guard_active:
                self.db.execute("INSERT INTO sender_guards VALUES(?,'flock-v1')",(request_id,))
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

    def reconcile(self, request_id, usage, cost, evidence):
        """Operator-only accounting transition, never a model tool.

        The operator verifies the provider record; its hash and attestation are
        retained. This settles billing, not the missing response or business task.
        """
        fields={"provider","provider_request_id","model_id","record_sha256",
                "reference","verified_by","verified_at","disposition"}
        if (not isinstance(evidence,dict) or set(evidence)!=fields or
            any(not isinstance(v,str) or not 1<=len(v)<=500 for v in evidence.values()) or
            evidence["provider"]!="aliyun_bailian" or evidence["model_id"]!=self.plan["model"] or
            evidence["disposition"] not in {"billed","not_billed"} or
            not re.fullmatch(r"[a-f0-9]{64}",evidence["record_sha256"])):
            raise ValueError("reconciliation_evidence_required")
        verified=datetime.fromisoformat(evidence["verified_at"].replace("Z","+00:00"))
        if verified.tzinfo is None or verified>datetime.now(timezone.utc):
            raise ValueError("reconciliation_verification_time")
        if not isinstance(usage,dict) or set(usage)!={"input_tokens","output_tokens"}:
            raise ValueError("reconciliation_usage_required")
        i,o=usage["input_tokens"],usage["output_tokens"]
        if any(type(v) is not int or v<0 for v in (i,o,cost)):
            raise ValueError("invalid_usage")
        if evidence["disposition"]=="not_billed" and (i or o or cost):
            raise ValueError("unbilled_record_has_usage")
        encoded=json.dumps({"evidence":evidence,"usage":usage,"charged_cost_micros":cost},sort_keys=True)
        with self.sender_guard(), self.transaction():
            row=self.request(request_id)
            prior=self.db.execute("SELECT evidence FROM reconciliations WHERE request_id=?",(request_id,)).fetchone()
            if prior:
                if prior[0]!=encoded: raise ValueError("reconciliation_immutable")
                return
            if row and row["status"]=="PENDING":
                guard=self.db.execute("SELECT protocol FROM sender_guards WHERE request_id=?",(request_id,)).fetchone()
                if not guard or guard[0]!="flock-v1":
                    raise ValueError("legacy_pending_sender_unverified")
                # Guard acquisition proves a guarded sender no longer holds the
                # transport. Do not guess from elapsed time or reusable PID values.
                self.db.execute("INSERT INTO recovery_events VALUES(?,'PENDING',?,?)",
                    (request_id,"exclusive_sender_guard_acquired",datetime.now(timezone.utc).isoformat()))
                row["error"]="orphaned_pending_no_active_sender"
            elif not row or row["status"]!="UNKNOWN":
                raise ValueError("reconciliation_requires_unknown")
            # BEGIN IMMEDIATE serializes this cross-request check with insertion.
            # One request-specific provider record cannot clear two unknowns.
            for prior_record, in self.db.execute("SELECT evidence FROM reconciliations"):
                previous=json.loads(prior_record)["evidence"]
                if ((previous["provider"],previous["provider_request_id"])==
                    (evidence["provider"],evidence["provider_request_id"]) or
                    previous["record_sha256"]==evidence["record_sha256"]):
                    raise ValueError("provider_evidence_already_used")
            self.db.execute("INSERT INTO reconciliations VALUES(?,?,?,?)",
                            (request_id,encoded,row["error"],datetime.now(timezone.utc).isoformat()))
            self.db.execute("UPDATE requests SET status='RECONCILED',actual_input=?,actual_output=?,"
                            "actual_cost=?,error='billing_reconciled_without_response' WHERE id=?",
                            (i,o,cost,request_id))

    def close(self):
        self.db.close()
