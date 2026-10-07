"""Synthetic pairing tests; no real benchmark records or gold are in Git."""

import importlib.util
import hashlib
import io
import json
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[2] / "testbed/madi_bench/inspect_pair.py"
spec = importlib.util.spec_from_file_location("madi_pair", MODULE)
madi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(madi)


def fixture(tmp_path, source_column="name", target_column="label", target_dataset="target", value="sample"):
    data = tmp_path / "synthetic.csv"
    data.write_text(f"name\n{value}\n")
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps({"properties": {"label": {"type": "string"}}}))
    gold = tmp_path / "gold.json"
    gold.write_text(json.dumps({"source_files": {"synthetic": "synthetic.csv"},
                               "target_dataset": "target", "mappings": [
        {"source_dataset": "synthetic", "source_column": source_column,
         "target_column": target_column, "target_dataset": target_dataset}]}))
    return data, schema, gold


def test_pair_only_returns_counts_and_booleans(tmp_path):
    result = madi.inspect_pair(*fixture(tmp_path))
    assert result["paired_sample_found"] is True
    assert result["source_rows"] == result["selected_source_mappings"] == 1
    assert all(isinstance(value, (int, bool)) for value in result.values())


@pytest.mark.parametrize("options,reason", [
    ({"source_column": "missing"}, "source column absent"),
    ({"target_column": "missing"}, "target column absent"),
    ({"target_dataset": "wrong"}, "target dataset mismatch"),
    ({"value": ""}, "no nonempty input sample"),
])
def test_rejects_invalid_pairs(tmp_path, options, reason):
    with pytest.raises(ValueError, match=reason):
        madi.inspect_pair(*fixture(tmp_path, **options))


def test_rejects_unidentified_file(tmp_path):
    data, schema, gold = fixture(tmp_path)
    another = tmp_path / "unidentified.csv"
    another.write_bytes(data.read_bytes())
    with pytest.raises(ValueError, match="not uniquely identified"):
        madi.inspect_pair(another, schema, gold)


def test_rejects_bad_file_provenance(tmp_path):
    (tmp_path / "dbpedia.csv").write_text("not the official data")
    with pytest.raises(ValueError, match="file size mismatch"):
        madi.verify_files(tmp_path)


def test_download_pauses_for_space_without_cleanup(tmp_path, monkeypatch):
    class Usage:
        free = 0
    monkeypatch.setattr(madi.shutil, "disk_usage", lambda _: Usage())
    with pytest.raises(ValueError, match="insufficient free disk space"):
        madi.download_minimum(tmp_path)
    assert list(tmp_path.iterdir()) == []


def mock_download(monkeypatch, content=b"synthetic"):
    blob = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
    monkeypatch.setattr(madi, "FILES", {"synthetic.dat": ("synthetic.dat", len(content), blob)})
    monkeypatch.setattr(madi, "urlopen", lambda *a, **k: io.BytesIO(content))
    return content


def test_interrupted_staging_can_retry_without_cleanup(tmp_path, monkeypatch):
    content = mock_download(monkeypatch)
    fsync = madi.os.fsync
    monkeypatch.setattr(madi.os, "fsync", lambda _: (_ for _ in ()).throw(OSError("simulated write interruption")))
    with pytest.raises(OSError, match="simulated write interruption"):
        madi.download_minimum(tmp_path)
    assert not (tmp_path / "synthetic.dat").exists()
    staged = list(tmp_path.glob("*.part.*"))
    assert len(staged) == 1
    monkeypatch.setattr(madi.os, "fsync", fsync)
    madi.download_minimum(tmp_path)
    assert (tmp_path / "synthetic.dat").read_bytes() == content
    assert staged[0].exists()


def test_corrupt_staging_is_not_published(tmp_path, monkeypatch):
    content = mock_download(monkeypatch)
    monkeypatch.setattr(madi, "urlopen", lambda *a, **k: io.BytesIO(b"x" * len(content)))
    with pytest.raises(ValueError, match="Git blob mismatch"):
        madi.download_minimum(tmp_path)
    assert not (tmp_path / "synthetic.dat").exists()
    assert len(list(tmp_path.glob("*.part.*"))) == 1


def test_existing_target_is_never_overwritten(tmp_path, monkeypatch):
    mock_download(monkeypatch)
    target = tmp_path / "synthetic.dat"
    target.write_bytes(b"existing")
    with pytest.raises(ValueError, match="size mismatch"):
        madi.download_minimum(tmp_path)
    assert target.read_bytes() == b"existing"


def test_publication_race_preserves_target(tmp_path, monkeypatch):
    mock_download(monkeypatch)
    link = madi.os.link
    def race(source, target):
        Path(target).write_bytes(b"concurrent existing")
        return link(source, target)
    monkeypatch.setattr(madi.os, "link", race)
    with pytest.raises(FileExistsError):
        madi.download_minimum(tmp_path)
    assert (tmp_path / "synthetic.dat").read_bytes() == b"concurrent existing"
    assert len(list(tmp_path.glob("*.part.*"))) == 1
