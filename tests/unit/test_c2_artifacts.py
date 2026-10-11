import json
from pathlib import Path
import pytest
from ada.tools.validation.artifacts import validate_synthetic_artifact, accept_sandbox_result
from ada.tools.sandbox.runner import SandboxRunner, SandboxResult


def test_external_validation_rejects_traversal_symlink_and_partial(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    (output / "result.json").write_text(json.dumps({"schema_version": "C2_SYNTHETIC_V1", "status": "prepared"}))
    assert validate_synthetic_artifact(output)["status"] == "SATISFIED"
    for name in ("../secret", "/etc/passwd", "sub/result.json", "..\\secret"):
        with pytest.raises(ValueError, match="unsafe_artifact_path"):
            validate_synthetic_artifact(output, name)
    (output / "result.json").unlink()
    (output / "result.json").symlink_to(tmp_path / "secret")
    with pytest.raises(OSError):
        validate_synthetic_artifact(output)
    (output / "result.json").unlink()
    (output / "result.json").write_text('{"schema_version":"C2_SYNTHETIC_V1"}')
    with pytest.raises(ValueError, match="artifact_contract_failure"):
        validate_synthetic_artifact(output)


def test_sandbox_refuses_symlink_input(tmp_path):
    target = tmp_path / "secret"
    target.write_text("fake secret")
    link = tmp_path / "input.json"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="invalid_approved_input"):
        SandboxRunner(tmp_path / "attempts").run(link, "true")


def test_failed_attempt_cannot_accept_even_well_formed_file(tmp_path):
    (tmp_path / "result.json").write_text('{"schema_version":"C2_SYNTHETIC_V1","status":"prepared"}')
    for result in (SandboxResult("one", tmp_path, 1, False, "failed"),
                   SandboxResult("two", tmp_path, 124, True, "timeout")):
        with pytest.raises(ValueError, match="sandbox_attempt_not_complete"):
            accept_sandbox_result(result)
