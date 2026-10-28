"""Read-only exact diagnostic replay of the retained 2026-10-28 qualification.
Requires the original local ledger/journal; no provider, credentials or evaluator.
Reports only counts/hashes, never raw model content.
"""
import copy,json,socket
from pathlib import Path
from hashlib import sha256
from collections import Counter
from unittest.mock import patch
from ada import cli_gate_a_priority as entry
from ada.cli_gate_a import shared_stage
from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters import relation_reference_checks as refs
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.thin_contract import expand
from ada.agent.readiness import context,validate_correction_candidate
from ada.state import priority_delivery_runtime as runtime
root=Path.cwd();run_id='c0cc14caa8e84ef6a8c93fc58c8680f0';rid=run_id+':ada:4'
def no_network(*a,**kw):raise AssertionError('offline_diagnostic_no_network')
with patch.object(socket.socket,'connect',no_network),patch.object(socket,'create_connection',no_network):
 with entry.session(root,shared_stage(root),root/'.local/gate-a-reference-paid-20261028/freeze.json',root/'.local/gate-a-priority-paid-20261025/runs') as (ledger,freeze,contexts):
  ctx=contexts['priority-qualification'];store=ctx['store'];state=store.load();events=store.events();before=(runtime.snapshot(ledger),list(store.connection.iterdump()))
  row=ledger.request(rid);adapter=ReadinessModel(ctx['model']._frozen_config(rid),None)
  adapter.interface_version='thin-contract-v1';adapter.bind_audit_policy('action-audit-v2');adapter.bind_mapping_policy('mapping-groups-v1');adapter.bind_reference_policy('requirement-anchors-v1')
  if ctx['knowledge'] is not None:adapter.bind_knowledge(ctx['knowledge'])
  adapter.bind_thin_request(rid)
  envelope=context(ctx['source'],copy.deepcopy(state));payload=adapter.project(copy.deepcopy(envelope));binding=adapter._thin_bindings[rid]
  assert digest(payload)==row['projection'];ctx['model']._check_frozen_request(row,ctx['model']._frozen_config(rid),payload)
  captured=[];original=refs.report_errors
  def observe(errors,**kwargs):
   values=list(errors);captured.extend(values);return original(values,**kwargs)
  expanded={}
  def complete(value):
   raw=expand(json.dumps(value,ensure_ascii=False),binding,envelope,request_id=rid,audit_policy=adapter.audit_policy,mapping_policy=adapter.mapping_policy,reference_policy=adapter.reference_policy)
   expanded.update(json.loads(raw));return validate_correction_candidate(json.loads(raw),copy.deepcopy(state),ctx['source'].specification)
  with patch.object(refs,'report_errors',observe):
   result=diagnose(json.loads(row['response']),json.loads(binding.schema_json),host_validate=complete,reference_policy=adapter.reference_policy)
  recorded=[e['payload'] for e in events if e['kind']=='contract_diagnostics' and e['payload']['parent_request_id']==rid][0]
  assert json.loads(result.feedback_json)==recorded['report']
  assert (runtime.snapshot(ledger),list(store.connection.iterdump()))==before
  p=expanded['parameters'];old=state['relation_plan'];merged={kind:{v['id']:v for v in old[kind]} for kind in ('operations','relations')}
  for kind in merged:merged[kind].update({v['id']:v for v in p['plan_updates'][kind]})
  ids={x for kind in merged for x in merged[kind]};reqs={v['id'] for v in state['requirements']}|{v['id'] for v in p['updates']}
  totals=runtime.snapshot(ledger);new_rows=ledger.db.execute('SELECT actual_input,actual_output,actual_cost FROM requests WHERE run_id=?',(run_id,)).fetchall()
  output={'version':'gate-a-reference-qualification-diagnostic-v1','run_id':run_id,'request_id':rid,'code_commit':'72d1773ad319a09aa78332b0e1dae7eb85897b18','workflow_freeze_sha256':digest(freeze),'implementation_sha256':digest(freeze['code']),'raw_response_sha256':sha256(row['response'].encode()).hexdigest(),'original_projection_reproduced':True,'recorded_diagnostics_reproduced':True,'original_ledger_and_journal_unchanged':True,'diagnostic_model_api_calls':0,'terminal':state['stop_reason'],'accepted_proposals':state['model_calls'],'requirements_draft_count':len(state['requirements']),'final_candidate_admitted':False,'semantic_review_completed':False,'full_gate_a_started':False,'model_output_complete':True,'mapping':{'merged_plan_items':len(ids),'merged_requirements':len(reqs),'returned_mapping_rows':len(p['mappings']),'item_ids_that_are_requirement_ids':sum(v['item_id'] in reqs for v in p['mappings']),'targets_that_are_plan_ids':sum(t['requirement_id'] in ids for v in p['mappings'] for t in v['targets'])},'untruncated_error_counts':dict(Counter(e.code for e in captured)),'terminal_errors_before_feedback_bounding':[{'code':e.code,'path':list(e.path)} for e in captured if e.target is None],'feedback':{'total_errors':result.total_errors,'retained_errors':len(result.errors),'bytes':len(result.feedback_json.encode()),'limit_bytes':8192,'truncated':result.truncated},'interpretation':'Model mixed plan identifiers with requirement identifiers in final mappings. Even complete feedback contains an extra-row global error; increasing feedback capacity alone cannot authorize the existing reference-only correction. No ID assignment or row deletion is inferred by the host.','new_usage':{'requests':len(new_rows),'input_tokens':sum(v[0] for v in new_rows),'output_tokens':sum(v[1] for v in new_rows),'cost_micros':sum(v[2] for v in new_rows)},'stage':{k:totals[k] for k in ('runs','requests','occupied_micros','input_tokens','output_tokens')},'request_status_counts':dict(ledger.db.execute('SELECT status,count(*) FROM requests GROUP BY status').fetchall())}
  output.update(diagnostic_script=str(Path(__file__).resolve().relative_to(root)),diagnostic_script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),reproduce_command='PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. python -m docs.audits.gate_a_reference_qualification_diagnostic')
  Path('docs/reports/gate_a_reference_qualification_result.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
  print(json.dumps(output,ensure_ascii=False))
