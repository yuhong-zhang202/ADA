"""Independent validation of specified versions using successful evidence only."""
def validate(requirement, evidence, source_version):
    c = requirement.criterion
    if c["kind"] == "semantic":
        return "UNKNOWN", "business_meaning_requires_authoritative_evidence", []
    for e in reversed(evidence):
        if e["source_version"] != source_version:
            continue
        p, result = e["parameters"], e["observation"]
        if p.get("table") != c["table"]:
            continue
        if c["kind"] in {"complete", "nonempty"} and e["tool"] == "profile":
            if c["kind"] == "complete" and p.get("column") != c["column"]:
                continue
            if not isinstance(result, dict) or type(result.get("rows")) is not int:
                continue
            if c["kind"] == "nonempty":
                passed = result["rows"] > 0
            else:
                passed = result["rows"] > 0 and result.get("column_present") is True and result.get("nonempty") == result["rows"]
            return ("SATISFIED" if passed else "NOT_SATISFIED"), "explicit_condition_checked", [e["id"]]
        if c["kind"] == "relationship" and e["tool"] == "relationship":
            if any(p.get(k) != c[k] for k in ("column", "target_table", "target_column")):
                continue
            passed = result["rows"] > 0 and result["linked"] == result["rows"]
            return ("SATISFIED" if passed else "NOT_SATISFIED"), "explicit_relationship_checked", [e["id"]]
    return "UNKNOWN", "insufficient_valid_evidence", []
