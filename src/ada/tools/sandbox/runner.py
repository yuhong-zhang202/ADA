"""Minimal bounded Docker execution boundary for approved synthetic inputs."""
import os
import json
import re
import resource
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


ALPINE_IMAGE = "alpine@sha256:5291449c3df73caf6ed85e649dec1b9e818b39a5d8c871e97afc13e9cd5e8fa8"


@dataclass(frozen=True)
class SandboxResult:
    attempt_id: str
    output_dir: Path
    exit_code: int
    timed_out: bool
    stdout: str


class SandboxRunner:
    def __init__(self, root: Path, image: str = ALPINE_IMAGE, docker: str = "docker",
                 timeout_seconds: int = 5, environment: dict | None = None):
        if not re.fullmatch(r"[a-zA-Z0-9_.:/@-]+", image) or timeout_seconds < 1 or timeout_seconds > 30:
            raise ValueError("invalid_sandbox_config")
        self.root = Path(root).resolve()
        self.image, self.docker = image, docker
        self.timeout_seconds = timeout_seconds
        self.environment = environment or os.environ.copy()
        self.root.mkdir(parents=True, exist_ok=True)

    def run(self, approved_input: Path, shell_program: str) -> SandboxResult:
        source = Path(approved_input)
        try:
            descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                info = os.fstat(descriptor)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024:
                    raise ValueError("invalid_approved_input")
                approved_bytes = os.read(descriptor, 64 * 1024 + 1)
                if len(approved_bytes) > 64 * 1024:
                    raise ValueError("invalid_approved_input")
            finally:
                os.close(descriptor)
        except OSError:
            raise ValueError("invalid_approved_input") from None
        try:
            value = json.loads(approved_bytes)
        except (ValueError, OSError):
            raise ValueError("invalid_synthetic_input") from None
        if not isinstance(value, dict) or set(value) != {"synthetic_orders"} or not isinstance(value["synthetic_orders"], list):
            raise ValueError("synthetic_only")
        if not isinstance(shell_program, str) or len(shell_program) > 4096:
            raise ValueError("invalid_program")
        # A distinct, newly created attempt. Only the explicit synthetic file is copied in.
        attempt_id = uuid4().hex
        attempt = self.root / attempt_id
        output_dir = attempt / "output"
        output_dir.mkdir(parents=True, exist_ok=False)
        container = "ada-c2-" + attempt_id
        input_volume, output_volume = "ada-c2-in-" + attempt_id, "ada-c2-out-" + attempt_id
        for volume in (input_volume, output_volume):
            subprocess.run([self.docker, "volume", "create", volume], env=self.environment,
                           capture_output=True, check=True, timeout=5)
        trusted_seed = [self.docker, "run", "-i", "--rm", "--pull", "never", "--network", "none",
            "--cap-drop", "ALL", "--cap-add", "CHOWN", "--security-opt", "no-new-privileges", "--user", "0:0",
            "--mount", f"type=volume,src={input_volume},dst=/input",
            "--mount", f"type=volume,src={output_volume},dst=/output", self.image,
            "/bin/sh", "-c", "cat >/input/approved.json && chmod 0444 /input/approved.json && chown 65534:65534 /output"]
        try:
            subprocess.run(trusted_seed, input=approved_bytes, env=self.environment,
                           capture_output=True, check=True, timeout=5)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            for volume in (input_volume, output_volume):
                subprocess.run([self.docker, "volume", "rm", volume], env=self.environment,
                               capture_output=True, timeout=5)
            raise
        command = [self.docker, "run", "--rm", "--pull", "never", "--name", container,
            "--platform", "linux/arm64", "--network", "none", "--read-only",
            "--user", "65534:65534", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--pids-limit", "32",
            "--cpus", "0.25", "--memory", "64m", "--memory-swap", "64m",
            "--ulimit", "fsize=1048576:1048576",
            "--mount", f"type=volume,src={input_volume},dst=/input,readonly",
            "--mount", f"type=volume,src={output_volume},dst=/output",
            "--workdir", "/", "--entrypoint", "/bin/sh", self.image, "-c", shell_program]
        timed_out = False
        exit_code = 1
        log = attempt / "container.log"
        try:
            with log.open("wb") as stream:
                def cap_log():
                    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024, 64 * 1024))
                process = subprocess.run(command, env=self.environment, stdout=stream,
                    stderr=subprocess.STDOUT, timeout=self.timeout_seconds, preexec_fn=cap_log)
            exit_code = process.returncode
        except subprocess.TimeoutExpired:
            timed_out, exit_code = True, 124
            subprocess.run([self.docker, "rm", "-f", container], env=self.environment,
                           capture_output=True, text=True, timeout=5)
        finally:
            # A trusted helper exports only fixed, small regular files. No guest path or
            # symlink is used as a host destination. The generated process cannot sign acceptance.
            for name in ("result.json", "readback.json", "boundary.txt", "network_status",
                         "network_probe", "host_probe", "write_error"):
                helper = [self.docker, "run", "--rm", "--pull", "never", "--network", "none",
                    "--read-only", "--user", "65534:65534", "--cap-drop", "ALL",
                    "--security-opt", "no-new-privileges",
                    "--mount", f"type=volume,src={output_volume},dst=/output,readonly",
                    self.image, "/bin/sh", "-c",
                    f'test ! -L /output/{name} && test -f /output/{name} && '
                    f'test "$(wc -c </output/{name})" -le 4096 && cat /output/{name}']
                try:
                    exported = subprocess.run(helper, env=self.environment, capture_output=True,
                                              timeout=5)
                    if exported.returncode == 0 and len(exported.stdout) <= 4096:
                        (output_dir / name).write_bytes(exported.stdout)
                except subprocess.TimeoutExpired:
                    pass
            for volume in (input_volume, output_volume):
                subprocess.run([self.docker, "volume", "rm", volume], env=self.environment,
                               capture_output=True, timeout=5)
        return SandboxResult(attempt_id, output_dir, exit_code, timed_out,
                             log.read_text(errors="replace")[:2000])
