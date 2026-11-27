"""Only the contracts needed by the B read-only investigation route."""
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Requirement:
    id: str
    version: str
    description: str
    criterion: dict[str, Any]
    criticality: str = "critical"
    dependencies: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.id or not self.version or not self.description:
            raise ValueError("requirement id/version/description are mandatory")
        if self.dependencies:
            raise ValueError("B single-requirement route cannot validate dependency progress")
        c = self.criterion
        if c.get("kind") not in {"nonempty", "complete", "relationship", "semantic"}:
            raise ValueError("unsupported explicit criterion")
        if not isinstance(c.get("table"), str):
            raise ValueError("criterion table missing")
        if c["kind"] == "complete" and not isinstance(c.get("column"), str):
            raise ValueError("criterion column missing")
        if c["kind"] == "relationship" and not all(isinstance(c.get(k), str)
                for k in ("column", "target_table", "target_column")):
            raise ValueError("criterion relationship missing")

    def record(self):
        return asdict(self)


@dataclass(frozen=True)
class Budget:
    model_calls: int = 5
    tool_calls: int = 4
    seconds: float = 360
    operation_seconds: float = 90
    output_tokens: int = 192
    input_bytes: int = 10000

    def __post_init__(self):
        if any(v <= 0 for v in asdict(self).values()):
            raise ValueError("all budget limits must be positive")


@dataclass
class Action:
    tool: str
    parameters: dict
    reason: str
    evidence_ids: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, value, *, audit_policy='action-audit-v1'):
        if not isinstance(value, dict) or set(value) != {"tool", "parameters", "reason", "evidence_ids"}:
            raise ValueError("invalid action shape")
        if not isinstance(value["tool"], str) or not isinstance(value["parameters"], dict):
            raise ValueError("invalid action types")
        from ada.domain.action_audit import validate_reason
        validate_reason(value["reason"], audit_policy)
        if not isinstance(value["evidence_ids"], list) or any(not isinstance(x, str) for x in value["evidence_ids"]):
            raise ValueError("invalid evidence references")
        return cls(**value)
