"""Provider-neutral OpenAI-compatible chat transport and ADA proposal adapter.

Construction is inert. A real HTTPS request requires an explicitly supplied transport,
controlled configuration and a C3 budget reservation before ``propose`` is called.
"""
import json
import os
import re
import socket
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

from ada.domain.contracts import Action


class ModelCallError(Exception):
    def __init__(self, category: str, *, http_status=None):
        super().__init__(category)
        self.category = category
        self.http_status = http_status if type(http_status) is int and 100 <= http_status <= 599 else None


@dataclass(frozen=True)
class CloudConfig:
    version: str
    provider: str
    model_id: str
    endpoint: str
    credential_ref: str
    data_rule: str
    timeout_seconds: int
    max_input_bytes: int
    max_input_tokens: int
    max_output_tokens: int
    temperature: float
    retry_limit: int
    input_price_micros_per_million: int
    output_price_micros_per_million: int
    provider_parameters: tuple[tuple[str, object], ...] = ()

    def __post_init__(self):
        parsed = urlparse(self.endpoint)
        if (not self.version or not self.provider or not self.model_id or
                parsed.scheme != "https" or not parsed.hostname or parsed.username or
                parsed.password or parsed.query or parsed.fragment or
                not parsed.path.endswith("/chat/completions") or
                not self.credential_ref.startswith("env:") or
                not re.fullmatch(r"[A-Z][A-Z0-9_]*", self.credential_ref[4:]) or
                self.data_rule not in {"synthetic_only", "readiness_projection_v1"} or
                type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= ((360 if self.version in {"gate-a-stage-plan-v25-rag-pilot", "gate-a-stage-plan-v27-plus-comparison", "gate-a-stage-plan-v28-delivery-comparison", "gate-a-stage-plan-v29-relation-reasoning", "gate-a-stage-plan-v30-priority-delivery"} else 180) if self.data_rule == "readiness_projection_v1" else 30) or
                type(self.max_input_bytes) is not int or not 1 <= self.max_input_bytes <= (262144 if self.version in {"gate-a-stage-plan-v29-relation-reasoning", "gate-a-stage-plan-v30-priority-delivery"} else 98304 if self.version == "gate-a-stage-plan-v28-delivery-comparison" else 65536) or
                type(self.max_input_tokens) is not int or self.max_input_tokens < 1 or
                type(self.max_output_tokens) is not int or self.max_output_tokens < 1 or
                type(self.temperature) not in (float, int) or not 0 <= self.temperature <= 1 or
                self.retry_limit != 0 or
                any(type(v) is not int or v < 0 for v in (
                    self.input_price_micros_per_million,
                    self.output_price_micros_per_million)) or
                not isinstance(self.provider_parameters, tuple)):
            raise ValueError("invalid_cloud_config")
        allowed = {"enable_thinking", "preserve_thinking", "thinking_budget", "seed"}
        try:
            options = dict(self.provider_parameters)
        except (TypeError, ValueError):
            raise ValueError("invalid_provider_parameters") from None
        if (len(options) != len(self.provider_parameters) or not set(options) <= allowed or
                any(type(options[k]) is not bool for k in
                    ("enable_thinking", "preserve_thinking") if k in options) or
                any(type(options[k]) is not int or options[k] < 0 for k in
                    ("thinking_budget", "seed") if k in options) or
                options.get("thinking_budget", 0) > self.max_output_tokens or
                (options.get("enable_thinking") is False and "thinking_budget" in options)):
            raise ValueError("invalid_provider_parameters")

    def estimated_cost_micros(self, input_tokens, output_tokens):
        return (input_tokens * self.input_price_micros_per_million +
                output_tokens * self.output_price_micros_per_million + 999_999) // 1_000_000

    @property
    def output_reservation_tokens(self):
        # The documented max_completion_tokens accounting can exceed the
        # configured cap by up to 10 tokens; reserve that envelope up front.
        return self.max_output_tokens + 10


class HTTPSJSONTransport:
    """Secret is read only at send time; no retry, raw response logging or redirect."""

    def post(self, config: CloudConfig, payload: dict):
        secret = os.environ.get(config.credential_ref[4:])
        if not secret:
            raise ModelCallError("credential_unavailable")
        request = Request(config.endpoint, data=json.dumps(payload, separators=(",", ":")).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + secret},
            method="POST")
        try:
            class NoRedirect(HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None
            with build_opener(ProxyHandler({}), NoRedirect()).open(
                    request, timeout=config.timeout_seconds) as response:
                if response.geturl() != config.endpoint:
                    raise ModelCallError("unexpected_redirect")
                raw = response.read(131073)
        except HTTPError as error:
            raise ModelCallError({401: "authentication_denied", 403: "access_denied",
                429: "rate_limited"}.get(error.code, "http_failure"), http_status=error.code) from None
        except (TimeoutError, socket.timeout):
            raise ModelCallError("timeout_unknown") from None
        except URLError as error:
            raise ModelCallError("timeout_unknown" if isinstance(error.reason,
                (TimeoutError, socket.timeout)) else "network_unknown") from None
        if len(raw) > 131072:
            raise ModelCallError("response_too_large")
        try:
            return json.loads(raw)
        except ValueError:
            raise ModelCallError("malformed_response") from None


class OpenAICompatibleProposalModel:
    """Converts vendor response to ADA's Action Proposal; never executes it."""

    def __init__(self, config: CloudConfig, transport):
        self.config, self.transport = config, transport
        self.provider, self.model_id = config.provider, config.model_id

    def project(self, messages: list[dict]):
        if (not isinstance(messages, list) or len(messages) != 1 or
                not isinstance(messages[0], dict) or
                messages[0].get("role") != "user" or
                not isinstance(messages[0].get("content"), dict)):
            raise ModelCallError("synthetic_projection_required")
        content = messages[0]["content"]
        if (set(content) != {"answer", "evidence_id", "source"} or
                content["source"] != "synthetic_orders" or
                content["answer"] not in {"confirmed", "denied"} or
                not isinstance(content["evidence_id"], str) or
                len(content["evidence_id"]) != 32 or
                any(c not in "0123456789abcdef" for c in content["evidence_id"])):
            raise ModelCallError("synthetic_projection_required")
        projected = [{"role": "system", "content":
            "Return one JSON Action Proposal with exactly tool, parameters, reason, evidence_ids. "
            "Only propose write_synthetic_receipt. Its parameters must contain exactly one "
            "field: answer, set to the supplied confirmed or denied value. "
            "The supplied source is context only and must not appear in parameters. "
            "Put the supplied evidence_id in the top-level evidence_ids array; "
            "do not put evidence_id in parameters. "
            "The host independently checks the proposal and does not grant you authority."},
            {"role": "user", "content": json.dumps(content, sort_keys=True)}]
        encoded = json.dumps(projected, ensure_ascii=False, separators=(",", ":")).encode()
        if len(encoded) > self.config.max_input_bytes:
            raise ModelCallError("input_projection_too_large")
        payload = {"model": self.config.model_id, "messages": projected,
                   "temperature": self.config.temperature,
                   "max_completion_tokens": self.config.max_output_tokens,
                   "stream": False}
        payload.update(dict(self.config.provider_parameters))
        return payload

    def propose(self, messages: list[dict]):
        return self.propose_projected(self.project(messages))

    def propose_projected(self, payload: dict):
        """Send the exact preflighted payload whose digest the host reserved."""
        response = self.transport.post(self.config, payload)
        if not isinstance(response, dict) or response.get("model") != self.config.model_id:
            raise ModelCallError("model_identity_mismatch")
        choices = response.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise ModelCallError("invalid_response_shape")
        choice = choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            raise ModelCallError("invalid_response_shape")
        if choice.get("finish_reason") == "stop" and isinstance(message.get("content"), str):
            proposal = message["content"]
        elif choice.get("finish_reason") == "tool_calls":
            calls = message.get("tool_calls")
            if (not isinstance(calls, list) or len(calls) != 1 or
                    not isinstance(calls[0], dict) or
                    calls[0].get("type") != "function" or
                    not isinstance(calls[0].get("function"), dict) or
                    calls[0].get("function", {}).get("name") != "submit_action_proposal" or
                    not isinstance(calls[0]["function"].get("arguments"), str)):
                raise ModelCallError("unsupported_tool_call")
            proposal = calls[0]["function"]["arguments"]
        else:
            raise ModelCallError("incomplete_or_unsupported_finish")
        usage = response.get("usage")
        if (not isinstance(usage, dict) or type(usage.get("prompt_tokens")) is not int or
                type(usage.get("completion_tokens")) is not int or
                usage["prompt_tokens"] < 0 or usage["completion_tokens"] < 0):
            raise ModelCallError("usage_unknown")
        if len(proposal) > 65536:
            raise ModelCallError("proposal_too_large")
        try:
            Action.parse(json.loads(proposal))
        except (ValueError, TypeError):
            # Usage is still available to the accounting wrapper below.
            return proposal, {"input_tokens": usage["prompt_tokens"],
                "output_tokens": usage["completion_tokens"], "proposal_invalid": True}
        return proposal, {"input_tokens": usage["prompt_tokens"],
            "output_tokens": usage["completion_tokens"]}
