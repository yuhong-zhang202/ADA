"""Offline design arithmetic; read-only ledger, no ADA runtime or network imports.

This script does not generate an executable spending plan or change any ledger.
All amounts are integer millionths of CNY. Closure envelopes are assumptions,
not evidence that the remaining business work fits the given number of calls.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def snapshot(path):
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        plan_body = db.execute('SELECT body FROM plan WHERE singleton=1').fetchone()[0]
        plan = json.loads(plan_body)
        # Never emit projections, response bodies, run manifests or credentials.
        rows = db.execute('SELECT status,count(*),sum(reserve_cost),sum(actual_cost),'
                          'sum(coalesce(actual_input,reserve_input)),'
                          'sum(coalesce(actual_output,reserve_output)) '
                          'FROM requests GROUP BY status ORDER BY status').fetchall()
        occupied = db.execute("SELECT sum(CASE WHEN status='SETTLED' THEN actual_cost "
                              "ELSE reserve_cost END) FROM requests").fetchone()[0]
        table_hashes = {}
        # Hash every existing table without exporting its content; use one read snapshot.
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            quoted = '"' + name.replace('"', '""') + '"'
            table_hashes[name] = digest(db.execute('SELECT * FROM ' + quoted + ' ORDER BY rowid').fetchall())
        return {'runs': db.execute('SELECT count(*) FROM runs').fetchone()[0],
                'requests': sum(r[1] for r in rows), 'by_status': rows,
                'occupied_micros': occupied, 'remaining_micros': 40_000_000-occupied,
                'plan_sha256': hashlib.sha256(plan_body.encode()).hexdigest(),
                'registered_max_runs': plan['max_runs'],
                'registered_stage_limits': plan['limits']['stage'],
                'tables_sha256': table_hashes}


def arithmetic(history):
    output = 12_298
    def cost(caps):
        return sum(cap*2 + output*8 for cap in caps)
    five = [20_000,100_000,120_000,100_000,160_000]
    correction = [190_000]
    n_full = [20_000]+[120_000]*8+[100_000,160_000]
    # Proposed O full-scope extension: one analysis, eight drafts, eight reviews.
    # Existing O only has a two-clause experimental runner; this is not implemented.
    o_full = [20_000]+[120_000]*8+[100_000]*8
    # Inventory budget allowance: O analysis/draft/review, N plan/draft/critic/revise,
    # common contract repair, dynamic investigation/action, constrained owner.
    # Ten representative calls do not prove all provider branches work.
    parts = {
        'compatibility_assumption_10x20k': [20_000]*10,
        'development_O_and_N_including_one_correction_each': (five+correction)*2,
        'formal_six_including_one_correction_each': (five+correction)*6,
        'four_raw_diagnostics': [100_000]*4,
        'full_N_and_shared_correction': n_full+correction,
        'full_O_and_shared_correction': o_full+correction,
        # One correction shared across full derivation and continuation, not twice.
        'closure_normal_pool_assumption_37x100k': [100_000]*37,
    }
    rows = {k: {'calls': len(v), 'input_cap_total': sum(v),
                'output_reservation_total': len(v)*output, 'reserve_micros': cost(v)}
            for k,v in parts.items()}
    experiment = sum(rows[k]['reserve_micros'] for k in list(parts)[:4])
    experiment_calls = sum(rows[k]['calls'] for k in list(parts)[:4])
    totals = {}
    for arm in ('N','O'):
        full = rows['full_'+arm+'_and_shared_correction']
        closure = rows['closure_normal_pool_assumption_37x100k']
        increment = experiment+full['reserve_micros']+closure['reserve_micros']
        calls = experiment_calls+full['calls']+closure['calls']
        totals[arm] = {'increment_micros': increment,
                       'cumulative_micros': history['occupied_micros']+increment,
                       'over_40_micros': history['occupied_micros']+increment-40_000_000,
                       'additional_requests': calls,
                       'cumulative_requests': history['requests']+calls,
                       'fully_funded': history['occupied_micros']+increment<=40_000_000}
    optimistic = cost(five*8+[100_000]*4+n_full+[100_000]*38)
    assert cost(five)==1_491_920 and cost(correction)==478_384
    assert cost(n_full)==3_562_224 and cost(o_full)==5_232_528
    assert history['occupied_micros']+optimistic>40_000_000
    assert not any(x['fully_funded'] for x in totals.values())
    return {'price_input_micros_per_token':2, 'price_output_micros_per_token':8,
            'output_reservation_per_call':output, 'parts':rows,
            'experiment_reserve_micros':experiment,
            'experiment_cumulative_micros':history['occupied_micros']+experiment,
            'full_scenarios':totals,
            'optimistic_excluding_compatibility_and_corrections_cumulative_micros':history['occupied_micros']+optimistic,
            'closure_call_sufficiency':'UNVERIFIED',
            'new_interfaces_capacity':'NOT_IMPLEMENTED_NOT_VALIDATED',
            'paid_admission':'NO_GO', 'not_a_runtime_plan':True}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ledger',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    before=snapshot(args.ledger)
    assert before['requests']==393 and before['runs']==48
    assert before['occupied_micros']==22_119_246
    assert {r[0]:r[1] for r in before['by_status']}=={'SETTLED':391,'UNKNOWN':2}
    report={'version':'gate-a-thin-interface-design-audit-v1','api_calls':0,
            'ledger_access':'sqlite_mode_ro_query_only','baseline':before,
            'budget':arithmetic(before)}
    after=snapshot(args.ledger)
    assert before==after, 'ledger changed during read-only audit'
    report['ledger_all_table_hashes_unchanged']=True
    with args.output.open('x') as f: json.dump(report,f,indent=2,ensure_ascii=False)
    print(json.dumps({'api_calls':0,'occupied_micros':before['occupied_micros'],
                      'remaining_micros':before['remaining_micros'],
                      'budget':report['budget']['full_scenarios'],
                      'ledger_unchanged':True}))


if __name__=='__main__': main()
