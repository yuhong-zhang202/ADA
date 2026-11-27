"""One fresh two-clause qualification after the host-owned draft change."""
from pathlib import Path
from hashlib import sha256
import json
import sys

from ada.adapters.catalog import digest
from ada.adapters.incremental_drafts import VERSION as REPRESENTATION
from ada.state import plan_link_window as prior
from ada.state.reference_successor_bridge import _historical

BASE = '870b813f1ed9a52ebaeb4e7167f5d85ff38311b4'
WINDOW = 'incremental_successor'
AUTH_KEY = 'incremental_authorization'
RETIRED = 'priority-incremental-retired-qualification'
FAILED_QUALIFICATION = '7477639597f140c985954be9095d2d5a'
DIRECTORY = prior.ORIGINAL_ROOT / '.local/gate-a-incremental-20261127'
OLD_PATH = prior.DIRECTORY / 'launch/freeze.json'
OLD_FREEZE = 'c711fe029981e8ab888d56cbd4f860ca1f6e2349802c91705e15de47570c4bab'
CASE_SHA = '0be4187db24766a5d6bcc760e87a70a07378761f86409dd7ec51ba132f538db6'
SOURCE = '35133d851a63e2e6ae9577015fd68f2c86af03987b49b857cbc9f67b82718fc1'
CORPUS = '7b25b07c3140c5fc29a7fba593aa9f6b7533fac8734968d24c0feccdc5db4b7f'
RUBRIC = '44f97842509748ef0c3b5c6805d3680946bbb48c3ece7ecf683c48aa09eb4c05'
RUBRIC_PATH = DIRECTORY / 'host-rubric-frozen.json'
LAUNCH_RECEIPT = 'docs/reports/gate_a_incremental_launch_review.json'
EVIDENCE = 'docs/reports/gate_a_incremental_launch_evidence.json'
CORRECTION_CAP = 195000
PROTECTED_FULL_MICROS = 15236976
BASELINE = dict(runs=64, requests=428, input_tokens=2290670, output_tokens=1314138, occupied_micros=23482468)
POLICY = {
    'version': 'priority-incremental-window-v1',
    'prior_plan_sha256': '80c9a996fcc7dd888a7e15e037e45e7681f834cf9964b6dd73b597940129ea48',
    'prior_ledger_fingerprint': 'b3841e5e6361d4ebea7c3b5102954c266305b264420998fae1bcff076b65d091',
    'retired_qualification_run_id': FAILED_QUALIFICATION, 'qualification_rubric_sha256': RUBRIC,
    'max_stage_requests': 435, 'max_stage_runs': 65, 'max_stage_input_tokens': 3085670,
    'max_stage_output_tokens': 1400224, 'max_stage_cost_micros': 25761156, 'qualification_only': True,
}
AUTHORIZATION = {
    **POLICY, 'version': 'incremental-qualification-approval-v1', 'approved_at_utc': '2026-11-27',
    'human_confirmation': '我的意思是接受你的建议，然后用新案例复验',
    'scope': 'one independent qualification, same model and independent assessment if a candidate freezes',
    'proposal_path': 'docs/GATE_A_INCREMENTAL_QUALIFICATION.md', 'proposal_sha256': '1f0eea9d2a6c9556a90ba18bd38a6b10aaa59b1e9c9f13fd1b2c3ec8f21ffcb3',
    'qualification_grants_path': str(DIRECTORY / 'paid-knowledge-grants.json'),
    'qualification_grants_sha256': 'e7c2b4387ab500e28b057cbcecf3071908d38b5d5e2ffe1ee3bb98eaa77e94a5',
}
PINS = {**prior.PINS, FAILED_QUALIFICATION: {
    'unit': 'priority-qualification',
    'manifest_sha256': '518fc8afa2499caf356b024c74339c9b0cc4b61a3246afe0e74896dfa09b53c7',
    'requests_sha256': 'd0e48a86a5a3efe2ec363591f3c7f2024f8fc8ee0b04ca909d3a39610d8ddd11',
    'journal_tables': {'checkpoint': '78ee51cc533da71d399e718a03c51bfdd3ee817c95edbff5ce05048bad4eefff',
                       'events': '00693151e589e704ffeb7447b6b12545ef3cfd939577899e61f839dd978383bd'},
}}


def latest(record):
    return sys.modules[__name__] if WINDOW in record else prior


def old_freeze():
    from ada.cli_gate_a_priority import read_bytes
    value = json.loads(read_bytes(OLD_PATH, 8388608))
    if digest(value) != OLD_FREEZE:
        raise ValueError('incremental_predecessor_freeze_changed')
    return value


def verify_materials(record):
    prior.verify_materials(record, definition=sys.modules[__name__])


def verify_approval(root):
    from ada.cli_gate_a_priority import read_bytes
    if sha256(read_bytes(Path(root) / AUTHORIZATION['proposal_path'])).hexdigest() != AUTHORIZATION['proposal_sha256']:
        raise ValueError('incremental_qualification_proposal_changed')
    if sha256(read_bytes(Path(root) / 'knowledge/analysis-method-v1.json')).hexdigest() != '1603bdff38f2a94f127b3fd8fc93f8027b30e4fff82f9e430538eb9b43376e25':
        raise ValueError('incremental_qualification_method_changed')


def validate_bridge_shape(value):
    return prior.validate_bridge_shape(value, PINS)


def bind(ledger, freeze, contexts):
    previous = prior.bind(ledger, old_freeze(), contexts)
    result = validate_bridge_shape({
        'current_workflow_freeze': digest(freeze), 'code_sha256': digest(freeze['code']),
        'preserved_manifests': _historical(ledger, contexts, PINS),
        'prior_bridge_sha256': digest(previous), 'compatibility': previous['compatibility'],
    })
    if WINDOW in ledger.plan and digest(ledger.plan[WINDOW]['bridge']) != digest(result):
        raise ValueError('incremental_qualification_continuation_changed')
    ledger._incremental_successor_freeze = freeze
    ledger._incremental_successor_contexts = contexts
    ledger._incremental_successor_bridge = result
    return result


def verify_bridge(ledger, bridge):
    if (getattr(ledger, '_incremental_successor_bridge', None) != bridge
            or digest(getattr(ledger, '_incremental_successor_freeze', None)) != bridge['current_workflow_freeze']
            or digest(ledger.plan[prior.WINDOW]['bridge']) != bridge['prior_bridge_sha256']):
        raise ValueError('incremental_qualification_binding_required')
    _historical(ledger, ledger._incremental_successor_contexts, {FAILED_QUALIFICATION: PINS[FAILED_QUALIFICATION]})
