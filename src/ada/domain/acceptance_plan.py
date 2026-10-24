"""Host-frozen condition coverage, separate from model proposals and data results.

The host must register an actual independent review before constructing
TrustedReview. Hashes pin what was reviewed; they do not establish semantic
accuracy or authenticate a compromised host. No runtime model tool creates a
TrustedReview or accepts a serialized review as authority.
"""
from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path
import re

from ada.adapters.catalog import canonical, digest
from ada.domain.readiness import DataRequirement

CONDITION_FIELDS = ('description', 'information', 'relationships', 'freshness',
                    'source_conditions', 'acceptance', 'alternative')
VERSION = 'condition-acceptance-plan-v1'


@dataclass(frozen=True)
class TrustedReview:
    """Capability supplied by the controlled host review registry, not an LLM."""
    task_id: str
    report_sha256: str
    candidate_sha256: str
    registration_event_id: str


def _require(value, reason):
    if not value:
        raise ValueError(reason)


def acceptance_conditions(requirements):
    result = []
    for requirement in requirements:
        if requirement['coverage'] != 'deep':
            continue
        for field in CONDITION_FIELDS:
            value = requirement[field]
            entries = enumerate(value) if isinstance(value, list) else [(None, value)]
            for index, text in entries:
                item = {'requirement_id': requirement['id'],
                        'requirement_version': requirement['version'], 'field': field,
                        'index': index, 'exact_text': text, 'text_sha256': digest(text)}
                result.append(dict(item, condition_id=digest(item)))
    return result


def validator_hashes():
    root = Path(__file__).resolve().parents[1]
    names = ('domain/acceptance_plan.py', 'domain/readiness.py',
             'adapters/catalog.py', 'tools/validation/readiness.py',
             'state/readiness_review.py', 'state/readiness_recovery.py')
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}


def _context(source, requirements, execution_plan):
    source.check_unchanged()
    refs = {item['id'] for item in source.specification['clauses']}
    ids = set()
    for requirement in requirements:
        parsed = DataRequirement.parse({k: v for k, v in requirement.items() if k != 'version'}, refs)
        _require(parsed.id not in ids and parsed.version == requirement.get('version'),
                 'acceptance_requirement_version')
        ids.add(parsed.id)
    _require(ids and any(r['coverage'] == 'deep' for r in requirements), 'acceptance_requirements_empty')
    _require(execution_plan.get('id') == digest({k: v for k, v in execution_plan.items() if k != 'id'}),
             'acceptance_execution_plan_hash')
    _require(execution_plan.get('source_version') == source.version and
             execution_plan.get('conditions_version') == digest(source.conditions) and
             execution_plan.get('rules_version') == digest(source.rules) and
             execution_plan.get('requirement_versions') == {r['id']: r['version'] for r in requirements},
             'acceptance_execution_plan_stale')
    return {'source_version': source.version, 'specification_sha256': digest(source.specification),
            'rules_sha256': digest(source.rules), 'requirements_sha256': digest(requirements),
            'execution_plan_sha256': digest(execution_plan),
            'conditions_sha256': digest(source.conditions), 'validator_hashes': validator_hashes()}


def build_acceptance_candidate(source, requirements, execution_plan, mappings):
    """Validate structure and pin coverage proposals; does not approve meaning.

Each mapping is {condition_id, check_ids, basis_refs, reason}. Empty check_ids
explicitly records unsupported coverage, and can never yield formal PASS.
"""
    context = _context(source, requirements, execution_plan)
    conditions = acceptance_conditions(requirements)
    condition_ids = {item['condition_id'] for item in conditions}
    checks = {item['id']: item for item in source.conditions['checks']}
    basis_ids = ({item['id'] for item in source.specification['clauses']} |
                 {item['id'] for item in source.rules['facts']} | set(checks))
    _require(isinstance(mappings, list) and len(mappings) == len(conditions), 'acceptance_mapping_coverage')
    by_id = {}
    for item in mappings:
        _require(isinstance(item, dict) and set(item) == {'condition_id', 'check_ids', 'basis_refs', 'reason'},
                 'acceptance_mapping_contract')
        key = item['condition_id']
        _require(isinstance(key, str) and key in condition_ids and key not in by_id, 'acceptance_mapping_identity')
        for field, allowed in (('check_ids', set(checks)), ('basis_refs', basis_ids)):
            values = item[field]
            _require(isinstance(values, list) and all(isinstance(x, str) for x in values) and
                     len(values) == len(set(values)) and set(values) <= allowed,
                     'acceptance_mapping_' + field)
        _require(bool(item['basis_refs']) and isinstance(item['reason'], str) and
                 1 <= len(item['reason']) <= 4000, 'acceptance_mapping_basis_required')
        by_id[key] = item
    _require(set(by_id) == condition_ids, 'acceptance_mapping_coverage')
    entries = []
    for item in conditions:
        mapping = by_id[item['condition_id']]
        entries.append(dict(item, check_ids=mapping['check_ids'], basis_refs=mapping['basis_refs'],
                            reason=mapping['reason'], check_definitions_sha256={
                                key: digest(checks[key]) for key in mapping['check_ids']}))
    payload = {'version': VERSION, **context, 'conditions': entries}
    return dict(payload, id=digest(payload))


def _validate_candidate(source, requirements, execution_plan, candidate):
    _require(isinstance(candidate, dict) and isinstance(candidate.get('conditions'), list),
             'acceptance_candidate_contract')
    try:
        mappings = [{key: item[key] for key in ('condition_id', 'check_ids', 'basis_refs', 'reason')}
                    for item in candidate['conditions']]
        rebuilt = build_acceptance_candidate(source, requirements, execution_plan, mappings)
        _require(canonical(rebuilt) == canonical(candidate), 'acceptance_candidate_stale')
    except (KeyError, TypeError):
        raise ValueError('acceptance_candidate_contract') from None


def _validate_review(review, candidate):
    fields = {'task_id', 'report_sha256', 'candidate_sha256', 'registration_event_id'}
    _require(isinstance(review, dict) and set(review) == fields and all(
        isinstance(review[k], str) and 1 <= len(review[k]) <= 500 for k in fields),
        'acceptance_review_contract')
    _require(all(re.fullmatch('[a-f0-9]{64}', review[k]) for k in ('report_sha256', 'candidate_sha256')),
             'acceptance_review_hash')
    _require(review['candidate_sha256'] == digest(candidate), 'acceptance_review_candidate_mismatch')


def _validate_repair_coverage(execution_plan,candidate):
    if execution_plan.get('recovery'):
        selected=set(execution_plan['recovery']['repair_requirement_ids'])
        entries=[e for e in candidate['conditions'] if e['requirement_id'] in selected]
        _require(entries and {e['requirement_id'] for e in entries}==selected
                 and all(e['check_ids'] for e in entries),'recovery_repair_acceptance_coverage_missing')


def freeze_acceptance_plan(source, requirements, execution_plan, candidate, review: TrustedReview):
    _require(type(review) is TrustedReview, 'acceptance_trusted_review_required')
    _validate_candidate(source, requirements, execution_plan, candidate)
    _validate_repair_coverage(execution_plan,candidate)
    receipt = asdict(review)
    _validate_review(receipt, candidate)
    payload = {'candidate': candidate, 'review': receipt}
    # Deep-copy the serialized plan so callers cannot alter a frozen plan by
    # mutating the candidate's lists after registration.
    import json
    return json.loads(canonical(dict(payload, id=digest(payload))))


def verify_acceptance_plan(source, requirements, execution_plan, frozen_plan):
    """Check version integrity; the caller must also verify its registry event."""
    _require(isinstance(frozen_plan, dict) and set(frozen_plan) == {'candidate', 'review', 'id'},
             'acceptance_frozen_contract')
    _require(frozen_plan['id'] == digest({k: v for k, v in frozen_plan.items() if k != 'id'}),
             'acceptance_frozen_hash')
    _validate_candidate(source, requirements, execution_plan, frozen_plan['candidate'])
    _validate_review(frozen_plan['review'], frozen_plan['candidate'])
    _validate_repair_coverage(execution_plan,frozen_plan['candidate'])
