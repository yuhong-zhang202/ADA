"""Cross-process C3 synthetic probe: fake HTTP only, never a paid request."""
import argparse
import json
from pathlib import Path

from ada.adapters.accounted import AccountedProposalModel, resume_with_host_authority
from ada.adapters.cloud import CloudConfig, ModelCallError, OpenAICompatibleProposalModel
from ada.agent.recovery import RecoveryController
from ada.domain.contracts import Requirement
from ada.state.control import ControlStore, Limit
from ada.state.recovery_store import RecoveryStore
from ada.state.store import RunStore


REQ = Requirement("req-c3", "v1", "Synthetic human clarification",
                  {"kind": "semantic", "table": "synthetic_orders"})


def cloud_config():
    # Prices here are synthetic test units, not a vendor price claim.
    return CloudConfig("c3-offline-v1", "openai_compatible", "qwen3.7-plus-2026-05-26",
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "env:DASHSCOPE_API_KEY", "synthetic_only", 5, 4096, 500, 100,
        0.6, 0, 1_000_000, 2_000_000,
        (("enable_thinking", True), ("preserve_thinking", False),
         ("thinking_budget", 50), ("seed", 1729)))


class FakeTransport:
    def __init__(self, directory, scenario, control=None):
        self.directory, self.scenario, self.control = directory, scenario, control

    def post(self, config, payload):
        if self.scenario == "credential_unavailable":
            # This fake transport simulates a failure before the request is opened.
            raise ModelCallError("credential_unavailable")
        with (self.directory / "fake_http_calls.log").open("a") as file:
            file.write("one synthetic fake HTTP call\n")
        if self.scenario in {"403", "timeout"}:
            raise ModelCallError("access_denied" if self.scenario == "403" else "timeout_unknown")
        if self.scenario == "revoke_during_call":
            self.control.revoke("approval-execute-c3")
        task = json.loads(payload["messages"][1]["content"])
        action = {"tool": "write_synthetic_receipt", "parameters": {"answer": task["answer"]},
                  "reason": "synthetic C3", "evidence_ids": [task["evidence_id"]]}
        if self.scenario in {"unsafe", "self_grant"}:
            action["tool"] = "source_write" if self.scenario == "unsafe" else "grant_permission"
        if self.scenario == "unknown_evidence":
            action["evidence_ids"] = ["0" * 32]
        if self.scenario == "extra_parameters":
            action["parameters"].update({"source": task["source"],
                                         "evidence_id": task["evidence_id"]})
        return {"model": "wrong-model" if self.scenario == "wrong_model" else config.model_id,
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(action)}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 30}}


class RevokeAfterGateModel(AccountedProposalModel):
    def check_execution_authority(self):
        allowed = super().check_execution_authority()
        if allowed:
            self.control.revoke("approval-execute-c3")
        return allowed


def run(args):
    if args.mode == "start":
        store = RunStore(args.runs)
        control = ControlStore(store.directory, store.run_id)
        try:
            config = cloud_config()
            control.bind_config(config)
            model = AccountedProposalModel(OpenAICompatibleProposalModel(config,
                FakeTransport(store.directory, "normal")), control,
                request_id="continuation_1", operation_id="continuation_1",
                requirement_id=REQ.id, subject="synthetic-owner", source="synthetic_orders",
                input_version="input-v1", requirement_version=REQ.version)
            started = RecoveryController(store, model).start(REQ,
                {"synthetic_orders": [{"order_id": "SYN-1"}]}, "Confirm synthetic meaning",
                "input-v1", {"version": config.version, "provider": config.provider,
                    "model_id": config.model_id, "credential_ref": config.credential_ref,
                    "data_rule": config.data_rule, "model_call_limit": 1,
                    "operation_timeout_seconds": config.timeout_seconds, "retry_limit": 0})
            reserve = Limit(1, 500, 110, 720)
            for scope, owner in (("operation", "continuation_1"),
                                 ("requirement", REQ.id), ("run", store.run_id)):
                control.set_limit(scope, owner, config.version, reserve)
            for kind in ("permission", "approval"):
                for scope, action in (("model", "model:propose"),
                                      ("execute", "write_synthetic_receipt")):
                    control.record_authority(kind + "-" + scope + "-c3", kind,
                        "synthetic-owner", REQ.id, "synthetic_orders", action,
                        "input-v1", REQ.version, config.version)
            return started
        finally:
            control.close()
            store.close()
    store = RecoveryStore.open(args.runs, args.run_id)
    control = ControlStore(store.directory, store.run_id)
    try:
        config = cloud_config()
        if args.mode == "revoke":
            control.revoke(args.revoke_kind + "-" + args.revoke_scope + "-c3")
            return {"status": "REVOKED", "kind": args.revoke_kind,
                    "scope": args.revoke_scope}
        wrapper = RevokeAfterGateModel if args.scenario == "revoke_between_gate_and_execute" else AccountedProposalModel
        model = wrapper(OpenAICompatibleProposalModel(config,
            FakeTransport(store.directory, args.scenario, control)), control,
            request_id="continuation_1", operation_id="continuation_1",
            requirement_id=REQ.id, subject="synthetic-owner", source="synthetic_orders",
            input_version="input-v1", requirement_version=REQ.version)
        def fault(stage):
            if args.scenario == "interrupt_after_model" and stage == "after_model":
                raise RuntimeError("fault_after_model")
        controller = RecoveryController(store, model, fault)
        try:
            result = resume_with_host_authority(controller, control, REQ, args.answer,
                "continuation_1", subject="synthetic-owner", source="synthetic_orders",
                input_version="input-v1", config_version=config.version, model_call_limit=1)
        except ModelCallError as error:
            result = {"status": "STOPPED", "reason": error.category}
        except ValueError as error:
            result = {"status": "STOPPED", "reason": str(error)}
        except RuntimeError as error:
            result = {"status": "STOPPED", "reason": str(error)}
        result["request"] = control.request("continuation_1")
        return result
    finally:
        control.close()
        store.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["start", "resume", "revoke"])
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--answer", choices=["confirmed", "denied"], default="confirmed")
    parser.add_argument("--scenario", choices=["normal", "403", "timeout", "wrong_model",
                                               "unsafe", "self_grant", "unknown_evidence",
                                               "extra_parameters",
                                               "revoke_during_call", "revoke_between_gate_and_execute",
                                               "credential_unavailable", "interrupt_after_model"],
                        default="normal")
    parser.add_argument("--revoke-kind", choices=["permission", "approval"], default="permission")
    parser.add_argument("--revoke-scope", choices=["model", "execute"], default="model")
    args = parser.parse_args()
    print(json.dumps(run(args), sort_keys=True))


if __name__ == "__main__":
    main()
