"""Minimal bounded Docker execution boundary for approved synthetic inputs."""
import os
import json
import re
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
        # Docker CLI and its helpers never inherit model/provider credentials.
        # Only the local Docker connection and ordinary process basics are needed.
        allowed_environment = {"PATH", "HOME", "USER", "LANG", "TMPDIR", "DOCKER_HOST",
            "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH",
            "COLIMA_HOME"}
        self.environment = {key: value for key, value in
            (environment if environment is not None else os.environ).items()
            if key in allowed_environment}
        self.root.mkdir(parents=True, exist_ok=True)

    def run(self, approved_input: Path, shell_program: str) -> SandboxResult:
        return self._run(approved_input, shell_program, tabular=False)

    def run_tabular(self, approved_input: Path, shell_program: str) -> SandboxResult:
        """Versioned TSV envelope for approved alias/record projections.

        Host policy must approve input and transformation before this boundary.
        The inherited C2 JSON contract is unchanged.
        """
        return self._run(approved_input, shell_program, tabular=True)

    def _run(self, approved_input: Path, shell_program: str, *, tabular: bool) -> SandboxResult:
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
        if tabular:
            if not approved_bytes.startswith(b"ADA_TABULAR_V1\n"):
                raise ValueError("invalid_tabular_envelope")
            for line in approved_bytes.decode("ascii").splitlines()[1:]:
                cells = line.split("\t")
                if (len(cells) != 4 or cells[0] not in {"M", "D"} or
                        any(not re.fullmatch(r"[A-Za-z0-9_./:+=|-]+", c) for c in cells[1:])):
                    raise ValueError("invalid_tabular_row")
        else:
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
        holder = "ada-c2-holder-" + attempt_id
        created = []
        log = attempt / "container.log"
        timed_out, exit_code = False, 1
        try:
            subprocess.run([self.docker, "volume", "create", input_volume], env=self.environment,
                           capture_output=True, check=True, timeout=5)
            created.append(input_volume)
            subprocess.run([self.docker, "volume", "create", "--driver", "local",
                "--opt", "type=tmpfs", "--opt", "device=tmpfs",
                "--opt", "o=size=8m,uid=65534,gid=65534", output_volume],
                env=self.environment, capture_output=True, check=True, timeout=5)
            created.append(output_volume)
            # Trusted host-controlled seeding; the generated worker remains non-root.
            trusted_seed = [self.docker, "run", "-i", "--rm", "--pull", "never",
                "--network", "none", "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--user", "0:0",
                "--pids-limit", "8", "--cpus", "0.1", "--memory", "32m",
                "--mount", f"type=volume,src={input_volume},dst=/input", self.image,
                "/bin/sh", "-c", "cat >/input/approved.json && chmod 0444 /input/approved.json"]
            subprocess.run(trusted_seed, input=approved_bytes, env=self.environment,
                           capture_output=True, check=True, timeout=5)
            # Keep tmpfs mounted after the worker exits so a separate trusted helper
            # can inspect and export fixed files. The guest output is capped at 8 MiB.
            hold = [self.docker, "run", "-d", "--rm", "--pull", "never", "--name", holder,
                "--network", "none", "--read-only", "--user", "65534:65534",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", "8", "--cpus", "0.1", "--memory", "32m",
                "--mount", f"type=volume,src={output_volume},dst=/output",
                self.image, "/bin/sh", "-c", "sleep 60"]
            subprocess.run(hold, env=self.environment, capture_output=True, check=True, timeout=5)
            command = [self.docker, "run", "--rm", "--pull", "never", "--name", container,
                "--platform", "linux/arm64", "--network", "none", "--read-only",
                "--user", "65534:65534", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--pids-limit", "32",
                "--cpus", "0.25", "--memory", "64m", "--memory-swap", "64m",
                "--ulimit", "fsize=1048576:1048576",
                "--mount", f"type=volume,src={input_volume},dst=/input,readonly",
                "--mount", f"type=volume,src={output_volume},dst=/output",
                "--workdir", "/", "--entrypoint", "/bin/sh", self.image, "-c", shell_program]
            try:
                with log.open("wb") as stream:
                    # A fixed shell wrapper sets the CLI file limit before exec.
                    # Python preexec_fn is unsafe when this runner is called from a thread.
                    limited = ["/bin/sh", "-c", 'ulimit -f 128; exec "$@"',
                               "ada-docker-limit", *command]
                    process = subprocess.run(limited, env=self.environment, stdout=stream,
                        stderr=subprocess.STDOUT, timeout=self.timeout_seconds)
                exit_code = process.returncode
            except subprocess.TimeoutExpired:
                timed_out, exit_code = True, 124
        finally:
            # Also remove on a non-timeout Docker CLI failure (including log limit).
            cleanup_failed = False
            try:
                subprocess.run([self.docker, "rm", "-f", container], env=self.environment,
                               capture_output=True, timeout=5)
            except subprocess.TimeoutExpired:
                cleanup_failed = True
            if output_volume in created:
                # A trusted helper exports only fixed, small regular files. No guest
                # path or symlink is used as a host destination.
                export_names = (("mapping.tsv", "view.tsv", "boundary.txt") if tabular else
                    ("result.json", "readback.json", "boundary.txt", "network_status",
                     "network_probe", "host_probe", "write_error", "fs_size"))
                export_limit = 65536 if tabular else 4096
                for name in export_names:
                    helper = [self.docker, "run", "--rm", "--pull", "never", "--network", "none",
                        "--read-only", "--user", "65534:65534", "--cap-drop", "ALL",
                        "--security-opt", "no-new-privileges", "--pids-limit", "8",
                        "--cpus", "0.1", "--memory", "32m",
                        "--mount", f"type=volume,src={output_volume},dst=/output,readonly",
                        self.image, "/bin/sh", "-c",
                        f'test ! -L /output/{name} && test -f /output/{name} && '
                        f'test "$(wc -c </output/{name})" -le {export_limit} && cat /output/{name}']
                    try:
                        exported = subprocess.run(helper, env=self.environment, capture_output=True,
                                                  timeout=5)
                        if exported.returncode == 0 and len(exported.stdout) <= export_limit:
                            (output_dir / name).write_bytes(exported.stdout)
                    except subprocess.TimeoutExpired:
                        pass
            try:
                subprocess.run([self.docker, "rm", "-f", holder], env=self.environment,
                               capture_output=True, timeout=5)
            except subprocess.TimeoutExpired:
                cleanup_failed = True
            for volume in (output_volume, input_volume):
                try:
                    removed = subprocess.run([self.docker, "volume", "rm", volume],
                        env=self.environment, capture_output=True, timeout=5)
                    if volume in created and removed.returncode != 0:
                        cleanup_failed = True
                except subprocess.TimeoutExpired:
                    cleanup_failed = True
            if cleanup_failed:
                raise RuntimeError("sandbox_cleanup_failed")
        return SandboxResult(attempt_id, output_dir, exit_code, timed_out,
                             log.read_text(errors="replace")[:2000])
