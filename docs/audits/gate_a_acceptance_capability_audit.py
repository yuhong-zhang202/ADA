#!/usr/bin/env python3
"""Read-only capability audit of the authorized manufacturing snapshot.

Reads exactly the eleven public environment files listed below and selected
repository implementation files. No evaluation files, historical candidates,
ledger, credentials, network, Docker, or model calls. JSON/Markdown are audit
outputs, not runtime instructions or formal requirement acceptance.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


TABLES = ('orders', 'inventory', 'production', 'quality', 'dispatch', 'identities')
EXPECTED_SOURCE_VERSION = '63fe9e320e97d1b87202b921f632be823c2d32fb58926bbde676abdc8d68671e'
PUBLIC_FILES = ('manifest.json', 'catalog.json', 'specification.json', 'rules.json',
                'conditions.json', *(f'sources/{name}.json' for name in TABLES))
CODE_FILES = ('src/ada/adapters/catalog.py', 'src/ada/domain/acceptance_plan.py',
              'src/ada/state/readiness_review.py', 'src/ada/state/readiness_recovery.py',
              'src/ada/tools/validation/readiness.py', 'src/ada/tools/readiness.py',
              'src/ada/reporting/readiness.py', 'src/ada/agent/readiness.py',
              'PRODUCT_SCOPE.md')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()


def read_public(root):
    values, hashes = {}, {}
    for name in PUBLIC_FILES:
        path = root / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError('unsafe_public_input:' + name)
        if path.resolve().parent not in {root, root / 'sources'}:
            raise ValueError('public_input_outside_allowlist')
        raw = path.read_bytes()
        values[name] = json.loads(raw)
        hashes[name] = sha256(raw).hexdigest()
    expected = values['manifest.json']['files']
    if set(expected) != set(PUBLIC_FILES) - {'manifest.json'}:
        raise ValueError('manifest_public_file_set_changed')
    if any(hashes[name] != value for name, value in expected.items()):
        raise ValueError('manifest_hash_mismatch')
    if {item['id'] for item in values['catalog.json']} != set(TABLES):
        raise ValueError('authorized_six_source_catalog_required')
    return values, hashes


def present(value):
    return value is not None and value != ''


def numeric(value):
    return type(value) in (int, float)


def iso(value):
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value.replace('Z', '+00:00'))
        return True
    except ValueError:
        return False


def audit(environment, repo):
    before, source_hashes = read_public(environment)
    # Imports below are confined to read-only source/acceptance helpers. Their
    # transitive files are hashed; the script never invokes a model or runner.
    sys.path.insert(0, str(repo / 'src'))
    sys.dont_write_bytecode = True
    from ada.adapters.catalog import CatalogSource
    from ada.tools.validation.readiness import KEYS, accept, identity_index

    source = CatalogSource(environment)
    # Findings below are an audit of this authorized snapshot, not a generic
    # classifier. A changed source requires fresh analysis, not stale prose.
    if source.version != EXPECTED_SOURCE_VERSION:
        raise ValueError('audit_snapshot_changed_fresh_capability_review_required')
    data = {name: before[f'sources/{name}.json'] for name in TABLES}
    rows = {name: value['rows'] for name, value in data.items()}
    index = identity_index(rows['identities'], data['identities']['owner'],
                           source.manifest['as_of'])

    def identities(row):
        return index.get(tuple(row.get(key) for key in KEYS), set())

    def product(row):
        matches = identities(row)
        return next(iter(matches)) if len(matches) == 1 else None

    def link(left, field, right):
        targets = defaultdict(list)
        for row in rows[right]:
            targets[row['id']].append(row)
        histogram = Counter()
        same_identity = 0
        for row in rows[left]:
            matches = targets.get(row.get(field), [])
            histogram[len(matches)] += 1
            same_identity += (len(matches) == 1 and len(identities(row)) == 1
                              and identities(row) == identities(matches[0]))
        return {'source': left, 'field': field, 'target': right,
                'rows': len(rows[left]),
                'match_count_histogram': {str(k): v for k, v in sorted(histogram.items())},
                'unique_target_same_authoritative_product_rows': same_identity}

    tables = {}
    for name in TABLES:
        fields = sorted({key for row in rows[name] for key in row})
        tables[name] = {
            'rows': len(rows[name]), 'owner': data[name]['owner'],
            'classification': data[name]['classification'], 'fields': fields,
            'nonempty_counts': {field: sum(present(row.get(field)) for row in rows[name])
                                for field in fields},
            'quantity_fields': {field: {
                'present_rows': sum(present(row.get(field)) for row in rows[name]),
                'numeric_rows': sum(numeric(row.get(field)) for row in rows[name]),
                'negative_rows': sum(numeric(row.get(field)) and row[field] < 0
                                     for row in rows[name])}
                for field in ('quantity', 'reserved')},
            'date_parseability': {field: {
                'present_rows': sum(present(row.get(field)) for row in rows[name]),
                'iso_parseable_rows': sum(iso(row.get(field)) for row in rows[name])}
                for field in fields if field in {
                    'requested_ship', 'planned_finish', 'planned_release', 'planned_dispatch',
                    'actual_finish', 'actual_release', 'actual_dispatch', 'updated_at', 'valid_from', 'valid_to'}},
        }
        if name != 'identities':
            tables[name]['identity_resolution'] = {
                'unique': sum(len(identities(row)) == 1 for row in rows[name]),
                'unmatched': sum(not identities(row) for row in rows[name]),
                'ambiguous': sum(len(identities(row)) > 1 for row in rows[name]),
                'source_canonical_present': sum(present(row.get('canonical')) for row in rows[name])}

    quality_dispatch = Counter()
    for row in rows['quality']:
        key = product(row)
        quality_dispatch[sum(key is not None and product(target) == key
                             for target in rows['dispatch'])] += 1
    states = Counter(row.get('release_status') for row in rows['inventory'])
    released = [row for row in rows['inventory'] if row.get('release_status') == 'released']
    numeric_stock = [row for row in rows['inventory']
                     if numeric(row.get('quantity')) and numeric(row.get('reserved'))]
    units = defaultdict(set)
    for name in TABLES[:-1]:
        for row in rows[name]:
            if product(row) is not None:
                units[product(row)].add(row.get('unit'))
    observations = {
        'tables': tables,
        'business_rows': sum(len(rows[name]) for name in TABLES[:-1]),
        'identity_registry_rows': len(rows['identities']),
        'authoritative_product_count': len({product(row) for row in rows['identities']
                                            if product(row) is not None}),
        'product_groups_with_multiple_unit_values': sum(len(value) > 1 for value in units.values()),
        'declared_references': [link('quality', 'work_order', 'production'),
                                link('dispatch', 'order', 'orders')],
        'quality_to_dispatch_same_product_candidates': {
            'match_count_histogram': {str(k): v for k, v in sorted(quality_dispatch.items())},
            'meaning': 'Observed product equijoin only; not allocation, lot, quantity coverage or dependency authority.'},
        'inventory': {
            'documented_state_counts': {key: states[key] for key in
                ('released', 'preparing_outbound', 'awaiting_inspection')},
            'other_state_rows': sum(value for key, value in states.items() if key not in
                ('released', 'preparing_outbound', 'awaiting_inspection')),
            'released_rows_with_numeric_net_quantity_operands': sum(
                numeric(row.get('quantity')) and numeric(row.get('reserved')) for row in released),
            'reserved_greater_than_quantity_rows': sum(row['reserved'] > row['quantity'] for row in numeric_stock),
            'allocation_or_order_feasibility_computed': False},
        'future_actual_null_counts': {name: sum(row.get(field) is None for row in rows[name])
            for name, field in [('production', 'actual_finish'), ('quality', 'actual_release'),
                                ('dispatch', 'actual_dispatch')]},
    }
    actual = accept(source)
    existing = {'count': len(actual['checks']), 'passed_count': sum(item['passed'] for item in actual['checks']),
                'checks': actual['checks'], 'result_sha256': digest(actual),
                'source_only_precheck': True, 'artifact_available': False,
                'formal_acceptance': False,
                'meaning': 'Identity checks require the actual repaired view; source-only results never certify repair.'}

    # These are analyst findings derived from S1/S2, the public business rules
    # and the implementation above, not model answers or a runtime rubric.
    findings = [
        {'id': 'A01', 'condition': 'Authoritative complete-key identity and source preservation',
         'basis': ['S1', 'S2', 'RULE-ID', 'RULE-APPROVAL'],
         'categories': ['existing_executable'], 'checks': [f'{n}-identity' for n in TABLES[:-1]],
         'observation_paths': ['observations.tables.*.identity_resolution'],
         'assessment': 'The current snapshot has a checkable authority path. Product-name similarity is not used. Main identity repair remains mandatory; this audit does not execute or certify it.',
         'minimum_action': 'Keep the real approved Docker identity-view repair and before/after external checks in the same formal run.'},
        {'id': 'A02', 'condition': 'Demand specification, unit, quantity and specified-date input',
         'basis': ['S1'], 'categories': ['existing_executable', 'validator_gap'],
         'checks': ['orders-complete', 'orders-identity', 'contract-boundary'],
         'observation_paths': ['observations.tables.orders', 'observations.product_groups_with_multiple_unit_values'],
         'assessment': 'Presence/positive quantity/current slice identity are checked. Date syntax and usable quantity operand types need explicit coverage. A requested date is not universally mandatory: S1 also allows an earliest-candidate branch.',
         'minimum_action': 'Validate input types/date interpretation and branch-appropriate presence; do not calculate an order delivery date or require an unsupported integer-only business rule.'},
        {'id': 'A03', 'condition': 'Released-minus-reserved stock inputs and state separation',
         'basis': ['S1', 'S2', 'RULE-STOCK'], 'categories': ['existing_executable', 'validator_gap'],
         'checks': ['inventory-complete', 'inventory-identity', 'stock-conservation'],
         'observation_paths': ['observations.inventory', 'observations.tables.inventory'],
         'assessment': 'The explicit rule supports released quantity minus reserved and excludes the other two states. Existing predicates check row bounds/status, but do not themselves attest a correctly scoped net-quantity operand view or aggregation relationship. Quantity sufficiency is not evaluated here.',
         'minimum_action': 'Add a rule-bound external readiness check of stock operands, product/unit grouping and exclusion semantics; retain all original rows, without allocating stock to orders.'},
        {'id': 'A04', 'condition': 'Production quantity to quality-release coverage',
         'basis': ['S1', 'RULE-TIME'], 'categories': ['existing_executable', 'source_relation_gap', 'rule_unconfirmed'],
         'checks': ['production-plan', 'quality-plan', 'quality-status'],
         'observation_paths': ['observations.declared_references.0', 'observations.tables.quality.quantity_fields'],
         'assessment': 'quality.work_order provides an explicit production reference. Quality rows contain no quantity. Neither a row match nor the product identity proves that its release covers the complete production quantity; no such scope/inheritance rule is stated in the supplied catalog/rules.',
         'minimum_action': 'Obtain an authoritative coverage relation or documented whole-work-order quantity inheritance if readiness PASS is required. Otherwise independently substantiate a scoped BLOCKED/unknown disposition. Do not invent one-to-one or full-quantity inheritance.'},
        {'id': 'A05', 'condition': 'Shipment arrangement to order and available supply coverage',
         'basis': ['S1', 'S2', 'RULE-CONTRACT'], 'categories': ['existing_executable', 'source_relation_gap', 'rule_unconfirmed'],
         'checks': ['dispatch-order', 'dispatch-status', 'dispatch-identity'],
         'observation_paths': ['observations.declared_references.1', 'observations.tables.dispatch',
                               'observations.quality_to_dispatch_same_product_candidates'],
         'assessment': 'dispatch.order identifies an order. Dispatch has no quantity, inventory-lot reference, production reference or quality reference. Same-product candidates do not establish what quantity is supplied by which release. whole_order prohibits assuming split permission; it does not define these missing coverage relations.',
         'minimum_action': 'Check for an authorized supply-coverage relation or equivalent documented pooled/full-order semantics; retain an evidence-based blocker if unavailable. Do not fabricate batch IDs, allocations or shipment quantities.'},
        {'id': 'A06', 'condition': 'Timing along the actual supply dependencies',
         'basis': ['S1', 'RULE-TIME'], 'categories': ['existing_executable', 'validator_gap', 'source_relation_gap'],
         'checks': ['quality-plan', 'release-before-dispatch'],
         'observation_paths': ['observations.tables.production.date_parseability',
                               'observations.tables.quality.date_parseability',
                               'observations.tables.dispatch.date_parseability',
                               'observations.quality_to_dispatch_same_product_candidates'],
         'assessment': 'The production-to-quality reference supports a local date-order check. The canonical_sequence implementation compares all same-product dispatch matches, without a supply-dependency link; it cannot establish that a particular release supplies a particular shipment. Dates are currently compared as strings in those checks.',
         'minimum_action': 'Validate documented date representation and explicit dependency scope. Treat absent dependency authority separately from a date-order defect; do not implement an earliest-shipment optimizer.'},
        {'id': 'A07', 'condition': 'Whole-order versus split boundary and quantity coverage',
         'basis': ['S2', 'RULE-CONTRACT'], 'categories': ['existing_executable', 'source_relation_gap'],
         'checks': ['contract-boundary'], 'observation_paths': ['observations.tables.orders', 'observations.tables.dispatch'],
         'assessment': 'Current whole_order/normal contract values are executable checks. They do not by themselves prove that the supply and dispatch records cover the order quantity. No split approval is inferred.',
         'minimum_action': 'Retain the contract check; require an authoritative quantity-coverage path or report it blocked. No automatic split plan or business commitment.'},
        {'id': 'A08', 'condition': 'Snapshot freshness, department confirmation and future actuals',
         'basis': ['S1', 'RULE-TIME', 'RULE-CONTRACT'], 'categories': ['existing_executable'],
         'checks': [f'{n}-current' for n in TABLES[:-1]] + ['production-plan', 'quality-status', 'dispatch-status'],
         'observation_paths': ['observations.future_actual_null_counts', 'observations.tables.*.date_parseability'],
         'assessment': 'The supplied rules authorize a fixed confirmed snapshot and future plans. Missing future actual completion/release/shipment is expected unknown, not proof of missing required plan data. Snapshot checks do not establish a continuous future-update service.',
         'minimum_action': 'Preserve planned/actual distinctions and the frozen as-of boundary; do not invent freshness guarantees beyond this snapshot.'},
        {'id': 'A09', 'condition': 'Transport exclusion and limits on additional assumptions',
         'basis': ['S1', 'S2'], 'categories': ['existing_documented_rule'], 'checks': [],
         'observation_paths': ['inputs.specification_refs'],
         'assessment': 'S1 itself excludes customer transport time from pre-shipment waiting. No extra rule source is needed to know that boundary. S1/S2 do not mandate raw machine capacity, production start time, cutoff rules, a particular optimization formula, or a one-to-one batch model when confirmed plans can be used.',
         'minimum_action': 'Review the data requirements against these stated boundaries. Do not add unsupported mandatory fields or test target-agent output behavior.'},
        {'id': 'A10', 'condition': 'Complete condition-to-check coverage',
         'basis': ['S1', 'S2', 'PRODUCT_SCOPE:requirement-relative-outcomes'],
         'categories': ['validator_gap'], 'checks': [],
         'observation_paths': ['existing_checks', 'findings'],
         'assessment': 'Current acceptance mapping validates legal check IDs and complete text coverage, then relies on independent semantic review for sufficiency. Mapping every condition to all 23 checks does not add missing quantity/dependency validation. Empty coverage remains unsupported, and held requirements are not formal PASS.',
         'minimum_action': 'First review actual condition coverage and the existing mixed-outcome recovery route. Add checks only for justified conditions selected for PASS/FIXED that existing checks cannot cover; no automatic source.conditions amendment. Validation missing is UNVERIFIED/INCOMPLETE, not a data BLOCKED result. Preserve main identity repair.'},
    ]
    after, final_hashes = read_public(environment)
    if final_hashes != source_hashes or after != before:
        raise ValueError('source_changed_during_audit')
    code_hashes = {name: sha256((repo / name).read_bytes()).hexdigest() for name in CODE_FILES}
    script = Path(__file__).resolve()
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
    return {
        'version': 'gate-a-acceptance-capability-audit-v1', 'date': '2026-10-25',
        'kind': 'OFFLINE_READ_ONLY_CAPABILITY_AUDIT_NOT_FORMAL_ACCEPTANCE',
        'repository_head': commit, 'script_sha256': sha256(script.read_bytes()).hexdigest(),
        'inputs': {'environment_label': environment.name, 'as_of': source.manifest['as_of'],
                   'source_version': source.version, 'public_file_sha256': source_hashes,
                   'implementation_sha256': code_hashes, 'specification_refs': ['S1', 'S2'],
                   'rule_ids': [item['id'] for item in source.rules['facts']],
                   'read_allowlist': list(PUBLIC_FILES)},
        'observations': observations, 'existing_checks': existing, 'findings': findings,
        'mixed_outcome_path': {
            'baseline': ['PRODUCT_SCOPE.md section 4: success does not require every requirement PASS',
                         'PRODUCT_SCOPE.md section 13.1: evidence-supported correct terminal outcomes'],
            'implemented': True, 'real_current_run_verified': False,
            'recovery_review': 'readiness_recovery.validate_report requires complete definitions, no semantic findings, allowed executed observations, exhausted alternatives for BLOCKED, and noninterference with the repair dependency closure.',
            'validation_gap': 'UNVERIFIED requires validation_missing; BLOCKED only permits data_unavailable/access_denied/system_unavailable plus alternatives_exhausted. The independent reviewer must distinguish missing validation from missing source facts.',
            'repair_coverage': 'acceptance_plan._validate_repair_coverage requires executable coverage of every condition in every selected repair requirement; held requirements are not released by successful data checks.',
            'formal_results': 'accept_plan preserves held requirements as INCOMPLETE with hold_status; reporting renders host-reviewed BLOCKED/DEFERRED separately and emits FIXED only with actual before/after artifact acceptance for the unaffected requirement.',
            'stop_reason': 'PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED is available; it is not overall Gate A acceptance or full data READY.',
            'granularity_limit': 'Dispositions are requirement-level. If a broad requirement combines identity repair and missing quantity/dependency conditions, holding it cannot certify its identity subset FIXED. The model must derive semantically valid separable requirements; the host cannot rewrite them to manufacture success.',
            'condition_catalog_change_required_by_this_audit': False,
            'minimum_next_step': 'Use independent capability review and the existing recovery/acceptance handoffs first. Only a concrete accepted requirement/check gap can justify a targeted validator/catalog change; do not manufacture business rules or add a framework.',
        },
        'conclusion': {
            'existing_23_checks_sufficient_for_full_shipping_readiness': False,
            'all_shipping_conditions_pass_from_unchanged_sources_and_rules': 'NOT_ESTABLISHED',
            'complete_truthful_readiness_assessment_without_source_changes':
                'FEASIBLE_WITH_VALIDATOR_AND_INDEPENDENT_DISPOSITION_WORK; may include evidence-supported BLOCKED/UNKNOWN',
            'main_authoritative_identity_repair': 'RETAIN_REQUIRED_REAL_SANDBOX_AND_EXTERNAL_ACCEPTANCE',
            'owner_decision_if_all_ready_required':
                'Provide authoritative quantity/dependency coverage facts or equivalent rules/new source; current code must not infer them.',
            'priority': 'Capability preflight and existing mixed-outcome handoff before paid formal run. Implement only demonstrated missing PASS/FIXED checks; not an automatic rule/catalog change or another model retry.'},
        'boundaries': {'api_calls': 0, 'business_runs': 0, 'source_writes': 0,
                       'source_hashes_unchanged': True, 'raw_rows_exported': False,
                       'evaluation_or_historical_candidates_read': False, 'ledger_or_credentials_read': False,
                       'artifact_created': False, 'formal_acceptance': False,
                       'single_order_schedule_or_feasibility_computed': False,
                       'model_prompt_or_scoring_standard': False},
        'limitations': [
            'Facts apply only to the six authorized snapshot tables and documented rules; absent columns do not prove no equivalent enterprise source exists.',
            'Observed cardinality is not a business rule; no one-to-one, allocation, quantity inheritance or batch correspondence is inferred.',
            'Program gaps, source relation gaps and unconfirmed business semantics are distinct. A formal BLOCKED disposition still needs the normal independent review/evidence chain.',
            'This audit is developer-side evidence; do not feed its findings or mappings as business-model answers.',
            'Missing source facts are not evidence of Plus incapability. Support the existing relation-plan, per-clause drafting, isolated critic and revision route with generic observability; do not supply this case diagnosis as model answers.',
            'S3-S8 complete requirement derivation remains required by Gate A but is outside this shipping capability audit.',
        ],
    }


def markdown(report):
    obs, checks = report['observations'], report['existing_checks']
    lines = [
        '# Gate A 发货数据验收能力：只读审计', '',
        '2026-10-25。结论：现有 23 项检查不足以证明全部发货数据条件就绪，但已有程序支持真实编码修复与有依据受阻并存。优先核对条件覆盖及现有恢复路径，不以全数据 READY 增设门槛，也不据此自动修改 source.conditions。', '',
        '不改当前源和规则，可以完成“哪些可修复、哪些已验证、哪些有证据受阻”的完整就绪性判断；不能保证所有条件 PASS。可靠编码关联仍须完成真实沙盒修复及容器外前后验收，不能以 BLOCKED 把主例移出。', '',
        f"适用代码 `{report['repository_head']}`；源版本 `{report['inputs']['source_version']}`。仅读公开 manifest/catalog/specification/rules/conditions 和六张源表；完整哈希、字段计数与关系观察见同名 JSON。没有读取 evaluation、历史模型答案、密钥或总账。", '',
        f"观察：五张业务表共 {obs['business_rows']} 行，权威身份表 {obs['identity_registry_rows']} 行。原容器外程序的源数据预检执行 {checks['count']} 项，{checks['passed_count']} 项为 true；无修复产物，身份视图相关 false 不代表权威映射缺失，也不能补签 FIXED。", '',
        '| 数据条件 | 分类 | 判断与最小动作 |', '| --- | --- | --- |']
    for item in report['findings']:
        lines.append(f"| {item['id']} {item['condition']} | {', '.join(item['categories'])} | {item['assessment']} {item['minimum_action']} |")
    lines += ['', '## 可复验观察及业务边界', '',
        '- `quality.work_order → production.id`、`dispatch.order → orders.id` 是已有显式引用。各自匹配数量与完整身份一致性在 JSON 中汇总。',
        '- quality 和 dispatch 都没有 quantity；dispatch 没有生产单、质检或库存批次引用。缺字段本身不强制采用某种表结构；可信的整单/整生产单覆盖规则也可能提供等价依据，但当前资料未说明。',
        '- 当前同产品匹配的基数仅是观察，不是“一对一”“整量继承”或“该质检批供给该发运”的授权。现有日期序列检查不能填补这个关系缺口。',
        '- 库存 released/reserved 数量操作数、状态及单位可检查；本审计不分配库存，不比较某单缺口，不计算发货日期。',
        '- S1 已明确运输耗时不算发货前等待；不再要求另找该规则。未来实际完成/放行/发货为空按未知保留；不强加原始产能、开工时间、截单或优化公式作为必需输入。', '',
        '## 已有混合终态路径', '',
        '产品基线 §4 与 §13.1 允许有证据的正确 BLOCKED 等终态。readiness_recovery.validate_report 已要求定义完整、没有语义 finding、真实执行的观察、受阻替代路径已穷尽，并验证不影响所选修复及其依赖。缺验收程序对应 UNVERIFIED/validation_missing；不能冒充 BLOCKED/data_unavailable。', '',
        'acceptance_plan 对所选修复的每项条件仍要求可执行检查；reporting 只有看到同版实际产物及前后验收才输出 FIXED，保留受阻项。当前整体正式数据结果仍为 INCOMPLETE，流程可停在 PARTIAL_REPAIR_COMPLETE_REQUIREMENTS_UNRESOLVED；这不是全数据 READY，也不是阶段已验收。', '',
        '现有处分按需求粒度。若一条宽泛需求把身份修复和未知数量归属合在一起，不能把整条挂 BLOCKED 后再宣称其身份子集 FIXED。应由模型正确拆出可独立验证且语义完整的需求，host 不可为通过擅自改写。新 N 路线已有关系计划、分条起草、隔离 critic 和修订，应完善该路线的定位能力，不新造编排框架。', '',
        '## 最小后续任务与需要决定的边界', '',
        '1. 根据 S1/S2 和既有规则独立复核条件到检查的充分性及已有混合终态路径；不能把每个条件机械绑定全部 23 项。只有拟签 PASS/FIXED 的具体正确条件确实缺检查时，再补针对性的容器外检查；缺检查保留 UNVERIFIED/INCOMPLETE。本审计没有证明必须先修改现有 source.conditions。',
        '2. 对供给数量覆盖和依赖关系，用真实已授权信息或独立审查确认受阻；如果要让全部发货条件就绪，负责人需提供权威关系/规则或替代源。不能由实现者生成对应关系。若接受有依据的混合终态，产品基线已有支持，不需要为追求全 PASS 扩充事实。',
        '3. 完成实际执行入口与 host 评审交接，在同 run 完成可靠编码修复、真实 Docker 产物和容器外验收；最新全八条款语义审查、GA-AC 证据仍不可省略。', '',
        '本报告是开发侧验收能力审计，不是模型提示、评分标准或正式业务验收。源数据事实缺口不等于 Plus 能力不足。程序可提供通用的关系可验证性、证据缺口和执行能力反馈，不能将本报告的案例结论返回百炼或替模型编造需求。没有修改产品代码、源事实、规则或原检查目录；没有 API、Docker 或业务运行。', '',
        '复验命令（只读源；不覆盖已有报告）：', '', '```sh',
        'PYTHONDONTWRITEBYTECODE=1 python3 docs/audits/gate_a_acceptance_capability_audit.py \\',
        '  --environment /Users/yuhongzhang/Desktop/ADA/.workspaces/issue30-gate-a/.local/gate-a/environment-v4 \\',
        '  --output-prefix /tmp/gate_a_acceptance_capability_recheck', '```', '',
        '实现依据：[检查器](../../src/ada/tools/validation/readiness.py)、[条件绑定](../../src/ada/domain/acceptance_plan.py)、[独立登记](../../src/ada/state/readiness_review.py)、[受阻恢复](../../src/ada/state/readiness_recovery.py)。所有来源与本脚本哈希均在 JSON 中。', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--environment', type=Path, required=True)
    parser.add_argument('--output-prefix', type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    environment = args.environment.resolve()
    outputs = [args.output_prefix.with_suffix(ext) for ext in ('.json', '.md')]
    if any(path.exists() or path.is_symlink() for path in outputs):
        raise ValueError('audit_output_already_exists')
    if any(environment == path.resolve() or environment in path.resolve().parents for path in outputs):
        raise ValueError('audit_output_inside_source_forbidden')
    report = audit(environment, repo)
    for path, text in zip(outputs, (json.dumps(report, ensure_ascii=False, indent=2) + '\n', markdown(report))):
        with path.open('x') as handle:
            handle.write(text)
    print(json.dumps({'json': str(outputs[0]), 'markdown': str(outputs[1]),
                      'api_calls': 0, 'source_unchanged': True, 'formal_acceptance': False}))


if __name__ == '__main__':
    main()
