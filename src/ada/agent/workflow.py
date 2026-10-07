"""The authorized B subroute only, not a full V1 state migration table."""
def final_state(acceptance, reason):
    if acceptance == "SATISFIED":
        return {"lifecycle": "TERMINAL", "outcome": "PASS", "issues": []}
    return {"lifecycle": "RESOLUTION", "outcome": None,
            "issues": [{"kind": "condition_not_met" if acceptance == "NOT_SATISFIED" else "unknown",
                        "reason": reason}]}
