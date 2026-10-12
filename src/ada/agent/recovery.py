"""Bounded C1 human-wait continuation using the existing LangGraph and RunStore.

Only the synthetic receipt action is implemented here. An execution intent is durable
before any effect. A retry reconciles its exact artifact or stops; it never executes
an uncertain intent twice. This is not general production-action recovery.
"""
import fcntl
import hashlib
import json
import os
import re
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.graph import StateGraph, START, END

from ada.adapters.base import ProposalModel, normalize_proposal
from ada.domain.contracts import Requirement
from ada.state.store import RunStore


def _bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _hash(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class ResumeConditions:
    permission_valid: bool
    approval_valid: bool
    input_version: str
    requirement_version: str
    model_call_limit: int
    config_version: str

    def __post_init__(self):
        if type(self.permission_valid) is not bool or type(self.approval_valid) is not bool:
            raise ValueError("invalid_current_authorization")
        if type(self.model_call_limit) is not int or self.model_call_limit < 0:
            raise ValueError("invalid_current_budget")


class RecoveryState(TypedDict):
    answer: str
    evidence_id: str
    execution_id: str
    action: object
    output: dict
    result: dict


class RecoveryController:
    def __init__(self, store: RunStore, model: ProposalModel,
                 fault: Callable[[str], None] | None = None):
        self.store, self.model, self.fault = store, model, fault or (lambda _: None)

    def start(self, requirement: Requirement, evidence: dict, question: str,
              input_version: str, config: dict):
        if self.store.events():
            raise ValueError("run_already_started")
        if not question or not input_version or not isinstance(evidence, dict):
            raise ValueError("invalid_start")
        required = {"version", "provider", "model_id", "credential_ref", "data_rule",
                    "model_call_limit", "operation_timeout_seconds", "retry_limit"}
        if (set(config) != required or type(config["model_call_limit"]) is not int or
                config["model_call_limit"] < 1 or config["retry_limit"] != 0 or
                (config["credential_ref"] != "none" and not re.fullmatch(
                    r"env:[A-Z][A-Z0-9_]*", config["credential_ref"])) or
                config["data_rule"] != "synthetic_only" or
                type(config["operation_timeout_seconds"]) not in (int, float) or
                not 1 <= config["operation_timeout_seconds"] <= 30):
            raise ValueError("invalid_controlled_config")
        if (getattr(self.model, "provider", None), getattr(self.model, "model_id", None)) != (config["provider"], config["model_id"]):
            raise ValueError("model_identity_mismatch")
        self.store.append(requirement, "use_case", {"task": requirement.description, "scope": "C1_synthetic_only"})
        self.store.append(requirement, "requirement", requirement.record())
        self.store.append(requirement, "configuration", config)
        evidence_id = self.store.append(requirement, "evidence", {"input_version": input_version, "synthetic": True})
        artifact = self.store.artifact(evidence_id, evidence)
        data = (self.store.directory / artifact["artifact"]).read_bytes()
        self.store.append(requirement, "manifest", {"evidence_id": evidence_id,
            "evidence_file": artifact["artifact"], "sha256": _hash(data), "input_version": input_version})
        self.store.append(requirement, "human_wait", {"question": question, "evidence_id": evidence_id})
        self.store.append(requirement, "state", {"lifecycle": "WAITING_HUMAN", "outcome": None})
        return {"run_id": self.store.run_id, "requirement_id": requirement.id,
                "evidence_id": evidence_id, "state": "WAITING_HUMAN"}

    def _history(self, requirement):
        rows = list(self.store.connection.execute(
            "SELECT id,requirement_id,version,kind,payload FROM events ORDER BY rowid"))
        if not rows or any(r[1] != requirement.id or r[2] != requirement.version for r in rows):
            raise ValueError("requirement_identity_mismatch")
        events = [{"id": r[0], "kind": r[3], "payload": json.loads(r[4])} for r in rows]
        one = lambda kind: [e for e in events if e["kind"] == kind]
        if len(one("requirement")) != 1 or _bytes(one("requirement")[0]["payload"]) != _bytes(requirement.record()):
            raise ValueError("requirement_record_mismatch")
        if len(one("manifest")) != 1 or len(one("configuration")) != 1 or len(one("human_wait")) != 1:
            raise ValueError("resume_manifest_incomplete")
        manifest = one("manifest")[0]["payload"]
        if manifest["evidence_file"] != manifest["evidence_id"] + ".json":
            raise ValueError("manifest_path_invalid")
        path = self.store.directory / manifest["evidence_file"]
        if not path.is_file() or path.is_symlink() or _hash(path.read_bytes()) != manifest["sha256"]:
            raise ValueError("manifest_evidence_mismatch")
        if not any(e["id"] == manifest["evidence_id"] for e in one("evidence")):
            raise ValueError("manifest_reference_missing")
        return events, manifest, one("configuration")[0]["payload"]

    def _verify_output(self, execution_id, expected):
        attempts = self.store.directory / "attempts"
        attempt = attempts / execution_id
        if attempts.is_symlink() or attempt.is_symlink():
            return None
        path = attempt / "result.json"
        if path.is_symlink() or not path.is_file():
            return None
        try:
            raw = path.read_bytes()
            if json.loads(raw) != expected:
                return None
            return _hash(raw)
        except (OSError, ValueError):
            return None

    def _finish(self, requirement, execution_id, expected, digest):
        events, _, _ = self._history(requirement)
        if not any(e["kind"] == "execution_complete" and e["payload"]["execution_id"] == execution_id for e in events):
            self.store.append(requirement, "execution_complete", {"execution_id": execution_id,
                "artifact": f"attempts/{execution_id}/result.json", "sha256": digest})
        events, _, _ = self._history(requirement)
        validations = [e for e in events if e["kind"] == "artifact_validation" and
                       e["payload"]["execution_id"] == execution_id]
        if validations and any(e["payload"]["sha256"] != digest for e in validations):
            raise ValueError("validation_hash_mismatch")
        if not validations:
            self.store.append(requirement, "artifact_validation", {"execution_id": execution_id,
                "status": "VERIFIED", "validator": "C1_SYNTHETIC_V1", "sha256": digest,
                "evidence_ids": [expected["evidence_id"]]})
            self.fault("after_validation")
        # Reconcile this transition even if the process died after validation.
        events, _, _ = self._history(requirement)
        states = [e["payload"] for e in events if e["kind"] == "state"]
        if not states:
            raise ValueError("state_history_missing")
        if states[-1] == {"lifecycle": "WAITING_HUMAN", "outcome": None}:
            self.store.append(requirement, "state", {"lifecycle": "INVESTIGATING", "outcome": None})
        return {"run_id": self.store.run_id, "requirement_id": requirement.id,
                "execution_id": execution_id, "status": "RECEIPT_VERIFIED", "sha256": digest,
                "evidence_id": expected["evidence_id"], "requirement_outcome": None}

    def resume(self, requirement: Requirement, answer: str, execution_id: str,
               current: ResumeConditions):
        if not answer or len(answer) > 200 or not execution_id.isidentifier() or len(execution_id) > 64:
            raise ValueError("invalid_resume_input")
        lock_path = self.store.directory / "resume.lock"
        with lock_path.open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            events, manifest, config = self._history(requirement)
            intents = [e for e in events if e["kind"] == "execution_intent"]
            if any(e["payload"]["execution_id"] != execution_id for e in intents):
                raise ValueError("different_execution_already_started")
            if intents and intents[0]["payload"]["answer"] != answer:
                raise ValueError("execution_answer_mismatch")
            expected = {"run_id": self.store.run_id, "requirement_id": requirement.id,
                        "evidence_id": manifest["evidence_id"], "answer": answer,
                        "execution_id": execution_id, "schema_version": "C1_SYNTHETIC_V1"}
            # Recheck current conditions before accepting or performing work.
            reason = ("permission_invalid" if not current.permission_valid else
                      "approval_invalid" if not current.approval_valid else
                      "input_changed" if current.input_version != manifest["input_version"] else
                      "requirement_changed" if current.requirement_version != requirement.version else
                      "config_changed" if current.config_version != config["version"] else None)
            if reason:
                self.store.append(requirement, "resume_denied", {"reason": reason, "execution_id": execution_id})
                return {"status": "STOPPED", "reason": reason}
            if intents:
                check_authority = getattr(self.model, "check_execution_authority", None)
                if callable(check_authority) and not check_authority():
                    self.store.append(requirement, "resume_denied", {"reason":
                        "execution_authority_invalid", "execution_id": execution_id})
                    return {"status": "STOPPED", "reason": "execution_authority_invalid"}
                digest = self._verify_output(execution_id, expected)
                if digest is None:
                    self.store.append(requirement, "resume_uncertain", {"execution_id": execution_id,
                        "reason": "intent_without_verifiable_artifact"})
                    return {"status": "UNCERTAIN", "reason": "intent_without_verifiable_artifact"}
                completes = [e for e in events if e["kind"] == "execution_complete"]
                if completes and any(e["payload"]["sha256"] != digest for e in completes):
                    return {"status": "UNCERTAIN", "reason": "completion_hash_mismatch"}
                return self._finish(requirement, execution_id, expected, digest)
            calls_used = getattr(self.model, "calls_used", None)
            used = (calls_used() if callable(calls_used) else
                len([e for e in events if e["kind"] == "model_call_started"]))
            can_replay = getattr(self.model, "can_replay", None)
            replay = bool(can_replay()) if callable(can_replay) else False
            if (current.model_call_limit < 1 or
                    (used >= min(current.model_call_limit, config["model_call_limit"]) and not replay)):
                self.store.append(requirement, "resume_denied", {"reason": "budget_exhausted", "used": used})
                return {"status": "STOPPED", "reason": "budget_exhausted", "model_calls": used}

            def propose(state):
                self.store.append(requirement, "model_call_started", {"call": used if replay else used + 1,
                    "model_id": config["model_id"], "provider": config["provider"],
                    "config_version": config["version"], "replay": replay})
                proposal = normalize_proposal(self.model, [{"role": "user", "content": {
                    "answer": state["answer"], "evidence_id": state["evidence_id"],
                    "source": "synthetic_orders"}}])
                self.store.append(requirement, "model_usage", {"call": used if replay else used + 1,
                    "usage": proposal.usage})
                self.fault("after_model")
                return {"action": proposal.action}

            def gate(state):
                action = state["action"]
                action_allowed = (action.tool == "write_synthetic_receipt" and
                           action.parameters == {"answer": state["answer"]} and
                           action.evidence_ids == [state["evidence_id"]])
                check_authority = getattr(self.model, "check_execution_authority", None)
                authority_allowed = check_authority() if callable(check_authority) else True
                allowed = action_allowed and authority_allowed
                reason = ("synthetic_only" if allowed else "action_denied" if not action_allowed
                          else "execution_authority_invalid")
                self.store.append(requirement, "gate", {"execution_id": execution_id,
                    "allowed": allowed, "reason": reason})
                if not allowed:
                    raise ValueError(reason)
                return {}

            def do_execute(state):
                self.store.append(requirement, "human_answer", {"answer": state["answer"],
                    "execution_id": execution_id})
                self.store.append(requirement, "execution_intent", {"execution_id": execution_id,
                    "answer": state["answer"], "effect": "verifiable_synthetic_file"})
                self.fault("after_intent")
                attempts = self.store.directory / "attempts"
                try:
                    attempts.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                # dirfd + O_NOFOLLOW keeps writes in the opened directory even if
                # a damaged parent path is swapped for a symlink during recovery.
                try:
                    parent_fd = os.open(attempts, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        os.mkdir(execution_id, mode=0o700, dir_fd=parent_fd)
                        child_fd = os.open(execution_id,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
                        try:
                            output_fd = os.open("result.json", os.O_WRONLY | os.O_CREAT |
                                os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=child_fd)
                            with os.fdopen(output_fd, "wb") as file:
                                file.write(_bytes(expected))
                                file.flush()
                                os.fsync(file.fileno())
                        finally:
                            os.close(child_fd)
                    finally:
                        os.close(parent_fd)
                except OSError:
                    raise ValueError("unsafe_attempt_directory") from None
                self.fault("after_write")
                digest = self._verify_output(execution_id, expected)
                if digest is None:
                    raise ValueError("synthetic_output_invalid")
                return {"output": {"sha256": digest}}

            def execute(state):
                make_guard = getattr(self.model, "execution_guard", None)
                guard = make_guard() if callable(make_guard) else nullcontext()
                try:
                    with guard:
                        return do_execute(state)
                except ValueError as error:
                    if str(error) == "execution_authority_invalid":
                        self.store.append(requirement, "gate", {"execution_id": execution_id,
                            "allowed": False, "reason": "execution_authority_invalid"})
                    raise

            def accept(state):
                return {"result": self._finish(requirement, execution_id, expected,
                                                state["output"]["sha256"])}

            graph = StateGraph(RecoveryState)
            for name, node in (("propose", propose), ("gate", gate), ("execute", execute), ("accept", accept)):
                graph.add_node(name, node)
            graph.add_edge(START, "propose")
            graph.add_edge("propose", "gate")
            graph.add_edge("gate", "execute")
            graph.add_edge("execute", "accept")
            graph.add_edge("accept", END)
            final = graph.compile().invoke({"answer": answer, "evidence_id": manifest["evidence_id"],
                "execution_id": execution_id, "action": None, "output": {}, "result": {}})
            return final["result"]
