"""Run the unchanged source-review pressure matrix through the actual new wire."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ada.adapters import relation_representation as wire
from docs.audits import gate_a_source_review_capacity as source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--normal-freeze', type=Path)
    parser.add_argument('--representation', choices=wire.VERSIONS, default=wire.VERSION)
    parser.add_argument('--missing-plan-links', action='store_true')
    args = parser.parse_args()
    from functools import partial
    correction_rows = source.staged.reference.correction_rows
    if args.missing_plan_links:
        correction_rows = partial(correction_rows, missing_plan_links=True)
    if args.representation == wire.incremental_drafts.VERSION:
        from ada.state.incremental_window import CORRECTION_CAP
        previous = correction_rows
        def correction_rows(*positional, **kwargs):
            # Only the independent two-clause run has a smaller correction budget.
            if positional[2].startswith('two_clauses_40:'):
                kwargs['correction_cap'] = CORRECTION_CAP
            return previous(*positional, **kwargs)
    staged = source.staged
    old_input, old_enrich = staged.staged_input, source.enrich
    def context(envelope, profile):
        value = old_input(envelope, profile)
        if value['state'].get('phase', '').startswith('relation_'):
            value['state'][wire.KEY] = args.representation
        return value
    def enrich(state, spec):
        value = old_enrich(state, spec)
        value['manifest'][wire.KEY] = args.representation
        return value
    argv = ['source-capacity', '--output', str(args.output)]
    if args.normal_freeze:
        argv += ['--normal-freeze', str(args.normal_freeze)]
    with patch.object(staged.reference, 'correction_rows', correction_rows), patch.object(staged, 'staged_input', context), patch.object(source, 'enrich', enrich), \
         patch.object(sys, 'argv', argv):
        status = source.main()
    # Keep the source matrix's results, counts, expected terminal stops and
    # syntax extremes verbatim; annotate which actual adapter they exercised.
    report = json.loads(args.output.read_text())
    report.update(missing_plan_links=args.missing_plan_links, version='relation-representation-capacity-v1', **{wire.KEY: args.representation})
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
