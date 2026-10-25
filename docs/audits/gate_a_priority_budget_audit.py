"""Read-only route scenarios, not an executable budget amendment or permission.

One qualification, representative interface checks and one full Gate A run.
The later 26-call pool is finite, shared by ADA/owner, and is not a claim of
business sufficiency. All costs use undiscounted pricing; UNKNOWN stays held.
"""
import argparse
import json
from pathlib import Path
from docs.audits.gate_a_interface_budget_audit import snapshot


def arithmetic(history):
    def cost(caps):
        return sum(n * 2 + 12298 * 8 for n in caps)
    common = {
        'seven_representative_interfaces': [20000] * 7,
        'one_five_step_qualification_and_one_correction': [20000, 100000, 120000, 100000, 160000, 190000],
        'one_full_eight_clause_derivation': [20000] + [120000] * 8 + [100000, 160000],
        'one_shared_full_run_correction': [190000],
    }
    rows = {k: {'requests': len(v), 'input_caps': v, 'reserve_micros': cost(v)} for k, v in common.items()}
    variants = []
    for cap in (100000, 120000, 160000):
        caps = [n for v in common.values() for n in v] + [cap] * 26
        cumulative = history['occupied_micros'] + cost(caps)
        variants.append({'later_shared_calls': 26, 'later_per_call_input_cap': cap,
                         'later_pool_reserve_micros': cost([cap] * 26),
                         'new_requests': len(caps), 'cumulative_requests': history['requests'] + len(caps),
                         'new_input_reservations': sum(caps), 'new_output_reservations': len(caps) * 12298,
                         'cumulative_cost_micros': cumulative, 'remaining_micros': 40000000 - cumulative,
                         'within_cost_cap': cumulative <= 40000000,
                         'request_limit_amendment_required': history['requests'] + len(caps) > history['registered_stage_limits']['calls']})
    assert variants[-1]['cumulative_cost_micros'] == 39976830
    assert all(v['new_requests'] == 51 for v in variants)
    return {'parts': rows, 'variants': variants,
            'tool_count_upper_bound': {'derivation': 11, 'later_ADA_and_owner_shared_pool': 26,
                                     'harness_prepare_and_accept': 2, 'maximum_tool_executions': 39,
                                     'note': 'Owner requests consume the shared pool but do not add ADA tool executions.'},
            'qualification_semantics': 'One predeclared case-specific qualification, not the old six-run comparison.',
            'closure_call_sufficiency': 'UNVERIFIED_FINITE_ATTEMPT',
            'actual_capacity_admission': 'SEPARATE_RECEIPT_REQUIRED',
            'request_reservation_and_future_protection': 'OFFLINE_CANDIDATE_SEPARATE_RUNTIME_REVIEW_REQUIRED',
            'paid_admission': 'NO_GO_NO_NEW_PAID_AUTHORIZATION', 'not_a_runtime_plan': True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ledger', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    before = snapshot(args.ledger)
    if (before['runs'], before['requests'], before['occupied_micros']) != (48, 393, 22119246):
        raise ValueError('Historical ledger changed; recalculate instead of reusing the proposal.')
    report = {'version': 'gate-a-priority-design-budget-v1', 'api_calls': 0,
              'baseline': before, 'scenarios': arithmetic(before)}
    if snapshot(args.ledger) != before:
        raise ValueError('Ledger changed during read-only audit.')
    report['ledger_all_table_hashes_unchanged'] = True
    with args.output.open('x') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps({'api_calls': 0, 'historical_occupied_micros': before['occupied_micros'],
                      'scenarios': [{k: v[k] for k in ('later_per_call_input_cap', 'cumulative_cost_micros',
                                                     'cumulative_requests')} for v in report['scenarios']['variants']],
                      'paid_admission': report['scenarios']['paid_admission']}))


if __name__ == '__main__':
    main()
