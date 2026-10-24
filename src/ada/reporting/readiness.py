"""Render formal results only from external acceptance; coverage is independent."""
from ada.adapters.catalog import digest


def _formal_result(state, requirement):
    frozen=state.get('acceptance_plan'); after=state.get('acceptance') or {}
    before=state.get('before') or {}
    if not frozen or state.get('acceptance_invalidated') or not state.get('artifact'):
        return None
    if (after.get('acceptance_plan_id')!=frozen.get('id') or
        frozen.get('id')!=digest({key:value for key,value in frozen.items() if key!='id'}) or
        frozen.get('candidate',{}).get('requirements_sha256')!=digest(state['requirements']) or
        frozen.get('candidate',{}).get('execution_plan_sha256')!=digest(state.get('plan')) or
        after.get('requirements_sha256')!=digest(state['requirements']) or
        before.get('acceptance_plan_id')!=frozen.get('id') or
        before.get('requirements_sha256')!=digest(state['requirements']) or
        before.get('source_version')!=state['source_version'] or
        before.get('conditions_version')!=after.get('conditions_version') or
        before.get('artifact_sha256') is not None or
        after.get('source_version')!=state['source_version'] or
        not after.get('artifact_sha256') or not after.get('source_unchanged') or
        not after.get('records_conserved')):
        return None
    matches=[item for item in after.get('requirement_results',[]) if
             item.get('requirement_id')==requirement['id'] and
             item.get('requirement_version')==requirement['version']]
    return matches[0] if len(matches)==1 else None

def report(state,run_id):
    results=[]
    before=state.get('before'); after=state.get('acceptance'); plan=state.get('plan')
    for r in state['requirements']:
        item={'id':r['id'],'version':r['version'],'capability':r['capability'],
              'description':r['description'],'coverage':r['coverage'],
              'specification_refs':r['specification_refs'],'outcome':None,'lifecycle':'PENDING','holds':[],
              'data_check_outcome':None,'semantic_coverage':'UNVERIFIED'}
        hold=(plan or {}).get('recovery',{}).get('requirement_statuses',{}).get(r['id'])
        if hold:
            item['outcome']=hold if hold in {'BLOCKED','DEFERRED'} else 'INCOMPLETE'
            item['lifecycle']='TERMINAL' if hold in {'BLOCKED','DEFERRED'} else 'RESOLUTION'
            item['holds']=[{'kind':hold,'review_registration':plan['recovery']['registration_event_id'],
                           'reason':'Host-registered independent disposition; retained in the required scope, not data PASS.'}]
            item['semantic_coverage']='UNVERIFIED'
            results.append(item);continue
        if r['coverage']=='not_evaluated':
            item['holds']=[{'kind':'coverage','reason':'not evaluated in this run; not evidence of missing data'}]
        elif plan and after and not state.get('acceptance_invalidated'):
            formal=_formal_result(state,r)
            ids=formal['check_ids'] if formal else plan['bindings'].get(r['id'],[])
            checked={c['check_id']:c['passed'] for c in after['checks']}
            previous={c['check_id']:c['passed'] for c in before['checks']} if before else {}
            if ids and all(checked.get(i) is True for i in ids):
                # Model-selected bindings establish which checks ran, not that
                # those checks cover every free-text condition in a requirement.
                # Never infer semantic completeness from a union of check ids.
                item['data_check_outcome']='PASS' if all(previous.get(i) is True for i in ids) else 'FIXED'
                if formal and formal['formal_outcome']=='PASS' and formal['semantic_coverage']=='REVIEWED':
                    item['outcome']=item['data_check_outcome']; item['lifecycle']='TERMINAL'
                    item['semantic_coverage']='REVIEWED'
                    item['acceptance_check_ids']=ids
                    results.append(item)
                    continue
                item['outcome']='INCOMPLETE'; item['lifecycle']='RESOLUTION'
                item['acceptance_check_ids']=ids
                item['holds']=[{'kind':'semantic_coverage_unverified',
                    'reason':'Bound data checks passed; independent coverage of the full requirement definition remains unverified.'}]
                if formal and formal['semantic_coverage']=='UNSUPPORTED':
                    item['semantic_coverage']='UNSUPPORTED'
                    item['holds']=[{'kind':'unsupported_condition',
                        'reason':'Independent review retained conditions without an executable check.'}]
            else:
                item['lifecycle']='RESOLUTION'; item['holds']=[{'kind':'acceptance_not_satisfied','check_ids':ids}]
                if formal:
                    item['outcome']='INCOMPLETE'; item['semantic_coverage']=formal['semantic_coverage']
        else:
            item['outcome']='INCOMPLETE'; item['lifecycle']='TERMINAL'
            item['holds']=[{'kind':state.get('stop_reason','not_completed')}]
        results.append(item)
    return {'run_id':run_id,'source_version':state['source_version'],'requirements':results,
            'before':before,'after':after,'artifact':state.get('artifact'),
            'stop_reason':state.get('stop_reason'),'model_proposals':state['model_calls'],
            'tool_calls':state['tool_calls'],'whole_target_ready':False,
            'acceptance_plan':state.get('acceptance_plan'),
            'deep_scope_ready':after is not None and after.get('formal_outcome')=='PASS' and bool([r for r in results if r['coverage']=='deep']) and all(
                r['outcome'] in {'PASS','FIXED'} for r in results if r['coverage']=='deep'),
            'condition_reviews':state.get('condition_reviews',[]),
            'candidate_lineage':state.get('manifest',{}).get('candidate_lineage'),
            'revalidated_parent_queries':state.get('candidate_query_cursor',0),
            'analysis_items':state.get('analysis_items',[]),'analysis_resolution':state.get('analysis_resolution'),
            'limitation':('Formal deep-scope outcomes require host-registered independent coverage review and actual external data checks. '
                          'Review is evidence, not a mathematical proof. Unevaluated abilities and production qualification remain unverified.'
                          if state.get('acceptance_plan') else
                          'Data-check outcomes apply only to the listed checks, not the full free-text requirement. Semantic completeness, uncovered abilities and production qualification remain unverified.'),
            'evidence_ids':[e['id'] for e in state['evidence']]}
