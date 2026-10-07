"""Synthetic parser tests, not benchmark answers or agent-quality evaluation."""

import hashlib
import importlib.util
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

MODULE = Path(__file__).resolve().parents[2] / "testbed/enterprise_bench/inspect_data.py"
spec = importlib.util.spec_from_file_location("enterprise_inspection", MODULE)
inspection = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inspection)


def archive(tmp_path, extra=None, account="A"):
    path = tmp_path / "data.zip"
    with ZipFile(path, "w") as zip_file:
        zip_file.writestr("crm_json_data/accounts.json", json.dumps([{"account_id": "A"}]))
        zip_file.writestr("crm_json_data/tickets.json", json.dumps([{"account_id": account}]))
        if extra:
            zip_file.writestr(*extra)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_reads_records_and_relationship(tmp_path):
    path, digest = archive(tmp_path)
    result = inspection.inspect_archive(path, digest)
    assert result["tickets_linked_to_accounts"] == 1
    assert result["json_record_counts"]["crm_json_data/accounts.json"] == 1


def test_rejects_wrong_hash(tmp_path):
    path, _ = archive(tmp_path)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        inspection.inspect_archive(path, "0" * 64)


@pytest.mark.parametrize("name", ["../escape.json", "/absolute.json", "..\\escape.json"])
def test_rejects_unsafe_names(tmp_path, name):
    path, digest = archive(tmp_path, (name, "[]"))
    with pytest.raises(ValueError, match="unsafe archive path"):
        inspection.inspect_archive(path, digest)


def test_rejects_malformed_json(tmp_path):
    path, digest = archive(tmp_path, ("broken.json", "not json"))
    with pytest.raises(json.JSONDecodeError):
        inspection.inspect_archive(path, digest)


def test_rejects_wrong_record_shape(tmp_path):
    path, digest = archive(tmp_path, ("object.json", "{}"))
    with pytest.raises(ValueError, match="list of JSON objects"):
        inspection.inspect_archive(path, digest)


def test_rejects_unmatched_relationship(tmp_path):
    path, digest = archive(tmp_path, account="B")
    with pytest.raises(ValueError, match="no actual account-ticket"):
        inspection.inspect_archive(path, digest)


def test_rejects_oversized_content(tmp_path, monkeypatch):
    path, digest = archive(tmp_path)
    monkeypatch.setattr(inspection, "MAX_UNCOMPRESSED", 1)
    with pytest.raises(ValueError, match="uncompressed size limit"):
        inspection.inspect_archive(path, digest)
