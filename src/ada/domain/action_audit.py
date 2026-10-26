"""Host-selected, versioned rules for top-level action audit prose.

The historical policy is deliberately unchanged.  No model field selects a
policy, and audit warnings never grant tool, evidence or acceptance authority.
"""
import json

LEGACY = 'action-audit-v1'
SEPARATED = 'action-audit-v2'
CONCISION_TARGET = 600


def validate_policy(version):
    if version not in (LEGACY, SEPARATED):
        raise ValueError('action_audit_policy_unsupported')
    return version


def policy_from_manifest(manifest):
    if not isinstance(manifest, dict):
        raise ValueError('action_audit_manifest_required')
    # Historical manifests predate this host-only feature. Explicit null or
    # unknown values are not an alternative way to request legacy behavior.
    return validate_policy(manifest['audit_policy'] if 'audit_policy' in manifest else LEGACY)


def validate_reason(value, policy):
    validate_policy(policy)
    if not isinstance(value, str):
        raise ValueError('invalid action reason')
    if policy == LEGACY:
        if len(value) > CONCISION_TARGET:
            raise ValueError('invalid action reason')
    elif not value.strip():
        raise ValueError('invalid action reason')


def audit_metadata(action, policy):
    """Metadata only: do not alter the action or infer business validity."""
    validate_policy(policy)
    if policy == LEGACY:
        return {}
    reason = action.get('reason') if isinstance(action, dict) else None
    validate_reason(reason, policy)
    warnings = []
    if len(reason) > CONCISION_TARGET:
        warnings.append({'code': 'reason_concision_target_exceeded', 'pointer': '/reason',
                         'characters': len(reason), 'target_characters': CONCISION_TARGET})
    return {'audit_policy': policy, 'audit_warnings': warnings}


def action_json(raw, policy):
    """Legacy decoding stays historical; new requests reject ambiguous JSON."""
    validate_policy(policy)
    if policy == LEGACY:
        return json.loads(raw)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('action_duplicate_json_key')
            result[key] = value
        return result
    def invalid_constant(_):
        raise ValueError('action_non_json_number')
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant)
