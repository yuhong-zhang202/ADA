"""Pure version-identity regressions; no runtime records or SQLite access."""
import json

import pytest

from scripts import mapping_history_compatibility as checker


def receipt(value):
    return {'current_implementation_sha256':value*64}


@pytest.mark.parametrize('versions',[
    ('a','b','b'),  # The reported defect: copies match each other, not original.
    ('a','a','b'),
    ('a','b','a'),
])
def test_original_and_both_copy_versions_must_match(versions):
    with pytest.raises(ValueError,match='implementation_changed_since_original_check'):
        checker.require_same_implementation(*(receipt(value) for value in versions))


def test_identical_original_and_copy_versions_pass():
    assert checker.require_same_implementation(receipt('a'),receipt('a'),receipt('a'))=='a'*64


def test_changed_current_version_rejects_before_reading_or_copying_records(tmp_path,monkeypatch):
    original=tmp_path/'software-original-receipt.json'
    original.write_text(json.dumps(dict(receipt('a'),
        status='READ_ONLY_HISTORICAL_COMPATIBILITY_PASS_NOT_PROVIDER_OR_GATE_A_PASS')))
    monkeypatch.setattr(checker.entry,'implementation',lambda root:{'software-fixture':'new version'})
    def forbidden(*args,**kwargs):
        raise AssertionError('version mismatch must stop before reading or copying runtime records')
    monkeypatch.setattr(checker,'file_hashes',forbidden)
    monkeypatch.setattr(checker.tempfile,'mkdtemp',forbidden)
    monkeypatch.setattr(checker.shutil,'copy2',forbidden)
    with pytest.raises(ValueError,match='implementation_changed_since_original_check'):
        checker.copied_rehearsal(tmp_path,tmp_path/'unused-stage',tmp_path/'unused-runs',
            tmp_path/'unused-freeze',original,tmp_path/'must-not-exist.json')
    assert not (tmp_path/'must-not-exist.json').exists()
