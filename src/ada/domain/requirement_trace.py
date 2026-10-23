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
            raise ValueError('analysis_resolution_requirement:'+key)
        texts=[v for field in FIELDS for v in (r[field] if isinstance(r[field],list) else [r[field]])]
        if x['quote'] not in texts:raise ValueError('analysis_resolution_quote_stale:'+key)
    for key,x in removed.items():
        if x['specification_quote'] not in clauses[known[key]['clause_id']]:
            raise ValueError('analysis_exclusion_specification_quote')
    return {'analysis_version':digest(items),'requirements_version':digest(requirements),
            'resolutions':list(links.values()),'exclusions':list(removed.values()),
            'structural_links_checked':True,'semantic_acceptance':False}


def _pointer_text(target, requirement, *, whole_fields=False):
    field=target.get('field'); index=target.get('index')
    if field not in FIELDS:raise ValueError('analysis_reference_field')
    value=requirement[field]
    if whole_fields and index is None:
        if isinstance(value,list) and not value:raise ValueError('analysis_reference_empty_field')
        import copy
        return copy.deepcopy(value)
    if isinstance(value,list):
        if type(index) is not int or not 0<=index<len(value):raise ValueError('analysis_reference_index')
        return value[index]
    if index is not None:raise ValueError('analysis_reference_scalar_index')
    return value


def _raise_requirement_reference_errors(keys):
    """Report bounded analysis identifiers, never replacement targets or meaning."""
    keys=list(dict.fromkeys(keys))
    prefix='analysis_resolution_requirement:'
    selected=[]
    for key in keys:
        if len(prefix+','.join([*selected,key])+f';omitted={len(keys)}')>120:
            break
        selected.append(key)
    suffix=f';omitted={len(keys)-len(selected)}' if len(selected)<len(keys) else ''
    raise ValueError(prefix+','.join(selected)+suffix)


def resolve_pointer_analysis(items,requirements,specification,resolutions,exclusions,previous=None,*,reference_mode="field_pointer_v1"):
    """Model selects positions; the host snapshots their exact text, not their meaning.

    Explicit updates may choose new targets. Omitted targets retain their original
    snapshots and must still match after any requirement edit or checkpoint resume.
    """
    mode=reference_mode
    if mode not in {'field_pointer_v1','field_pointer_v2'}:raise ValueError('analysis_reference_mode_unknown')
    whole_fields=mode=='field_pointer_v2'
    if previous and previous.get('reference_mode')!=mode:raise ValueError('analysis_reference_mode_changed')
    known={x['id']:x for x in items}; reqs={r['id']:r for r in requirements}
    clauses={c['id']:c['text'] for c in specification['clauses']}
    links={x['analysis_id']:x for x in (previous or {}).get('resolutions',[])}
    removed={x['analysis_id']:x for x in (previous or {}).get('exclusions',[])}
    supplied=set();invalid_requirements=set()
    for values,fields,kind in ((resolutions,{'analysis_id','targets'},'link'),(exclusions,{'analysis_id','reason'},'exclude')):
        if not isinstance(values,list) or len(values)>len(items):raise ValueError('analysis_resolution_contract')
        for value in values:
            if not isinstance(value,dict) or set(value)!=fields:raise ValueError('analysis_resolution_contract')
            key=value['analysis_id']
            if not isinstance(key,str) or key not in known:raise ValueError('analysis_resolution_reference')
            if key in supplied:raise ValueError('analysis_resolution_duplicate_or_conflicting:'+key)
            supplied.add(key)
            if kind=='exclude':
                reason=value['reason']
                if not isinstance(reason,str) or not reason.strip() or len(reason)>800:raise ValueError('analysis_resolution_contract')
                removed[key]={'analysis_id':key,'reason':reason,'specification_quote':clauses[known[key]['clause_id']]}
                links.pop(key,None);continue
            targets=value['targets']
            if not isinstance(targets,list) or not 1<=len(targets)<=8:raise ValueError('analysis_reference_targets')
            snapshots=[];seen=set()
            for target in targets:
                if not isinstance(target,dict) or set(target)!={'requirement_id','field','index'}:raise ValueError('analysis_reference_contract')
                rid=target['requirement_id']
                if not isinstance(rid,str):raise ValueError('analysis_resolution_requirement:'+key)
                req=reqs.get(rid)
                if not req or known[key]['clause_id'] not in req['specification_refs']:
                    invalid_requirements.add(key);continue
                quote=_pointer_text(target,req,whole_fields=whole_fields)
                identity=(rid,target['field'],target['index'])
                if identity in seen:raise ValueError('analysis_reference_duplicate')
                seen.add(identity);snapshots.append(dict(target,quote=quote))
            links[key]={'analysis_id':key,'targets':snapshots};removed.pop(key,None)
    if set(links)|set(removed)!=set(known) or set(links)&set(removed):raise ValueError('analysis_resolution_incomplete')
    for key,link in links.items():
        for target in link['targets']:
            req=reqs.get(target['requirement_id'])
            if not req or known[key]['clause_id'] not in req['specification_refs']:
                invalid_requirements.add(key);continue
            if _pointer_text(target,req,whole_fields=whole_fields)!=target['quote']:raise ValueError('analysis_reference_stale:'+key)
    if invalid_requirements:
        # Original analysis order makes feedback stable across proposal ordering.
        _raise_requirement_reference_errors(key for key in known if key in invalid_requirements)
    for key,exclusion in removed.items():
        if exclusion['specification_quote']!=clauses[known[key]['clause_id']]:raise ValueError('analysis_exclusion_specification_quote')
    return {'analysis_version':digest(items),'requirements_version':digest(requirements),
            'reference_mode':mode,'resolutions':list(links.values()),'exclusions':list(removed.values()),
            'structural_links_checked':True,'semantic_acceptance':False}
