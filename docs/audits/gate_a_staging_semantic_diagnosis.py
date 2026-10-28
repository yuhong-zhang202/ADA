"""Offline descriptive audit of one failed candidate; no provider or ledger writes."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
from ada.cli_gate_a_priority import ReadOnlyLedger
from ada.state.priority_delivery_runtime import snapshot

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--stages', type=Path, required=True)
parser.add_argument('--stage', type=Path, required=True)
parser.add_argument('--output', type=Path, required=True)
a = parser.parse_args()
export = json.loads(a.stages.read_text())
if export['run_id'] != '0c2999a2f1854779ad88889e50c5b19d':
    raise ValueError('diagnosis_run_mismatch')
s = export['stages']
initial = {r['id']: r for r in s['relation_initial_draft']}
final = {r['id']: r for r in s['requirements']}
with closing(ReadOnlyLedger(a.stage)) as ledger:
    before = snapshot(ledger)
    rows = ledger.db.execute('SELECT id,status,actual_input,actual_output,actual_cost FROM requests WHERE run_id=? ORDER BY rowid', ('0c2999a2f1854779ad88889e50c5b19d',)).fetchall()
    assert snapshot(ledger) == before
scalar_fields = ('description', 'capability', 'freshness', 'alternative')
list_fields = ('entities', 'information', 'relationships', 'source_conditions', 'acceptance')
r = {
    'status': 'OFFLINE_DIAGNOSIS_NOT_ACCEPTANCE', 'api_calls': 0,
    'ledger_unchanged': True, 'ledger_fingerprint': before['ledger_fingerprint'],
    'initial_count': len(initial), 'final_count': len(final),
    'added_requirements': sorted(set(final)-set(initial)),
    'changed_fields': {rid: [k for k in final[rid] if k != 'version' and final[rid][k] != initial[rid][k]] for rid in initial if final[rid] != initial[rid]},
    'plan_operations': len(s['relation_plan']['operations']),
    'relation_kinds': dict(Counter(x['kind'] for x in s['relation_plan']['relations'])),
    'operations_whose_inputs_only_name_authority_ids': [x['id'] for x in s['relation_plan']['operations'] if x['input_facts'] == x['basis']['source_ids']],
    'empty_relationship_requirements': [rid for rid, q in final.items() if not q['relationships']],
    'max_scalar_chars': max(len(q[k]) for q in final.values() for k in scalar_fields),
    'max_list_item_chars': max(len(v) for q in final.values() for k in list_fields for v in q[k]),
    'max_list_items': max(len(q[k]) for q in final.values() for k in list_fields),
    'public_limits': {'scalar_chars':800,'list_item_chars':300,'list_items':20,'requirements':40,'output_tokens':12288},
    'requests': [dict(zip(('id','status','input_tokens','output_tokens','cost_micros'), row)) for row in rows],
    'budget_arithmetic_only': {'current_micros':before['occupied_micros'],'same_caps_qualification':2288688,'same_caps_full':15236976,'hypothetical_total':before['occupied_micros']+2288688+15236976,'cap':41000000},
    'limitations': ['No causal model ablation performed','No semantic correctness inferred from counters','Future changed prompt or contract capacity remains unverified','No new paid window authorized'],
}
with a.output.open('x') as output:
    output.write(json.dumps(r, ensure_ascii=False, indent=2)+'\n')
print(json.dumps(r,ensure_ascii=False))
