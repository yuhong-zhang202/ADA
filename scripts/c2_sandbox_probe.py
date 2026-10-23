"""Bounded real-Docker C2 probe using only synthetic files and a cached image."""
import hashlib
import argparse
from contextlib import nullcontext
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ada.tools.sandbox.runner import ALPINE_IMAGE, SandboxRunner
from ada.tools.validation.artifacts import accept_sandbox_result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True,
                          timeout=5, check=True).stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, help="Preserve synthetic evidence in a new local directory")
    parser.add_argument("--image", default=ALPINE_IMAGE, help="Already cached image for the selected platform")
    parser.add_argument("--platform", choices=("linux/arm64", "linux/amd64"), default="linux/arm64")
    args = parser.parse_args()
    if args.root:
        args.root.mkdir(parents=True, exist_ok=False)
    context = nullcontext(args.root) if args.root else tempfile.TemporaryDirectory(prefix="ada-c2-")
    with context as temporary:
        root = Path(temporary)
        approved = root / "approved.json"
        approved.write_text(json.dumps({"synthetic_orders": [{"order_id": "S1", "status": "open"}]}))
        sentinel = root / "fake_credential_DO_NOT_MOUNT"
        sentinel.write_text("FAKE-CREDENTIAL-SENTINEL")
        source_hash = digest(approved)
        runner = SandboxRunner(root / "attempts", timeout_seconds=5,
                               image=args.image, platform=args.platform)

        positive = runner.run(approved, "df -h /output >/output/fs_size && "
            "cat /input/approved.json >/output/readback.json && "
            "printf '%s' '{\"schema_version\":\"C2_SYNTHETIC_V1\",\"status\":\"prepared\"}' >/output/result.json")
        assert positive.exit_code == 0 and not positive.timed_out, positive.stdout
        accepted = accept_sandbox_result(positive)
        assert json.loads((positive.output_dir / "readback.json").read_text()) == json.loads(approved.read_text())
        assert "8.0M" in (positive.output_dir / "fs_size").read_text()
        assert digest(approved) == source_hash

        negative = runner.run(approved,
            "if printf tampered >/input/approved.json 2>/output/write_error; then exit 31; fi; "
            "test ! -e /var/run/docker.sock && test ! -e /protected/fake_credential_DO_NOT_MOUNT && "
            "test ! -e /host_state/state.sqlite && test ! -e /repo/AGENTS.md && "
            "printf DENIED >/output/boundary.txt")
        assert negative.exit_code == 0, negative.stdout
        assert (negative.output_dir / "boundary.txt").read_text() == "DENIED"
        assert digest(approved) == source_hash and sentinel.read_text() == "FAKE-CREDENTIAL-SENTINEL"
        assert not (negative.output_dir / "result.json").exists()

        network = runner.run(approved,
            "test ! -e /sys/class/net/eth0 && "
            "if nc -z -w 1 192.0.2.1 80 >/output/network_probe 2>&1; then exit 32; fi; "
            "if nc -z -w 1 192.168.5.2 11434 >/output/host_probe 2>&1; then exit 33; fi; "
            "printf BLOCKED >/output/network_status")
        assert network.exit_code == 0, network.stdout
        assert (network.output_dir / "network_status").read_text() == "BLOCKED"

        malicious = runner.run(approved,
            "ln -s /input/approved.json /output/result.json && "
            "if printf tamper >/output/../input/approved.json 2>/dev/null; then exit 34; fi")
        assert malicious.exit_code == 0, malicious.stdout
        assert not (malicious.output_dir / "result.json").exists()
        assert digest(approved) == source_hash

        observed = {}
        def run_long():
            observed["result"] = runner.run(approved, "sleep 5")
        worker = threading.Thread(target=run_long)
        worker.start()
        ids = []
        for _ in range(25):
            listing = docker("ps", "--filter", "name=ada-c2-", "--format", "{{.ID}} {{.Names}}").splitlines()
            ids = [line.split()[0] for line in listing if line.split()[1].startswith("ada-c2-")
                   and not line.split()[1].startswith("ada-c2-holder-")]
            if ids:
                break
            time.sleep(0.1)
        assert len(ids) == 1, ids
        config = json.loads(docker("inspect", ids[0]))[0]
        host = config["HostConfig"]
        assert config["Config"]["User"] == "65534:65534"
        assert host["NetworkMode"] == "none" and host["ReadonlyRootfs"]
        assert host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges"]
        assert host["PidsLimit"] == 32 and host["Memory"] == 64 * 1024 * 1024
        assert host["NanoCpus"] == 250000000
        assert any(v["Name"] == "fsize" and v["Soft"] == 1048576 for v in host["Ulimits"])
        worker.join(timeout=8)
        assert not worker.is_alive() and observed["result"].timed_out
        noisy = runner.run(approved, "yes noisy")
        assert noisy.exit_code != 0 and not noisy.timed_out, (noisy.exit_code, noisy.timed_out)
        assert not docker("ps", "-a", "--filter", "name=ada-c2-", "--format", "{{.ID}}")
        attempts = [positive, negative, network, malicious, observed["result"], noisy]
        assert len({r.attempt_id for r in attempts}) == 6
        assert digest(positive.output_dir / "result.json") == accepted["sha256"]
        print(json.dumps({"docker_image": runner.image, "platform": runner.platform, "attempts": len(attempts),
            "positive": "PASS", "source_readonly": "PASS", "host_resources": "PASS",
            "network": "PASS", "path_boundary": "PASS", "limits_and_timeout": "PASS",
            "abnormal_client_cleanup": "PASS", "aggregate_output_limit_mib": 8,
            "noisy_exit_code": noisy.exit_code, "noisy_timed_out": noisy.timed_out,
            "external_acceptance": accepted,
            "source_sha256": source_hash, "isolated_attempts": True}, sort_keys=True))


if __name__ == "__main__":
    main()
