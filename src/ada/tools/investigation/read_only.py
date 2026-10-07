"""Small distinct read-only checks returning metrics, never source records."""
TOOLS = {
    "schema": {"table"},
    "profile": {"table", "column"},
    "relationship": {"table", "column", "target_table", "target_column"},
    "finish": {"assessment"},
}
DESCRIPTIONS = {
    "schema": "Inspect available column names for one authorized table; no completeness proof.",
    "profile": "Count rows and nonempty column values. column='' counts rows only.",
    "relationship": "Count nonempty source identifiers linked to target identifiers.",
    "finish": "Stop; parameters.assessment is your interpretation: SATISFIED, NOT_SATISFIED or UNKNOWN. Independent program checks evidence; your assessment never signs acceptance.",
}


def valid_result(tool, result):
    if not isinstance(result, dict) or type(result.get("rows")) is not int or result["rows"] < 0:
        return False
    if tool == "schema":
        return isinstance(result.get("columns"), list) and all(isinstance(c, str) for c in result["columns"])
    if tool == "profile":
        return type(result.get("nonempty")) is int and 0 <= result["nonempty"] <= result["rows"] and type(result.get("column_present")) is bool
    if tool == "relationship":
        return type(result.get("linked")) is int and 0 <= result["linked"] <= result["rows"] and type(result.get("target_rows")) is int and result["target_rows"] >= 0
    return False


class ReadOnlyTools:
    def __init__(self, source):
        self.source = source

    def execute(self, action):
        p = action.parameters
        rows = self.source.rows(p["table"])
        if action.tool == "schema":
            return {"columns": sorted({key for row in rows for key in row}), "rows": len(rows)}
        if action.tool == "profile":
            column = p["column"]
            present = not column or bool(rows) and all(column in row for row in rows)
            nonempty = sum(row.get(column) not in (None, "") for row in rows) if column else len(rows)
            return {"rows": len(rows), "column_present": present, "nonempty": nonempty}
        if action.tool == "relationship":
            targets = self.source.rows(p["target_table"])
            ids = {str(r[p["target_column"]]) for r in targets if r.get(p["target_column"]) not in (None, "")}
            linked = sum(r.get(p["column"]) not in (None, "") and str(r[p["column"]]) in ids for r in rows)
            return {"rows": len(rows), "linked": linked, "target_rows": len(targets)}
        raise ValueError("unsupported executable tool")
