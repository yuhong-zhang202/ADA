"""Supplement the unchanged matrix with planning source-role key corrections.

The existing matrix keeps its clause-reference failures. This separate run
changes only the invalid reference location, preserving the complete original
parent, response, pressure families and all size limits. No provider calls.
"""
import argparse
import copy
import json
from hashlib import sha256
from pathlib import Path
import sys
from unittest.mock import patch

from ada.adapters.relation_representation import SOURCE_EDGES_VERSION, SOURCE_ROLE_VERSIONS
from docs.audits import gate_a_representation_capacity as representation


def main():
    if not __debug__:
        raise SystemExit('audit_requires_assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--normal-freeze', type=Path)
    parser.add_argument('--representation', choices=SOURCE_ROLE_VERSIONS, default=SOURCE_EDGES_VERSION)
    args = parser.parse_args()
    reference = representation.source.staged.reference
    old_invalid = reference.mapping.invalid_candidate

    def invalid(candidate, tool):
        if tool != 'plan_relations':
            return old_invalid(candidate, tool)
        value = copy.deepcopy(candidate)
        # This is the public decoded wire (source lists before role encoding).
        path = ('parameters', 'plan', 'operations', 0, 'basis', 'source_ids', 0)
        target = value
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = 'UNKNOWN_SOURCE_CAPACITY_ONLY'
        return value, path

    argv = ['source-role-capacity', '--output', str(args.output),
            '--representation', args.representation]
    if args.normal_freeze:
        argv += ['--normal-freeze', str(args.normal_freeze)]
    with patch.object(reference.mapping, 'invalid_candidate', invalid), patch.object(sys, 'argv', argv):
        status = representation.main()
    result = json.loads(args.output.read_text())
    selected = [dict(row, plan_family=report['plan_family'], anchor_profile=report['anchor_profile'])
                for report in result['reports'] for row in report['corrections']
                if row.get('invalid_reference_path', [])[:3] == ['parameters', 'plan', 'operations']
                and row.get('scenario', '').startswith('reachable')]
    assert len(selected) == 72
    assert all(row['invalid_reference_path'][4] == 'basis' and row['invalid_reference_path'][5] == 'sources'
               for row in selected)
    result['supplemental_planning_source_role_corrections'] = selected
    result['supplemental_scope'] = '72 source-role corrections; all other rerun rows overlap the retained original matrix'
    result['supplemental_audit_sha256'] = sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
