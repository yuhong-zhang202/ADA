"""Read-only source inspection for development; never imported by ADA runtime."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

DATA_SHA256 = "24d6d134067ffc763c953fab8ec28022c98bb4da11aa0e4456798d7f9bb656bc"
MAX_UNCOMPRESSED = 64 * 1024 * 1024


def inspect_archive(path: Path, expected_sha256: str = DATA_SHA256) -> dict:
    """Check provenance and parse original JSON without extracting or modifying it."""
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("archive exceeds the approved minimum download size")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise ValueError("archive SHA-256 mismatch")
    counts = {}
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if sum(entry.file_size for entry in entries) > MAX_UNCOMPRESSED:
            raise ValueError("archive exceeds uncompressed size limit")
        for entry in entries:
            name = PurePosixPath(entry.filename)
            if name.is_absolute() or ".." in name.parts or "\\" in entry.filename:
                raise ValueError("unsafe archive path")
            if entry.filename.endswith(".json"):
                records = json.loads(archive.read(entry))
                if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                    raise ValueError("expected a list of JSON objects")
                counts[entry.filename] = len(records)
        accounts = json.loads(archive.read("crm_json_data/accounts.json"))
        tickets = json.loads(archive.read("crm_json_data/tickets.json"))
        ids = {account["account_id"] for account in accounts}
        linked = sum(ticket.get("account_id") in ids for ticket in tickets)
        if not ids or not tickets or not linked:
            raise ValueError("no actual account-ticket relationship found")
    return {"sha256": digest, "archive_entries": len(entries),
            "uncompressed_bytes": sum(e.file_size for e in entries),
            "json_record_counts": counts, "tickets_linked_to_accounts": linked}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect_archive(args.archive), indent=2, sort_keys=True))
