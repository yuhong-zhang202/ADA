"""Structural trace of model analysis into candidate requirements, never semantic acceptance."""
from ada.adapters.catalog import digest

KINDS=('necessary_inputs','draft_gaps','unsupported_assumptions')
FIELDS=('information','relationships','source_conditions','acceptance','description','alternative','freshness')


def analysis_items(analyses):
    return [dict(id=f"A{n+1}",clause_id=clause,kind=kind,text=text)
            for n,(clause,kind,text) in enumerate((a['clause_id'],kind,text)
                for a in analyses for kind in KINDS for text in a[kind])]


def resolve_analysis(items, requirements, specification, resolutions, exclusions, previous=None):
    """Validate complete declared links; a live textual link does not prove semantic equivalence.

    Refinement is an explicit upsert, so omitted links cannot silently disappear.
    Exact quoted conditions are rechecked after every edit, including resumed edits.
    """
    known={x['id']:x for x in items}; reqs={r['id']:r for r in requirements}
    clauses={c['id']:c['text'] for c in specification['clauses']}
    links={x['analysis_id']:x for x in (previous or {}).get('resolutions',[])}
    removed={x['analysis_id']:x for x in (previous or {}).get('exclusions',[])}
    supplied=[]
    for values,fields,target,other in ((resolutions,{'analysis_id','requirement_id','quote'},links,removed),
            (exclusions,{'analysis_id','specification_quote','reason'},removed,links)):
        if not isinstance(values,list) or len(values)>len(items):raise ValueError('analysis_resolution_contract')
        for x in values:
            if (not isinstance(x,dict) or set(x)!=fields or
                    any(not isinstance(v,str) or not v.strip() or len(v)>800 for v in x.values())):
                raise ValueError('analysis_resolution_contract')
            key=x['analysis_id']
            if key not in known or key in supplied:raise ValueError('analysis_resolution_reference')
            supplied.append(key);target[key]=dict(x);other.pop(key,None)
    if set(links)|set(removed)!=set(known) or set(links)&set(removed):
        raise ValueError('analysis_resolution_incomplete')
    for key,x in links.items():
        r=reqs.get(x['requirement_id'])
        if not r or known[key]['clause_id'] not in r['specification_refs']:
            raise ValueError('analysis_resolution_requirement')
        texts=[v for field in FIELDS for v in (r[field] if isinstance(r[field],list) else [r[field]])]
        if x['quote'] not in texts:raise ValueError('analysis_resolution_quote_stale:'+key)
    for key,x in removed.items():
        if x['specification_quote'] not in clauses[known[key]['clause_id']]:
            raise ValueError('analysis_exclusion_specification_quote')
    return {'analysis_version':digest(items),'requirements_version':digest(requirements),
            'resolutions':list(links.values()),'exclusions':list(removed.values()),
            'structural_links_checked':True,'semantic_acceptance':False}
