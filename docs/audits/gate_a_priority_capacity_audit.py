"""Offline actual thin projection sizes; no network, key, ledger or rubric reads.

The old local graph fixture supplies contexts only. Its output is not a model
answer, semantic qualification, or runtime authorization. Failed bounds remain
failures even when later, explicitly labelled capacity scenarios are measured.
"""
import copy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
from unittest.mock import patch

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.relation_reasoning import unpack_repeated_text
from ada.adapters.contract_repair import (ContractError,RepairTarget,report_errors,prepare_plan,
                                         build_repair_payload,ContractRepairError)
from ada.agent.readiness import context
from ada.state.relation_budget import configuration, CAPS, SCHEDULES, FULL
from ada.tools.readiness import ReadinessTools
from scripts import relation_reasoning_preflight as previous

HISTORY = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/issue30-recovery/.local/gate-a-recovery/runs/6164c0ac15a1416cbf3d1b6e88a6dbb0/state.sqlite')
HISTORY_SHA = '87894db0f38d59d158692255b914a01f2683c1c2cfe1bc238de398d4bfe9c9a0'
FAKE_REF = 'env:ADA_OFFLINE_CAPACITY_FAKE'


def cfg(cap):
    return replace(configuration(cap), credential_ref=FAKE_REF)


def never_connect(*args, **kwargs):
    raise AssertionError('capacity_probe_network_forbidden')


def serialized(model, envelope, request_id):
    """Same thin construction for measuring denied requests without sending."""
    return model._thin_projection(envelope,request_id)[0]


def measure(envelope, knowledge, name, cap):
    model = ReadinessModel(cfg(cap), None)
    model.interface_version = 'thin-contract-v1'
    if knowledge is not None:model.bind_knowledge(knowledge)
    request_id = 'offline:' + name + ':' + str(cap)
    model.bind_thin_request(request_id)
    result = {'case': name, 'phase': envelope['state'].get('phase'), 'role': envelope['role'],
              'input_cap': cap, 'wire_cap': model.config.max_input_bytes,
              'context_sha256': digest(envelope), 'api_calls': 0, 'content_removed_for_probe': False}
    try:
        payload = serialized(model, envelope, request_id)
        result.update(wire_bytes=len(json.dumps(payload,separators=(',',':')).encode()),
                      conservative_tokens=len(canonical(payload))+512, payload_sha256=digest(payload))
        try:
            runtime = model.project(envelope)
            assert canonical(runtime) == canonical(payload)
            result['runtime_error'] = None
        except ModelCallError as exc:result['runtime_error'] = exc.category
        result['ten_percent_margin'] = (result['wire_bytes']*10 <= model.config.max_input_bytes*9
            and result['conservative_tokens']*10 <= cap*9)
        result['admitted'] = result['ten_percent_margin'] and result['runtime_error'] is None
    except (ModelCallError,ValueError) as exc:
        result.update(admitted=False, runtime_error=getattr(exc,'category',str(exc)), ten_percent_margin=False)
    return result


def repair_measurements(envelope,knowledge,name,full_raw):
    """Mutate only actual neutral fixture reference leaves, retaining full text."""
    model=ReadinessModel(cfg(190000),None);model.interface_version='thin-contract-v1'
    model.bind_knowledge(knowledge);model.bind_thin_request('repair-parent:'+name)
    payload,binding=model._thin_projection(envelope,'repair-parent:'+name)
    value=json.loads(full_raw);bound=json.loads(binding.fields_json)
    for key in bound['action']:value.pop(key)
    for key in bound['parameters']:value['parameters'].pop(key)
    from ada.domain.relation_contract_v2 import sources
    source_ids=tuple(sources(envelope['specification']))
    requirements=envelope['state'].get('requirements',[])+value['parameters'].get('requirements',[])
    requirement_ids=tuple(dict.fromkeys(r['id'] for r in requirements))
    evidence_ids=tuple(r['id'] for r in envelope['state'].get('known_evidence',[]))
    paths=[]
    def scan(node,path=()):
        if isinstance(node,dict):
            if 'source_ids' in node and node['source_ids']:
                paths.append((path+('source_ids',0),source_ids))
            if 'requirement_id' in node and requirement_ids:
                paths.append((path+('requirement_id',),requirement_ids))
            if node.get('evidence_ids') and evidence_ids:
                paths.append((path+('evidence_ids',0),evidence_ids))
            for key,item in node.items():scan(item,path+(key,))
        elif isinstance(node,list):
            for index,item in enumerate(node):scan(item,path+(index,))
    scan(value)
    if not paths:return [{'case':name,'status':'NO_REFERENCE_LEAF_IN_FIXTURE','admitted':False}]
    rows=[]
    for requested in sorted({1,min(32,len(paths))}):
        candidate=copy.deepcopy(value);errors=[]
        for path,domain in paths[:requested]:
            target=candidate
            for part in path[:-1]:target=target[part]
            target[path[-1]]='INVALID-CAPACITY-REFERENCE'
            errors.append(ContractError(path,'unknown_reference','Choose a reference from the full visible ID domain.',
                'reference',RepairTarget(path,'reference',domain)))
        report=report_errors(errors)
        if report.truncated:
            # This is a rejected branch, never an emitted truncated feedback request.
            try:prepare_plan(run_id='offline',parent_request_id='parent',parent_status='SETTLED',
                parent_raw=json.dumps(candidate),snapshot_sha256=digest(envelope),report=report)
            except ContractRepairError as exc:
                rows.append({'case':name,'requested_errors':requested,'status':'FEEDBACK_LIMIT_REJECTED',
                    'error':str(exc),'feedback_bytes':len(report.feedback_json.encode()),'admitted':False,
                    'expected_stop':True,'api_calls':0})
            else:raise AssertionError('truncated_feedback_was_allowed')
            # Measure the largest complete report on a separate labelled fixture;
            # this does not permit continuing the over-limit candidate above.
            eligible=requested-1
            while eligible and report_errors(errors[:eligible]).truncated:eligible-=1
            if not eligible:continue
            candidate=copy.deepcopy(value)
            for path,domain in paths[:eligible]:
                target=candidate
                for part in path[:-1]:target=target[part]
                target[path[-1]]='INVALID-CAPACITY-REFERENCE'
            report=report_errors(errors[:eligible])
        raw=json.dumps(candidate,ensure_ascii=False,separators=(',',':'))
        plan=prepare_plan(run_id='offline',parent_request_id='parent',parent_status='SETTLED',
            parent_raw=raw,snapshot_sha256=digest(envelope),report=report)
        actual=build_repair_payload(payload,plan)
        wire=len(json.dumps(actual,separators=(',',':')).encode());tokens=len(canonical(actual))+512
        admitted=wire*10<=262144*9 and tokens*10<=190000*9
        rows.append({'case':name,'status':'FULL_REPAIR_PAYLOAD_MEASURED','api_calls':0,
            'error_count':report.total_errors,'feedback_bytes':len(report.feedback_json.encode()),
            'candidate_sha256':digest(candidate),'parent_wire_sha256':digest(payload),
            'payload_sha256':digest(actual),'wire_bytes':wire,'conservative_tokens':tokens,
            'input_cap':190000,'wire_cap':262144,'admitted':admitted,
            'candidate_and_context_retained':True,'semantic_quality':'NOT_TESTED'})
    return rows


def historical():
    with sqlite3.connect(HISTORY.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        value=json.loads(db.execute('SELECT body FROM checkpoint WHERE singleton=1').fetchone()[0])
    requirements=value['requirements']
    if len(requirements)!=34 or digest(requirements)!=HISTORY_SHA:raise ValueError('historical_fixture_changed')
    return [{k:v for k,v in r.items() if k!='version'} for r in requirements]


def observations(source):
    """27 actual distinct read-only query observations; no reference answers."""
    source=source.original
    entries=[]
    def add(tool,params,observation):
        entries.append({'id':'Q'+str(len(entries)+1),'tool':tool,'parameters':params,'observation':observation})
    names=sorted(source.ids)
    for name in names:
        add('inspect_source',{'source':name,'where':{}},source.inspect(name,{}))
    for name in names:
        row=source.read(name)['rows'][0]
        for key in sorted(row)[:3]:
            add('profile_source',{'source':name,'keys':[key]},source.profile(name,[key]))
    for name in names:
        if len(entries)>=27:break
        row=source.read(name)['rows'][0];key=sorted(row)[0]
        where={key:row[key]}
        add('inspect_source',{'source':name,'where':where},source.inspect(name,where))
    if len(entries)!=27 or len({digest([x['tool'],x['parameters']]) for x in entries})!=27:
        raise ValueError('27_distinct_queries_required')
    return entries


class Captured(Exception):pass


def owner_contexts(source):
    found=[]
    class Capture:
        def propose(self,e,*args):found.append(copy.deepcopy(e));raise Captured()
    tools=ReadinessTools(source,None,owner_model=Capture())
    # This is a neutral call-envelope fixture, not an approved or inferred plan.
    plan={'id':'capacity-only','transformation':'identity_view_v1','source_version':source.version,'requirement_versions':{}}
    for call in (lambda:tools.align({'questions':['Explain the documented scope.']},plan,'offline-owner-align'),
                 lambda:tools.clarify(['Which existing documented rule applies?'],'offline-owner-clarify')):
        try:call()
        except Captured:pass
    if len(found)!=2:raise ValueError('owner_context_capture_incomplete')
    return found


def main():
    os.environ['ADA_OFFLINE_CAPACITY_FAKE']='OFFLINE-ONLY-NOT-A-CREDENTIAL'
    socket.socket.connect=never_connect
    socket.create_connection=never_connect
    rows=[];cases=[];repairs=[]
    old_config=previous.configuration
    budget_config=configuration
    # Every model in the pre-existing local fixture reads only the inert fake
    # variable, never the user's real credential reference.
    with patch.object(previous,'configuration',lambda:replace(old_config(),credential_ref=FAKE_REF)), \
         patch('ada.state.relation_budget.configuration',lambda cap=20000,seed=1729:replace(budget_config(cap,seed),credential_ref=FAKE_REF)), \
         tempfile.TemporaryDirectory(prefix='ada-priority-capacity-') as directory:
        for label,full,count,history in [('two_clauses_40',False,40,None),
                ('eight_clauses_40',True,40,None),('historical_34',True,34,historical())]:
            root=Path(directory)/label;root.mkdir()
            report,state,fixture=previous.probe(root,full=full,count=count,pressure=True,historical=history,
                approved_capacity=True,contract_version='relation-reasoning-v2')
            caps=SCHEDULES[FULL] if full else CAPS
            cases.append({'case':label,'fixture_sha256':report['fixture_sha256'],
                          'fixture_graph_complete':report['mechanism_complete'],
                          'steps_observed':len(fixture.payloads),'steps_expected':len(caps),
                          'historical_used_only_for_pressure':history is not None})
            knowledge=fixture.model.knowledge
            for i,payload in enumerate(fixture.payloads):
                content=json.loads(payload['messages'][1]['content'])
                e=unpack_repeated_text(content) if 'text_dictionary' in content else content['context']
                name=label+':'+str(i)
                rows.append(measure(e,knowledge,name,caps[i]))
                fixture.envelope=e
                raw=fixture.post(cfg(caps[i]),payload)['choices'][0]['message']['content']
                repairs.extend(repair_measurements(e,knowledge,name,raw))
            if not full:continue
            source=previous.FullSource(CatalogSource(root/'environment'));source.rules=source.original.rules
            source.catalog=source.original.catalog;source.conditions=source.original.conditions
            # Keep the exact final candidate and reference material. Only control
            # state is moved into the offline future-delivery context fixture.
            delivery=copy.deepcopy(state)
            delivery['manifest']['gate_a_delivery']='gate-a-delivery-v1'
            delivery['manifest']['recovery_review']='requirement-recovery-v1'
            delivery['manifest']['plan']['max_proposals_per_run']=49
            delivery.update(phase='discovery',discovered=False,done=False,model_calls=11)
            for stage in ('initial_discovery','27_queries','rejected_refinement'):
                if stage!='initial_discovery':
                    delivery.update(phase='investigation',discovered=True,evidence=observations(source),model_calls=38)
                if stage=='rejected_refinement':
                    delivery['rejected_proposal']={'tool':'refine_requirements','reason':'Neutral rejected capacity fixture.',
                        'evidence_ids':[x['id'] for x in delivery['evidence']], 'parameters':{
                            'requirements':[{k:v for k,v in r.items() if k!='version'} for r in delivery['requirements']],
                            'resolutions':[],'exclusions':[], 'condition_reviews':[]}}
                    delivery['last_error']={'category':'TOOL_CONTRACT_OR_SYSTEM','tool':'refine_requirements','reason':'capacity_fixture_not_a_business_answer'}
                e=context(source,delivery)
                if stage!='initial_discovery' and len(e['observations'])!=27:raise ValueError('observations_silently_dropped')
                for cap in (100000,120000,160000):rows.append(measure(e,knowledge,label+':'+stage,cap))
                if stage=='rejected_refinement':
                    # A complete neutral follow-up refinement candidate: only
                    # already fully visible deep definitions, all required review
                    # fields, and actual visible evidence aliases. No conditions
                    # or evaluator answers are supplied by this capacity fixture.
                    definitions=[{k:v for k,v in r.items() if k!='version'} for r in delivery['requirements'] if r['coverage']=='deep']
                    notes=[dict(requirement_id=r['id'],necessity_check='Neutral capacity review, not semantic evidence.',
                        sufficiency_check='Neutral capacity review, not semantic evidence.',
                        outcome_independence_check='Neutral capacity review, not semantic evidence.',
                        rationale='This fixture measures serialized capacity only.',evidence_ids=['E1']) for r in definitions]
                    raw=json.dumps({'tool':'refine_requirements','reason':'Neutral capacity candidate.',
                        'evidence_ids':['E1'],'parameters':{'requirements':definitions,
                            'resolutions':[],'exclusions':[],'condition_reviews':notes}},ensure_ascii=False)
                    repairs.extend(repair_measurements(e,knowledge,label+':delivery-refine',raw))
            for i,e in enumerate(owner_contexts(source)):
                rows.append(measure(e,None,label+':owner:'+str(i),20000))
        result={'version':'gate-a-priority-thin-capacity-v1','api_calls':0,'network_disabled':True,
            'original_ledger_accessed':False,'historical_requirement_sha256':HISTORY_SHA,
            'historical_model_fields_sha256':digest(historical()),
            'production_network_transport_used':False,'local_fake_transport_used':True,
            'local_fixture_responses_not_quality_evidence':True,
            'cases':cases,'measurements':rows,
            'contract_repair_capacity':{'status':'MEASURED_NOT_RUNTIME_QUALIFICATION',
                'measurements':repairs,'admitted':all(r['admitted'] for r in repairs if not r.get('expected_stop'))},
            'whole_route_admitted':False,'semantic_quality':'NOT_TESTED','paid_authorization':False}
        result['interpretation']={
            'existing_context_projection':'Actual agent.context retains full deep definitions, summaries for untested definitions, and its existing bounded row samples; no additional content removal by this probe.',
            'ordinary_100k_route':'NOT_ADMITTED',
            'ordinary_160k_scenario':'MEASURED_FIXTURES_FIT_NOT_RUNTIME_AUTHORIZATION',
            'repair_feedback_overflow':'Terminal expected stop, never a shorter continuing request for the same failed candidate.',
            'historical_hash_note':'Verified original 34-requirement snapshot and exact 14-field projection; no forced match to an unverified alternate hash.',
            'before_lossless_interning_receipt':'gate_a_priority_capacity_before_interning.json'}
        result['implementation_sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in map(Path,[
            'src/ada/adapters/readiness_model.py','src/ada/adapters/thin_contract.py',
            'src/ada/adapters/contract_repair.py','src/ada/agent/readiness.py',
            'src/ada/state/gate_a_delivery.py','scripts/relation_reasoning_preflight.py',
            'docs/audits/gate_a_priority_capacity_audit.py'])}
        output=Path('docs/reports/gate_a_priority_capacity_audit.json')
        output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps({'api_calls':0,'measurements':len(rows),
            'failures':[{'case':r['case'],'cap':r['input_cap'],'error':r['runtime_error']} for r in rows if not r['admitted']],
            'repair_status':result['contract_repair_capacity']['status']}))


if __name__=='__main__':main()
