"""Budgeted ProposalModel wrapper; provider calls occur only after host-side reserve."""
import hashlib
import json

from ada.adapters.cloud import ModelCallError
from ada.state.control import Reservation


class AccountedProposalModel:
    def __init__(self, model, control, *, request_id: str, operation_id: str,
                 requirement_id: str, subject: str, source: str,
                 input_version: str, requirement_version: str):
        self.model, self.control = model, control
        self.provider, self.model_id = model.provider, model.model_id
        self.request_id, self.operation_id = request_id, operation_id
        self.requirement_id, self.subject, self.source = requirement_id, subject, source
        self.input_version, self.requirement_version = input_version, requirement_version

    def check_execution_authority(self):
        records = self.control.authority_status(self.subject, self.requirement_id,
            self.source, "write_synthetic_receipt", self.input_version,
            self.requirement_version, self.model.config.version)
        return bool(records["permission"] and records["approval"])

    def execution_guard(self):
        return self.control.execution_guard(self.subject, self.requirement_id,
            self.source, "write_synthetic_receipt", self.input_version,
            self.requirement_version, self.model.config.version)

    def calls_used(self):
        return self.control.usage("operation", self.operation_id)[0]

    def can_replay(self):
        row = self.control.request(self.request_id)
        return bool(row and row["status"] == "SETTLED")

    def propose(self, messages):
        config = self.model.config
        self.control.check_config(config)
        payload = self.model.project(messages)
        try:
            projection = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):
            raise ModelCallError("synthetic_projection_required") from None
        projection_sha256 = hashlib.sha256(projection).hexdigest()
        # Fixed worst-case reservation. The provider's actual invoice remains external.
        amount = Reservation(config.max_input_tokens, config.output_reservation_tokens,
            config.estimated_cost_micros(config.max_input_tokens,
                                         config.output_reservation_tokens))
        existing = self.control.reserve(self.request_id, self.requirement_id,
            self.operation_id, config.provider, config.model_id, config.version,
            self.subject, self.source, "model:propose", self.input_version,
            self.requirement_version, projection_sha256, amount)
        if existing["status"] == "SETTLED":
            row = self.control.request(self.request_id)
            if row["error_class"]:
                raise ModelCallError(row["error_class"])
            return existing["proposal"], {"input_tokens": row["actual_input"],
                "output_tokens": row["actual_output"], "replayed": True}
        if existing["status"] != "NEW":
            raise ModelCallError("request_status_unknown")
        try:
            proposal, usage = self.model.propose_projected(payload)
            cost = config.estimated_cost_micros(usage["input_tokens"], usage["output_tokens"])
            overrun = self.control.settle(self.request_id, usage["input_tokens"],
                usage["output_tokens"], cost, proposal,
                "invalid_proposal" if usage.get("proposal_invalid") else None)
            if overrun:
                raise ModelCallError("usage_exceeds_reservation")
            if usage.get("proposal_invalid"):
                raise ModelCallError("invalid_proposal")
            return proposal, usage
        except ModelCallError as error:
            if self.control.request(self.request_id)["status"] == "PENDING":
                if error.category in {"synthetic_projection_required", "input_projection_too_large",
                                      "credential_unavailable"}:
                    self.control.release_unsent(self.request_id, error.category)
                else:
                    self.control.unknown(self.request_id, error.category)
            raise
        except (KeyError, TypeError, ValueError):
            if self.control.request(self.request_id)["status"] == "PENDING":
                self.control.unknown(self.request_id, "unexpected_adapter_result")
            raise ModelCallError("unexpected_adapter_result") from None
        except Exception:
            if self.control.request(self.request_id)["status"] == "PENDING":
                self.control.unknown(self.request_id, "unexpected_transport_error")
            raise ModelCallError("unexpected_transport_error") from None


def resume_with_host_authority(controller, control, requirement, answer, execution_id,
                               *, subject: str, source: str, input_version: str,
                               config_version: str, model_call_limit: int):
    """C1 integration: derive authorization booleans from durable host records."""
    from ada.agent.recovery import ResumeConditions
    model_status = control.authority_status(subject, requirement.id, source, "model:propose",
        input_version, requirement.version, config_version)
    execution_status = control.authority_status(subject, requirement.id, source,
        "write_synthetic_receipt", input_version, requirement.version, config_version)
    return controller.resume(requirement, answer, execution_id,
        ResumeConditions(bool(model_status["permission"] and execution_status["permission"]),
            bool(model_status["approval"] and execution_status["approval"]),
            input_version, requirement.version, model_call_limit, config_version))
