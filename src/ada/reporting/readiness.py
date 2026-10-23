"""Render formal results only from external acceptance; coverage is independent."""

def report(state,run_id):
    results=[]
    before=state.get('before'); after=state.get('acceptance'); plan=state.get('plan')
    for r in state['requirements']:
        item={'id':r['id'],'version':r['version'],'capability':r['capability'],
              'description':r['description'],'coverage':r['coverage'],
              'specification_refs':r['specification_refs'],'outcome':None,'lifecycle':'PENDING','holds':[],
              'data_check_outcome':None,'semantic_coverage':'UNVERIFIED'}
        if r['coverage']=='not_evaluated':
            item['holds']=[{'kind':'coverage','reason':'not evaluated in this run; not evidence of missing data'}]
        elif plan and after and not state.get('acceptance_invalidated'):
            ids=plan['bindings'].get(r['id'],[])
            checked={c['check_id']:c['passed'] for c in after['checks']}
            previous={c['check_id']:c['passed'] for c in before['checks']} if before else {}
            if ids and all(checked.get(i) is True for i in ids):
                # Model-selected bindings establish which checks ran, not that
                # those checks cover every free-text condition in a requirement.
                # Never infer semantic completeness from a union of check ids.
                item['data_check_outcome']='PASS' if all(previous.get(i) is True for i in ids) else 'FIXED'
                item['outcome']='INCOMPLETE'; item['lifecycle']='RESOLUTION'
                item['acceptance_check_ids']=ids
                item['holds']=[{'kind':'semantic_coverage_unverified',
                    'reason':'Bound data checks passed; independent coverage of the full requirement definition remains unverified.'}]
            else:
                item['lifecycle']='RESOLUTION'; item['holds']=[{'kind':'acceptance_not_satisfied','check_ids':ids}]
        else:
            item['outcome']='INCOMPLETE'; item['lifecycle']='TERMINAL'
            item['holds']=[{'kind':state.get('stop_reason','not_completed')}]
        results.append(item)
    return {'run_id':run_id,'source_version':state['source_version'],'requirements':results,
            'before':before,'after':after,'artifact':state.get('artifact'),
            'stop_reason':state.get('stop_reason'),'model_proposals':state['model_calls'],
            'tool_calls':state['tool_calls'],'whole_target_ready':False,
            'condition_reviews':state.get('condition_reviews',[]),
            'candidate_lineage':state.get('manifest',{}).get('candidate_lineage'),
            'revalidated_parent_queries':state.get('candidate_query_cursor',0),
            'analysis_items':state.get('analysis_items',[]),'analysis_resolution':state.get('analysis_resolution'),
            'limitation':'Data-check outcomes apply only to the listed checks, not the full free-text requirement. Semantic completeness, uncovered abilities and production qualification remain unverified.',
            'evidence_ids':[e['id'] for e in state['evidence']]}
