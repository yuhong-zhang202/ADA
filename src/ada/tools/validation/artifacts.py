"""Independent versioned artifact acceptance, outside the generated container."""
import hashlib
import json
import os
import stat
from pathlib import Path


def validate_synthetic_artifact(output_dir: Path, relative_name: str = "result.json") -> dict:
    if not relative_name or "/" in relative_name or "\\" in relative_name or relative_name in {".", ".."}:
        raise ValueError("unsafe_artifact_path")
    root = Path(output_dir)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("unsafe_output_dir")
    path = root / relative_name
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            raise ValueError("invalid_artifact_file")
        data = os.read(fd, 4097)
    finally:
        os.close(fd)
    value = json.loads(data)
    if value != {"schema_version": "C2_SYNTHETIC_V1", "status": "prepared"}:
        raise ValueError("artifact_contract_failure")
    return {"status": "SATISFIED", "schema_version": "C2_SYNTHETIC_V1",
            "sha256": hashlib.sha256(data).hexdigest()}


def accept_sandbox_result(result) -> dict:
    """Never promote output from a failed or timed-out attempt."""
    if result.exit_code != 0 or result.timed_out:
        raise ValueError("sandbox_attempt_not_complete")
    return validate_synthetic_artifact(result.output_dir)
