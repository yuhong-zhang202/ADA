"""One bounded priority route; preparation is offline and never opens a writer.

Paid authority is a reviewed host constant in priority_delivery_runtime, never a
CLI flag, a frozen file, a review report, or a model proposal. Review packets and
stage exports are host-only outputs and never enter the business model context.
"""
import argparse
import copy
import re
import hashlib
import json
import os
import pwd
from pathlib import Path
import sqlite3
import subprocess
from contextlib import contextmanager

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import CloudConfig, HTTPSJSONTransport
from ada.adapters.knowledge import KnowledgeCatalog
from ada.adapters.readiness_model import ReadinessModel, StageAccountedModel
from ada.agent.readiness import run
from ada.state import gate_a_delivery as delivery
from ada.state import plan_link_window as plan_link
from ada.state import incremental_window as incremental
from ada.state import priority_admission as admission
from ada.state import priority_delivery_budget as policy
from ada.state import priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadinessStore, ReadOnlyReadinessStore
from ada.state.stage import StageLedger
from ada.tools.readiness import ReadinessTools

VERSION = 'priority-entry-v1'
# Host decision about offline capability, not actual requirement coverage or
# business acceptance. The supporting review covers the pre-change code only;
# this decision remains subject to the normal dedicated review/release process.
# Source code itself is already bound by implementation(root), not duplicated here.
COVERAGE_ADMISSION = {
    'version': 'priority-offline-coverage-admission-v1',
    'decision': 'OFFLINE_CAPABILITY_SUPPORTED',
    'scope': 'existing_checks_and_evidence_bound_mixed_outcome_workflow',
    'supporting_review_commit': '34e9f6fe91793b584bc970c6e5b025b4c3e743d2',
    'main_identity_repair_required': True,
    'validation_missing_is_data_blocker': False,
    'actual_requirement_coverage_accepted': False,
    'business_result_accepted': False,
    'paid_authority': False,
    'runtime_reviews_required': ['complete_requirements', 'observed_recovery_basis_and_noninterference',
                                 'all_selected_repair_conditions', 'external_actual_artifact_acceptance'],
    'evidence_sha256': {
        'PRODUCT_SCOPE.md': '5444146bc1a4fc894aaa354486819d3292ef01d3ca6908248ce0e913ba1b4684',
        'docs/GATE_A_PRIORITY_DELIVERY_PLAN.md': '6fad45d1b261972e9da289478d6f837b58aaab66803a91153c45207bdc200e6a',
        'docs/reports/gate_a_acceptance_capability_audit.md': 'e2926da83173fe72018a7ef6f3d9b194bd9b795b3b9b2e52129403390f60d6ac',
        'docs/reports/gate_a_acceptance_capability_audit.json': 'd21b943e8ea998e0b4395cd6cb4de96ca0aa85a6e88c4edfc40fdddc6216e263',
        'docs/reports/gate_a_priority_entry_tests.json': 'b4ae9267d59509fa4e4d8255d4a633fa0ed0ceec10840aa51617c025faa4dda9',
        'docs/reports/gate_a_priority_dedicated_review_34e9f6f.json': 'cf9c784e665ed6d607b58cbc7274e5320c0c77118a4645b295ba4d54f9da61b4',
    },
}


def read_bytes(path, limit=1048576):
    path = Path(path)
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('priority_unsafe_input')
    return path.read_bytes()


def coverage_admission(root):
    """Verify pinned host evidence; never interpret a supplied JSON decision."""
    for relative, expected in COVERAGE_ADMISSION['evidence_sha256'].items():
        if hashlib.sha256(read_bytes(Path(root) / relative)).hexdigest() != expected:
            raise ValueError('priority_coverage_evidence_changed')
    return copy.deepcopy(COVERAGE_ADMISSION)


def write_new(path, value, *, compact=False):
    path = Path(path)
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('priority_unsafe_output')
    with path.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=None if compact else 2,
                  separators=(',', ':') if compact else None)
        stream.write('\n')


class ReadOnlyLedger(StageLedger):
    """Use the original ledger's exact accounting without its initializing ctor."""
    usage = StageLedger.usage
    request = StageLedger.request
    validate_model = StageLedger.validate_model
    _check_plan = StageLedger._check_plan

    def __init__(self, directory):
        self.directory = Path(directory)
        path = self.directory / 'gate-a-issue30.sqlite'
        if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
            raise ValueError('priority_original_ledger_required')
        self.db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
        self.db.execute('PRAGMA query_only=ON')
        self.plan = json.loads(self.db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0])

    def close(self):
        self.db.close()


class Source:
    """Literal public business reference plus original read-only data interface."""
    def __init__(self, environment, case_path=None):
        from ada.cli_gate_a import check_approved_environment
        self.original = CatalogSource(environment)
        check_approved_environment(self.original)
        self.manifest = copy.deepcopy(self.original.manifest)
        self.specification = copy.deepcopy(self.original.specification)
        self.rules = copy.deepcopy(self.original.rules)
        self.conditions = copy.deepcopy(self.original.conditions)
        self.case_path = Path(case_path) if case_path else None
        self.case = None
        if self.case_path:
            self.case = json.loads(read_bytes(self.case_path, 65536))
            value = self.case
            if (set(value) != {'version', 'classification', 'case_id', 'base_source_version', 'clauses', 'rules'}
                    or value['classification'] != 'synthetic_business_input'
                    or not isinstance(value['case_id'], str) or not value['case_id']
                    or value['base_source_version'] != self.original.version
                    or not isinstance(value['clauses'], list)
                    or [c.get('id') for c in value['clauses']] != ['S1', 'S2']
                    or any(set(c) != {'id', 'text'} or not isinstance(c['text'], str) or not c['text'] for c in value['clauses'])
                    or not isinstance(value['rules'], dict)
                    or value['rules'].get('classification') != 'synthetic_business_rule'):
                raise ValueError('priority_qualification_input_contract')
            self.specification['clauses'] = copy.deepcopy(value['clauses'])
            self.rules = copy.deepcopy(value['rules'])
            self.specification['ada_scope'] = 'Derive the complete S1 and S2 data requirements; stop before record investigation.'
        self.specification['confirmed_business_reference'] = copy.deepcopy(self.rules)
        self.specification['business_reference_provenance'] = {
            'source': 'case:rules' if self.case else 'environment:rules.json',
            'source_sha256': digest(self.rules), 'enterprise': 'gate-a-synthetic'}
        self._material = self.material()
        self.version = digest(self._material)

    def material(self):
        return {'base_source_version': self.original.version, 'case': self.case,
                'specification': self.specification, 'rules': self.rules, 'conditions': self.conditions}

    def check_unchanged(self):
        self.original.check_unchanged()
        if digest(self.material()) != self.version:
            raise ValueError('priority_source_changed')
        if self.case_path and json.loads(read_bytes(self.case_path, 65536)) != self.case:
            raise ValueError('priority_qualification_input_changed')

    def __getattr__(self, name):
        value = getattr(self.original, name)
        if not callable(value):
            return value
        def checked(*args, **kwargs):
            self.check_unchanged()
            if self.case_path:
                raise ValueError('priority_qualification_record_investigation_forbidden')
            result = value(*args, **kwargs)
            if isinstance(result, dict) and 'source_version' in result:
                result = dict(result, source_version=self.version)
            return result
        return checked


def implementation(root):
    root = Path(root)
    paths = sorted((root / 'src/ada').rglob('*.py'))
    paths += sorted((root / 'testbed/manufacturing').rglob('*.py'))
    paths += [root / p for p in ('pyproject.toml', 'uv.lock', 'scripts/priority_interface_preflight.py')]
    return {str(p.relative_to(root)): hashlib.sha256(read_bytes(p)).hexdigest() for p in paths}


def interface_module():
    from scripts import priority_interface_preflight
    return priority_interface_preflight


def knowledge_inputs(corpus, grants, enterprise, source):
    result = {'corpus': str(Path(corpus).resolve()), 'grants': str(Path(grants).resolve()),
              'enterprise': enterprise, 'as_of': source.manifest['as_of'][:10]}
    for field in ('corpus', 'grants'):
        result[field + '_sha256'] = hashlib.sha256(read_bytes(result[field])).hexdigest()
    catalog = load_knowledge(result)
    result['identity'] = catalog.identity
    return result


def load_knowledge(record):
    for field in ('corpus', 'grants'):
        if hashlib.sha256(read_bytes(record[field])).hexdigest() != record[field + '_sha256']:
            raise ValueError('priority_knowledge_changed')
    catalog = KnowledgeCatalog(record['corpus'], record['grants'], role='ada', enterprise=record['enterprise'],
                               as_of=record['as_of'], search_mode='lexical-v3')
    if 'identity' in record and record['identity'] != catalog.identity:
        raise ValueError('priority_knowledge_changed')
    catalog.read_document('analysis-method', digest(catalog.documents['analysis-method']), audience='cloud')
    return catalog


def interface_material(case):
    return {'source_version': case.source.version, 'specification': case.source.specification,
            'rules': case.source.rules, 'conditions': case.source.conditions,
            'envelope': case.envelope, 'manifest': case.manifest}


def prepare(root, stage, output, *, environment, corpus, grants, enterprise,
            qualification_case=None, qualification_corpus=None, qualification_grants=None):
    coverage = coverage_admission(root)
    source = Source(environment)
    module = interface_module()
    if tuple(module.UNITS) != policy.COMPATIBILITY:
        raise ValueError('priority_interface_order_changed')
    interfaces = {unit: digest(interface_material(module.build(unit))) for unit in policy.COMPATIBILITY}
    qualification = None
    if any((qualification_case, qualification_corpus, qualification_grants)):
        if not all((qualification_case, qualification_corpus, qualification_grants)):
            raise ValueError('priority_qualification_materials_incomplete')
        candidate = Source(environment, qualification_case)
        qualification = {'case_path': str(Path(qualification_case).resolve()), 'source_version': candidate.version,
            'knowledge': knowledge_inputs(qualification_corpus, qualification_grants, enterprise, candidate)}
    ledger = ReadOnlyLedger(stage)
    try:
        prior = runtime.snapshot(ledger)
        proposed = policy.proposal(prior)
    finally:
        ledger.close()
    freeze = {'version': VERSION, 'code': implementation(root), 'environment': str(Path(environment).resolve()),
        'source_version': source.version, 'knowledge': knowledge_inputs(corpus, grants, enterprise, source),
        'qualification': qualification, 'interfaces': interfaces, 'prior_snapshot': prior,
        'proposed_policy': proposed, 'coverage_admission': coverage,
        'semantic_answers_in_runtime': False}
    write_new(output, freeze)
    return {'freeze_sha256': digest(freeze), 'model_api_calls': 0, 'paid_enabled': False,
            'status': 'PREPARED_NOT_ADMITTED', 'blockers': blockers(freeze)}


def blockers(freeze):
    return ([ 'priority_paid_window_not_authorized'] if runtime.AUTHORIZATION is None else []) + (
        ['priority_qualification_materials_missing'] if freeze.get('qualification') is None else [])


def audit_approval(root):
    """Bind the human-approved proposal and all four required review conditions."""
    runtime._audit_authorized()
    authorization = runtime.AUDIT_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authorization['proposal_path'])).hexdigest() != authorization['proposal_sha256']:
        raise ValueError('audit_successor_approval_proposal_changed')
    raw = read_bytes(Path(root) / authorization['required_review_path'])
    if hashlib.sha256(raw).hexdigest() != authorization['required_review_sha256']:
        raise ValueError('audit_successor_required_design_review_changed')
    review = json.loads(raw)
    if (review.get('proposal_sha256') != authorization['proposal_sha256']
            or review.get('verdict') != 'PASS_WITH_CONDITIONS' or review.get('unresolved_design_blockers') != []):
        raise ValueError('audit_successor_required_design_review_changed')
    return review


def mapping_approval(root):
    """Verify the exact finite window approved after the offline grouping review."""
    runtime._mapping_authorized()
    authorization = runtime.MAPPING_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authorization['proposal_path'])).hexdigest() != authorization['proposal_sha256']:
        raise ValueError('mapping_successor_approval_proposal_changed')


def reference_approval(root):
    """Verify the approved capacity change and unique qualification/full window."""
    runtime._reference_authorized()
    authorization = runtime.REFERENCE_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authorization['proposal_path'])).hexdigest() != authorization['proposal_sha256']:
        raise ValueError('reference_successor_approval_proposal_changed')


def staging_approval(root):
    """Verify the approved capacity change and unique qualification/full window."""
    runtime._staging_authorized()
    authorization = runtime.STAGING_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authorization['proposal_path'])).hexdigest() != authorization['proposal_sha256']:
        raise ValueError('staging_successor_approval_proposal_changed')


def representation_approval(root):
    runtime._representation_authorized()
    authorization = runtime.REPRESENTATION_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authorization['proposal_path'])).hexdigest() != authorization['proposal_sha256']:
        raise ValueError('representation_successor_approval_proposal_changed')


def representation_qualification(record):
    """Pin approved normal inputs only; no rubric or historical answer is loaded."""
    if (set(record) != {'case_path', 'source_version', 'knowledge'}
            or hashlib.sha256(read_bytes(record['case_path'])).hexdigest()
               != 'ad1dff0770a5ede6befbe0f069d79e590a80f6b41e94ae966c58082159b85198'
            or record['source_version'] != '7471338586cb8009762ab94349182f5424ea577f9dbf78c326289f85b0412fb9'
            or record['knowledge']['corpus_sha256'] != '3d03777176404e14e5dc17f0b6da4b4f2a70a7e2c344dde574cadb7176e5cb79'
            or record['knowledge']['enterprise'] != 'gate-a-synthetic'
            or json.loads(read_bytes(record['knowledge']['grants'])) != {
                'version': 'knowledge-grants-v1', 'documents': {
                    name: {'local_roles': ['ada'], 'cloud_roles': ['ada']}
                    for name in ('analysis-method', 'enterprise-rules')}}):
        raise ValueError('representation_successor_qualification_materials_changed')
    load_knowledge(record['knowledge'])


def selection_approval(root):
    runtime._selection_authorized()
    authority = runtime.SELECTION_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authority['proposal_path'])).hexdigest() != authority['proposal_sha256']:
        raise ValueError('selection_successor_approval_proposal_changed')
    interface = json.loads(read_bytes(Path(root) /
        '.local/gate-a-selection-qualification-20261029/interface-freeze.json'))
    if digest(interface) != 'ceda37f00b785c68ee1fea02130069b33614482383471099119b294c52d2410d':
        raise ValueError('selection_successor_interface_freeze_changed')
    plumbing = {'src/ada/cli_gate_a_priority.py', 'src/ada/state/priority_delivery_budget.py',
                'src/ada/state/priority_delivery_runtime.py', 'src/ada/state/selection_successor_budget.py',
               'src/ada/state/selection_successor_bridge.py', 'src/ada/state/stage.py'}
    current, frozen = implementation(root), interface['implementation']
    if ({k: v for k, v in current.items() if k not in plumbing}
            != {k: v for k, v in frozen.items() if k not in plumbing}
            or hashlib.sha256(read_bytes(Path(root) / 'knowledge/analysis-method-v1.json')).hexdigest()
                != interface['method_sha256']):
        raise ValueError('selection_successor_business_implementation_changed')


def selection_qualification(record):
    """Pin approved normal inputs only; no rubric or historical answer is loaded."""
    if (set(record) != {'case_path', 'source_version', 'knowledge'}
            or hashlib.sha256(read_bytes(record['case_path'])).hexdigest()
               != 'ba9740d398220537729bf522aec0f853a02a420bd250fdbf0cf19fa4303ccf58'
            or record['source_version'] != 'ebd8d9d2eebdc283335ee575e0e33eea800c97dd77f206b993263a27d1a1cc5a'
            or record['knowledge']['corpus_sha256'] != '3506d275001f6ba28d96840beeea13a96834fa79e6d214566a7c25edf8bfcc4f'
            or record['knowledge']['enterprise'] != 'gate-a-synthetic'
            or record['knowledge'].get('as_of') != '2026-10-20'
            or 'identity' not in record['knowledge']
            or json.loads(read_bytes(record['knowledge']['grants'])) != {
                'version': 'knowledge-grants-v1', 'documents': {
                    name: {'local_roles': ['ada'], 'cloud_roles': ['ada']}
                    for name in ('analysis-method', 'enterprise-rules')}}):
        raise ValueError('selection_successor_qualification_materials_changed')
    load_knowledge(record['knowledge'])


def source_edges_approval(root):
    runtime._source_edges_authorized()
    authority = runtime.SOURCE_EDGES_AUTHORIZATION
    if hashlib.sha256(read_bytes(Path(root) / authority['proposal_path'])).hexdigest() != authority['proposal_sha256']:
        raise ValueError('source_edges_successor_approval_proposal_changed')
    interface = json.loads(read_bytes(Path(root) /
        '.local/gate-a-source-edges-qualification-20261115/interface-freeze.json'))
    if digest(interface) != 'c8ddbcddeacece1c65daa6d8fa73816d0acdf9a2e58abf5117be99e90c2b16f2':
        raise ValueError('source_edges_successor_interface_freeze_changed')
    plumbing = {'src/ada/cli_gate_a_priority.py', 'src/ada/state/priority_delivery_budget.py',
                'src/ada/state/priority_delivery_runtime.py', 'src/ada/state/source_edges_successor_budget.py',
               'src/ada/state/source_edges_successor_bridge.py', 'src/ada/state/priority_admission.py'}
    current, frozen = implementation(root), interface['implementation']
    if ({k: v for k, v in current.items() if k not in plumbing}
            != {k: v for k, v in frozen.items() if k not in plumbing}
            or hashlib.sha256(read_bytes(Path(root) / 'knowledge/analysis-method-v1.json')).hexdigest()
                != interface['method_sha256']):
        raise ValueError('source_edges_successor_business_implementation_changed')


def source_edges_qualification(record):
    """Pin approved normal inputs only; no rubric or historical answer is loaded."""
    if (set(record) != {'case_path', 'source_version', 'knowledge'}
            or hashlib.sha256(read_bytes(record['case_path'])).hexdigest()
               != '0b065293258fd321517c06db669fe06c346d1cf8cc933185a4b526ad3c7afbec'
            or record['source_version'] != '6705b2494003f4f1b14d7ca02bc1d99073090392e0275f237a7b47c576ca0365'
            or record['knowledge']['corpus_sha256'] != '14ec8acbc85c8444ae08cc7dff78ad69ee84d22233aa6d976d5162dd336c816a'
            or Path(record['knowledge']['grants']).resolve() != Path(runtime.SOURCE_EDGES_AUTHORIZATION['qualification_grants_path'])
            or record['knowledge']['grants_sha256'] != runtime.SOURCE_EDGES_AUTHORIZATION['qualification_grants_sha256']
            or record['knowledge']['enterprise'] != 'gate-a-synthetic'
            or record['knowledge'].get('as_of') != '2026-10-20'
            or 'identity' not in record['knowledge']
            or json.loads(read_bytes(record['knowledge']['grants'])) != {
                'version': 'knowledge-grants-v1', 'documents': {
                    name: {'local_roles': ['ada'], 'cloud_roles': ['ada']}
                    for name in ('analysis-method', 'enterprise-rules')}}):
        raise ValueError('source_edges_successor_qualification_materials_changed')
    load_knowledge(record['knowledge'])


def selection_review_prompt(root, base_tree, target_tree, *, source_edges=False):
    diff = subprocess.check_output(
        ['git', '--no-replace-objects', 'diff', '--no-ext-diff', '--no-textconv', '--no-renames',
         '--no-color', '--full-index', '--binary', '--src-prefix=a/', '--dst-prefix=b/',
         base_tree, target_tree, '--'], cwd=root)
    checksum = hashlib.sha256(diff).hexdigest()
    rules = subprocess.check_output(
        ['git', '--no-replace-objects', 'cat-file', 'blob', target_tree + ':AGENTS.md'], cwd=root)
    label = 'source-edges-window' if source_edges else 'selection-window'
    prompt = (
        f'Review this exact Gate A {label} diff from Git tree {base_tree} to {target_tree}. '
        f'Diff SHA-256 is {checksum}. Inspect all changed code and relevant callers. '
        'Use this supplied diff as the review scope, without substituting a commit-parent comparison. '
        'Provide prioritized, actionable findings.\n\n'
        'Repository review rules from the target tree:\n' + rules.decode('utf-8')
        + '\n\nExact tree diff:\n' + diff.decode('utf-8'))
    return prompt.strip(), checksum


def verify_selection_review_checkout(root, tree):
    entries = subprocess.check_output(
        ['git', '--no-replace-objects', 'ls-tree', '-rz', '--full-tree', tree], cwd=root)
    for entry in entries.split(b'\0')[:-1]:
        header, name = entry.split(b'\t', 1)
        mode, kind, oid = header.split()
        path = root / os.fsdecode(name)
        if kind != b'blob' or mode not in {b'100644', b'100755'} or path.is_symlink() or not path.is_file():
            raise PermissionError('selection_successor_review_checkout_changed')
        body = path.read_bytes()
        blob = hashlib.sha1(f'blob {len(body)}\0'.encode())
        blob.update(body)
        if (blob.hexdigest().encode() != oid
                or bool(path.stat().st_mode & 0o100) != (mode == b'100755')):
            raise PermissionError('selection_successor_review_checkout_changed')


def require_source_edges_capacity(root, receipt, code, expected_freeze=None):
    """Bind the existing offline matrix to this exact launch, before any Key/write."""
    from collections import Counter
    try:
        freeze = load_freeze(root, receipt['execution_freeze_path'])
        raw = read_bytes(receipt['capacity_report_path'], 4194304)
        capacity = json.loads(raw)
        reviewed = json.loads(subprocess.check_output(
            ['git', '--no-replace-objects', 'cat-file', 'blob',
             receipt['reviewed_target_tree'] + ':docs/reports/gate_a_source_edges_window_wiring.json'], cwd=root))
        if hashlib.sha256(raw).hexdigest() != reviewed['final_paid_grants_capacity']['report_sha256']:
            raise ValueError('capacity_report_not_reviewed')
        if (digest(freeze) != receipt['execution_freeze_sha256']
                or freeze['code'] != code
                or expected_freeze is not None and digest(freeze) != digest(expected_freeze)
                or hashlib.sha256(raw).hexdigest() != receipt['capacity_report_sha256']
                or capacity['mandatory_route_capacity_status'] != 'GO_OFFLINE_CAPACITY_ONLY'
                or capacity['implementation_unchanged'] is not True
                or capacity['relation_representation'] != 'shared-context-source-edges-v3'
                or capacity['required_payload_count'] != 861
                or capacity['model_api_calls'] != 0
                or {k: v for k, v in capacity['implementation_sha256'].items() if k.startswith('src/')}
                    != {k: v for k, v in code.items() if k.startswith('src/')}):
            raise ValueError('capacity_binding_changed')
        reference = json.loads(subprocess.check_output(
            ['git', '--no-replace-objects', 'cat-file', 'blob',
             receipt['reviewed_target_tree'] + ':docs/reports/gate_a_source_edges_qualification_capacity.json'], cwd=root))
        rows = [dict(row, plan_family=report['plan_family'], anchor_profile=report['anchor_profile'], measure_kind=kind)
                for report in capacity['reports'] for kind in ('ordinary', 'corrections') for row in report[kind]]
        rows += [dict(row, measure_kind='ordinary') for row in capacity['additional_ordinary']]
        rows = [row for row in rows if row['scenario'].startswith('reachable')]
        fields = ('case', 'phase', 'variant', 'scenario', 'anchor_profile', 'plan_family', 'measure_kind',
                  'invalid_reference_path', 'diagnostic_paths', 'diagnostic_error_codes',
                  'input_cap', 'wire_cap', 'status', 'error', 'runtime_error', 'ten_percent_margin',
                  'corrected_full_host_valid', 'response_character_limit_passed',
                  'whole_candidate_retained', 'whole_parent_payload_retained', 'admitted')
        ids = lambda values: Counter(digest({k: row.get(k) for k in fields}) for row in values)
        required = [row for row in rows if not row.get('expected_contract_stop')]
        stops = [row for row in rows if row.get('expected_contract_stop')]
        if (ids(required) != ids(reference['required_results'])
                or ids(stops) != ids(reference['expected_stop_results'])
                or any(row['admitted'] is not True for row in required)):
            raise ValueError('capacity_routes_incomplete')
        for row in required:
            if (any(type(row[k]) is not int or row[k] < 0 for k in
                    ('wire_bytes', 'wire_cap', 'conservative_input_tokens', 'input_cap'))
                    or row['wire_bytes'] * 10 > row['wire_cap'] * 9
                    or row['conservative_input_tokens'] * 10 > row['input_cap'] * 9
                    or row['wire_schema']['status'] != 'RAN'
                    or row['wire_schema']['valid'] is not True
                    or row['measure_kind'] == 'corrections' and
                       (type(row['raw_characters']) is not int or not 0 <= row['raw_characters'] <= 65536)):
                raise ValueError('capacity_measurement_incomplete')
        for report in capacity['reports']:
            if {case['case'] for case in report['cases']} != {'two_clauses_40', 'eight_clauses_40'}:
                raise ValueError('capacity_normal_inputs_missing')
            for case in report['cases']:
                overlay = case['normal_input_overlay']
                inputs = freeze['qualification'] if case['case'] == 'two_clauses_40' else freeze
                if (overlay['freeze_sha256'] != digest(freeze)
                        or overlay['source_version'] != inputs['source_version']
                        or overlay['knowledge_identity'] != inputs['knowledge']['identity']
                        or overlay['normal_input_file_sha256']['knowledge/grants'] != inputs['knowledge']['grants_sha256']
                        or overlay['rubric_or_candidate_loaded'] is not False):
                    raise ValueError('capacity_normal_inputs_changed')
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        raise PermissionError('source_edges_launch_capacity_required') from exc


def source_edges_closure_prompt(root, original_tree, final_tree):
    diff = subprocess.check_output([
        'git', '--no-replace-objects', 'diff', '--no-ext-diff', '--no-textconv',
        '--binary', '--full-index', original_tree, final_tree, '--'], cwd=root)
    return (f'复核以下原受审树 {original_tree} 到最终树 {final_tree} 的完整差异及受影响路径。'
            '核对最终冻结、容量、副本与两项原意见。只有两项均已解决或在固定环境非阻断，'
            '且没有实质阻断或未决时才可给 READY。否则给 BLOCKED。'
            '仅返回 JSON，包含 decision、final_tree 和两条按原顺序的 findings，'
            '每条包含 disposition（FIXED 或 NONBLOCKING 或 OPEN）与 reason。\n'
            + diff.decode('utf-8'))


def require_selection_review(root, code, *, source_edges=False, freeze=None):
    """Require the host's completed-review record before opening a writer."""
    from ada.cli_gate_a import git
    root = Path(root)
    if freeze is not None and plan_link.WINDOW in freeze:
        from ada.state.plan_link_launch_review import require_review
        return require_review(root, code, freeze)
    receipt_path = ('docs/reports/gate_a_source_edges_launch_review.json' if source_edges
                    else 'docs/reports/gate_a_selection_window_review.json')
    authority = runtime.SOURCE_EDGES_AUTHORIZATION if source_edges else runtime.SELECTION_AUTHORIZATION
    try:
        receipt = json.loads(read_bytes(root / receipt_path))
        rollout = Path(receipt['review_rollout_path'])
        # Use the Codex application's original session journal, outside the
        # checkout, within the host account's trust boundary. Workspace inputs
        # cannot replace the review record, just as they cannot grant budget.
        if (len(rollout.parts) != 4
                or any(not part.isascii() or not part.isdecimal() or len(part) != width
                       for part, width in zip(rollout.parts[:3], (4, 2, 2)))
                or not rollout.name.startswith('rollout-')
                or not rollout.name.endswith('-' + receipt['review_session_id'] + '.jsonl')):
            raise ValueError('selection_review_session_path_invalid')
        app_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        raw = read_bytes(app_home / '.codex/sessions' / rollout, 8388608)
        events = [json.loads(line) for line in raw.splitlines()]
        meta = [v['payload'] for v in events if v['type'] == 'session_meta']
        completed = [v['payload'] for v in events if v['type'] == 'event_msg'
                     and v['payload'].get('type') == 'task_complete']
        closure = source_edges and receipt.get('decision') == 'ORIGINAL_REVIEW_FINAL_DIFF_READY'
        if closure:
            # Bind the full review, clarification, blocked verdict and the
            # original reviewer's read-only evidence probe before final review.
            prefix_size = 3005039
            prefix = raw[:prefix_size]
            if (hashlib.sha256(prefix).hexdigest() != 'e13a7579664b2004d7e4272500d15802037f41f7b4ce143d08ea058e2dd46258'
                    or receipt['review_session_id'] != '01a1e1de-5d91-7a30-b244-c750bb266003'
                    or len(completed) != 5):
                raise ValueError('original_review_changed')
            final_commit = receipt['final_reviewed_commit']
            if not re.fullmatch(r'[0-9a-f]{40}', final_commit):
                raise ValueError('invalid_final_commit')
            final_tree = git(root, '--no-replace-objects', 'rev-parse', final_commit + '^{tree}')
            if final_tree != receipt['final_reviewed_tree']:
                raise ValueError('invalid_final_tree')
            tail = [json.loads(line) for line in raw[prefix_size:].splitlines()]
            prompts = [item['text'] for e in tail if e['type'] == 'response_item'
                       and e['payload'].get('role') == 'user' for item in e['payload']['content']]
            models = [e['payload']['model'] for e in tail if e['type'] == 'turn_context']
            final = json.loads(completed[-1]['last_agent_message'])
            if (models != ['gpt-6.1-sol'] or prompts != [source_edges_closure_prompt(
                    root, receipt['reviewed_target_tree'], final_tree)]
                    or final['decision'] != 'READY' or final['final_tree'] != final_tree
                    or len(final['findings']) != 2 or not all(
                        f['disposition'] in ('FIXED', 'NONBLOCKING') and f['reason'].strip()
                        for f in final['findings'])):
                raise ValueError('final_review_incomplete')
            events = [json.loads(line) for line in raw[:2696818].splitlines()]
        if len(meta) != 1 or (not closure and len(completed) != 1):
            raise ValueError('selection_review_session_incomplete')
        verdict = json.loads(completed[0]['last_agent_message'])
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise PermissionError('selection_successor_launch_review_required') from exc
    if source_edges:
        require_source_edges_capacity(root, dict(receipt, reviewed_target_tree=final_tree) if closure else receipt, code, freeze)
    reviewed_code = digest(code)
    commit = receipt.get('reviewed_commit', '')
    head = receipt.get('reviewed_head', '')
    base = authority['proposal_commit']
    review_tree = (root / ('.local/gate-a-source-edges-window-20261115/review-tree' if source_edges
                          else '.local/gate-a-selection-window-20261108/review-tree')).resolve()
    user_texts = [item.get('text', '') for event in events if event['type'] == 'response_item'
                  and event['payload'].get('role') == 'user'
                  for item in event['payload'].get('content', []) if item.get('type') == 'input_text']
    if ((not closure and receipt.get('decision') != 'PASS_NO_OPEN_FINDINGS')
            or receipt.get('proposal_sha256') != authority['proposal_sha256']
            or receipt.get('reviewed_code_sha256') != reviewed_code
            or any(not isinstance(oid, str) or len(oid) != 40
                   or not all(c in '0123456789abcdef' for c in oid) for oid in (commit, head))
            or receipt.get('review_rollout_sha256') != hashlib.sha256(raw).hexdigest()
            or meta[0].get('source') != {'subagent': 'review'}
            or meta[0].get('id') != receipt.get('review_session_id')
            or meta[0].get('git', {}).get('commit_hash') != commit
            or meta[0].get('cwd') != str(review_tree.resolve())
            or (not closure and (verdict.get('overall_correctness') != 'patch is correct' or verdict.get('findings') != []))
            or git(root, '--no-replace-objects', 'rev-list', '--parents', '-n', '1', commit).split()
                != [commit, base]
            or git(root, '--no-replace-objects', 'rev-parse', commit + '^{tree}')
                != git(root, '--no-replace-objects', 'rev-parse', head + '^{tree}')):
        raise PermissionError('selection_successor_launch_review_changed')
    if (git(review_tree, 'config', '--local', '--bool', '--get', 'core.useReplaceRefs') != 'false'
            or git(review_tree, 'for-each-ref', '--format=%(refname)', 'refs/replace')):
        raise PermissionError('selection_successor_review_replacement_refs')
    if git(review_tree, '--no-replace-objects', 'rev-parse', 'HEAD') != commit:
        raise PermissionError('selection_successor_review_commit_changed')
    if git(review_tree, 'status', '--porcelain', '--untracked-files=all', '--ignored'):
        raise PermissionError('selection_successor_review_checkout_changed')
    for ref, field in ((base, 'reviewed_base_tree'), (commit, 'reviewed_target_tree')):
        if (git(review_tree, '--no-replace-objects', 'rev-parse', ref + '^{tree}')
                != receipt.get(field)
                or git(root, '--no-replace-objects', 'rev-parse', ref + '^{tree}') != receipt[field]):
            raise PermissionError('selection_successor_review_trees_changed')
    changes = subprocess.check_output(
        ['git', '--no-replace-objects', 'diff', '--no-ext-diff', '--no-renames', '--name-only', '-z',
         final_tree if closure else receipt['reviewed_target_tree'], 'HEAD^{tree}', '--'], cwd=root)
    if changes not in {b'', receipt_path.encode() + b'\0'}:
        raise PermissionError('selection_successor_launch_tree_changed')
    prompt, checksum = selection_review_prompt(root, receipt['reviewed_base_tree'], receipt['reviewed_target_tree'], source_edges=source_edges)
    # Codex still includes the account's own instructions when project docs are disabled.
    account_rules_path = app_home / '.codex/AGENTS.md'
    if account_rules_path.is_file():
        account_rules = read_bytes(account_rules_path).decode('utf-8').strip()
        if account_rules:
            expected = f'# AGENTS.md instructions\n\n<INSTRUCTIONS>\n{account_rules}\n</INSTRUCTIONS>'
            if not user_texts or user_texts.pop(0) != expected:
                raise PermissionError('selection_successor_review_account_rules_changed')
    if (len(user_texts) != 2 or not user_texts[0].startswith('<environment_context>')
            or not user_texts[0].rstrip().endswith('</environment_context>')
            or user_texts[1].strip() != prompt or receipt.get('reviewed_diff_sha256') != checksum):
        raise PermissionError('selection_successor_review_diff_changed')
    verify_selection_review_checkout(review_tree, receipt['reviewed_target_tree'])
    for relative, expected in code.items():
        if hashlib.sha256(read_bytes((root if closure else review_tree) / relative)).hexdigest() != expected:
            raise PermissionError('selection_successor_reviewed_code_bytes_changed')
    return {'code_sha256': reviewed_code, 'reviewed_commit': final_commit if closure else commit,
            'review_rollout_sha256': receipt['review_rollout_sha256'], 'paid_execution': True}


def load_freeze(root, path):
    # Host-only append history is 8.1 MB for the approved source-edges window.
    # This bound is unrelated to model payload, output or correction limits.
    freeze = json.loads(read_bytes(path, 8388608))
    return validate_freeze(root, freeze)


def validate_freeze(root, freeze):
    coverage = coverage_admission(root)
    if (freeze.get('version') != VERSION or freeze.get('code') != implementation(root)
            or freeze.get('coverage_admission') != coverage
            or freeze.get('semantic_answers_in_runtime') is not False):
        raise ValueError('priority_freeze_changed')
    source = Source(freeze['environment'])
    if source.version != freeze['source_version']:
        raise ValueError('priority_environment_changed')
    load_knowledge(freeze['knowledge'])
    if freeze['qualification']:
        q = freeze['qualification']; candidate = Source(freeze['environment'], q['case_path'])
        if candidate.version != q['source_version']:
            raise ValueError('priority_qualification_changed')
        load_knowledge(q['knowledge'])
    module = interface_module()
    if tuple(module.UNITS) != policy.COMPATIBILITY or freeze['interfaces'] != {
            unit: digest(interface_material(module.build(unit))) for unit in policy.COMPATIBILITY}:
        raise ValueError('priority_interfaces_changed')
    proposed = policy.proposal(freeze['prior_snapshot'])
    if plan_link.WINDOW in freeze:
        layer = incremental.latest(freeze)
        old = layer.old_freeze()
        value = freeze[layer.WINDOW]
        varying = {'code', 'proposed_policy', 'qualification', layer.WINDOW}
        if (set(value) != {'old_freeze_sha256', 'prior_snapshot', 'host_rubric_sha256'}
                or value['old_freeze_sha256'] != layer.OLD_FREEZE
                or value['host_rubric_sha256'] != layer.RUBRIC
                or digest({k: v for k, v in freeze.items() if k not in varying})
                    != digest({k: v for k, v in old.items() if k not in varying})):
            raise ValueError('plan_link_frozen_inputs_changed')
        layer.verify_approval(root)
        layer.verify_materials(freeze['qualification'])
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed[layer.WINDOW] = copy.deepcopy(layer.POLICY)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            proposed[key] = layer.POLICY[key]
    elif 'source_edges_successor' in freeze:
        from ada.state import source_edges_successor_bridge as successor
        value = freeze['source_edges_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot', 'host_rubric_sha256'}
                or value['host_rubric_sha256'] != policy.SOURCE_EDGES_SUCCESSOR['qualification_rubric_sha256']
                or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'source_edges_successor', 'qualification'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy', 'qualification'}}):
            raise ValueError('source_edges_successor_materials_changed')
        source_edges_approval(root)
        source_edges_qualification(freeze['qualification'])
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['source_edges_successor'] = copy.deepcopy(policy.SOURCE_EDGES_SUCCESSOR)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            proposed[key] = policy.SOURCE_EDGES_SUCCESSOR[key]
    elif 'selection_successor' in freeze:
        from ada.state import selection_successor_bridge as successor
        value = freeze['selection_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot'} or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'selection_successor', 'qualification'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy', 'qualification'}}):
            raise ValueError('selection_successor_materials_changed')
        selection_approval(root)
        selection_qualification(freeze['qualification'])
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['selection_successor'] = copy.deepcopy(policy.SELECTION_SUCCESSOR)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            proposed[key] = policy.SELECTION_SUCCESSOR[key]
    elif 'representation_successor' in freeze:
        from ada.state import representation_successor_bridge as successor
        value = freeze['representation_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot'} or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'representation_successor', 'qualification'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy', 'qualification'}}):
            raise ValueError('representation_successor_materials_changed')
        representation_approval(root)
        representation_qualification(freeze['qualification'])
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['representation_successor'] = copy.deepcopy(policy.REPRESENTATION_SUCCESSOR)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            proposed[key] = policy.REPRESENTATION_SUCCESSOR[key]
    elif 'staging_successor' in freeze:
        from ada.state import staging_successor_bridge as successor
        value = freeze['staging_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot'} or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'staging_successor'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy'}}):
            raise ValueError('staging_successor_materials_changed')
        staging_approval(root)
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['staging_successor'] = copy.deepcopy(policy.STAGING_SUCCESSOR)
        for key in ('max_stage_input_tokens','max_stage_output_tokens'):
            proposed[key] = policy.STAGING_SUCCESSOR[key]
    elif 'reference_successor' in freeze:
        from ada.state import reference_successor_bridge as successor
        value = freeze['reference_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot'} or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'reference_successor'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy'}}):
            raise ValueError('reference_successor_materials_changed')
        reference_approval(root)
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['reference_successor'] = copy.deepcopy(policy.REFERENCE_SUCCESSOR)
    elif 'mapping_successor' in freeze:
        from ada.state import mapping_successor_bridge as successor
        value = freeze['mapping_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot'} or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'mapping_successor'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy'}}):
            raise ValueError('mapping_successor_materials_changed')
        mapping_approval(root)
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['mapping_successor'] = copy.deepcopy(policy.MAPPING_SUCCESSOR)
    elif 'audit_successor' in freeze:
        from ada.state import audit_text_successor_bridge as successor
        value = freeze['audit_successor']; old = value.get('old_freeze')
        if (set(value) != {'old_freeze', 'prior_snapshot'} or digest(old) != successor.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'audit_successor'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy'}}):
            raise ValueError('audit_successor_materials_changed')
        audit_approval(root)
        proposed = copy.deepcopy(old['proposed_policy'])
        proposed['audit_text_successor'] = copy.deepcopy(policy.AUDIT_SUCCESSOR)
    elif 'bound_recovery' in freeze:
        from ada.state import bound_reference_bridge as bridge
        recovery = freeze['bound_recovery']
        old = recovery.get('old_freeze')
        if (set(recovery) != {'old_freeze', 'prior_snapshot'} or digest(old) != bridge.OLD_FREEZE
                or {k: v for k, v in freeze.items() if k not in {'code', 'proposed_policy', 'bound_recovery'}}
                != {k: v for k, v in old.items() if k not in {'code', 'proposed_policy'}}):
            raise ValueError('priority_bound_materials_changed')
        runtime._bound_authorized()
        if hashlib.sha256(read_bytes(Path(root) / runtime.BOUND_AUTHORIZATION['proposal_path'])).hexdigest() != runtime.BOUND_AUTHORIZATION['proposal_sha256']:
            raise ValueError('priority_bound_approval_proposal_changed')
        proposed['bound_reference_recovery'] = copy.deepcopy(policy.BOUND_RECOVERY)
    if freeze['proposed_policy'] != proposed:
        raise ValueError('priority_policy_changed')
    return freeze


def prepare_representation_successor(root, stage, output, old_path, runs, *, case, corpus, grants, selection=False, source_edges=False, plan_links=False, incremental_case=False):
    """Read-only preparation of the approved pair; amendment happens separately."""
    if plan_links or incremental_case:
        plan_links = True
        bridge = incremental if incremental_case else plan_link
        window, window_policy = bridge.WINDOW, bridge.POLICY
        approve, validate = bridge.verify_approval, bridge.verify_materials
        from functools import partial
        upgrade = partial(runtime.upgrade_source_edges_successor_plan, plan_links=True, layer=bridge)
    elif source_edges:
        from ada.state import source_edges_successor_bridge as bridge
        window, window_policy = 'source_edges_successor', policy.SOURCE_EDGES_SUCCESSOR
        approve, validate = source_edges_approval, source_edges_qualification
        upgrade = runtime.upgrade_source_edges_successor_plan
    elif selection:
        from ada.state import selection_successor_bridge as bridge
        window, window_policy = 'selection_successor', policy.SELECTION_SUCCESSOR
        approve, validate = selection_approval, selection_qualification
        upgrade = runtime.upgrade_selection_successor_plan
    else:
        from ada.state import representation_successor_bridge as bridge
        window, window_policy = 'representation_successor', policy.REPRESENTATION_SUCCESSOR
        approve, validate = representation_approval, representation_qualification
        upgrade = runtime.upgrade_representation_successor_plan
    old = json.loads(read_bytes(old_path, 8388608 if plan_links else 4194304))
    if digest(old) != bridge.OLD_FREEZE:
        raise ValueError(window + '_old_freeze_changed')
    approve(root)
    source = Source(old['environment'], case)
    qualification = {'case_path': str(Path(case).resolve()), 'source_version': source.version,
        'knowledge': knowledge_inputs(corpus, grants, old['knowledge']['enterprise'], source)}
    validate(qualification)
    reader = ReadOnlyLedger(stage); contexts = {}
    try:
        freeze = copy.deepcopy(old)
        freeze['code'] = implementation(root)
        freeze['qualification'] = qualification
        freeze[window] = {'old_freeze': old, 'prior_snapshot': runtime.snapshot(reader)}
        if plan_links:
            # The previous nested tree is already hash-bound on disk. Avoid copying it twice.
            freeze[window] = {'old_freeze_sha256': bridge.OLD_FREEZE, 'prior_snapshot': runtime.snapshot(reader),
                              'host_rubric_sha256': bridge.RUBRIC}
        if source_edges:
            freeze[window]['host_rubric_sha256'] = policy.SOURCE_EDGES_SUCCESSOR['qualification_rubric_sha256']
        freeze['proposed_policy'][window] = copy.deepcopy(window_policy)
        for key in ('max_stage_input_tokens', 'max_stage_output_tokens'):
            freeze['proposed_policy'][key] = window_policy[key]
        contexts = rebind_runs(reader, freeze, runs, validate=False, readonly=True)
        receipt = bridge.bind(reader, freeze, contexts)
        proposed = upgrade(reader.plan, freeze[window]['prior_snapshot'], receipt)
        runtime.verify_history(reader)
    finally:
        for ctx in contexts.values(): ctx['store'].close()
        reader.close()
    # Nested historical freezes are retained verbatim as values; whitespace is
    # not evidence. Compact serialization stays within the existing read cap.
    write_new(output, freeze, compact=True)
    load_freeze(root, output)
    return {'status': window.upper() + '_PREPARED_NOT_SENT', 'model_api_calls': 0,
            'freeze_sha256': digest(freeze), 'bridge_sha256': digest(receipt),
            'historical_interfaces': len(receipt['compatibility']),
            'max_stage_requests': proposed['limits']['stage']['calls'], 'max_stage_runs': proposed['max_runs']}


def prepare_staging_successor(root, stage, output, old_path, runs):
    """Freeze the complete new policy while preserving every old failure."""
    from ada.state import staging_successor_bridge as bridge
    old = json.loads(read_bytes(old_path, 4194304))
    if digest(old) != bridge.OLD_FREEZE:
        raise ValueError('staging_successor_old_freeze_changed')
    staging_approval(root)
    reader = ReadOnlyLedger(stage); contexts = {}
    try:
        freeze = copy.deepcopy(old)
        freeze['code'] = implementation(root)
        freeze['staging_successor'] = {'old_freeze': old, 'prior_snapshot': runtime.snapshot(reader)}
        freeze['proposed_policy']['staging_successor'] = copy.deepcopy(policy.STAGING_SUCCESSOR)
        for key in ('max_stage_input_tokens','max_stage_output_tokens'):
            freeze['proposed_policy'][key] = policy.STAGING_SUCCESSOR[key]
        contexts = rebind_runs(reader, freeze, runs, validate=False, readonly=True)
        receipt = bridge.bind(reader, freeze, contexts)
        proposed = runtime.upgrade_staging_successor_plan(reader.plan, freeze['staging_successor']['prior_snapshot'], receipt)
        runtime.verify_history(reader)
    finally:
        for ctx in contexts.values(): ctx['store'].close()
        reader.close()
    write_new(output, freeze)
    load_freeze(root, output)
    return {'status': 'STAGING_SUCCESSOR_PREPARED_NOT_SENT', 'model_api_calls': 0,
            'freeze_sha256': digest(freeze), 'bridge_sha256': digest(receipt),
            'historical_interfaces': len(receipt['compatibility']),
            'max_stage_requests': proposed['limits']['stage']['calls'], 'max_stage_runs': proposed['max_runs']}


def prepare_reference_successor(root, stage, output, old_path, runs):
    """Freeze the complete new policy while preserving every old failure."""
    from ada.state import reference_successor_bridge as bridge
    old = json.loads(read_bytes(old_path, 4194304))
    if digest(old) != bridge.OLD_FREEZE:
        raise ValueError('reference_successor_old_freeze_changed')
    reference_approval(root)
    reader = ReadOnlyLedger(stage); contexts = {}
    try:
        freeze = copy.deepcopy(old)
        freeze['code'] = implementation(root)
        freeze['reference_successor'] = {'old_freeze': old, 'prior_snapshot': runtime.snapshot(reader)}
        freeze['proposed_policy']['reference_successor'] = copy.deepcopy(policy.REFERENCE_SUCCESSOR)
        contexts = rebind_runs(reader, freeze, runs, validate=False, readonly=True)
        receipt = bridge.bind(reader, freeze, contexts)
        proposed = runtime.upgrade_reference_successor_plan(reader.plan, freeze['reference_successor']['prior_snapshot'], receipt)
        runtime.verify_history(reader)
    finally:
        for ctx in contexts.values(): ctx['store'].close()
        reader.close()
    write_new(output, freeze)
    load_freeze(root, output)
    return {'status': 'REFERENCE_SUCCESSOR_PREPARED_NOT_SENT', 'model_api_calls': 0,
            'freeze_sha256': digest(freeze), 'bridge_sha256': digest(receipt),
            'historical_interfaces': len(receipt['compatibility']),
            'max_stage_requests': proposed['limits']['stage']['calls'], 'max_stage_runs': proposed['max_runs']}


def prepare_mapping_successor(root, stage, output, old_path, runs):
    """Freeze the approved grouping successor without modifying history or billing."""
    from ada.state import mapping_successor_bridge as bridge
    old = json.loads(read_bytes(old_path, 4194304))
    if digest(old) != bridge.OLD_FREEZE:
        raise ValueError('mapping_successor_old_freeze_changed')
    mapping_approval(root)
    reader = ReadOnlyLedger(stage); contexts = {}
    try:
        freeze = copy.deepcopy(old)
        freeze['code'] = implementation(root)
        freeze['mapping_successor'] = {'old_freeze': old, 'prior_snapshot': runtime.snapshot(reader)}
        freeze['proposed_policy']['mapping_successor'] = copy.deepcopy(policy.MAPPING_SUCCESSOR)
        contexts = rebind_runs(reader, freeze, runs, validate=False, readonly=True)
        receipt = bridge.bind(reader, freeze, contexts)
        proposed = runtime.upgrade_mapping_successor_plan(reader.plan, freeze['mapping_successor']['prior_snapshot'], receipt)
        runtime.verify_history(reader)
    finally:
        for ctx in contexts.values(): ctx['store'].close()
        reader.close()
    write_new(output, freeze)
    load_freeze(root, output)
    return {'status': 'MAPPING_SUCCESSOR_PREPARED_NOT_SENT', 'model_api_calls': 0,
            'freeze_sha256': digest(freeze), 'bridge_sha256': digest(receipt),
            'historical_interfaces': len(receipt['compatibility']),
            'max_stage_requests': proposed['limits']['stage']['calls'], 'max_stage_runs': proposed['max_runs']}


def prepare_audit_successor(root, stage, output, old_path, runs):
    """Create only an offline freeze after complete historical compatibility."""
    from ada.state import audit_text_successor_bridge as bridge
    old = json.loads(read_bytes(old_path, 4194304))
    if digest(old) != bridge.OLD_FREEZE:
        raise ValueError('audit_successor_old_freeze_changed')
    runtime._audit_authorized()
    reader = ReadOnlyLedger(stage); contexts = {}
    try:
        freeze = copy.deepcopy(old)
        freeze['code'] = implementation(root)
        freeze['audit_successor'] = {'old_freeze': old, 'prior_snapshot': runtime.snapshot(reader)}
        freeze['proposed_policy']['audit_text_successor'] = copy.deepcopy(policy.AUDIT_SUCCESSOR)
        contexts = rebind_runs(reader, freeze, runs, validate=False, readonly=True)
        receipt = bridge.bind(reader, freeze, contexts)
        proposed = runtime.upgrade_audit_successor_plan(reader.plan, freeze['audit_successor']['prior_snapshot'], receipt)
        runtime.verify_history(reader)
    finally:
        for ctx in contexts.values(): ctx['store'].close()
        reader.close()
    write_new(output, freeze)
    load_freeze(root, output)
    return {'status': 'AUDIT_SUCCESSOR_PREPARED_NOT_SENT', 'model_api_calls': 0,
            'freeze_sha256': digest(freeze), 'bridge_sha256': digest(receipt),
            'historical_v1_compatible_interfaces': len(receipt['compatibility']),
            'new_v2_provider_interface_calls': 0,
            'max_stage_requests': proposed['limits']['stage']['calls'], 'max_stage_runs': proposed['max_runs']}


def prepare_recovery(root, stage, output, old_path, runs):
    """No writer or transport: freeze current code and replay exact old evidence."""
    from ada.state import bound_reference_bridge as bridge
    old = json.loads(read_bytes(old_path, 4194304))
    if digest(old) != bridge.OLD_FREEZE:
        raise ValueError('priority_bound_old_freeze_changed')
    reader = ReadOnlyLedger(stage)
    contexts = {}
    try:
        freeze = copy.deepcopy(old)
        freeze['code'] = implementation(root)
        freeze['bound_recovery'] = {'old_freeze': old, 'prior_snapshot': runtime.snapshot(reader)}
        freeze['proposed_policy']['bound_reference_recovery'] = copy.deepcopy(policy.BOUND_RECOVERY)
        # Do not write the final freeze before the real, read-only replay passes.
        contexts = rebind_runs(reader, freeze, runs, validate=False, readonly=True)
        receipt = bridge.bind(reader, freeze, contexts)
        proposal = runtime.upgrade_bound_recovery_plan(reader.plan, freeze['bound_recovery']['prior_snapshot'], receipt)
        capacity = bound_capacity(contexts[policy.COMPATIBILITY[3]])
        runtime.verify_history(reader)
    finally:
        for ctx in contexts.values(): ctx['store'].close()
        reader.close()
    # The regular loader will also recheck all current source and knowledge rights.
    write_new(output, freeze)
    load_freeze(root, output)
    return {'status': 'BOUND_RECOVERY_PREPARED_NOT_SENT', 'model_api_calls': 0,
            'freeze_sha256': digest(freeze), 'bridge_sha256': digest(receipt),
            'max_stage_requests': proposal['limits']['stage']['calls'], 'capacity': capacity}


def bound_capacity(ctx):
    """Build the real untrimmed repair payload without claiming or sending it."""
    from ada.adapters.contract_repair import prepare_plan
    from ada.adapters.public_contract_checks import diagnose
    from ada.adapters.thin_contract import expand
    from ada.state.priority_interface_recovery import full_host_validator
    model, case = ctx['model'], ctx['case']
    rid = policy.BOUND_PARENT
    row = model.ledger.request(rid)
    model.model.bind_thin_request(rid)
    payload = model.model.project(copy.deepcopy(case.envelope))
    binding = model.model._thin_bindings[rid]
    validate = full_host_validator(case)
    def host(candidate):
        return validate(json.loads(expand(json.dumps(candidate, ensure_ascii=False), binding,
                                         case.envelope, request_id=rid)))
    report = diagnose(json.loads(row['response']), json.loads(binding.schema_json), host_validate=host)
    plan = prepare_plan(run_id=ctx['store'].run_id, parent_request_id=rid,
        parent_status=row['status'], parent_raw=row['response'], snapshot_sha256=digest(case.envelope), report=report)
    repair_payload, _ = model._repair_binding(payload, binding, case.envelope, plan, rid + ':contract:1')
    byte_count = len(json.dumps(repair_payload, separators=(',', ':')).encode())
    tokens = len(canonical(repair_payload)) + 512
    cfg = runtime.expected_config(policy.BOUND_CORRECTION_CAP)
    if byte_count * 10 > cfg['max_input_bytes'] * 9 or tokens * 10 > cfg['max_input_tokens'] * 9:
        raise ValueError('priority_bound_repair_capacity_failed')
    return {'wire_bytes': byte_count, 'conservative_tokens': tokens, 'input_cap': cfg['max_input_tokens'],
            'payload_sha256': digest(repair_payload), 'plan_sha256': plan.plan_sha256}


def preflight(root, stage, freeze_path, runs=None):
    freeze = load_freeze(root, freeze_path)
    if plan_link.WINDOW in freeze:
        if runs is None: raise ValueError('plan_link_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': incremental.latest(freeze).WINDOW.upper() + '_READ_ONLY_CHECKED' if incremental.WINDOW in freeze else 'PLAN_LINK_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze), 'bridge_sha256': digest(getattr(ledger, '_' + incremental.latest(freeze).WINDOW + '_bridge'))}
    if 'source_edges_successor' in freeze:
        if runs is None: raise ValueError('source_edges_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'SOURCE_EDGES_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._source_edges_successor_bridge)}
    if 'selection_successor' in freeze:
        if runs is None: raise ValueError('selection_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'SELECTION_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._selection_successor_bridge)}
    if 'representation_successor' in freeze:
        if runs is None: raise ValueError('representation_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'REPRESENTATION_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._representation_successor_bridge)}
    if 'staging_successor' in freeze:
        if runs is None: raise ValueError('staging_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'STAGING_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._staging_successor_bridge)}
    if 'reference_successor' in freeze:
        if runs is None: raise ValueError('reference_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'REFERENCE_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._reference_successor_bridge)}
    if 'mapping_successor' in freeze:
        if runs is None: raise ValueError('mapping_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'MAPPING_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._mapping_successor_bridge)}
    if 'audit_successor' in freeze:
        if runs is None: raise ValueError('audit_successor_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            return {'status': 'AUDIT_SUCCESSOR_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'stage_usage': ledger.usage(),
                    'freeze_sha256': digest(freeze),
                    'bridge_sha256': digest(ledger._audit_successor_bridge)}
    if 'bound_recovery' in freeze:
        if runs is None: raise ValueError('priority_bound_original_runs_required')
        with session(root, stage, freeze_path, runs) as (ledger, _, contexts):
            capacity = bound_capacity(contexts[policy.COMPATIBILITY[3]])
            return {'status': 'BOUND_RECOVERY_READ_ONLY_CHECKED', 'model_api_calls': 0,
                    'paid_enabled': False, 'gate_a_pass': False, 'capacity': capacity,
                    'stage_usage': ledger.usage(), 'freeze_sha256': digest(freeze)}
    ledger = ReadOnlyLedger(stage)
    try:
        if ledger.plan.get('version') == runtime.VERSION:
            runtime.verify_history(ledger)
            if ledger.plan['priority_policy'] != freeze['proposed_policy']:
                raise ValueError('priority_policy_changed')
            # Run journals and independent review records require host rebinding
            # before execution; a SQL summary alone cannot establish admission.
            state = 'EXISTING_RUNS_REQUIRE_HOST_REBIND'
        else:
            if runtime.snapshot(ledger) != freeze['prior_snapshot']:
                raise ValueError('priority_original_ledger_changed')
            state = 'OFFLINE_MATERIALS_CHECKED_NOT_ADMITTED'
        usage = ledger.usage()
    finally:
        ledger.close()
    return {'status': state, 'model_api_calls': 0, 'paid_enabled': False, 'gate_a_pass': False,
            'blockers': blockers(freeze), 'stage_usage': usage, 'freeze_sha256': digest(freeze)}


def configuration(unit):
    value = runtime.expected_config(policy.SCHEDULES[unit][0])
    value['provider_parameters'] = tuple(tuple(v) for v in value['provider_parameters'])
    return CloudConfig(**value)


def materials(freeze, unit):
    if unit in policy.COMPATIBILITY:
        case = interface_module().build(unit)
        return case.source, getattr(case, 'knowledge', None), case
    if unit == policy.QUALIFICATION:
        q = freeze['qualification']
        if q is None:
            raise ValueError('priority_qualification_materials_missing')
        if plan_link.WINDOW in freeze:
            incremental.latest(freeze).verify_materials(q)
        elif 'source_edges_successor' in freeze:
            source_edges_qualification(q)
        elif 'selection_successor' in freeze:
            selection_qualification(q)
        source = Source(freeze['environment'], q['case_path'])
        if source.version != q['source_version']:
            raise ValueError('priority_qualification_changed')
        return source, load_knowledge(q['knowledge']), None
    if unit != policy.FULL:
        raise ValueError('priority_unit_invalid')
    source = Source(freeze['environment'])
    if source.version != freeze['source_version']:
        raise ValueError('priority_environment_changed')
    return source, load_knowledge(freeze['knowledge']), None


def manifest_for(ledger, freeze, unit, source, knowledge, case=None):
    result = copy.deepcopy(case.manifest) if case else {
        'relation_reasoning': 'relation-reasoning-v2', 'requirement_analysis': True,
        'requirement_traceability': True, 'clause_drafting': True, 'clause_requirement_review': True,
        'analysis_reference_mode': 'field_pointer_v2', 'condition_review_mode': 'counterexample_host_disposition_v2',
        'validation_scope': {'deep_clause_ids': ['S1', 'S2']},
        'reference_delivery': {'version': 'reference-delivery-v1', 'arm': 'B', 'document_id': 'analysis-method',
                               'document_sha256': digest(knowledge.documents['analysis-method'])},
        'knowledge': {'session': knowledge.identity, 'max_calls': 3}, 'contract_repair': 'contract-repair-v1'}
    if unit == policy.FULL:
        result.update(gate_a_delivery=delivery.VERSION, execute_approved_plan=True,
                      independent_acceptance_required=True, recovery_review='requirement-recovery-v1')
    if 'audit_successor' in freeze and case is None:
        result['audit_policy'] = 'action-audit-v2'
    if 'mapping_successor' in freeze and case is None:
        result['mapping_policy'] = 'mapping-groups-v1'
    if 'reference_successor' in freeze and case is None:
        result['reference_policy'] = 'requirement-anchors-v1'
    if 'staging_successor' in freeze and case is None:
        result['relation_reasoning'] = 'relation-reasoning-v3'
    if 'representation_successor' in freeze and case is None:
        result['normal_source_review'] = 'normal-source-review-v1'
        result['relation_representation'] = (incremental.REPRESENTATION if incremental.WINDOW in freeze else 'shared-context-source-edges-v3'
            if 'source_edges_successor' in freeze else 'shared-context-selections-v2'
            if 'selection_successor' in freeze else 'shared-context-fields-v1')
    result.update(plan=copy.deepcopy(ledger.plan), code=freeze['code'], source_version=source.version,
        budget_window=unit, model_config=runtime.expected_config(policy.SCHEDULES[unit][0]),
        priority_workflow_freeze=digest(freeze))
    return result


def bind_context(ledger, freeze, store, unit, *, transport=None):
    from ada.state import audit_text_successor_bridge as successor
    from ada.state import mapping_successor_bridge as mapping_successor
    from ada.state import reference_successor_bridge as reference_successor
    from ada.domain.action_audit import policy_from_manifest
    from ada.state import staging_successor_bridge as staging_successor
    from ada.state import representation_successor_bridge as representation_successor
    from ada.state import selection_successor_bridge as selection_successor
    from ada.state import source_edges_successor_bridge as source_edges_successor
    incremental_historical = incremental.WINDOW in freeze and store.run_id in incremental.PINS
    effective_freeze = incremental.old_freeze() if incremental_historical else freeze
    plan_link_historical = plan_link.WINDOW in effective_freeze and store.run_id in plan_link.PINS
    if plan_link_historical:
        effective_freeze = plan_link.old_freeze()
    source_edges_historical = 'source_edges_successor' in effective_freeze and store.run_id in source_edges_successor.PINS
    if source_edges_historical:
        effective_freeze = effective_freeze['source_edges_successor']['old_freeze']
    selection_historical = 'selection_successor' in effective_freeze and store.run_id in selection_successor.PINS
    if selection_historical:
        effective_freeze = effective_freeze['selection_successor']['old_freeze']
    representation_historical = ('representation_successor' in effective_freeze
                                 and store.run_id in representation_successor.PINS)
    if representation_historical:
        effective_freeze = effective_freeze['representation_successor']['old_freeze']
    staging_historical = 'staging_successor' in effective_freeze and store.run_id in staging_successor.PINS
    if staging_historical:
        effective_freeze = effective_freeze['staging_successor']['old_freeze']
    reference_historical = 'reference_successor' in effective_freeze and store.run_id in reference_successor.PINS
    if reference_historical:
        effective_freeze = effective_freeze['reference_successor']['old_freeze']
    mapping_historical = 'mapping_successor' in effective_freeze and store.run_id in mapping_successor.PINS
    if mapping_historical:
        effective_freeze = effective_freeze['mapping_successor']['old_freeze']
    historical = 'audit_successor' in effective_freeze and store.run_id in successor.PINS
    if historical:
        effective_freeze = effective_freeze['audit_successor']['old_freeze']
    source, knowledge, case = materials(effective_freeze, unit)
    adapter = ReadinessModel(configuration(unit), transport or HTTPSJSONTransport())
    adapter.interface_version = 'thin-contract-v1'
    saved = runtime._manifest(ledger, store.run_id)
    adapter.bind_audit_policy(policy_from_manifest(saved))
    from ada.domain.mapping_representation import policy_from_manifest as mapping_from_manifest
    adapter.bind_mapping_policy(mapping_from_manifest(saved))
    from ada.domain.reference_policy import policy_from_manifest as reference_from_manifest
    adapter.bind_reference_policy(reference_from_manifest(saved))
    if knowledge is not None:
        adapter.bind_knowledge(knowledge)
    if case is not None:
        interface_module().configure_adapter(adapter, unit)
    bound = 'bound_recovery' in freeze and store.run_id == policy.BOUND_PARENT.split(':')[0]
    model = StageAccountedModel(adapter, ledger, store.run_id, lambda: runtime._authorized(ledger),
        allow_contract_repair_send=bound or unit in (policy.QUALIFICATION, policy.FULL))
    model.bind_repair_store(store)
    if historical or mapping_historical or reference_historical or staging_historical or representation_historical or selection_historical or source_edges_historical or plan_link_historical or incremental_historical:
        from types import SimpleNamespace
        expected = manifest_for(SimpleNamespace(plan=saved['plan']), effective_freeze,
                                unit, source, knowledge, case)
        pins = (incremental.PINS if incremental_historical else plan_link.PINS if plan_link_historical else
                source_edges_successor.PINS if source_edges_historical else
                selection_successor.PINS if selection_historical else
                representation_successor.PINS if representation_historical else
                staging_successor.PINS if staging_historical else
                reference_successor.PINS if reference_historical else
                mapping_successor.PINS if mapping_historical else successor.PINS)
        if digest(saved) != pins[store.run_id]['manifest_sha256']:
            raise ValueError('priority_historical_manifest_changed')
    else:
        expected = manifest_for(ledger, freeze, unit, source, knowledge, case)
    if 'bound_recovery' in effective_freeze:
        from ada.state import bound_reference_bridge as bridge
        if store.run_id in bridge.PINS:
            expected = bridge.preserved_manifest(ledger, effective_freeze, store.run_id, case)
    if runtime._manifest(ledger, store.run_id) != expected:
        raise ValueError('priority_registered_manifest_changed')
    state = store.load()
    if state and state.get('manifest') != (case.manifest if bound else expected):
        raise ValueError('priority_checkpoint_manifest_changed')
    admission.bind(ledger, store.run_id, source=source, store=store, model=model,
                   knowledge=knowledge, interface_check=case.check if case else None)
    return {'source': source, 'knowledge': knowledge, 'case': case, 'model': model, 'store': store, 'manifest': expected}


def rebind_runs(ledger, freeze, runs, *, transport=None, validate=True, readonly=False):
    """Reconstruct all host callbacks from code, never from a serialized callable."""
    from ada.state import selection_successor_bridge as selection_successor
    from ada.state import source_edges_successor_bridge as source_edges_successor
    contexts = {}
    try:
        for run_id, body in ledger.db.execute('SELECT id,manifest FROM runs ORDER BY rowid').fetchall():
            saved = json.loads(body); unit = saved.get('budget_window')
            if unit not in policy.UNITS:
                continue
            from ada.state import audit_text_successor_bridge as successor
            from ada.state import mapping_successor_bridge as mapping_successor
            from ada.state import reference_successor_bridge as reference_successor
            key = (policy.RETIRED_QUALIFICATION if 'audit_successor' in freeze
                   and run_id == successor.FAILED_QUALIFICATION else unit)
            if 'mapping_successor' in freeze and run_id == mapping_successor.FAILED_QUALIFICATION:
                key = policy.MAPPING_RETIRED_QUALIFICATION
            if 'reference_successor' in freeze and run_id == reference_successor.FAILED_QUALIFICATION:
                key = policy.REFERENCE_RETIRED_QUALIFICATION
            from ada.state import staging_successor_bridge as staging_successor
            if 'staging_successor' in freeze and run_id == staging_successor.FAILED_QUALIFICATION:
                key = policy.STAGING_RETIRED_QUALIFICATION
            from ada.state import representation_successor_bridge as representation_successor
            if 'representation_successor' in freeze and run_id == representation_successor.FAILED_QUALIFICATION:
                key = policy.REPRESENTATION_RETIRED_QUALIFICATION
            if 'selection_successor' in freeze and run_id == selection_successor.FAILED_QUALIFICATION:
                key = policy.SELECTION_RETIRED_QUALIFICATION
            if 'source_edges_successor' in freeze and run_id == source_edges_successor.FAILED_QUALIFICATION:
                key = policy.SOURCE_EDGES_RETIRED_QUALIFICATION
            if plan_link.WINDOW in freeze and run_id == plan_link.FAILED_QUALIFICATION:
                key = plan_link.RETIRED
            if incremental.WINDOW in freeze and run_id == incremental.FAILED_QUALIFICATION:
                key = incremental.RETIRED
            if key in contexts:
                raise ValueError('priority_run_restart_forbidden')
            historical = (('audit_successor' in freeze and run_id in successor.PINS)
                          or ('mapping_successor' in freeze and run_id in mapping_successor.PINS)
                          or ('reference_successor' in freeze and run_id in reference_successor.PINS)
                          or ('staging_successor' in freeze and run_id in staging_successor.PINS)
                          or ('representation_successor' in freeze and run_id in representation_successor.PINS)
                          or ('selection_successor' in freeze and run_id in selection_successor.PINS)
                          or ('source_edges_successor' in freeze and run_id in source_edges_successor.PINS)
                          or (plan_link.WINDOW in freeze and run_id in incremental.latest(freeze).PINS))
            store = (ReadOnlyReadinessStore(runs, run_id) if readonly or historical
                     else ReadinessStore(runs, run_id))
            try:
                contexts[key] = bind_context(ledger, freeze, store, unit, transport=transport)
            except Exception:
                store.close()
                raise
        if not validate:
            return contexts
        if plan_link.WINDOW in freeze:
            incremental.latest(freeze).bind(ledger, freeze, contexts)
        elif 'source_edges_successor' in freeze:
            source_edges_successor.bind(ledger, freeze, contexts)
        elif 'selection_successor' in freeze:
            selection_successor.bind(ledger, freeze, contexts)
        elif 'representation_successor' in freeze:
            representation_successor.bind(ledger, freeze, contexts)
        elif 'staging_successor' in freeze:
            staging_successor.bind(ledger, freeze, contexts)
        elif 'reference_successor' in freeze:
            reference_successor.bind(ledger, freeze, contexts)
        elif 'mapping_successor' in freeze:
            mapping_successor.bind(ledger, freeze, contexts)
        elif 'audit_successor' in freeze:
            successor.bind(ledger, freeze, contexts)
        elif 'bound_recovery' in freeze:
            from ada.state import bound_reference_bridge as bridge
            bridge.bind(ledger, freeze, contexts)
        runtime._checked(ledger)
        runtime._admissions(ledger)
        for ctx in contexts.values():
            if ctx['case'] is None:
                continue
            records = [e for e in ctx['store'].events() if e['kind'] == 'priority_interface_checked']
            if records:
                # Recompute every completed interface, including failed ones;
                # a settled paid response alone is not a successful interface.
                if 'bound_recovery' in freeze and ctx['store'].run_id == policy.BOUND_PARENT.split(':')[0]:
                    admission.bound_interface_result(ledger, require_success=False)
                else:
                    admission.record_interface_check(ledger, ctx['store'].run_id, ctx['case'].envelope)
        return contexts
    except Exception:
        for ctx in contexts.values():
            ctx['store'].close()
        raise



def source_edges_report_only(checkpoint, manifest=None):
    """Match readiness.run's pre-graph report paths; they cannot call a model."""
    return bool(checkpoint.get('done') or checkpoint.get('pending_effect') or (
        (checkpoint.get('manifest',{}) if manifest is None else manifest).get('execute_approved_plan')
        and checkpoint.get('phase')=='reporting' and checkpoint.get('acceptance')
        and checkpoint.get('stop_reason') in {'DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING',
            'ACCEPTANCE_NOT_SATISFIED','REQUIREMENT_ACCEPTANCE_COMPLETE',
            'PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED'}))


def require_source_edges_paid_resume(checkpoint, events, *, ledger=None, allow_local_report=False):
    """Check checkpoint and already committed stops before any new request."""
    from ada.state import readiness_recovery as recovery, relation_reasoning as relations
    if allow_local_report and source_edges_report_only(checkpoint):
        return
    resumable = {None, 'PAUSED_CHECKPOINT', 'WAITING_INDEPENDENT_ACCEPTANCE_REVIEW',
                 recovery.WAITING, delivery.WAITING}
    actions={e['id']:e['payload'] for e in events if e['kind']=='action'}
    denials=[e for e in events if e['kind']=='gate' and e['payload'].get('allowed') is False]
    durable_stop=(any(e['kind']=='model_error' or (e['kind']=='contract_repair_stopped' and e['payload'].get('terminal')) for e in events)
        or any(e['kind']=='execution' and e['payload'].get('success') is False
            and (e['payload'].get('category')=='ACCESS_BLOCKED' or relations.enabled(checkpoint)) for e in events)
        or len({e['payload'].get('action_id') for e in denials})>=2 or any(actions.get(e['payload'].get('action_id'),{}).get('origin')=='parent_query_revalidation' for e in denials))
    if (source_edges_report_only(checkpoint) or checkpoint.get('stop_reason') not in resumable or durable_stop):
        raise ValueError('source_edges_paid_resume_stopped')
    # A claimed correction cannot be sent again. Reuse its existing settled-child
    # check before loading credentials, including the claim/reservation crash gap.
    from ada.state import contract_repair_session as repair
    for event in events:
        if event['kind'] == 'contract_repair_claimed':
            claim = event['payload']
            if ledger is None:
                raise ValueError('source_edges_paid_resume_stopped')
            try:
                repair._checked_child(ledger, ledger.request(claim['parent_request_id']),
                                      claim['repair_request_id'], claim['repair_payload_sha256'])
            except (repair.ContractRepairError, KeyError, TypeError):
                raise ValueError('source_edges_paid_resume_stopped') from None


@contextmanager
def session(root, stage, freeze_path, runs, *, execute=False, mutate=False, run_unit=None, resume=False):
    if mutate:
        if not execute:
            raise PermissionError('priority_explicit_execute_required')
        runtime._authorized()  # BEFORE any writer, run directory, key or transport.
    freeze = load_freeze(root, freeze_path)
    if mutate and blockers(freeze):
        raise ValueError(blockers(freeze)[0])
    selected = 'selection_successor' in freeze
    edged = 'source_edges_successor' in freeze
    window = 'source_edges_successor' if edged else 'selection_successor'
    linked = plan_link.WINDOW in freeze
    if linked:
        layer = incremental.latest(freeze)
        window = layer.WINDOW
        if run_unit is not None and run_unit != policy.QUALIFICATION:
            raise ValueError('plan_link_qualification_only')
    if mutate and selected and Path(runs).resolve() != runtime.SELECTION_RUNS_DIRECTORY.resolve():
        raise PermissionError('selection_successor_original_runs_required')
    if mutate and selected and (Path(stage) / 'gate-a-issue30.sqlite').resolve() != runtime.SELECTION_LEDGER_PATH.resolve():
        raise PermissionError('selection_successor_original_ledger_required')
    if mutate and selected and run_unit is not None and not resume:
        runtime.require_selection_credential(configuration(run_unit).credential_ref)
    reader = ReadOnlyLedger(stage)
    launch_review = None
    try:
        old_plan = reader.plan
        if mutate and selected:
            if window in old_plan:
                if linked:
                    runtime._plan_link_authorized(reader, layer)
                else:
                    (runtime._source_edges_authorized if edged else runtime._selection_authorized)(reader)
                launch_review = old_plan[window]['launch_review']
                if launch_review['code_sha256'] != digest(freeze['code']):
                    raise PermissionError('selection_successor_launch_review_changed')
            else:
                if run_unit != policy.QUALIFICATION or resume:
                    raise PermissionError('selection_successor_first_qualification_start_required')
                launch_review = require_selection_review(root, freeze['code'], source_edges=edged, freeze=freeze)
        if old_plan.get('version') != runtime.VERSION and runtime.snapshot(reader) != freeze['prior_snapshot']:
            raise ValueError('priority_original_ledger_changed')
    finally:
        reader.close()
    if old_plan.get('version') != runtime.VERSION and not mutate:
        raise ValueError('priority_paid_window_not_started')
    ledger = StageLedger(stage, old_plan) if mutate else ReadOnlyLedger(stage)
    contexts = {}
    try:
        if 'source_edges_successor' in freeze:
            from ada.state import source_edges_successor_bridge as bridge
            if linked:
                bridge = layer
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if window not in old_plan:
                if runtime.snapshot(ledger) != freeze[window]['prior_snapshot']:
                    raise ValueError('source_edges_successor_original_ledger_changed')
                proposed = runtime.upgrade_source_edges_successor_plan(
                    old_plan, freeze[window]['prior_snapshot'], receipt, launch_review, plan_links=linked, layer=bridge)
                if mutate: ledger.amend_plan(proposed, layer.AUTHORIZATION if linked else runtime.SOURCE_EDGES_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            if mutate and resume and run_unit is not None and run_unit in contexts:
                require_source_edges_paid_resume(contexts[run_unit]['store'].load() or {},
                    contexts[run_unit]['store'].events(), ledger=ledger,
                    allow_local_report=not os.environ.get(configuration(run_unit).credential_ref[4:]))
            yield ledger, freeze, contexts
            return
        if 'selection_successor' in freeze:
            from ada.state import selection_successor_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'selection_successor' not in old_plan:
                if runtime.snapshot(ledger) != freeze['selection_successor']['prior_snapshot']:
                    raise ValueError('selection_successor_original_ledger_changed')
                proposed = runtime.upgrade_selection_successor_plan(
                    old_plan, freeze['selection_successor']['prior_snapshot'], receipt, launch_review)
                if mutate: ledger.amend_plan(proposed, runtime.SELECTION_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            yield ledger, freeze, contexts
            return
        if 'representation_successor' in freeze:
            from ada.state import representation_successor_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'representation_successor' not in old_plan:
                if runtime.snapshot(ledger) != freeze['representation_successor']['prior_snapshot']:
                    raise ValueError('representation_successor_original_ledger_changed')
                proposed = runtime.upgrade_representation_successor_plan(old_plan, freeze['representation_successor']['prior_snapshot'], receipt)
                if mutate: ledger.amend_plan(proposed, runtime.REPRESENTATION_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            yield ledger, freeze, contexts
            return
        if 'staging_successor' in freeze:
            from ada.state import staging_successor_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'staging_successor' not in old_plan:
                if runtime.snapshot(ledger) != freeze['staging_successor']['prior_snapshot']:
                    raise ValueError('staging_successor_original_ledger_changed')
                proposed = runtime.upgrade_staging_successor_plan(old_plan, freeze['staging_successor']['prior_snapshot'], receipt)
                if mutate: ledger.amend_plan(proposed, runtime.STAGING_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            yield ledger, freeze, contexts
            return
        if 'reference_successor' in freeze:
            from ada.state import reference_successor_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'reference_successor' not in old_plan:
                if runtime.snapshot(ledger) != freeze['reference_successor']['prior_snapshot']:
                    raise ValueError('reference_successor_original_ledger_changed')
                proposed = runtime.upgrade_reference_successor_plan(old_plan, freeze['reference_successor']['prior_snapshot'], receipt)
                if mutate: ledger.amend_plan(proposed, runtime.REFERENCE_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            yield ledger, freeze, contexts
            return
        if 'mapping_successor' in freeze:
            from ada.state import mapping_successor_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'mapping_successor' not in old_plan:
                if runtime.snapshot(ledger) != freeze['mapping_successor']['prior_snapshot']:
                    raise ValueError('mapping_successor_original_ledger_changed')
                proposed = runtime.upgrade_mapping_successor_plan(old_plan, freeze['mapping_successor']['prior_snapshot'], receipt)
                if mutate: ledger.amend_plan(proposed, runtime.MAPPING_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            yield ledger, freeze, contexts
            return
        if 'audit_successor' in freeze:
            from ada.state import audit_text_successor_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'audit_text_successor' not in old_plan:
                if runtime.snapshot(ledger) != freeze['audit_successor']['prior_snapshot']:
                    raise ValueError('audit_successor_original_ledger_changed')
                proposed = runtime.upgrade_audit_successor_plan(old_plan, freeze['audit_successor']['prior_snapshot'], receipt)
                if mutate: ledger.amend_plan(proposed, runtime.AUDIT_AUTHORIZATION)
            # Historical journals stay read-only. Only new active journals may
            # receive state/review records; no old unused slot can be consumed.
            runtime._checked(ledger)
            runtime._admissions(ledger)
            yield ledger, freeze, contexts
            return
        if 'bound_recovery' in freeze:
            from ada.state import bound_reference_bridge as bridge
            contexts = rebind_runs(ledger, freeze, runs, validate=False, readonly=not mutate)
            receipt = bridge.bind(ledger, freeze, contexts)
            if 'bound_reference_recovery' not in old_plan:
                if runtime.snapshot(ledger) != freeze['bound_recovery']['prior_snapshot']:
                    raise ValueError('priority_bound_original_ledger_changed')
                proposed = runtime.upgrade_bound_recovery_plan(old_plan, freeze['bound_recovery']['prior_snapshot'], receipt)
                if mutate: ledger.amend_plan(proposed, runtime.BOUND_AUTHORIZATION)
            runtime._checked(ledger)
            runtime._admissions(ledger)
            if 'bound_reference_recovery' in ledger.plan:
                admission.bound_interface_result(ledger, require_success=False)
            for ctx in contexts.values():
                if ctx['case'] is None or ctx['store'].run_id == policy.BOUND_PARENT.split(':')[0]:
                    continue
                if any(e['kind'] == 'priority_interface_checked' for e in ctx['store'].events()):
                    admission.record_interface_check(ledger, ctx['store'].run_id, ctx['case'].envelope)
            yield ledger, freeze, contexts
            return
        if old_plan.get('version') != runtime.VERSION:
            ledger.amend_plan(runtime.upgrade_plan(old_plan, freeze['prior_snapshot']), runtime.AUTHORIZATION)
        if mutate:
            runtime._authorized(ledger)
        contexts = rebind_runs(ledger, freeze, runs)
        yield ledger, freeze, contexts
    finally:
        for ctx in contexts.values():
            ctx['store'].close()
        ledger.close()


def execute_unit(root, stage, freeze_path, runs, unit, *, execute=False, resume=False):
    from ada.cli_gate_a import git, runner, save_report
    from ada.state.readiness_review import registered_acceptance_review
    if not execute:
        raise PermissionError('priority_explicit_execute_required')
    runtime._authorized()
    if git(root, 'status', '--porcelain'):
        raise ValueError('formal_run_requires_committed_clean_code')
    with session(root, stage, freeze_path, runs, execute=execute, mutate=True,
                 run_unit=unit, resume=resume) as (ledger, freeze, contexts):
        for ctx in contexts.values():
            for event in ctx['store'].events():
                if event['kind'] != 'priority_interface_checked' or not event['payload']['checks']['errors']:
                    continue
                bound = 'bound_recovery' in freeze and ctx['store'].run_id == policy.BOUND_PARENT.split(':')[0]
                if not bound:
                    raise ValueError('priority_interface_contract_rejected')
                if unit != policy.COMPATIBILITY[3]:
                    admission.bound_interface_result(ledger, require_success=True)
        if resume != (unit in contexts):
            raise ValueError('priority_existing_run_requires_resume' if unit in contexts else 'priority_resume_run_missing')
        if unit not in contexts:
            for previous in policy.UNITS[:policy.UNITS.index(unit)]:
                if previous in policy.COMPATIBILITY:
                    ctx = contexts.get(previous)
                    if ctx is None or not any(e['kind'] == 'priority_interface_checked' for e in ctx['store'].events()):
                        raise ValueError('priority_prior_interface_check_required')
            source, knowledge, case = materials(freeze, unit)
            manifest = manifest_for(ledger, freeze, unit, source, knowledge, case)
            runtime.register(ledger, manifest)  # Check before allocating a new journal.
            store = ReadinessStore(runs)
            try:
                ledger.register_run(store.run_id, manifest, store=store)
                contexts[unit] = bind_context(ledger, freeze, store, unit)
            except Exception:
                store.close()
                raise
        ctx = contexts[unit]; store = ctx['store']; model = ctx['model']
        if resume and 'selection_successor' in freeze:
            checkpoint = store.load() or {}
            # Match the frozen readiness.run() paths that return before the graph.
            pending_report = source_edges_report_only(checkpoint, ctx['manifest'])
            pending_validation = bool(checkpoint.get('artifact')) and not checkpoint.get('acceptance')
            pending_preparation = (ctx['manifest'].get('execute_approved_plan') and checkpoint.get('plan')
                and checkpoint.get('approval')
                and not checkpoint.get('artifact'))
            pending_requirement_review = (checkpoint.get('phase') == delivery.PHASE
                and (not checkpoint.get('delivery_snapshot')
                     or delivery._registered(checkpoint, store.events()) is None))
            from ada.state import readiness_recovery as recovery
            pending_recovery_review = (recovery.enabled(checkpoint)
                and checkpoint.get('recovery_request') and not checkpoint.get('plan')
                and recovery.registered(ctx['source'], checkpoint, store) is None)
            if not (checkpoint.get('done') or checkpoint.get('pending_effect') or pending_report
                    or pending_validation or pending_preparation or pending_requirement_review
                    or pending_recovery_review):
                # An active resume can advance from local replay to a new request.
                runtime.require_selection_credential(configuration(unit).credential_ref)
                runtime.require_selection_execution(ledger)
        if ctx['case']:
            envelope = copy.deepcopy(ctx['case'].envelope)
            role = 'owner' if envelope['role'] == 'planning_owner' else 'ada'
            if 'bound_recovery' in freeze and store.run_id == policy.BOUND_PARENT.split(':')[0]:
                execute_bound_recovery(ledger, freeze, contexts, ctx)
            else:
                model.propose(envelope, f'{store.run_id}:{role}:0', 'priority-interface')
                admission.record_interface_check(ledger, store.run_id, envelope)
                checked = [e for e in store.events() if e['kind'] == 'priority_interface_checked']
                if checked[0]['payload']['checks']['errors']:
                    raise ValueError('priority_interface_contract_rejected')
            if unit == policy.COMPATIBILITY[-1]:
                runtime.record_admission(ledger, 'interfaces')
            result = {'status': 'INTERFACE_CHECK_RECORDED', 'gate_a_pass': False}
        else:
            tools = ReadinessTools(ctx['source'], runner(store.directory / 'sandbox') if unit == policy.FULL else None,
                                   owner_model=model, knowledge=ctx['knowledge'])
            result = run(ctx['source'], model, tools, store, ctx['manifest'],
                         acceptance_review=registered_acceptance_review)
            save_report(store.directory, result)
            if (unit == policy.QUALIFICATION
                    and result.get('stop_reason') == 'RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'):
                admission.qualification_packet(ledger)
        return dict(result, run_id=store.run_id, stage_usage=ledger.usage())


def execute_bound_recovery(ledger, freeze, contexts, ctx):
    from ada.state import bound_reference_bridge as bridge
    from ada.state import priority_interface_recovery as recovery
    from ada.domain.contracts import Action
    case, model = ctx['case'], ctx['model']
    rid = policy.BOUND_PARENT
    # Rebuild the entire real child before any claim or request reservation.
    bound_capacity(ctx)
    model.model.bind_thin_request(rid)
    payload = model.model.project(copy.deepcopy(case.envelope))
    original = model.original_request_reader(rid, case.envelope)
    action = Action.parse(json.loads(original['host_interpretation']['raw']))
    binding = bridge.initialization_binding(ledger, case)
    recovery.initialize(ctx['store'], case, binding, ledger=ledger,
                        original_payload=payload, original_action=action)
    def live_check(envelope):
        if envelope != case.envelope: raise ValueError('priority_bound_envelope_changed')
        bridge.bind(ledger, freeze, contexts)
        recovery.initialize(ctx['store'], case, binding, ledger=ledger,
                            original_payload=payload, original_action=action)
        return True
    model.propose_checked(copy.deepcopy(case.envelope), rid, ledger.request(rid)['requirement_id'],
        host_validate=recovery.full_host_validator(case), live_check=live_check,
        repair_tools={action.tool})
    admission.record_bound_interface_recovery(ledger)


def review_context(contexts, kind):
    unit = policy.QUALIFICATION if kind == 'qualification' else policy.FULL
    if unit not in contexts:
        raise ValueError('priority_review_run_missing')
    return contexts[unit]


def review(ledger, contexts, kind, operation, *, output=None, task_id=None, report=None,
           report_sha256=None, candidate=None, mappings=None, revision=0,
           previous_report_sha256=None, revision_basis=None, review_input_receipt=None):
    from ada.state import readiness_review as acceptance
    from ada.state import readiness_recovery as recovery
    from ada.domain.acceptance_plan import build_acceptance_candidate
    ctx = review_context(contexts, kind); source = ctx['source']; store = ctx['store']
    source.check_unchanged()
    if ctx['knowledge'] is not None:
        from ada.adapters.knowledge import KNOWLEDGE_TOOLS
        ctx['knowledge'].check_current()
        for evidence in (store.load() or {}).get('evidence', []):
            if evidence['tool'] in KNOWLEDGE_TOOLS or evidence['observation'].get('knowledge_session'):
                ctx['knowledge'].validate_observation(evidence['observation'])
    kwargs = {'knowledge': ctx['knowledge'], 'original_request_reader': ctx['model'].original_request_reader}
    if operation == 'export':
        if kind == 'qualification':
            packet = admission.qualification_packet(ledger, read_only=True)
        elif kind == 'requirements':
            packet = delivery.review_packet(source, store, **kwargs)
        elif kind == 'recovery':
            packet = recovery.packet(source, store.load())
        else:
            packet = acceptance.review_packet(source, store.load())
        write_new(output, packet)
        return {'exported': str(output), 'model_api_calls': 0}
    if operation == 'candidate':
        if kind != 'acceptance':
            raise ValueError('priority_candidate_only_for_acceptance')
        state = store.load(); acceptance.review_packet(source, state)
        value = build_acceptance_candidate(source, state['requirements'], state['plan'], json.loads(read_bytes(mappings)))
        write_new(output, value)
        return {'candidate_id': value['id'], 'model_api_calls': 0}
    if operation == 'admit' and kind == 'qualification':
        runtime.record_admission(ledger, 'qualification')
        return {'qualification_admitted': True, 'gate_a_pass': False, 'model_api_calls': 0}
    if not task_id:
        raise ValueError('priority_external_review_task_required')
    if operation == 'begin':
        if kind == 'qualification':
            event = admission.begin_review(ledger, task_id, revision=revision,
                previous_report_sha256=previous_report_sha256,
                revision_basis=json.loads(read_bytes(revision_basis)) if revision_basis else None)
        elif kind == 'requirements':
            event = delivery.begin_review(source, store, task_id, **kwargs)
        elif kind == 'recovery':
            event = recovery.begin(source, store, task_id)
        else:
            event = acceptance.begin_review(source, store, json.loads(read_bytes(candidate)), task_id)
    elif operation == 'complete':
        raw = read_bytes(report)
        if kind == 'qualification':
            event = admission.complete_review(ledger, task_id, raw, expected_report_sha256=report_sha256,
                input_receipt=json.loads(read_bytes(review_input_receipt)) if review_input_receipt else None)
        elif kind == 'requirements':
            event = delivery.complete_review(source, store, task_id, raw, expected_report_sha256=report_sha256, **kwargs)
        elif kind == 'recovery':
            event = recovery.complete(source, store, task_id, raw, report_sha256)
        else:
            event = acceptance.complete_review(source, store, task_id, raw, expected_report_sha256=report_sha256)
    else:
        raise ValueError('priority_review_operation_invalid')
    return {'review_event': event, 'gate_a_pass': False, 'model_api_calls': 0}


def export_stages(contexts, unit, output):
    if unit not in contexts:
        raise ValueError('priority_run_missing')
    ctx = contexts[unit]; state = ctx['store'].load()
    if not state:
        raise ValueError('priority_checkpoint_required')
    keys = ('phase', 'stop_reason', 'last_error', 'model_calls', 'tool_calls', 'owner_calls',
            'requirements', 'relation_plan', 'relation_initial_draft', 'relation_mappings',
            'relation_critique', 'relation_dispositions', 'relation_versions')
    value = {'version': VERSION, 'run_id': ctx['store'].run_id, 'manifest_sha256': digest(ctx['manifest']),
             'host_diagnostic_only': True, 'gate_a_pass': False,
             'stages': {k: state[k] for k in keys if k in state}}
    write_new(output, value)
    return {'exported': str(output), 'model_api_calls': 0}


def main(argv=None):
    from ada.cli_gate_a import project_root, shared_stage
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['prepare', 'prepare-recovery', 'prepare-audit-successor', 'prepare-mapping-successor', 'prepare-reference-successor', 'prepare-staging-successor', 'prepare-representation-successor', 'prepare-selection-successor', 'prepare-source-edges-successor', 'prepare-plan-link-successor', 'prepare-incremental-successor', 'preflight', 'run', 'review', 'export-stages'])
    parser.add_argument('--freeze', type=Path, required=True)
    parser.add_argument('--runs', type=Path, default=Path('.local/gate-a/priority-runs'))
    parser.add_argument('--unit', choices=policy.UNITS)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--previous-freeze', type=Path)
    for name in ('environment', 'corpus', 'grants', 'qualification-case', 'qualification-corpus',
                 'qualification-grants', 'output', 'report', 'candidate', 'mappings', 'revision-basis', 'review-input-receipt'):
        parser.add_argument('--' + name, type=Path)
    parser.add_argument('--enterprise')
    parser.add_argument('--kind', choices=['qualification', 'requirements', 'recovery', 'acceptance'])
    parser.add_argument('--review-operation', choices=['export', 'candidate', 'begin', 'complete', 'admit'])
    parser.add_argument('--task-id')
    parser.add_argument('--report-sha256')
    parser.add_argument('--revision', type=int, default=0)
    parser.add_argument('--previous-report-sha256')
    args = parser.parse_args(argv)
    root = project_root(); stage = shared_stage(root)
    if args.operation in ('prepare-representation-successor', 'prepare-selection-successor', 'prepare-source-edges-successor', 'prepare-plan-link-successor', 'prepare-incremental-successor'):
        if not all((args.previous_freeze, args.qualification_case, args.qualification_corpus, args.qualification_grants)):
            parser.error(args.operation + ' requires previous-freeze and qualification case/corpus/grants')
        result = prepare_representation_successor(root, stage, args.freeze, args.previous_freeze, args.runs,
            case=args.qualification_case, corpus=args.qualification_corpus, grants=args.qualification_grants,
            selection=args.operation == 'prepare-selection-successor',
            source_edges=args.operation == 'prepare-source-edges-successor',
            plan_links=args.operation == 'prepare-plan-link-successor',
            incremental_case=args.operation == 'prepare-incremental-successor')
    elif args.operation == 'prepare-staging-successor':
        if not args.previous_freeze: parser.error('prepare-staging-successor requires --previous-freeze')
        result = prepare_staging_successor(root, stage, args.freeze, args.previous_freeze, args.runs)
    elif args.operation == 'prepare-reference-successor':
        if not args.previous_freeze: parser.error('prepare-reference-successor requires --previous-freeze')
        result = prepare_reference_successor(root, stage, args.freeze, args.previous_freeze, args.runs)
    elif args.operation == 'prepare-mapping-successor':
        if not args.previous_freeze: parser.error('prepare-mapping-successor requires --previous-freeze')
        result = prepare_mapping_successor(root, stage, args.freeze, args.previous_freeze, args.runs)
    elif args.operation == 'prepare-audit-successor':
        if not args.previous_freeze: parser.error('prepare-audit-successor requires --previous-freeze')
        result = prepare_audit_successor(root, stage, args.freeze, args.previous_freeze, args.runs)
    elif args.operation == 'prepare-recovery':
        if not args.previous_freeze: parser.error('prepare-recovery requires --previous-freeze')
        result = prepare_recovery(root, stage, args.freeze, args.previous_freeze, args.runs)
    elif args.operation == 'prepare':
        if not all((args.environment, args.corpus, args.grants, args.enterprise)):
            parser.error('prepare requires environment, corpus, grants and enterprise')
        result = prepare(root, stage, args.freeze, environment=args.environment, corpus=args.corpus,
            grants=args.grants, enterprise=args.enterprise, qualification_case=args.qualification_case,
            qualification_corpus=args.qualification_corpus, qualification_grants=args.qualification_grants)
    elif args.operation == 'preflight':
        result = preflight(root, stage, args.freeze, args.runs)
    elif args.operation == 'run':
        if not args.unit:
            parser.error('run requires --unit')
        result = execute_unit(root, stage, args.freeze, args.runs, args.unit,
                              execute=args.execute, resume=args.resume)
    else:
        if args.operation == 'review' and (not args.kind or not args.review_operation):
            parser.error('review requires --kind and --review-operation')
        if args.operation == 'export-stages' and (not args.unit or not args.output):
            parser.error('export-stages requires --unit and --output')
        # Review mutations have no model calls, but only an existing, authorized
        # window may receive operator review records; exports use read-only SQL.
        mutate = args.operation == 'review' and args.review_operation in {'begin', 'complete', 'admit'}
        with session(root, stage, args.freeze, args.runs, execute=args.execute, mutate=mutate) as (ledger, _, contexts):
            if args.operation == 'export-stages':
                result = export_stages(contexts, args.unit, args.output)
            else:
                result = review(ledger, contexts, args.kind, args.review_operation, output=args.output,
                    task_id=args.task_id, report=args.report, report_sha256=args.report_sha256,
                    candidate=args.candidate, mappings=args.mappings, revision=args.revision,
                    previous_report_sha256=args.previous_report_sha256, revision_basis=args.revision_basis,
                    review_input_receipt=args.review_input_receipt)
    print(json.dumps(result, ensure_ascii=False))
    # Console entry points pass this value to sys.exit(). JSON belongs on stdout;
    # successful command execution is separate from the reported admission state.
    return 0
