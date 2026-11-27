"""Compare the measured new qualification inputs to the frozen route inventory."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json

from ada.adapters.catalog import digest
from ada.cli_gate_a_priority import load_freeze, read_bytes, write_new
from ada.state import plan_link_window as window, incremental_window as incremental


def routes(matrix):
    rows = [dict(row, plan_family=report['plan_family'], anchor_profile=report['anchor_profile'], measure_kind=kind)
            for report in matrix['reports'] for kind in ('ordinary', 'corrections') for row in report[kind]]
    rows.extend(dict(row, measure_kind='ordinary') for row in matrix['additional_ordinary'])
    return [row for row in rows if row['scenario'].startswith('reachable')]


def identities(rows):
    fields = ('case', 'phase', 'variant', 'scenario', 'anchor_profile', 'plan_family', 'measure_kind',
              'invalid_reference_path', 'diagnostic_paths', 'diagnostic_error_codes', 'input_cap', 'wire_cap',
              'status', 'error', 'runtime_error', 'ten_percent_margin', 'corrected_full_host_valid',
              'response_character_limit_passed', 'whole_candidate_retained', 'whole_parent_payload_retained',
              'admitted', 'expected_contract_stop')
    return Counter(digest({key: row.get(key) for key in fields}) for row in rows)


def measured_rows(rows):
    for row in rows:
        assert row['admitted'] is True and row['wire_schema']['status'] == 'RAN' and row['wire_schema']['valid'] is True
        for actual, cap in [('wire_bytes', 'wire_cap'), ('conservative_input_tokens', 'input_cap')]:
            assert type(row[actual]) is int and 0 <= row[actual] * 10 <= row[cap] * 9
        if row.get('measure_kind') == 'corrections' or 'raw_characters' in row:
            assert type(row['raw_characters']) is int and 0 <= row['raw_characters'] <= 65536


def summarize(root, directory):
    if not __debug__:
        raise ValueError('matrix_audit_requires_assertions')
    freeze = load_freeze(root, directory/'freeze.json')
    reference = json.loads(read_bytes(root/'docs/reports/gate_a_plan_link_window_capacity.json'))['matrices']
    layer = incremental.latest(freeze)
    result = {}
    for name in ('ordinary', 'roles', 'links'):
        base = read_bytes(window.ORIGINAL_ROOT/'.local/gate-a-plan-link-20261124'/('final-'+name+'.json'), 4194304)
        assert sha256(base).hexdigest() == reference[name]['raw_sha256']
        raw = read_bytes(directory/(name+'.json'), 4194304)
        matrix = json.loads(raw)
        assert matrix['implementation_unchanged'] is True and matrix['model_api_calls'] == 0
        assert matrix['predeclared_manifest_sha256'] == reference[name]['predeclared_manifest_sha256']
        assert matrix['mandatory_route_capacity_status'] == 'GO_OFFLINE_CAPACITY_ONLY'
        assert matrix['relation_representation'] == (incremental.REPRESENTATION if layer is incremental else 'shared-context-source-edges-v3')
        assert {k:v for k,v in matrix['implementation_sha256'].items() if k.startswith('src/')} == {
            k:v for k,v in freeze['code'].items() if k.startswith('src/')}
        rows = routes(matrix)
        historical = routes(json.loads(base))
        if layer is incremental:
            for row in historical:
                if row['case'].startswith('two_clauses_40') and row['measure_kind'] == 'corrections' and row.get('input_cap') == 200000:
                    row['input_cap'] = incremental.CORRECTION_CAP
        assert identities(rows) == identities(historical)
        needed = [row for row in rows if not row.get('expected_contract_stop')]
        stops = [row for row in rows if row.get('expected_contract_stop')]
        assert len(needed) == matrix['required_payload_count'] == 861
        assert len(stops) == matrix['expected_terminal_stops'] == 48
        assert all(row['status']=='REPAIR_NOT_ELIGIBLE' for row in stops)
        measured_rows(needed)
        assert len(matrix['syntax_extremes']) == 6 and all(r['admitted'] is False for r in matrix['syntax_extremes'])
        for report in matrix['reports']:
            assert {c['case'] for c in report['cases']} == {'two_clauses_40','eight_clauses_40'}
            for case in report['cases']:
                overlay = case['normal_input_overlay']
                inputs = freeze['qualification'] if case['case'] == 'two_clauses_40' else freeze
                assert overlay['freeze_sha256']==digest(freeze) and overlay['source_version']==inputs['source_version']
                assert overlay['knowledge_identity']==inputs['knowledge']['identity']
                assert overlay['normal_input_file_sha256']['knowledge/grants']==inputs['knowledge']['grants_sha256']
                assert overlay['rubric_or_candidate_loaded'] is False
        supplemental = []
        if name == 'roles':
            supplemental = matrix['supplemental_planning_source_role_corrections']
        if name == 'links':
            supplemental = [r for r in needed if 'missing_selected_operation' in r.get('diagnostic_error_codes',[])]
        if name != 'ordinary':
            assert len(supplemental)==72 and all(r['corrected_full_host_valid'] is True for r in supplemental)
            measured_rows(supplemental)
        result[name] = dict(sha256=sha256(raw).hexdigest(), shapes=len(needed), expected_stops=len(stops),
                            rejected_extremes=6, supplemental=len(supplemental))
    return dict(code_sha256=digest(freeze['code']), freeze_sha256=digest(freeze), matrices=result,
                model_api_calls=0, normal_qualification_sha256=layer.CASE_SHA, counts_overlap=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    args = parser.parse_args()
    summary = summarize(Path.cwd(),args.directory)
    write_new(args.directory/'capacity.json',summary)
    print(json.dumps(summary, sort_keys=True))
