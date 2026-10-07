"""Reject arbitrary code/SQL/shell, unknown sources and invalid references."""
from ada.tools.investigation.read_only import TOOLS


def check(action, source, evidence_ids, tool_count, budget):
    if action.tool not in TOOLS:
        return False, "tool_not_allowed"
    if set(action.parameters) != TOOLS[action.tool]:
        return False, "parameters_shape"
    if any(not isinstance(v, str) or len(v) > 80 for v in action.parameters.values()):
        return False, "parameters_type_or_length"
    if action.tool == "finish" and action.parameters["assessment"] not in {"SATISFIED", "NOT_SATISFIED", "UNKNOWN"}:
        return False, "invalid_assessment"
    if not set(action.evidence_ids) <= set(evidence_ids):
        return False, "unknown_evidence_reference"
    if action.tool != "finish" and tool_count >= budget.tool_calls:
        return False, "tool_budget_exhausted"
    for key in ("table", "target_table"):
        if key in action.parameters and action.parameters[key] not in source.tables:
            return False, "source_not_allowed"
    for key, table_key in (("column", "table"), ("target_column", "target_table")):
        if key in action.parameters and action.parameters[key]:
            # A missing declared column is a data observation, not permission to run code.
            if not action.parameters[key].isidentifier():
                return False, "invalid_column_identifier"
    return True, "allowed_readonly"
