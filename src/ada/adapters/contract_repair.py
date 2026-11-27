"""Bounded, host-directed contract repair; never a semantic retry policy.

Only host checks create errors and repair targets. This module deliberately does
not infer field paths from arbitrary validator exception messages or ask a model
to propose its own edit mask. The caller owns durable events, atomic budget
reservation, transport, replay and live source/permission checks. A repair claim
must be persisted *before* reserving/sending its one request.
"""
from __future__ import annotations

import copy
from collections import Counter
from ada.adapters import plan_link_patch
from dataclasses import dataclass
import hashlib
import json
from typing import Callable, Iterable


VERSION = 'contract-repair-v1'
REFERENCE_KEYS_VERSION = 'contract-repair-reference-keys-v2'
SOURCE_ROLES_VERSION = 'contract-repair-source-roles-v3'
PLAN_LINK_VERSION = 'contract-repair-plan-links-v1'
MAX_ERRORS = 32
MAX_FEEDBACK_BYTES = 8192
CLAIM_KEY = 'contract_repair_once'
Path = tuple[str | int, ...]
_CATEGORIES = ('structure', 'type', 'reference', 'global')
_KEY_MODES = ('reference_key', 'source_role_key')
_MODES = ('reference', 'insert_reference', 'wrap_singleton', 'unwrap_singleton', 'rename_key', 'select_operation_source', *_KEY_MODES)
_MISSING = object()


class ContractRepairError(ValueError):
    """A public failure code, without raw model text or validator exceptions."""


def _json(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        raise ContractRepairError('non_json_value') from None


def _sha(value: str):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _strict_json(raw):
    if not isinstance(raw, str):
        raise ContractRepairError('raw_response_required')

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ContractRepairError('ambiguous_duplicate_json_key')
            result[key] = value
        return result

    def constant(_):
        raise ContractRepairError('non_json_constant')

    try:
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)
    except (json.JSONDecodeError, RecursionError):
        raise ContractRepairError('unparseable_response') from None
    _json(value)
    return value


def _path(path):
    if not isinstance(path, tuple) or any(
            not isinstance(part, (str, int)) or isinstance(part, bool) or
            (isinstance(part, int) and part < 0) for part in path):
        raise ContractRepairError('invalid_field_path')
    return path


def pointer(path: Path):
    """A JSON Pointer for display; typed tuple paths remain authoritative."""
    return ''.join('/' + str(part).replace('~', '~0').replace('/', '~1')
                   for part in _path(path))


def _get(value, path):
    for part in path:
        if isinstance(value, dict) and isinstance(part, str):
            if part not in value:
                return _MISSING
            value = value[part]
        elif isinstance(value, list) and type(part) is int and part < len(value):
            value = value[part]
        else:
            return _MISSING
    return value


def _set(value, path, item):
    parent = _get(value, path[:-1])
    if isinstance(parent, dict) and isinstance(path[-1], str):
        parent[path[-1]] = copy.deepcopy(item)
    elif isinstance(parent, list) and type(path[-1]) is int and path[-1] < len(parent):
        parent[path[-1]] = copy.deepcopy(item)
    else:
        raise ContractRepairError('repair_parent_unavailable')


def _scalar(value):
    return value is None or type(value) in (str, int)


@dataclass(frozen=True)
class RepairTarget:
    """A program-selected local transformation, not an unrestricted subtree.

    ``values`` is the complete public admissible set, never a ranked suggestion
    or hidden answer. Reference repair can change semantics and still needs the
    independent semantic review. Mechanical modes preserve every original value.
    """
    path: Path
    mode: str
    values: tuple[str | int | None, ...] = ()
    destination: str | None = None

    def __post_init__(self):
        _path(self.path)
        if not self.path or self.mode not in _MODES:
            raise ContractRepairError('unsafe_repair_target')
        if not isinstance(self.values, tuple):
            raise ContractRepairError('immutable_public_values_required')
        if self.mode in ('reference', 'insert_reference', *_KEY_MODES):
            if not self.values or any(not _scalar(x) for x in self.values):
                raise ContractRepairError('public_reference_domain_required')
            if len({_json(x) for x in self.values}) != len(self.values):
                raise ContractRepairError('duplicate_public_reference_value')
            if self.mode in _KEY_MODES and (not isinstance(self.path[-1], str)
                    or any(not isinstance(x, str) for x in self.values)):
                raise ContractRepairError('reference_key_domain_required')
        elif self.mode == 'select_operation_source':
            if (len(self.values) != 1 or not isinstance(self.values[0], str)
                    or len(self.path) != 3 or self.path[:2] != ('parameters', 'obligations')
                    or type(self.path[2]) is not int or self.path[2] < 0):
                raise ContractRepairError('invalid_source_obligation_target')
        elif self.values:
            raise ContractRepairError('unexpected_reference_domain')
        if self.mode == 'rename_key':
            if not isinstance(self.path[-1], str) or not isinstance(self.destination, str) or self.destination == self.path[-1]:
                raise ContractRepairError('unique_key_replacement_required')
        elif self.destination is not None:
            raise ContractRepairError('unexpected_key_destination')

    def record(self):
        return dict(path=list(self.path), mode=self.mode,
                    values=list(self.values), destination=self.destination)


@dataclass(frozen=True)
class ContractError:
    path: Path
    code: str
    rule: str
    category: str = 'structure'
    target: RepairTarget | None = None
    dependent_checks_skipped: bool = False

    def __post_init__(self):
        _path(self.path)
        if self.category not in _CATEGORIES or not isinstance(self.code, str) or not self.code.strip() or not isinstance(self.rule, str) or not self.rule.strip():
            raise ContractRepairError('public_error_contract_invalid')
        if self.target is not None:
            if self.target.path != self.path:
                raise ContractRepairError('repair_path_must_match_error')
            if self.target.mode in ('reference', 'insert_reference', *_KEY_MODES) and self.category != 'reference':
                raise ContractRepairError('reference_error_required')

    def record(self):
        return dict(path=list(self.path), pointer=pointer(self.path), code=self.code,
                    rule=self.rule, category=self.category,
                    dependent_checks_skipped=self.dependent_checks_skipped,
                    repair=self.target.record() if self.target else None)


@dataclass(frozen=True)
class ContractCheck:
    """An independent host check with explicit structural dependencies.

    A structural/type error at a dependency or its ancestor skips this check.
    Skips are visible in the report. Other independent checks still run, so one
    bad parent does not hide unrelated errors or cause cascading exceptions.
    """
    name: str
    validate: Callable[[object], Iterable[ContractError]]
    dependencies: tuple[Path, ...] = ()


@dataclass(frozen=True)
class ErrorReport:
    errors: tuple[ContractError, ...]
    total_errors: int
    truncated: bool
    skipped_checks: tuple[str, ...]
    feedback_json: str


def report_errors(errors: Iterable[ContractError], *, skipped_checks=()):
    """Bound public feedback; any dropped error/skip makes repair ineligible."""
    rows = list(errors)
    if any(not isinstance(error, ContractError) for error in rows):
        raise ContractRepairError('structured_host_errors_required')
    # Stable ordering independent of validator traversal or dictionary order.
    rows.sort(key=lambda error: (_CATEGORIES.index(error.category),
                                pointer(error.path), error.code, _json(error.record())))
    skips = tuple(sorted(set(skipped_checks)))
    retained = rows[:MAX_ERRORS]
    truncated = len(rows) > MAX_ERRORS

    def feedback():
        return _json(dict(version=VERSION, errors=[x.record() for x in retained],
                          total_errors=len(rows), truncated=truncated,
                          skipped_checks=list(skips)))

    output = feedback()
    while len(output.encode('utf-8')) > MAX_FEEDBACK_BYTES and retained:
        retained.pop()
        truncated = True
        output = feedback()
    if len(output.encode('utf-8')) > MAX_FEEDBACK_BYTES:
        skips = ('additional_check_details_exceed_feedback_limit',)
        truncated = True
        output = feedback()
    return ErrorReport(tuple(retained), len(rows), truncated, skips, output)


def collect_errors(candidate, checks: Iterable[ContractCheck]):
    """Collect public diagnostics without leaking arbitrary exception text.

    Checks should be supplied in structure/type/reference/global order. They are
    passed detached candidates; a check cannot repair the candidate as a side
    effect. This does not claim to replace complete host or semantic validation.
    """
    _json(candidate)
    errors = []
    skipped = []
    for check in checks:
        if not isinstance(check, ContractCheck) or not check.name or not callable(check.validate):
            raise ContractRepairError('invalid_host_check')
        for dependency in check.dependencies:
            _path(dependency)
        blockers = [error for error in errors if error.category in {'structure', 'type'}]
        if any(dependency[:len(error.path)] == error.path
               for dependency in check.dependencies for error in blockers):
            skipped.append(check.name + ':invalid_parent')
            continue
        try:
            found = list(check.validate(copy.deepcopy(candidate)))
            if any(not isinstance(error, ContractError) for error in found):
                raise TypeError
        except Exception:
            # The failing check is not safe to turn into a model correction.
            found = [ContractError((), 'unlocatable_host_validation_failure',
                                   'A complete host check could not safely locate its failure.',
                                   'global')]
        errors.extend(found)
    return report_errors(errors, skipped_checks=skipped)


def _targets_valid(candidate, targets):
    occupied = []
    key_groups = {}
    for target in targets:
        paths = [target.path]
        value = _get(candidate, target.path)
        parent = _get(candidate, target.path[:-1])
        if target.mode == 'insert_reference':
            if value is not _MISSING or not isinstance(parent, dict) or not isinstance(target.path[-1], str):
                raise ContractRepairError('unsafe_reference_insertion')
        elif value is _MISSING:
            raise ContractRepairError('repair_field_missing')
        elif target.mode == 'reference' and value is not None and type(value) not in (str, int, float, bool):
            raise ContractRepairError('reference_must_be_leaf')
        elif target.mode == 'unwrap_singleton' and (not isinstance(value, list) or len(value) != 1):
            raise ContractRepairError('lossless_unwrap_unavailable')
        elif target.mode == 'rename_key':
            if not isinstance(parent, dict) or target.destination in parent:
                raise ContractRepairError('ambiguous_key_replacement')
            paths.append(target.path[:-1] + (target.destination,))
        elif target.mode in _KEY_MODES:
            valid_value = (value is True if target.mode == 'reference_key'
                           else type(value) is int and value in (0, 1))
            if not isinstance(parent, dict) or not valid_value or any(key in parent for key in target.values):
                raise ContractRepairError('unsafe_reference_key_replacement')
            key_groups.setdefault(target.path[:-1], []).append(target)
        for path in paths:
            if any(path[:len(other)] == other or other[:len(path)] == path for other in occupied):
                raise ContractRepairError('overlapping_repair_targets')
            occupied.append(path)
    for group in key_groups.values():
        # Every unknown member of one set has the same complete unused domain.
        # Count therefore proves a distinct assignment exists; no matching oracle.
        if (any(t.values != group[0].values or t.mode != group[0].mode for t in group)
                or len(group) > len(group[0].values)):
            raise ContractRepairError('reference_key_domains_unsatisfiable')
    return key_groups


@dataclass(frozen=True)
class RepairPlan:
    run_id: str
    parent_request_id: str
    parent_raw_sha256: str
    candidate_json: str
    snapshot_sha256: str
    feedback_json: str
    targets_json: str
    plan_sha256: str
    version: str = VERSION

    def record(self):
        return dict(self.__dict__)


def _plan_hash(record):
    return _sha(_json({key: value for key, value in record.items() if key != 'plan_sha256'}))


def prepare_plan(*, run_id, parent_request_id, parent_status, parent_raw,
                 snapshot_sha256, report: ErrorReport, response_complete=True, allow_reference_keys=False,
                 allow_source_roles=False, compact_plan_links=False):
    """Freeze one already settled response and its host-selected local edits."""
    if parent_status != 'SETTLED' or not response_complete:
        raise ContractRepairError('settled_complete_parent_required')
    if not isinstance(run_id, str) or not run_id or not isinstance(parent_request_id, str) or not parent_request_id:
        raise ContractRepairError('repair_identity_required')
    if not isinstance(snapshot_sha256, str) or len(snapshot_sha256) != 64 or any(x not in '0123456789abcdef' for x in snapshot_sha256):
        raise ContractRepairError('snapshot_digest_required')
    if not isinstance(report, ErrorReport) or report.truncated:
        raise ContractRepairError('complete_error_report_required')
    recomputed = report_errors(report.errors, skipped_checks=report.skipped_checks)
    if recomputed != report:
        raise ContractRepairError('error_report_changed')
    if not report.errors or report.total_errors != len(report.errors):
        raise ContractRepairError('nonempty_complete_error_report_required')
    if any(error.target is None for error in report.errors):
        raise ContractRepairError('nonrepairable_contract_error')
    candidate = _strict_json(parent_raw)
    # Duplicate diagnostics may name the same transformation; conflicting masks
    # are rejected, never merged into a broader parent edit permission.
    target_records = {_json(error.target.record()): error.target for error in report.errors}
    targets = [target_records[key] for key in sorted(target_records)]
    keyed = any(target.mode in _KEY_MODES for target in targets)
    roles = any(target.mode == 'source_role_key' for target in targets)
    if keyed and allow_reference_keys is not True:
        raise ContractRepairError('reference_key_policy_required')
    links = any(t.mode == 'select_operation_source' for t in targets)
    if links and (not allow_source_roles or not all(t.mode == 'select_operation_source' for t in targets)):
        raise ContractRepairError('plan_source_link_policy_required')
    if compact_plan_links and not links:
        raise ContractRepairError('plan_link_patch_requires_only_missing_operation_links')
    if roles and allow_source_roles is not True:
        raise ContractRepairError('source_role_policy_required')
    _targets_valid(candidate, targets)
    link_version = plan_link_patch.VERSION if compact_plan_links else PLAN_LINK_VERSION
    record = dict(run_id=run_id, parent_request_id=parent_request_id,
                  parent_raw_sha256=_sha(parent_raw), candidate_json=_json(candidate),
                  snapshot_sha256=snapshot_sha256, feedback_json=report.feedback_json,
                  targets_json=_json([target.record() for target in targets]),
                  version=link_version if links else SOURCE_ROLES_VERSION if roles else REFERENCE_KEYS_VERSION if keyed else VERSION)
    return RepairPlan(**record, plan_sha256=_plan_hash(record))


def _verify_plan(plan):
    if (not isinstance(plan, RepairPlan) or plan.version not in (VERSION, REFERENCE_KEYS_VERSION, SOURCE_ROLES_VERSION, PLAN_LINK_VERSION, plan_link_patch.VERSION)
            or _plan_hash(plan.record()) != plan.plan_sha256):
        raise ContractRepairError('repair_plan_changed')
    modes = {row['mode'] for row in json.loads(plan.targets_json)}
    link_version = plan_link_patch.VERSION if plan.version == plan_link_patch.VERSION else PLAN_LINK_VERSION
    expected = (link_version if modes == {'select_operation_source'} else SOURCE_ROLES_VERSION if 'source_role_key' in modes
                else REFERENCE_KEYS_VERSION if 'reference_key' in modes else VERSION)
    if plan.version != expected:
        raise ContractRepairError('repair_key_version_mismatch')


def claim_once(run_state: dict, plan: RepairPlan):
    """Return detached run state with its unique slot consumed, before sending.

    This pure function is not a database transaction. The caller must serialize
    the state update and reserve the budget durably before transport; replay an
    existing ledger request rather than claiming/sending it again on recovery.
    """
    _verify_plan(plan)
    if not isinstance(run_state, dict) or CLAIM_KEY in run_state:
        raise ContractRepairError('repair_already_claimed_or_state_invalid')
    if run_state.get('run_id', plan.run_id) != plan.run_id:
        raise ContractRepairError('repair_run_mismatch')
    result = copy.deepcopy(run_state)
    result[CLAIM_KEY] = dict(version=plan.version, run_id=plan.run_id,
                            parent_request_id=plan.parent_request_id,
                            parent_raw_sha256=plan.parent_raw_sha256,
                            plan_sha256=plan.plan_sha256, status='CLAIMED')
    return result


def build_repair_payload(original_payload: dict, plan: RepairPlan):
    """Retain the complete original request and append one bounded correction.

    No context, candidate, schema or feedback is shortened. The caller must test
    the serialized *whole* returned payload against its normal capacity gate and
    reserve the correction's input/output limits before transport. Host-only
    hashes, request IDs and run metadata are not sent in the new message.
    """
    _verify_plan(plan)
    if not isinstance(original_payload, dict) or not isinstance(original_payload.get('messages'), list):
        raise ContractRepairError('original_payload_messages_required')
    if plan.version == plan_link_patch.VERSION:
        return plan_link_patch.payload(original_payload, plan)
    payload = copy.deepcopy(original_payload)
    instruction = (
        'This is the single permitted contract correction for the rejected candidate below. '
        'Return the complete candidate using the unchanged response schema. '
        'Only the listed host-selected targets may change; preserve every other value, '
        'business text, identifier and array order exactly. Mechanical wrapping, '
        'unwrapping and key renaming must retain all original values. Reference choices '
        'must come from the full public admissible set supplied in the diagnostic, '
        'which does not identify the correct business relationship. Do not add missing '
        'business definitions or revise a candidate to improve its business analysis. '
        'If the public correction cannot resolve the error within these restrictions, '
        'do not invent a business value. Complete host and independent semantic '
        'validation still apply; this feedback does not grant acceptance.'
    )
    if plan.version in (REFERENCE_KEYS_VERSION, SOURCE_ROLES_VERSION):
        instruction += (' For reference_key targets, replace only unknown keys with distinct unused IDs '
                        'from their complete listed domain. Retain true, the number of selections, '
                        'every valid selected key and all other content; never add or delete a selection.')
    if plan.version == SOURCE_ROLES_VERSION:
        instruction += (' For source_role_key targets, rename unknown source keys only, retaining each integer '
                        '0/1 role. The result must admit a one-to-one role-preserving renaming of all unknown keys; '
                        'do not change any known key, its role, or the number of either role. '
                        'All unused IDs are admissible choices, not a business recommendation.')
    if plan.version == PLAN_LINK_VERSION:
        instruction += (' For each select_operation_source target, values[0] is its missing source ID. '
                        'Use the original material to choose one or more existing operations. Only add this '
                        'ID with integer 1 or change its 0 to 1 in those operations: basis.sources. '
                        'Diagnostic indices start at zero. Coverage and basis lists are observations, not '
                        'recommended or exclusive choices. Preserve every row and all other fields.')
    message = dict(contract_repair=plan.version, instruction=instruction,
                   original_candidate=json.loads(plan.candidate_json),
                   errors=json.loads(plan.feedback_json),
                   allowed_targets=json.loads(plan.targets_json))
    payload['messages'].append(dict(role='user', content=_json(message)))
    _json(payload)
    return payload


def action_wire(plan, response_raw):
    """Expand a short reply for action validation while retaining its raw ledger response."""
    if plan.version == plan_link_patch.VERSION:
        return _json(plan_link_patch.merge(plan, _strict_json(response_raw)))
    return response_raw


def validate_replacement(plan: RepairPlan, replacement_raw: str, *, claim: dict,
                         current_snapshot_sha256: str, full_validate: Callable):
    """Accept only the frozen local change and rerun complete host validation.

    Returns a detached candidate. It does not commit or grant semantic/data PASS.
    ``full_validate`` must return an ErrorReport or iterable of ContractError;
    exceptions and incomplete diagnostics stop repair without a second attempt.
    """
    _verify_plan(plan)
    expected_claim = claim_once({}, plan)[CLAIM_KEY]
    if claim != expected_claim:
        raise ContractRepairError('repair_claim_mismatch')
    if current_snapshot_sha256 != plan.snapshot_sha256:
        raise ContractRepairError('repair_snapshot_changed')
    original = _strict_json(plan.candidate_json)
    replacement = _strict_json(replacement_raw)
    if plan.version == plan_link_patch.VERSION:
        replacement = plan_link_patch.merge(plan, replacement)
    expected = copy.deepcopy(original)
    targets = [RepairTarget(tuple(row['path']), row['mode'], tuple(row['values']), row['destination'])
               for row in json.loads(plan.targets_json)]
    key_groups = _targets_valid(original, targets)
    for target in targets:
        old = _get(original, target.path)
        new = _get(replacement, target.path)
        if target.mode == 'select_operation_source':
            source, = target.values
            selected = False
            for i, op in enumerate(expected['parameters']['plan']['operations']):
                path = ('parameters', 'plan', 'operations', i, 'basis', 'sources', source)
                role = _get(replacement, path)
                if type(role) is int and role == 1:
                    op['basis']['sources'][source] = 1
                    selected = True
            if not selected:
                raise ContractRepairError('operation_source_selection_required')
        elif target.mode in {'reference', 'insert_reference'}:
            if new is _MISSING or _json(new) not in {_json(value) for value in target.values}:
                raise ContractRepairError('replacement_reference_outside_public_domain')
            _set(expected, target.path, new)
        elif target.mode == 'wrap_singleton':
            _set(expected, target.path, [old])
        elif target.mode == 'unwrap_singleton':
            _set(expected, target.path, old[0])
        elif target.mode in _KEY_MODES:
            continue  # All unordered members of one set are checked together.
        else:
            parent = _get(expected, target.path[:-1])
            parent[target.destination] = parent.pop(target.path[-1])
    for path, group in key_groups.items():
        before = _get(original, path); after = _get(replacement, path)
        old_keys = {target.path[-1] for target in group}
        if not isinstance(after, dict) or old_keys & after.keys():
            raise ContractRepairError('replacement_reference_key_not_replaced')
        new_keys = after.keys() - before.keys()
        if len(new_keys) != len(group) or not new_keys <= set(group[0].values):
            raise ContractRepairError('replacement_reference_key_outside_public_domain')
        if group[0].mode == 'source_role_key':
            # The complete unused domain is the same for each target. Equality
            # of role counts proves a role-preserving bijection exists; it does
            # not infer which new source the model meant by an invalid ID.
            if (any(type(after[k]) is not int or after[k] not in (0, 1) for k in new_keys)
                    or Counter(before[k] for k in old_keys) != Counter(after[k] for k in new_keys)):
                raise ContractRepairError('replacement_source_role_changed')
        parent = _get(expected, path)
        for key in old_keys:
            parent.pop(key)
        parent.update({key: after[key] if group[0].mode == 'source_role_key' else True for key in new_keys})
    if _json(replacement) != _json(expected):
        raise ContractRepairError('replacement_changed_frozen_content')
    try:
        checked = full_validate(copy.deepcopy(replacement))
        report = checked if isinstance(checked, ErrorReport) else report_errors(checked)
    except Exception:
        raise ContractRepairError('complete_host_revalidation_failed') from None
    if report.truncated or report.total_errors or report.errors or report.skipped_checks:
        raise ContractRepairError('replacement_failed_complete_host_validation')
    return copy.deepcopy(replacement)
