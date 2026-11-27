"""Bindings for the approved diagnostic qualification with planning-link correction."""
from pathlib import Path
import hashlib
import json

from ada.adapters.catalog import digest
from ada.state import source_edges_successor_bridge as predecessor
from ada.state.reference_successor_bridge import _historical

WINDOW = 'plan_link_successor'
RETIRED = 'priority-plan-link-retired-qualification'
FAILED_QUALIFICATION = '09a1badc398e4f19b1def6dda5a3f35f'
BASE = '05258c452176de8eb2026978218211e5a924d8ff'
ORIGINAL_ROOT = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/issue32-plus-controlled')
DIRECTORY = ORIGINAL_ROOT / '.local/gate-a-plan-link-window-20261127'
OLD_PATH = ORIGINAL_ROOT / '.local/gate-a-source-edges-window-20261115/launch-18/freeze.json'
OLD_FREEZE = 'a650e0a421b088eeff2e0e6b235bd1074f4d020594bb30f3fecac7126568f171'
CASE_SHA = '03fe0616ad92eb06b0a585e4b01712bfa55135172b1d329dbef887f460de9a86'
SOURCE = '2de6d53c611b0bc9cbd67ab5dc2d8e5607147e82949ebff93640b0aa380c6f3c'
CORPUS = '70c19443fb2a7d3c14634d7e93bb5f0cfb270fd0ad17235c1950bf47fa930631'
RUBRIC = '7ac6721746cd793aab802001ba96fae2d995182109e3f76d62b41dde35f0e217'
RUBRIC_PATH = ORIGINAL_ROOT / '.local/gate-a-plan-link-20261124/host-rubric-frozen.json'
LAUNCH_RECEIPT = 'docs/reports/gate_a_plan_link_launch_review.json'
POLICY = {
    'version': 'priority-plan-link-window-v1',
    'prior_plan_sha256': '8ebf19dcb68b9bfd7278b6852a58b07a93252512e97b070a77d4ee4ae908f769',
    'prior_ledger_fingerprint': '4f184746af98e41dfd48fe1808f39810444087e74783ce437aac34f0ea043944',
    'retired_qualification_run_id': FAILED_QUALIFICATION,
    'qualification_rubric_sha256': RUBRIC,
    'max_stage_requests': 471, 'max_stage_runs': 65,
    'max_stage_input_tokens': 8775138, 'max_stage_output_tokens': 1866017,
    'max_stage_cost_micros': 41000000, 'qualification_only': True,
}
BASELINE = {'runs': 63, 'requests': 425, 'input_tokens': 2275138,
            'output_tokens': 1300309, 'occupied_micros': 23340772}
AUTHORIZATION = {
    **POLICY, 'version': 'plan-link-qualification-approval-v1', 'approved_at_utc': '2026-11-27',
    'human_confirmation': '你可以先进行验证，然后就是告诉我结论',
    'scope': 'frozen qualification and independent assessment; return before a full run',
    'proposal_commit': BASE, 'proposal_path': 'docs/GATE_A_PLAN_LINK_WINDOW_PROPOSAL.md',
    'proposal_sha256': '2be197861affad29bda5efdd496a915bb4133e3732c17c370c1b2b55ca59ede9',
    'qualification_grants_path': str(DIRECTORY / 'paid-knowledge-grants.json'),
    'qualification_grants_sha256': '838e5d661d1ebf84fd3cab3433d176dd329f08d6154ec6df0555a4c7c806bcdb',
}
PINS = {
    **predecessor.PINS,
    FAILED_QUALIFICATION: {
        'unit': 'priority-qualification',
        'manifest_sha256': 'a48cf376f6eda674f091a56ca6b36149ed0e83ac6dc17d9e580798c461ce832e',
        'requests_sha256': '7ea4e9e40ba6e58c2675e4b558cef551330af0d216ca74b13d9fbcb889384ab5',
        'journal_tables': {
            'checkpoint': 'ef60f9a379a306ea4f790268907337a9eb03d0dafa0fa6ef0df66d66b14d2f38',
            'events': 'db691dcfd314290229ad83384f90065084a27e92c8cf59d20628844bff0aedc7',
        },
    },
}


def old_freeze():
    from ada.cli_gate_a_priority import read_bytes
    value = json.loads(read_bytes(OLD_PATH, 8388608))
    if digest(value) != OLD_FREEZE:
        raise ValueError('plan_link_predecessor_freeze_changed')
    return value


def verify_materials(record, *, definition=None):
    import sys
    layer = definition or sys.modules[__name__]
    from ada.cli_gate_a_priority import read_bytes, load_knowledge
    knowledge = record['knowledge']
    authorized = layer.AUTHORIZATION
    if (set(record) != {'case_path', 'source_version', 'knowledge'}
            or hashlib.sha256(read_bytes(record['case_path'])).hexdigest() != layer.CASE_SHA
            or record['source_version'] != layer.SOURCE or knowledge['corpus_sha256'] != layer.CORPUS
            or Path(knowledge['grants']).resolve() != Path(authorized['qualification_grants_path'])
            or knowledge['grants_sha256'] != authorized['qualification_grants_sha256']
            or knowledge['enterprise'] != 'gate-a-synthetic' or knowledge['as_of'] != '2026-10-20'
            or not knowledge.get('identity')
            or json.loads(read_bytes(knowledge['grants'])) != {'version': 'knowledge-grants-v1', 'documents': {
                name: {'local_roles': ['ada'], 'cloud_roles': ['ada']}
                for name in ('analysis-method', 'enterprise-rules')}}):
        raise ValueError('plan_link_qualification_materials_changed')
    load_knowledge(knowledge)


def verify_approval(root):
    from ada.cli_gate_a_priority import implementation, read_bytes
    if hashlib.sha256(read_bytes(Path(root) / AUTHORIZATION['proposal_path'])).hexdigest() != AUTHORIZATION['proposal_sha256']:
        raise ValueError('plan_link_proposal_changed')
    # Only host accounting, review and entry wiring may change after case creation.
    plumbing = {'src/ada/cli_gate_a_priority.py', 'src/ada/state/plan_link_window.py',
                'src/ada/state/plan_link_launch_review.py', 'src/ada/state/priority_delivery_budget.py',
                'src/ada/state/priority_delivery_runtime.py', 'src/ada/state/priority_admission.py'}
    current = {k: v for k, v in implementation(root).items() if k not in plumbing}
    frozen = json.loads(read_bytes(DIRECTORY / 'interface.json'))
    if digest(frozen) != INTERFACE or current != {k: v for k, v in frozen.items() if k not in plumbing}:
        raise ValueError('plan_link_business_implementation_changed')
    if hashlib.sha256(read_bytes(Path(root) / 'knowledge/analysis-method-v1.json')).hexdigest() != '1603bdff38f2a94f127b3fd8fc93f8027b30e4fff82f9e430538eb9b43376e25':
        raise ValueError('plan_link_method_changed')


INTERFACE = 'f61aed66204ebd4510a3e267280cfe13bd77e367fd930c1575b33eaa7e9d5003'


def validate_bridge_shape(value, pins=None):
    if pins is None:
        pins = PINS
    from ada.state.priority_delivery_budget import COMPATIBILITY, _hash
    hashes = {'current_workflow_freeze', 'code_sha256', 'prior_bridge_sha256'}
    if (not isinstance(value, dict) or set(value) != hashes | {'preserved_manifests', 'compatibility'}
            or any(not _hash(value[k]) for k in hashes)
            or value['preserved_manifests'] != {run: row['manifest_sha256'] for run, row in pins.items()}
            or not isinstance(value['compatibility'], list)
            or [row.get('unit') for row in value['compatibility']] != list(COMPATIBILITY)):
        raise ValueError('plan_link_bridge_invalid')
    return value


def bind(ledger, freeze, contexts):
    prior = predecessor.bind(ledger, old_freeze(), contexts)
    result = validate_bridge_shape({
        'current_workflow_freeze': digest(freeze), 'code_sha256': digest(freeze['code']),
        'preserved_manifests': _historical(ledger, contexts, PINS),
        'prior_bridge_sha256': digest(prior), 'compatibility': prior['compatibility'],
    })
    if WINDOW in ledger.plan and digest(ledger.plan[WINDOW]['bridge']) != digest(result):
        raise ValueError('plan_link_continuation_changed')
    ledger._plan_link_successor_freeze = freeze
    ledger._plan_link_successor_bridge = result
    ledger._plan_link_successor_contexts = contexts
    return result


def verify_bridge(ledger, bridge):
    if (digest(getattr(ledger, '_plan_link_successor_bridge', None)) != digest(bridge)
            or digest(getattr(ledger, '_plan_link_successor_freeze', None)) != bridge['current_workflow_freeze']
            or digest(ledger.plan['source_edges_successor']['bridge']) != bridge['prior_bridge_sha256']):
        raise ValueError('plan_link_host_binding_required')
    _historical(ledger, ledger._plan_link_successor_contexts, {FAILED_QUALIFICATION: PINS[FAILED_QUALIFICATION]})
