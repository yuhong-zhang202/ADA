"""Limited local benchmark input/gold pairing; output identifiers and counts only."""

import argparse
import csv
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

REVISION = "655faa751536b0c33150f681adc1a305c570a114"
BASE_URL = f"https://raw.githubusercontent.com/wbsg-uni-mannheim/MaDI-Bench/{REVISION}/use%20cases/companies/base/input/"
FILES = {
    "dbpedia.csv": ("data/dbpedia.csv", 1171597, "1fdf8788c41c0cc9a09f2c3e300b554285b0f6d9"),
    "dbpedia_metadata.json": ("data/dbpedia_metadata.json", 2917, "a256786bb0441721e8f78c4b61557712ab10736b"),
    "target_schema.json": ("schemamatching/target_schema.json", 4333, "7aba35c289544efbaaaa984d7dcb11e0b8454fca"),
    "sm_mapping_gold.json": ("schemamatching/sm_mapping_gold.json", 4656, "81437e01a54185d0d2c9def0a4b454cf584e90ee"),
}


def verify_file(path: Path, size: int, expected_blob: str) -> dict:
    if path.stat().st_size != size:
        raise ValueError("source file size mismatch")
    content = path.read_bytes()
    blob = hashlib.sha1(f"blob {size}\0".encode() + content).hexdigest()
    if blob != expected_blob:
        raise ValueError("source Git blob mismatch")
    return {"bytes": size, "git_blob": blob,
            "sha256": hashlib.sha256(content).hexdigest()}


def verify_files(directory: Path) -> dict:
    manifest = {}
    for name, (relative, size, expected_blob) in FILES.items():
        path = directory / name
        manifest[name] = verify_file(path, size, expected_blob)
        manifest[name]["url"] = BASE_URL + relative
    return manifest


def download_minimum(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(directory).free < 64 * 1024 * 1024:
        raise ValueError("insufficient free disk space; no cleanup attempted")
    for name, (relative, size, expected_blob) in FILES.items():
        path = directory / name
        if path.exists():
            continue  # Never overwrite existing data; verification will check it.
        with urlopen(BASE_URL + relative, timeout=30) as response:
            content = response.read(size + 1)
        if len(content) != size:
            raise ValueError("download size mismatch")
        # Keep failed/successful staging files; never clean up user data.
        with tempfile.NamedTemporaryFile(dir=directory, prefix=name + ".part.",
                                         delete=False) as destination:
            staged = Path(destination.name)
            destination.write(content)
            destination.flush()
            os.fsync(destination.fileno())
        verify_file(staged, size, expected_blob)
        # Same-directory hard link atomically publishes without overwriting.
        os.link(staged, path)
    verify_files(directory)


def inspect_pair(data: Path, schema: Path, gold: Path) -> dict:
    target = json.loads(schema.read_text())
    reference = json.loads(gold.read_text())
    properties = target.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ValueError("missing target schema properties")
    sources = reference.get("source_files")
    mappings = reference.get("mappings")
    if not isinstance(sources, dict) or not isinstance(mappings, list):
        raise ValueError("invalid gold structure")
    names = [name for name, path in sources.items() if Path(path).name == data.name]
    if len(names) != 1:
        raise ValueError("source file is not uniquely identified in gold")
    selected = [row for row in mappings if row.get("source_dataset") == names[0]]
    if not selected:
        raise ValueError("no gold mappings for selected source")
    count = 0
    sample_found = False
    with data.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        headers = reader.fieldnames
        if not headers or len(headers) != len(set(headers)):
            raise ValueError("missing or duplicate source columns")
        for mapping in selected:
            if mapping["source_column"] not in headers:
                raise ValueError("gold source column absent from input")
            if mapping["target_column"] not in properties:
                raise ValueError("gold target column absent from schema")
            if mapping["target_dataset"] != reference["target_dataset"]:
                raise ValueError("gold target dataset mismatch")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("malformed CSV record")
            count += 1
            sample_found |= any(row[m["source_column"]].strip() for m in selected)
    if not count or not sample_found:
        raise ValueError("no nonempty input sample corresponding to gold")
    return {"source_rows": count, "source_columns": len(headers),
            "target_properties": len(properties), "gold_mappings_total": len(mappings),
            "selected_source_mappings": len(selected), "paired_sample_found": sample_found,
            "all_selected_columns_valid": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--download", action="store_true", help="limited approved local use only")
    args = parser.parse_args()
    if args.download:
        download_minimum(args.directory)
    manifest = verify_files(args.directory)
    result = inspect_pair(args.directory / "dbpedia.csv", args.directory / "target_schema.json",
                          args.directory / "sm_mapping_gold.json")
    print(json.dumps({"revision": REVISION, "files": manifest, "pair_check": result}, indent=2))
