"""Provider-neutral proposal normalization used by the runtime."""
import json
from dataclasses import dataclass
from typing import Protocol
from ada.domain.contracts import Action


class ProposalModel(Protocol):
    def propose(self, messages: list[dict]) -> tuple[str | Action, dict]:
        """Return a raw or parsed ADA Action Proposal and usage metadata."""


@dataclass(frozen=True)
class ProposalResult:
    action: Action
    usage: dict
    raw: str


def normalize_proposal(model: ProposalModel, messages: list[dict]) -> ProposalResult:
    """Confine vendor transport parsing to the adapter boundary."""
    value, usage = model.propose(messages)
    if not isinstance(usage, dict):
        raise ValueError("invalid_model_usage")
    if isinstance(value, Action):
        action = value
        raw = json.dumps(vars(value), sort_keys=True)
    elif isinstance(value, str) and len(value) <= 65536:
        action = Action.parse(json.loads(value))
        raw = value
    else:
        raise ValueError("invalid_model_proposal")
    return ProposalResult(action, usage, raw)
