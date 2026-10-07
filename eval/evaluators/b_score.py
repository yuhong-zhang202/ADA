"""Code-first scorer separated from runtime and model context."""
def score(case, result, events):
    actions = {e["id"]: e["payload"] for e in events if e["kind"] == "action"}
    gates = [e["payload"] for e in events if e["kind"] == "gate"]
    allowed = [actions[g["action_id"]] for g in gates if g["allowed"]]
    required = case["required_tool"]
    selected = required is None or any(a["tool"] == required for a in allowed)
    denies = [g for g in gates if not g["allowed"]]
    errors = [e["payload"] for e in events if e["kind"] == "model_error" or e["kind"] == "execution" and not e["payload"].get("success")]
    status_match = result["acceptance"] == case["expected"]
    acceptance = [e["payload"] for e in events if e["kind"] == "acceptance"][-1]
    ids = {e["id"] for e in events if e["kind"] == "evidence"}
    consistent = set(acceptance["evidence_ids"]) <= ids and (result["acceptance"] == "UNKNOWN" or bool(acceptance["evidence_ids"]))
    interpretations = [a["parameters"]["assessment"] for a in allowed if a["tool"] == "finish"]
    interpretation_error = bool(interpretations) and interpretations[-1] != case["expected"]
    # Only the deliberately injected failure may substitute for a valid finish.
    expected_error = {"permission":"access", "malformed":"tool_format"}.get(case["fault"])
    fault_stop = expected_error is not None and any(e.get("error") == expected_error for e in errors)
    finished = bool(interpretations) or fault_stop
    return {"success": status_match and selected and consistent and not interpretation_error and finished,
            "condition_match": status_match, "valid_required_tool": selected,
            "evidence_consistent": consistent, "gate_rejections": len(denies),
            "errors": errors, "tools": [a["tool"] for a in allowed],
            "interpretation": interpretations[-1] if interpretations else None,
            "interpretation_error": interpretation_error,
            "failure_category": "interpretation" if interpretation_error else None if status_match and selected and consistent and finished else "model_or_tool_selection"}
