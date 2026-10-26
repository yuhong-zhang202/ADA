"""Trusted host selection of content-only or requirement-anchor references."""

LEGACY = 'content-references-v1'
ANCHORED = 'requirement-anchors-v1'


def validate_policy(version):
    if not isinstance(version, str) or version not in (LEGACY, ANCHORED):
        raise ValueError('reference_policy_unsupported')
    return version


def policy_from_manifest(manifest):
    if not isinstance(manifest, dict):
        raise ValueError('reference_manifest_required')
    # A missing field belongs to historical runs. Explicit null is not legacy.
    return validate_policy(manifest['reference_policy'] if 'reference_policy' in manifest else LEGACY)


def metadata(policy):
    validate_policy(policy)
    return {} if policy == LEGACY else {'reference_policy': policy}
