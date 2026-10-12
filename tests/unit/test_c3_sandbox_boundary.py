"""Offline command contract; PR #21 holds the prior real Docker boundary evidence."""
import json
import subprocess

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
