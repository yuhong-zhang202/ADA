"""Synthetic C1 subprocess probe; no provider or source-system access."""
import argparse
import json
import os

from ada.adapters.mock import MockProposalModel
from ada.agent.recovery import RecoveryController, ResumeConditions
from ada.domain.contracts import Requirement
from ada.state.recovery_store import RecoveryStore


def requirement():
    return Requirement("req-c1", "v1", "Synthetic human clarification",
                       {"kind": "semantic", "table": "synthetic_orders"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("start", "resume"))
    parser.add_argument("--runs", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--answer", default="confirmed")
    parser.add_argument("--execution-id", default="continuation_1")
    parser.add_argument("--deny", choices=("permission", "approval", "input", "requirement", "budget", "config"))
    parser.add_argument("--fault", choices=("after_intent", "after_write", "after_validation"))
    args = parser.parse_args()
    req = requirement()
    store = RecoveryStore(args.runs) if args.mode == "start" else RecoveryStore.open(args.runs, args.run_id)
    try:
        def fault(stage):
            if args.fault == stage:
                os._exit(47)
        controller = RecoveryController(store, MockProposalModel(), fault)
        if args.mode == "start":
            result = controller.start(req, {"row_count": 2, "fields": ["order_id", "status"]},
                "Confirm the synthetic status meaning", "source-v1", {
                    "version": "config-v1", "provider": "mock", "model_id": "deterministic-c1-v1",
                    "credential_ref": "none", "data_rule": "synthetic_only", "model_call_limit": 1,
                    "operation_timeout_seconds": 5, "retry_limit": 0})
        else:
            result = controller.resume(req, args.answer, args.execution_id, ResumeConditions(
                permission_valid=args.deny != "permission", approval_valid=args.deny != "approval",
                input_version="source-v2" if args.deny == "input" else "source-v1",
                requirement_version="v2" if args.deny == "requirement" else "v1",
                model_call_limit=0 if args.deny == "budget" else 1,
                config_version="config-v2" if args.deny == "config" else "config-v1"))
        print(json.dumps(result, sort_keys=True))
    finally:
        store.close()


if __name__ == "__main__":
    main()
