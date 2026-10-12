"""Offline command contract; PR #21 holds the prior real Docker boundary evidence."""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from ada.tools.sandbox.runner import SandboxRunner


def test_docker_cli_and_guest_receive_no_model_key_or_network(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs.get("env", {})))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    source = tmp_path / "synthetic.json"
    source.write_text(json.dumps({"synthetic_orders": [{"order_id": "SYN-1"}]}))
    runner = SandboxRunner(tmp_path / "attempts", environment={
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
            assert command[command.index("--network") + 1] == "none"
            assert "--env" not in command and "-e" not in command


def test_key_probe_rejects_symlinked_ada_socket_parent(monkeypatch):
    # The visible socket path may spell .colima/ada even when that directory
    # redirects to another daemon. Reject it before any Docker operation.
    with tempfile.TemporaryDirectory(prefix="ada-socket-", dir="/private/tmp") as home:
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
