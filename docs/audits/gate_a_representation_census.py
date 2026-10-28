"""Offline size attribution, not an adapter or a new capacity acceptance test.

Reuses the unchanged mandatory source-review fixtures. No API, key, ledger or
rubric is read. Candidate encodings are measurements only, never sent to a model.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ada.adapters.catalog import canonical, digest
from ada.adapters.relation_reasoning import unpack_repeated_text
from docs.audits import gate_a_source_review_capacity as baseline

FIELD_ALIASES = {
    'trigger_alternatives_unknowns': 'conditions', 'object_unit_scope': 'scope',
    'time_perspective': 'time', 'operation_ids': 'ops', 'source_ids': 'sources',
    'computed_outputs': 'outputs', 'input_facts': 'inputs',
    'source_obligations': 'obligations', 'available_facts': 'available',
    'required_facts': 'required', 'source_id': 'source',
    'requirement_targets': 'req_targets', 'requirement_anchors': 'anchors',
    'requirement_id': 'requirement', 'missing_or_unsupported': 'gap',
    'admissible_situation': 'situation', 'affected_scope': 'affected',
}


def rename_fields(value, names):
    if isinstance(value, dict):
        renamed = {names.get(k, k): rename_fields(v, names) for k, v in value.items()}
        if len(renamed) != len(value):
            raise ValueError('measurement_alias_collision')
        return renamed
    if isinstance(value, list):
        return [rename_fields(v, names) for v in value]
    return value


def size(value):
    return len(canonical(value))


def distribution(value):
    keys, strings = Counter(), Counter()
    def visit(v):
        if isinstance(v, dict):
            for k, x in v.items():
                keys[k] += 1
                visit(x)
        elif isinstance(v, list):
            for x in v:
                visit(x)
        elif isinstance(v, str):
            strings[v] += 1
    visit(value)
    return {
        'serialized_utf8_bytes': size(value),
        'key_bytes_including_quotes_colon': sum((size(k) + 1) * n for k, n in keys.items()),
        'string_value_bytes_including_quotes': sum(size(v) * n for v, n in strings.items()),
        'repeated_value_upper_bound_before_reference_cost': sum(size(v) * (n - 1) for v, n in strings.items()),
        'top_key_costs': [{'key': k, 'count': n, 'bytes': (size(k) + 1) * n}
                          for k, n in sorted(keys.items(), key=lambda item: (size(item[0]) + 1) * item[1], reverse=True)[:12]],
    }


def intern_tree(value):
    """Measurement-only exact subtree sharing; no textual/semantic merging."""
    counts = Counter()
    def scan(v):
        if isinstance(v, (dict, list, str)) and size(v) >= 48:
            counts[canonical(v)] += 1
        if isinstance(v, dict):
            if set(v) == {'$shared'}:
                raise ValueError('measurement_marker_collision')
            for x in v.values(): scan(x)
        elif isinstance(v, list):
            for x in v: scan(x)
    scan(value)
    table, indices = [], {}
    def walk(v):
        encoded = canonical(v)
        if counts[encoded] > 1 and len(encoded) >= 48:
            if encoded not in indices:
                indices[encoded] = len(table)
                table.append(copy.deepcopy(v))
            return {'$shared': indices[encoded]}
        if isinstance(v, dict): return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list): return [walk(x) for x in v]
        return v
    result = {'data': walk(value), 'shared': table,
              'encoding': 'Replace each sole $shared object by the exact indexed shared value. All other content and order are unchanged.'}
    def restore(v):
        if isinstance(v, dict):
            if set(v) == {'$shared'}: return copy.deepcopy(table[v['$shared']])
            return {k: restore(x) for k, x in v.items()}
        if isinstance(v, list): return [restore(x) for x in v]
        return v
    assert restore(result['data']) == value
    return result


def explain(payload):
    user = json.loads(payload['messages'][1]['content'])
    context = unpack_repeated_text(user) if 'text_locations' in user else user.get('context')
    result = {'payload_sha256': digest(payload),
              'current_wire_bytes': len(json.dumps(payload, separators=(',', ':')).encode()),
              'current_conservative_input_tokens': size(payload) + 512,
              'native_schema_bytes': size(payload['response_format']),
              'system_characters': len(payload['messages'][0]['content']),
              'first_user_serialized_bytes': size(payload['messages'][1]['content']),
              'existing_text_dictionary_bytes': size(user.get('text_dictionary', [])),
              'existing_text_locations_bytes': size(user.get('text_locations', {}))}
    if context is None:
        return result
    result['components'] = {'specification': distribution(context['specification'])}
    for k, v in context['state'].items():
        result['components']['state.' + k] = distribution(v)
    result['context'] = distribution(context)
    reconstructed = {'contract': user.get('contract'), 'context': context}
    candidate = copy.deepcopy(payload)
    candidate['messages'][1]['content'] = canonical(intern_tree(reconstructed)).decode()
    result['shared_context_only'] = {
        'conservative_input_tokens': size(candidate) + 512,
        'wire_bytes': len(json.dumps(candidate, separators=(',', ':')).encode()),
        'roundtrip_equal': True,
        'status': 'SIZE_EXPERIMENT_ONLY_NOT_SUPPORTED_RUNTIME'}
    if len(payload['messages']) > 2:
        feedback = json.loads(payload['messages'][-1]['content'])
        result['correction_components'] = {k: distribution(v) for k, v in feedback.items()}
        result['parent_response_characters'] = len(canonical(feedback['original_candidate']).decode())
    return result


def summarize_existing(directory, destination=None):
    """Attribute saved requests without rerunning unaffected baseline checks."""
    base = json.loads((directory / 'baseline.json').read_text())
    rows = [r for group in base['reports'] for key in ('ordinary', 'corrections') for r in group[key]]
    rows += base['additional_ordinary']
    required = [r for r in rows if r.get('scenario', '').startswith('reachable') and not r.get('expected_contract_stop')]
    required_hashes = {r['payload_sha256'] for r in required if 'payload_sha256' in r}
    result = {'baseline_required': len(required), 'baseline_passed': sum(r['admitted'] for r in required),
              'baseline_failed': sum(not r['admitted'] for r in required),
              'baseline_status': base['mandatory_route_capacity_status'],
              'syntax_extremes_all_fit': base['all_syntax_extremes_covered'],
              'baseline_report_sha256': __import__('hashlib').sha256((directory / 'baseline.json').read_bytes()).hexdigest(),
              'field_aliases': FIELD_ALIASES, 'proposed_interface_implemented': False,
              'proposed_capacity_go': False, 'selected_payloads': {}}
    phase_maxima = {}
    for row in required:
        if row.get('phase') and 'conservative_input_tokens' in row:
            phase = row['phase']
            if phase not in phase_maxima or row['conservative_input_tokens'] > phase_maxima[phase]['conservative_input_tokens']:
                phase_maxima[phase] = {k: row[k] for k in ('case', 'payload_sha256', 'conservative_input_tokens', 'input_cap')}
    result['baseline_mandatory_ordinary_maxima'] = phase_maxima
    paths = [*directory.glob('*_correction.json'), *directory.glob('*_ordinary.json')]
    for path in sorted(paths):
        if not path.stem.startswith('relation_'):
            continue  # The proposed encoding does not change downstream tools.
        payload = json.loads(path.read_text())
        if digest(payload) not in required_hashes:
            continue  # Do not relabel stress/syntax-only cases as mandatory.
        candidates = [(path.stem, payload)]
        if path.stem.endswith('_correction'):
            candidates.append((path.stem.replace('_correction', '_parent'), dict(payload, messages=payload['messages'][:-1])))
        for label, candidate in candidates:
            if digest(candidate) not in required_hashes:
                continue
            analysis = explain(candidate)
            user = json.loads(candidate['messages'][1]['content'])
            context = unpack_repeated_text(user) if 'text_locations' in user else user['context']
            measured = copy.deepcopy(candidate)
            # Retain the larger ORIGINAL schema and original correction message;
            # count the exact alias legend as additional request overhead. This
            # is a conservative size sketch, not a callable new wire contract.
            shared = intern_tree({'contract': user.get('contract'), 'context': context})
            shared['proposed_output_field_aliases'] = FIELD_ALIASES
            measured['messages'][1]['content'] = canonical(shared).decode()
            analysis['shared_context_with_alias_legend_size_sketch'] = {
                'conservative_input_tokens': size(measured) + 512,
                'wire_bytes': len(json.dumps(measured, separators=(',', ':')).encode()),
                'original_larger_schema_and_correction_retained': True,
                'runtime_validated': False}
            if label.endswith('_correction'):
                raw = json.loads(candidate['messages'][-1]['content'])['original_candidate']
                compact = rename_fields(raw, FIELD_ALIASES)
                restored = rename_fields(compact, {v: k for k, v in FIELD_ALIASES.items()})
                assert restored == raw
                analysis['output_alias_size_sketch'] = {
                    'original_characters': len(canonical(raw).decode()),
                    'proposed_characters': len(canonical(compact).decode()),
                    'roundtrip_equal': True, 'values_and_array_order_unchanged': True,
                    'model_generation_tested': False}
            result['selected_payloads'][label] = analysis
    with (destination or directory / 'summary.json').open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--normal-freeze', type=Path)
    parser.add_argument('--summarize-existing', action='store_true')
    parser.add_argument('--summary-output', type=Path)
    args = parser.parse_args()
    if args.summarize_existing:
        result = summarize_existing(args.output_dir, args.summary_output)
        print(json.dumps({k: result[k] for k in ('baseline_required', 'baseline_failed', 'proposed_capacity_go')}))
        return
    args.output_dir.mkdir(parents=True, exist_ok=False)
    inherited = baseline.staged.reference.inherited
    old_sizes = inherited.sizes
    captured, payloads, maxima = {}, {}, {}
    def sizes(payload):
        result = old_sizes(payload)
        # Keep exact unique requests locally, avoiding duplicates from repeated
        # project/host validation of the same mandatory request.
        user = json.loads(payload['messages'][1]['content'])
        context = user.get('context', {})
        phase = context.get('state', {}).get('phase', 'other')
        correction = len(payload['messages']) > 2 and 'contract_repair' in payload['messages'][-1]['content']
        identity = digest(payload)
        captured[identity] = {'phase': phase, 'correction': correction, **result}
        if identity not in payloads:
            payloads[identity] = copy.deepcopy(payload)
        return result
    argv = ['source-review-capacity', '--output', str(args.output_dir / 'baseline.json')]
    if args.normal_freeze: argv += ['--normal-freeze', str(args.normal_freeze)]
    with patch.object(sys, 'argv', argv), patch.object(inherited, 'sizes', sizes):
        baseline_exit = baseline.main()
    baseline_report = json.loads((args.output_dir / 'baseline.json').read_text())
    rows = [r for group in baseline_report['reports'] for kind in ('ordinary', 'corrections') for r in group[kind]]
    rows += baseline_report['additional_ordinary']
    required_hashes = {r['payload_sha256'] for r in rows if r.get('scenario', '').startswith('reachable')
                       and not r.get('expected_contract_stop') and 'payload_sha256' in r}
    for identity in required_hashes:
        payload = payloads[identity]
        phase, correction = captured[identity]['phase'], captured[identity]['correction']
        key = phase + (':correction' if correction else ':ordinary')
        if key not in maxima or size(payload) > size(maxima[key]):
            maxima[key] = payload
        if correction:
            raw = json.loads(payload['messages'][-1]['content'])['original_candidate']
            parent_key = phase + ':largest_parent'
            if parent_key not in maxima or len(canonical(raw).decode()) > len(canonical(json.loads(maxima[parent_key]['messages'][-1]['content'])['original_candidate']).decode()):
                maxima[parent_key] = payload
    report = {'version': 'representation-census-v1', 'business_api_calls': 0,
              'runtime_modified': False, 'baseline_exit_code': baseline_exit,
              'baseline_status': baseline_report['mandatory_route_capacity_status'],
              'mandatory_shapes': baseline_report['required_payload_count'],
              'distinct_serialized_payloads': len(captured),
              'maxima_selected_after_mandatory_filter': True,
              'counts_not_independent_test_successes': True,
              'worst_by_phase': {k: explain(v) for k, v in maxima.items()},
              'measurements': list(captured.values())}
    for k, v in maxima.items():
        (args.output_dir / (k.replace(':', '_') + '.json')).write_text(json.dumps(v, ensure_ascii=False, indent=2) + '\n')
    (args.output_dir / 'census.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'baseline': report['baseline_status'], 'shapes': report['mandatory_shapes'], 'unique_payloads': len(captured)}))


if __name__ == '__main__':
    main()
