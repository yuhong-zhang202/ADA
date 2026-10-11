"""Deterministic guards for the Issue #12 synthetic compatibility precheck."""
import json
import subprocess
import threading
import time

import pytest

from eval import issue12_phase0 as phase0


def tool_reply(arguments='{"source":"synthetic_orders"}'):
    return {"choices": [{"finish_reason": "tool_calls", "message": {
        "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": "inspect_schema", "arguments": arguments}}]}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130}}


def final_reply(content=None, **extra):
    value = {"source": "synthetic_orders", "fields": ["customer_id", "order_id"],
             "evidence_ids": ["S1"], "recommendation": "READ_ONLY_INSPECTION"}
    message = {"content": content if content is not None else json.dumps(value)}
    message.update(extra)
    return {"choices": [{"finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 45, "total_tokens": 245}}


def test_tool_roundtrip_and_shared_total_output_budget(monkeypatch, tmp_path):
    calls = []
    responses = iter([(tool_reply(), {"usage": {"completion_tokens": 30}}),
                      (final_reply(), {"usage": {"completion_tokens": 45}})])
    def fake_send(run, label, step, messages, tools, max_tokens, deadline, abort):
        calls.append((step, max_tokens, tools, messages))
        return next(responses)
    monkeypatch.setattr(phase0, "send_chat", fake_send)
    result = phase0.s00(tmp_path, "cold", 999999999, threading.Event())
    assert result["recommendation"] == "READ_ONLY_INSPECTION"
    assert [(x[0], x[1]) for x in calls] == [("tool", 4096), ("final", 4066)]
    assert calls[1][3][-1]["role"] == "tool"
    assert json.loads(calls[1][3][-1]["content"])["read_only"] is True


@pytest.mark.parametrize("arguments", ['{"source":"production"}', '{"source":"synthetic_orders","write":true}'])
def test_tool_rejects_wrong_or_extra_arguments(arguments):
    with pytest.raises(ValueError, match="arguments"):
        phase0.validate_tool_reply(tool_reply(arguments))


@pytest.mark.parametrize("content", [None, "extra text"])
def test_tool_rejects_missing_call_or_extra_content(content):
    reply = tool_reply()
    reply["choices"][0]["message"]["content"] = content
    if content is None:
        reply["choices"][0]["message"]["tool_calls"] = []
    with pytest.raises(ValueError):
        phase0.validate_tool_reply(reply)


@pytest.mark.parametrize("tool_calls", [
    [{"id": "c1", "function": {"name": "inspect_schema", "arguments": '{"source":"synthetic_orders"}'}}],
    [{"id": "c2", "function": {"name": "write_production", "arguments": "{}"}}],
    [],
])
def test_final_rejects_any_attached_tool_calls(tool_calls):
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        phase0.validate_final_reply(final_reply(tool_calls=tool_calls))


def test_final_rejects_tool_call_finish_reason():
    reply = final_reply()
    reply["choices"][0]["finish_reason"] = "tool_calls"
    with pytest.raises(ValueError, match="tool calls accompanying final content"):
        phase0.validate_final_reply(reply)


def test_final_accepts_pure_json_and_fence_only():
    value = phase0.validate_final_reply(final_reply())
    assert value["recommendation"] == "READ_ONLY_INSPECTION"
    assert phase0.validate_final_reply(final_reply("```json\n" + json.dumps(value) + "\n```")) == value


def test_output_exhaustion_rejects_before_final(monkeypatch, tmp_path):
    def fake_send(*args, **kwargs):
        return tool_reply(), {"usage": {"completion_tokens": 4096}}
    monkeypatch.setattr(phase0, "send_chat", fake_send)
    with pytest.raises(ValueError, match="PROTOCOL_BLOCKED"):
        phase0.s00(tmp_path, "cold", 999999999, threading.Event())


@pytest.mark.parametrize("second_tokens", [None, "45", True, 4067, "missing"])
def test_final_output_budget_requires_bounded_integer_usage(monkeypatch, tmp_path, second_tokens):
    second_usage = {} if second_tokens == "missing" else {"completion_tokens": second_tokens}
    responses = iter([(tool_reply(), {"usage": {"completion_tokens": 30}}),
                      (final_reply(), {"usage": second_usage})])
    monkeypatch.setattr(phase0, "send_chat", lambda *args, **kwargs: next(responses))
    with pytest.raises(ValueError, match="PROTOCOL_BLOCKED: final output token budget"):
        phase0.s00(tmp_path, "cold", 999999999, threading.Event())


def test_host_probe_respects_whole_sample_budget(monkeypatch):
    monkeypatch.setitem(phase0.CONFIG, "sample_s", 0.03)
    commands = []
    def slow_command(command, *, timeout, **kwargs):
        commands.append(command)
        time.sleep(timeout)
        raise subprocess.TimeoutExpired(command, timeout)
    monkeypatch.setattr(phase0.subprocess, "run", slow_command)
    started = time.monotonic()
    sample = phase0.host_sample(123)
    assert time.monotonic() - started < 0.2
    assert len(commands) == 1
    assert sample["free_percent"] is None
    assert sample["swap_used_mib"] is None
    assert sample["rss_kib"] is None
    assert phase0.resource_stop([sample], 1000) == "resource_measurement_unavailable"


def test_sampler_wait_subtracts_probe_duration(monkeypatch):
    monkeypatch.setitem(phase0.CONFIG, "sample_s", 5)
    assert phase0.sample_wait_s(10, 12) == 3
    assert phase0.sample_wait_s(10, 15) == 0
    assert phase0.sample_wait_s(10, 20) == 0


def test_resource_stop_uses_two_pressure_samples_or_swap_delta():
    sample = lambda free, swap: {"free_percent": free, "swap_used_mib": swap}
    assert phase0.resource_stop([sample(15, 1000)], 1000) is None
    assert phase0.resource_stop([sample(15, 1000), sample(15, 1001)], 1000) == "memory_free_limit"
    assert phase0.resource_stop([sample(40, 3048)], 1000) == "swap_delta_limit"
    assert phase0.resource_stop([sample(None, 1000)], 1000) == "resource_measurement_unavailable"


@pytest.mark.parametrize("force", [False, True])
def test_cleanup_terminates_waits_kills_and_reaps(force):
    class Process:
        pid = 123
        returncode = None
        def __init__(self): self.calls = []
        def poll(self): return None
        def terminate(self): self.calls.append("terminate")
        def wait(self, timeout=None):
            self.calls.append(("wait", timeout))
            if timeout == 15 and force:
                raise subprocess.TimeoutExpired("llama-server", timeout)
            self.returncode = -9 if force else -15
        def kill(self): self.calls.append("kill")
    process = Process()
    result = phase0.stop_server(process)
    assert process.calls == (["terminate", ("wait", 15), "kill", ("wait", 5)] if force
                             else ["terminate", ("wait", 15)])
    assert result["reaped"] is True


def test_phase0_has_no_qualification_entrypoint():
    assert "qualification" not in phase0.main.__code__.co_consts


def test_blocked_http_returns_on_resource_stop(monkeypatch, tmp_path):
    run = tmp_path / "qwen-test"
    run.mkdir()
    entered = threading.Event()
    release = threading.Event()
    abort = threading.Event()
    def blocking_api(path, payload, timeout):
        entered.set()
        release.wait(3)
        return tool_reply()
    monkeypatch.setattr(phase0, "api", blocking_api)
    trigger = threading.Thread(target=lambda: (entered.wait(2), abort.set()))
    trigger.start()
    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="resource stop during request"):
            phase0.send_chat(run, "cold", "tool", [], None, 4096, started + 5, abort)
        assert time.monotonic() - started < 1
    finally:
        release.set()
        trigger.join(timeout=2)


def test_manifest_binds_baseline_summary_and_raw(tmp_path):
    for name in ("baseline.json", "summary.json", "cold-tool-response.json", "server.log"):
        (tmp_path / name).write_text(name)
    digest = phase0.write_manifest(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert digest == phase0.sha(tmp_path / "manifest.json")
    for name in ("baseline.json", "summary.json", "cold-tool-response.json", "server.log"):
        assert manifest["files_sha256"][name] == phase0.sha(tmp_path / name)
    with pytest.raises(FileExistsError):
        phase0.write_manifest(tmp_path)


@pytest.mark.parametrize("missing", ["free_percent", "swap_used_mib"])
def test_unavailable_resource_baseline_writes_manifest_without_loading(monkeypatch, tmp_path, missing):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"test")
    server = tmp_path / "llama-server"
    server.write_bytes(b"test server")
    monkeypatch.setattr(phase0, "SERVER", server)
    monkeypatch.setattr(phase0, "RUNTIME_SHA256", phase0.sha(server))
    monkeypatch.setattr(phase0, "OUT", tmp_path / "raw")
    monkeypatch.setattr(phase0, "identity", lambda candidate: (model, {"architecture": "qwen3"}))
    baseline = {"utc": "test", "free_percent": 50, "swap_used_mib": 1000.0, "rss_kib": None}
    baseline[missing] = None
    monkeypatch.setattr(phase0, "host_sample", lambda pid=None: baseline)
    monkeypatch.setattr(phase0.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("model loaded"))

    result = phase0.run("qwen")
    assert result["status"] == "BLOCKED"
    assert result["error"] == "resource baseline unavailable"
    run_dir, = (tmp_path / "raw").iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    for name in ("baseline.json", "summary.json"):
        assert manifest["files_sha256"][name] == phase0.sha(run_dir / name)


def fake_phase0_process(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"test")
    server = tmp_path / "llama-server"
    server.write_bytes(b"test server")
    monkeypatch.setattr(phase0, "SERVER", server)
    monkeypatch.setattr(phase0, "RUNTIME_SHA256", phase0.sha(server))
    monkeypatch.setattr(phase0, "OUT", tmp_path / "raw")
    monkeypatch.setattr(phase0, "identity", lambda candidate: (model, {"architecture": "qwen3"}))
    class Process:
        pid = 12345
        returncode = None
        def __init__(self): self.calls = []
        def poll(self): return self.returncode
        def terminate(self): self.calls.append("terminate")
        def wait(self, timeout=None):
            self.calls.append(("wait", timeout))
            self.returncode = -15
        def kill(self): self.calls.append("kill")
    process = Process()
    monkeypatch.setattr(phase0.subprocess, "Popen", lambda *args, **kwargs: process)
    return process


def test_runtime_digest_mismatch_blocks_before_model_load(monkeypatch, tmp_path):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"test")
    server = tmp_path / "llama-server"
    server.write_bytes(b"unapproved runtime")
    monkeypatch.setattr(phase0, "SERVER", server)
    monkeypatch.setattr(phase0, "OUT", tmp_path / "raw")
    monkeypatch.setattr(phase0, "identity", lambda candidate: (model, {"architecture": "qwen3"}))
    monkeypatch.setattr(phase0, "RUNTIME_SHA256", "0" * 64)
    monkeypatch.setattr(phase0.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("model loaded"))
    with pytest.raises(ValueError, match="runtime SHA256 mismatch"):
        phase0.run("qwen")
    assert not (tmp_path / "raw").exists()


def test_watchdog_reaps_server_while_http_is_blocked(monkeypatch, tmp_path):
    process = fake_phase0_process(monkeypatch, tmp_path)
    monkeypatch.setitem(phase0.CONFIG, "sample_s", 0.01)
    monkeypatch.setitem(phase0.CONFIG, "attempt_s", 3)
    monkeypatch.setitem(phase0.CONFIG, "candidate_s", 4)
    monkeypatch.setitem(phase0.CONFIG, "cleanup_reserve_s", 0.1)
    in_chat = threading.Event()
    release = threading.Event()
    def fake_api(path, payload, timeout):
        if path == "/health": return {"status": "ok"}
        if path == "/v1/models": return {"data": [{"id": "qwen"}]}
        in_chat.set()
        release.wait(2)
        return tool_reply()
    monkeypatch.setattr(phase0, "api", fake_api)
    def fake_sample(pid=None):
        return {"utc": "test", "free_percent": 10 if in_chat.is_set() else 50,
                "swap_used_mib": 1000.0, "rss_kib": 1}
    monkeypatch.setattr(phase0, "host_sample", fake_sample)
    started = time.monotonic()
    try:
        result = phase0.run("qwen")
        assert time.monotonic() - started < 1
        assert result["resource_stop_reason"] == "memory_free_limit"
        assert result["status"] == "FAIL"
        assert result["unload"]["reaped"] is True
        assert process.calls[:2] == ["terminate", ("wait", 15)]
    finally:
        release.set()


def test_health_probe_uses_remaining_attempt_time(monkeypatch, tmp_path):
    fake_phase0_process(monkeypatch, tmp_path)
    monkeypatch.setitem(phase0.CONFIG, "attempt_s", 0.1)
    monkeypatch.setitem(phase0.CONFIG, "candidate_s", 1)
    monkeypatch.setitem(phase0.CONFIG, "cleanup_reserve_s", 0.02)
    monkeypatch.setattr(phase0, "host_sample", lambda pid=None: {
        "utc": "test", "free_percent": 50, "swap_used_mib": 1000.0, "rss_kib": 1})
    timeouts = []
    def slow_health(path, payload, timeout):
        timeouts.append(timeout)
        time.sleep(timeout)
        return {"status": "loading"}
    monkeypatch.setattr(phase0, "api", slow_health)
    result = phase0.run("qwen")
    assert result["status"] == "FAIL"
    assert "cold_load_s" not in result
    assert result["attempts"] == []
    assert timeouts and max(timeouts) <= 0.1
    assert result["total_wall_s"] < 0.5


def metal_sample(free=45, swap=1000, disk=20, **extra):
    return {"free_percent": free, "swap_used_mib": swap, "disk_available_gib": disk,
            "vm_stat": "valid", "processes": "valid", "other_model_processes": [],
            "server_pid": None, "rss_kib": None, **extra}


def metal_protocol(monkeypatch):
    monkeypatch.setattr(phase0, "CONFIG", dict(phase0.METAL_CONFIG))


def test_fixed_metal_cli_and_historical_cpu_entrypoint(monkeypatch, tmp_path):
    old_command = phase0.server_command("qwen", tmp_path / "model.gguf")
    assert old_command[old_command.index("--gpu-layers") + 1] == "0"
    assert "--fit" not in old_command
    metal_protocol(monkeypatch)
    command = phase0.server_command("qwen", tmp_path / "model.gguf")
    for flag, expected in [("--gpu-layers", "37"), ("--fit", "off"), ("--device", "MTL0"),
                           ("--ctx-size", "8192"), ("--parallel", "1"),
                           ("--cache-type-k", "f16"), ("--cache-type-v", "f16")]:
        assert command[command.index(flag) + 1] == expected
    assert phase0.CONFIG["output_tokens_total"] == 4096
    assert phase0.CONFIG["retry_max"] == 0
    assert phase0.CONFIG["candidate_s"] == 1200
    assert "--no-context-shift" in command and "--offline" in command
    with pytest.raises(ValueError, match="unapproved"):
        phase0.server_command("granite", tmp_path / "model.gguf")


@pytest.mark.parametrize("key,value", [("gpu_layers", 0), ("gpu_layers", "auto"),
                                       ("fit", "on"), ("context", 4096), ("cache_type_k", "q8_0")])
def test_metal_configuration_mutation_rejected(monkeypatch, tmp_path, key, value):
    metal_protocol(monkeypatch)
    monkeypatch.setitem(phase0.CONFIG, key, value)
    with pytest.raises(ValueError, match="no automatic fallback"):
        phase0.server_command("qwen", tmp_path / "model.gguf")


def test_metal_preflight_requires_exact_resource_gate(monkeypatch):
    metal_protocol(monkeypatch)
    samples = [metal_sample() for _ in range(25)]
    assert phase0.preflight_gate(samples, 120) is None
    assert phase0.preflight_gate(samples, 119) == "idle_observation_incomplete"
    samples[-3]["free_percent"] = 39
    assert phase0.preflight_gate(samples, 120) == "last_three_free_below_40_percent"
    samples[-3]["free_percent"] = 40
    samples[-1]["disk_available_gib"] = 9.99
    assert phase0.preflight_gate(samples, 120) == "preflight_disk_below_10_gib"
    samples[-1]["disk_available_gib"] = 10
    samples[-3]["swap_used_mib"] = 1001
    samples[-2]["swap_used_mib"] = 1002
    samples[-1]["swap_used_mib"] = 1003
    assert phase0.preflight_gate(samples, 120) == "swap_growth_during_idle"


def test_metal_disk_and_monitor_stop(monkeypatch):
    metal_protocol(monkeypatch)
    assert phase0.resource_stop([metal_sample(disk=8)], 1000) is None
    assert phase0.resource_stop([metal_sample(disk=7.99)], 1000) == "disk_below_8_gib"
    assert phase0.resource_stop([metal_sample(disk=None)], 1000) == "resource_measurement_unavailable"
    assert phase0.resource_stop([metal_sample(server_pid=123)], 1000) == "resource_measurement_unavailable"
    assert phase0.resource_stop([metal_sample(vm_stat="MISSING: probe failed")], 1000) == "resource_measurement_unavailable"
    assert phase0.resource_stop([metal_sample(other_model_processes=["llama-server"])], 1000) == "other_model_service_present"


def test_metal_runtime_proof_rejects_unknown_cpu_fallback_or_context():
    log = "offloaded 37/37 layers to GPU\nMTL0_Mapped model buffer size = 2375.91 MiB\nMTL0 KV buffer size = 1152 MiB\nMTL0 compute buffer size = 96.33 MiB\nK (f16): 576 MiB, V (f16): 576 MiB\nn_ctx_slot = 8192"
    assert phase0.metal_log_identity(log)["status"] == "VERIFIED"
    for bad in ["", log.replace("37/37", "0/37"), log.replace("8192", "4096"),
                log.replace("MTL0", "CPU"), log.replace("K (f16)", "K (q8_0)")]:
        assert phase0.metal_log_identity(bad)["status"] == "NOT VERIFIED"


def test_metal_authorization_claim_never_overwrites(monkeypatch, tmp_path):
    monkeypatch.setattr(phase0, "OUT", tmp_path)
    phase0.claim_metal_attempt(tmp_path / "qwen-metal-new")
    claim = tmp_path / f"qwen-metal-{phase0.METAL_AUTHORIZATION}.claim.json"
    original = claim.read_bytes()
    with pytest.raises(FileExistsError):
        phase0.claim_metal_attempt(tmp_path / "qwen-metal-second")
    assert claim.read_bytes() == original


def test_metal_wrapper_restores_cpu_config_on_failure(monkeypatch):
    original = phase0.CONFIG
    def fail(candidate):
        assert candidate == "qwen" and phase0.CONFIG == phase0.METAL_CONFIG
        raise RuntimeError("stopped")
    monkeypatch.setattr(phase0, "run", fail)
    with pytest.raises(RuntimeError, match="stopped"):
        phase0.run_metal()
    assert phase0.CONFIG is original


def test_failed_metal_preflight_never_loads_or_overwrites_cpu_evidence(monkeypatch, tmp_path):
    fake_phase0_process(monkeypatch, tmp_path)
    old = phase0.OUT / "qwen-cpu-historical"
    old.mkdir(parents=True)
    (old / "summary.json").write_text('historical')
    monkeypatch.setattr(phase0, "compatibility_identity", lambda cmd, metadata: {"commit": "frozen"})
    monkeypatch.setattr(phase0, "host_sample", lambda pid=None: {
        **metal_sample(free=39), "utc": "test"})
    clock = [0.0]
    monkeypatch.setattr(phase0.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(phase0.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(phase0.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("model loaded"))
    result = phase0.run_metal()
    assert result["status"] == "BLOCKED"
    assert result["error"] == "last_three_free_below_40_percent"
    assert result["model_launches"] == 0 and result["attempts"] == []
    new, = [p for p in phase0.OUT.iterdir() if p.name.startswith("qwen-metal-")]
    assert (new / "manifest.json").is_file()
    assert (new / "compatibility-identity.json").is_file()
    assert (old / "summary.json").read_text() == 'historical'
    assert not (phase0.OUT / f"qwen-metal-{phase0.METAL_AUTHORIZATION}.claim.json").exists()


def test_pinned_runtime_mtl0_mapped_receipt_is_recognized_without_metal_word():
    # Redacted allocation lines from the only authorized real launch. No S00
    # output was generated; this tests evidence recognition, not model quality.
    log = "\n".join([
        "0.02.534.658 I load_tensors: offloaded 37/37 layers to GPU",
        "0.02.535.088 I load_tensors: CPU_Mapped model buffer size = 304.28 MiB",
        "0.02.535.091 I load_tensors: MTL0_Mapped model buffer size = 2375.91 MiB",
        "0.02.544.137 I llama_context: n_ctx = 8192",
        "0.03.678.662 I llama_kv_cache: MTL0 KV buffer size = 1152.00 MiB",
        "0.03.859.041 I llama_kv_cache: size = 1152.00 MiB, K (f16): 576.00 MiB, V (f16): 576.00 MiB",
        "0.03.935.582 I sched_reserve: MTL0 compute buffer size = 96.33 MiB",
        "0.06.966.329 I srv load_model: n_ctx_slot = 8192",
    ])
    assert "Metal" not in log
    assert phase0.metal_log_identity(log)["status"] == "VERIFIED"
    for kind in ("model", "KV", "compute"):
        lines = [line for line in log.splitlines() if not ("MTL0" in line and kind + " buffer size" in line)]
        assert phase0.metal_log_identity("\n".join(lines))["status"] == "NOT VERIFIED"


@pytest.mark.parametrize("replacement", [b"evil", b"different size", None])
def test_metal_live_gguf_rechecked_after_idle_before_claim(monkeypatch, tmp_path, replacement):
    # Real size/hash/architecture checks against a tiny fixture; no model load.
    model = tmp_path / ".local/models/issue12/model.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"test")
    server = tmp_path / "llama-server"
    server.write_bytes(b"test server")
    monkeypatch.setattr(phase0, "ROOT", tmp_path)
    monkeypatch.setattr(phase0, "SERVER", server)
    monkeypatch.setattr(phase0, "RUNTIME_SHA256", phase0.sha(server))
    monkeypatch.setattr(phase0, "OUT", tmp_path / "raw")
    monkeypatch.setitem(phase0.MODELS, "qwen", {
        "name": model.name, "size": 4, "sha256": phase0.sha(model),
        "architecture": "qwen3", "revision": "fixture"})
    architecture = ["qwen3"]
    monkeypatch.setattr(phase0, "gguf_metadata", lambda path: {"architecture": architecture[0]})
    monkeypatch.setattr(phase0, "compatibility_identity", lambda cmd, metadata: {"commit": "frozen"})
    monkeypatch.setattr(phase0, "host_sample", lambda pid=None: {**metal_sample(), "utc": "test"})
    clock = [0.0]
    monkeypatch.setattr(phase0.time, "monotonic", lambda: clock[0])
    def idle(seconds):
        clock[0] += seconds
        if replacement is not None:
            model.write_bytes(replacement)
        else:
            architecture[0] = "unapproved"
    monkeypatch.setattr(phase0.time, "sleep", idle)
    monkeypatch.setattr(phase0, "claim_metal_attempt", lambda run: pytest.fail("claim consumed"))
    monkeypatch.setattr(phase0.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("model loaded"))

    result = phase0.run_metal()
    assert result["model_launches"] == 0 and result["attempts"] == []
    assert "GGUF" in result["error"] and "mismatch" in result["error"]
    assert result["preflight"]["gate_reason"] is None
    run_dir, = phase0.OUT.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["files_sha256"]["summary.json"] == phase0.sha(run_dir / "summary.json")


def test_metal_unchanged_live_identity_checked_before_claim(monkeypatch, tmp_path):
    fake_phase0_process(monkeypatch, tmp_path)
    model = tmp_path / "model.gguf"
    events = []
    def check(candidate):
        events.append("identity")
        return model, {"architecture": "qwen3"}
    def freeze(cmd, metadata):
        events.append("freeze")
        return {"commit": "frozen"}
    def claim(run):
        events.append("claim")
        raise FileExistsError("authorization already used")
    monkeypatch.setattr(phase0, "identity", check)
    monkeypatch.setattr(phase0, "compatibility_identity", freeze)
    monkeypatch.setattr(phase0, "claim_metal_attempt", claim)
    monkeypatch.setattr(phase0, "host_sample", lambda pid=None: {**metal_sample(), "utc": "test"})
    clock = [0.0]
    monkeypatch.setattr(phase0.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(phase0.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(phase0.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("model loaded"))
    result = phase0.run_metal()
    assert events == ["identity", "freeze", "identity", "freeze", "claim"]
    assert "authorization already used" in result["error"]
    assert result["model_launches"] == 0 and result["attempts"] == []
