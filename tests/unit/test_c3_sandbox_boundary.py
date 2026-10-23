"""Offline command contract; PR #21 holds the prior real Docker boundary evidence."""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from ada.tools.sandbox.runner import SandboxRunner


@pytest.mark.parametrize("platform", ["linux/arm64", "linux/amd64"])
def test_docker_cli_and_guest_receive_no_model_key_or_network(tmp_path, monkeypatch, platform):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs.get("env", {})))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    source = tmp_path / "synthetic.json"
    source.write_text(json.dumps({"synthetic_orders": [{"order_id": "SYN-1"}]}))
    runner = SandboxRunner(tmp_path / "attempts", platform=platform, environment={
        "PATH": "/usr/bin", "DOCKER_HOST": "unix:///fake/docker.sock",
        "DASHSCOPE_API_KEY": "FAKE-SENTINEL-NOT-A-REAL-KEY",
        "OPENAI_API_KEY": "ANOTHER-FAKE-SENTINEL"})
    runner.run(source, "printf synthetic > /output/boundary.txt")
    assert calls
    for command, environment in calls:
        assert "DASHSCOPE_API_KEY" not in environment
        assert "OPENAI_API_KEY" not in environment
        assert "FAKE-SENTINEL" not in " ".join(command)
        if "run" in command:
            assert command[command.index("--platform") + 1] == platform
            assert command[command.index("--pull") + 1] == "never"
            assert command[command.index("--network") + 1] == "none"
            assert "--env" not in command and "-e" not in command


@pytest.mark.parametrize("platform", ["windows/amd64", "linux/386", "linux/amd64 --privileged", ""])
def test_unsupported_platform_rejected_before_creating_attempt(tmp_path, platform):
    root = tmp_path / "attempts"
    with pytest.raises(ValueError, match="invalid_sandbox_config"):
        SandboxRunner(root, platform=platform)
    assert not root.exists()


@pytest.mark.parametrize("host,scope,resolved,allowed", [
    ("unix:///var/run/docker.sock", "managed-cloud", "/run/docker.sock", True),
    ("unix:///run/docker.sock", "managed-cloud", "/run/docker.sock", True),
    ("unix:///var/run/docker.sock", "colima-ada", "/run/docker.sock", False),
    ("unix:///var/run/docker.sock", "managed-cloud", "/other/docker.sock", False),
    ("unix:///other/docker.sock", "managed-cloud", "/other/docker.sock", False),
    ("tcp://127.0.0.1:2375", "managed-cloud", "/run/docker.sock", False),
])
def test_key_probe_requires_explicit_local_daemon_scope(monkeypatch, host, scope, resolved, allowed):
    from scripts.c3_docker_key_probe import validate_socket

    monkeypatch.setattr(Path, "is_socket", lambda self: True)
    monkeypatch.setattr(Path, "resolve", lambda self, **kwargs: Path(resolved))
    if allowed:
        assert validate_socket(host, scope) == "unix:///run/docker.sock"
    else:
        with pytest.raises(SystemExit, match="ADA_DOCKER_SOCKET_REQUIRED"):
            validate_socket(host, scope)


def test_key_probe_rejects_missing_managed_socket(monkeypatch):
    from scripts.c3_docker_key_probe import validate_socket

    monkeypatch.setattr(Path, "is_socket", lambda self: False)
    with pytest.raises(SystemExit, match="ADA_DOCKER_SOCKET_REQUIRED"):
        validate_socket("unix:///run/docker.sock", "managed-cloud")


def test_key_probe_rejects_symlinked_ada_socket_parent(monkeypatch):
    # The visible socket path may spell .colima/ada even when that directory
    # redirects to another daemon. Reject it before any Docker operation.
    with tempfile.TemporaryDirectory(prefix="ada-socket-") as home:
        base = Path(home)
        other = base / "other"
        other.mkdir()
        (base / ".colima").mkdir()
        (base / ".colima" / "ada").symlink_to(other, target_is_directory=True)
        (other / "docker.sock").touch()
        root = base / "probe_out"
        project = Path(__file__).resolve().parents[2]
        spec = importlib.util.spec_from_file_location(
            "c3_docker_key_probe", project / "scripts" / "c3_docker_key_probe.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: base))
        monkeypatch.setattr(Path, "is_socket", lambda self: True)
        monkeypatch.setattr(sys, "argv", ["probe", "--docker-host",
            f"unix://{base}/.colima/ada/docker.sock", "--root", str(root)])
        with pytest.raises(SystemExit, match="ADA_DOCKER_SOCKET_REQUIRED"):
            module.main()
        assert not root.exists()
