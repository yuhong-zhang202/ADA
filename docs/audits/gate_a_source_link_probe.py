"""Read-only measurement of the failed source-link contract; never repair a candidate."""
import argparse
import copy
import json
import hashlib
from itertools import product
import socket
from pathlib import Path
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical
from ada.agent.readiness import context
from ada.state import priority_delivery_runtime as runtime
from scripts.mapping_history_compatibility import table_hashes


def main():
    if not __debug__:
        raise RuntimeError('audit_requires_assertions_enabled')
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('root','stage','runs','freeze','output'):
        p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args()
    with entry.session(a.root,a.stage,a.freeze,a.runs) as (ledger,freeze,contexts):
        before=runtime.snapshot(ledger)
        ctx=contexts[entry.policy.QUALIFICATION];store=ctx['store'];state=store.load()
        assert store.run_id=='66caaffd8e214059b475065535621f66'
        assert state['done'] and state['stop_reason']=='INCOMPLETE_MODEL_nonrepairable_contract_error'
        journal=table_hashes(store.connection)
        rid=store.run_id+':ada:0';row=ledger.request(rid)
        recorded=[e['payload'] for e in store.events() if e['kind']=='contract_diagnostics']
        assert len(recorded)==1 and recorded[0]['parent_request_id']==rid
        response_sha256=hashlib.sha256(row['response'].encode()).hexdigest()
        assert recorded[0]['parent_raw_sha256']==response_sha256
        original=ctx['model'].original_request_reader(rid,context(ctx['source'],state))
        host=json.loads(original['host_interpretation']['raw'])['parameters']
        operations=host['plan']['operations'];rows=host['source_obligations']
        basis={(source,op['id']) for op in operations for source in op['basis']['source_ids']}
        declared={(r['source_id'],op) for r in rows for op in r['operation_ids']}
        wire=json.loads(row['response']);sketch=copy.deepcopy(wire)
        for r in sketch['parameters']['obligations']:del r['ops']
        size=lambda v:{'canonical_utf8_bytes':len(canonical(v)),
                       'reserialized_ascii_json_bytes':len(json.dumps(v,separators=(',',':')).encode())}
        original_size=size(wire);sketch_size=size(sketch)
        # A lawful old record can intentionally select a strict subset of basis edges.
        b={('S1','op_a'),('S1','op_b')};o={('S1','op_a')}
        assert o < b and {s for s,_ in o}=={s for s,_ in b}
        universe=[('S1','op_a'),('S1','op_b'),('S2','op_a'),('S2','op_b')]
        valid=invalid=0
        for basis_bits in product((False,True),repeat=4):
            for selected_bits in product((False,True),repeat=4):
                base={edge for edge,on in zip(universe,basis_bits) if on}
                selected={edge for edge,on in zip(universe,selected_bits) if on}
                if not selected <= base:
                    invalid+=1;continue
                encoded={edge:(1 if edge in selected else 0) for edge in base}
                assert set(encoded)==base and {edge for edge,role in encoded.items() if role==1}==selected
                valid+=1
        assert (valid,invalid)==(81,175)
        ctx['source'].check_unchanged();ctx['knowledge'].check_current()
        assert runtime.snapshot(ledger)==before and table_hashes(store.connection)==journal
        result={'version':'source-link-contract-offline-probe-v1','run_id':store.run_id,
            'source_response_sha256':response_sha256,
            'operations':len(operations),'normal_source_rows':len(rows),
            'operation_basis_edges':len(basis),'row_selected_edges':len(declared),
            'intersection':len(basis & declared),'row_edges_absent_from_basis':len(declared-basis),
            'basis_edges_absent_from_rows':len(basis-declared),
            'basis_sources':len({s for s,_ in basis}),
            'applicable_sources_without_basis_operation':[r['source_id'] for r in rows if r['applicability']=='applies' and not any(s==r['source_id'] for s,_ in basis)],
            'observed_invalid_candidate_original_preserved':True,
            'size_only_sketch_not_executed':{'change':'delete only model-filled obligations.ops','before':original_size,'after':sketch_size,
                'saved':{k:original_size[k]-sketch_size[k] for k in original_size}},
            'strict_subset_counterexample':{'basis_edges':sorted(b),'selected_edges':sorted(o),'new_inverse_adds_edge':['S1','op_b'],
                'lossless_reconstruction_of_old_selection':False},
            'neutral_two_source_two_operation_algebra':{'valid_set_pairs_roundtrip':valid,'inconsistent_pairs_excluded':invalid,'empty_graphs_included':True,'not_a_full_contract_or_capacity_test':True},
            'new_policy_implemented':False,'new_capacity_verified':False,'semantic_pass':False,
            'ledger_and_journal_unchanged':True,'api_calls':0,'key_loaded':False}
        entry.write_new(a.output,result)
        print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    def deny(*a,**k):raise AssertionError('offline_probe_network_forbidden')
    with patch.object(socket.socket,'connect',deny),patch.object(entry.HTTPSJSONTransport,'post',deny):main()
