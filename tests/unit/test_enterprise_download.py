"""Actual shell acquisition flow with explicit synthetic transfer/validator stubs."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def setup(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copyfile(ROOT / "scripts/get_enterprise_data.sh", tmp_path / "scripts/get_enterprise_data.sh")
    (tmp_path / ".venv/bin").mkdir(parents=True)
    (tmp_path / ".venv/bin/python").symlink_to(sys.executable)
    (tmp_path / "testbed/enterprise_bench").mkdir(parents=True)
    # Isolate shell promotion/retry behavior; real checksum/parser has separate tests.
    (tmp_path / "testbed/enterprise_bench/inspect_data.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "assert Path(sys.argv[1]).read_bytes() == b'validated-synthetic-fixture'\n"
    )
    (tmp_path / "bin").mkdir()
    fake_curl = tmp_path / "bin/curl"
    fake_curl.write_text(
        f"#!{sys.executable}\nimport os,sys\nfrom pathlib import Path\n"
        "output = Path(sys.argv[sys.argv.index('--output') + 1])\n"
        "mode = os.environ['TRANSFER_MODE']\n"
        "payload = b'validated-synthetic-fixture' if mode == 'ok' else b'partial'\n"
        "output.write_bytes(payload)\n"
        "sys.exit(28 if mode == 'interrupted' else 0)\n"
    )
    fake_curl.chmod(0o755)
    return tmp_path / ".local/data/enterprise-bench/data.zip"


def run(tmp_path, mode):
    env = dict(os.environ, PATH=str(tmp_path / "bin") + os.pathsep + os.environ["PATH"],
               TRANSFER_MODE=mode)
    return subprocess.run(["sh", "scripts/get_enterprise_data.sh"], cwd=tmp_path,
                          env=env, capture_output=True, text=True)


def test_interrupted_download_is_retryable_without_cleanup(tmp_path):
    target = setup(tmp_path)
    first = run(tmp_path, "interrupted")
    assert first.returncode == 28
    assert not target.exists()
    partials = list(target.parent.glob("data.zip.part.*"))
    assert len(partials) == 1 and partials[0].read_bytes() == b"partial"
    second = run(tmp_path, "ok")
    assert second.returncode == 0, second.stderr
    assert target.read_bytes() == b"validated-synthetic-fixture"
    assert partials[0].read_bytes() == b"partial"


def test_failed_verification_never_publishes_target(tmp_path):
    target = setup(tmp_path)
    result = run(tmp_path, "invalid")
    assert result.returncode != 0
    assert not target.exists()
    assert list(target.parent.glob("data.zip.part.*"))


def test_existing_file_is_preserved(tmp_path):
    target = setup(tmp_path)
    target.parent.mkdir(parents=True)
    target.write_bytes(b"existing-file-never-overwritten")
    result = run(tmp_path, "ok")
    assert result.returncode != 0
    assert target.read_bytes() == b"existing-file-never-overwritten"
    assert not list(target.parent.glob("data.zip.part.*"))
