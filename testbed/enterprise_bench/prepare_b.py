"""Project actual Enterprise identifiers only; no raw records printed/shared."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

SHA256 = "24d6d134067ffc763c953fab8ec28022c98bb4da11aa0e4456798d7f9bb656bc"


def prepare(archive, output):
    raw = Path(archive).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("official Enterprise source mismatch")
    with ZipFile(archive) as zip:
        accounts = json.loads(zip.read("crm_json_data/accounts.json"))
        tickets = json.loads(zip.read("crm_json_data/tickets.json"))
    tables = {"accounts": [{"account_id": row["account_id"]} for row in accounts],
              "tickets": [{"account_id": row.get("account_id")} for row in tickets]}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as file:
        json.dump(tables, file, sort_keys=True)
    return {"source_sha256": SHA256, "projection_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            "counts": {name: len(rows) for name, rows in tables.items()}, "scope": "identifier_projection_not_full_benchmark"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.archive, args.output), indent=2))
