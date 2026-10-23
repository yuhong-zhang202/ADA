"""Bounded real-Docker C3 key-filter probe using only synthetic sentinels.

Example: PYTHONPATH=src python scripts/c3_docker_key_probe.py \
  --docker-host unix:///path/to/.colima/ada/docker.sock --root .local/c3-docker-probe
The caller must use a fresh root and an ADA-owned Docker daemon.
"""
import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

from ada.tools.sandbox.runner import ALPINE_IMAGE, SandboxRunner


def validate_socket(host, scope):
    if not host.startswith("unix://"):
        raise SystemExit("ADA_DOCKER_SOCKET_REQUIRED")
    socket = Path(host.removeprefix("unix://"))
    if scope == "colima-ada":
        expected = Path.home() / ".colima" / "ada" / "docker.sock"
        allowed = {expected}
    elif scope == "managed-cloud":
        # /var/run is a standard symlink to /run in the managed Linux image.
        # Accept only these fixed local paths, never an arbitrary redirected socket.
        expected = Path("/run/docker.sock")
        allowed = {expected, Path("/var/run/docker.sock")}
    else:
        raise SystemExit("ADA_DOCKER_SOCKET_REQUIRED")
    if (socket not in allowed or not socket.is_socket()
            or socket.resolve(strict=True) != expected):
        raise SystemExit("ADA_DOCKER_SOCKET_REQUIRED")
    return "unix://" + str(expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--docker-host", required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--docker-scope", choices=("colima-ada", "managed-cloud"),
                        default="colima-ada", help="Explicitly select the task-owned daemon")
    parser.add_argument("--image", default=ALPINE_IMAGE, help="Already cached image for the selected platform")
    parser.add_argument("--platform", choices=("linux/arm64", "linux/amd64"), default="linux/arm64")
    args = parser.parse_args()
    docker_host = validate_socket(args.docker_host, args.docker_scope)
    docker = shutil.which("docker")
    if docker is None:
        raise SystemExit("DOCKER_CLI_MISSING")
    root = args.root.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    audit = root / "docker_cli_env_audit.txt"
    wrapper = root / "docker_checked.sh"
    wrapper.write_text(
        "#!/bin/sh\n"
        "if env | grep -Eq '^(DASHSCOPE_API_KEY|OPENAI_API_KEY)='; then\n"
        f"  printf 'PRESENT\\n' >> {shlex.quote(str(audit))}\n"
        "  exit 97\n"
        "fi\n"
        f"printf 'ABSENT\\n' >> {shlex.quote(str(audit))}\n"
        f"exec {shlex.quote(docker)} --host={shlex.quote(docker_host)} \"$@\"\n"
    )
    wrapper.chmod(0o700)
    approved = root / "synthetic_orders.json"
    approved.write_text('{"synthetic_orders":[{"order_id":"SYN-KEY-FILTER"}]}')
    approved.chmod(0o600)

    # Override any inherited real key before constructing the runner. Only
    # fake sentinels are involved; no credential bytes enter the container.
    environment = dict(os.environ)
    for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY",
                 "DOCKER_CERT_PATH"):
        environment.pop(name, None)
    environment["DASHSCOPE_API_KEY"] = "FAKE-C3-KEY-SENTINEL"
    environment["OPENAI_API_KEY"] = "FAKE-C3-OTHER-SENTINEL"
    environment["DOCKER_HOST"] = docker_host
    runner = SandboxRunner(root / "attempts", docker=str(wrapper),
                           timeout_seconds=15, environment=environment,
                           image=args.image, platform=args.platform)
    if ("DASHSCOPE_API_KEY" in runner.environment or
            "OPENAI_API_KEY" in runner.environment):
        raise SystemExit("HOST_KEY_FILTER_FAILED")

    program = (
        "set -eu; "
        "if env | grep -Eq '^(DASHSCOPE_API_KEY|OPENAI_API_KEY)='; then "
        "printf 'KEY_PRESENT\\n' >/output/boundary.txt; exit 7; fi; "
        "if [ -e /var/run/docker.sock ]; then "
        "printf 'DOCKER_SOCKET_PRESENT\\n' >/output/boundary.txt; exit 8; fi; "
        "printf 'KEY_AND_SOCKET_ABSENT\\n' >/output/boundary.txt; "
        "if [ \"$(tail -n +3 /proc/net/dev | sed 's/:.*//' | tr -d ' ')\" != lo ]; then "
        "printf 'NETWORK_PRESENT\\n' >/output/network_status; exit 9; fi; "
        "printf 'NETWORK_NONE\\n' >/output/network_status; "
        "cat /input/approved.json >/output/readback.json"
    )
    result = runner.run(approved, program)
    if result.exit_code != 0 or result.timed_out:
        raise SystemExit("DOCKER_WORKER_FAILED")
    if ((result.output_dir / "boundary.txt").read_text().strip() !=
            "KEY_AND_SOCKET_ABSENT" or
            (result.output_dir / "network_status").read_text().strip() != "NETWORK_NONE" or
            json.loads((result.output_dir / "readback.json").read_text()) !=
            json.loads(approved.read_text())):
        raise SystemExit("DOCKER_BOUNDARY_FAILED")
    audit_rows = audit.read_text().splitlines()
    if len(audit_rows) < 5 or set(audit_rows) != {"ABSENT"}:
        raise SystemExit("DOCKER_CLI_KEY_FILTER_FAILED")

    containers = subprocess.run([docker, "ps", "-a", "--format", "{{.Names}}"],
        env=runner.environment, capture_output=True, text=True, check=True, timeout=5)
    volumes = subprocess.run([docker, "volume", "ls", "--format", "{{.Name}}"],
        env=runner.environment, capture_output=True, text=True, check=True, timeout=5)
    if (any(name.startswith("ada-c2-") for name in containers.stdout.splitlines()) or
            any(name.startswith("ada-c2-") for name in volumes.stdout.splitlines())):
        raise SystemExit("DOCKER_CLEANUP_FAILED")
    summary = {
        "profile": "ada" if args.docker_scope == "colima-ada" else "managed-cloud",
        "docker_host": docker_host, "platform": runner.platform,
        "image": runner.image, "attempt_id": result.attempt_id,
        "cli_invocations_checked": len(audit_rows), "cli_key_absent": True,
        "container_key_absent": True, "container_docker_socket_absent": True,
        "container_network_none_observed": True, "exit_code": result.exit_code,
        "timed_out": result.timed_out, "remaining_ada_c2_containers": 0,
        "remaining_ada_c2_volumes": 0,
        "approved_sha256": hashlib.sha256(approved.read_bytes()).hexdigest(),
        "readback_sha256": hashlib.sha256((result.output_dir / "readback.json").read_bytes()).hexdigest(),
    }
    receipt = root / "summary.json"
    receipt.write_text(json.dumps(summary, sort_keys=True) + "\n")
    receipt.chmod(0o600)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
