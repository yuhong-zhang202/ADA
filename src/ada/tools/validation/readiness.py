"""External acceptance: inspect actual source/artifact bytes, never a model verdict."""
import base64
import collections
import json
from datetime import datetime
from pathlib import Path
from ada.adapters.catalog import canonical,digest

KEYS=('namespace','code','spec','unit','version')


def identity_index(rows, authority, as_of=None):
    index=collections.defaultdict(set)
    for r in rows:
        if r.get('authority')!=authority or r.get('confirmed') is not True:
            continue
        if as_of is not None and (
                not r.get('valid_from') or r['valid_from'] > as_of or
                (r.get('valid_to') is not None and r['valid_to'] <= as_of)):
            continue
        index[tuple(r[k] for k in KEYS)].add(r['canonical'])
    return index


def _view_bytes(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>65536:
        raise ValueError('unsafe_view')
    return path.read_bytes()


def _parse_view(payload):
    rows=[]
    for line in payload.decode().splitlines():
        source,row_id,payload,identity,status=line.split('\t')
        row=json.loads(base64.b64decode(payload,validate=True))
        rows.append({'source':source,'id':row_id,'record':row,'canonical':json.loads(base64.b64decode(identity,validate=True)),'status':status})
    return rows


def read_view(path):
    return _parse_view(_view_bytes(path))


def predicate(expr,row):
    if not isinstance(expr,dict) or len(expr)!=1: raise ValueError('predicate_contract')
    op,args=next(iter(expr.items()))
    if op=='all': return all(predicate(x,row) for x in args)
    if op=='implies': return not predicate(args[0],row) or predicate(args[1],row)
    if op=='present': return row.get(args) is not None and row.get(args)!=''
    field,value=args
    observed=row[field]
    if op=='eq': return type(observed) is type(value) and observed==value
    if op=='one_of': return observed in value
    if op=='eq_fields': return observed==row[value]
    if op=='lte_fields': return observed<=row[value]
    if op=='gte': return type(observed) in (int,float) and observed>=value
    if op=='gt': return type(observed) in (int,float) and observed>value
    raise ValueError('predicate_operator_denied')


def accept(source,view_path=None):
    source.check_unchanged()
    checks=source.conditions['checks']
    tables={name:source.read(name)['rows'] for name in source.ids}
    authority_ids={c['authority_source'] for c in checks if c['kind']=='identity'}
    indexes={name:identity_index(tables[name],source.read(name)['owner'],
                                source.manifest['as_of']) for name in authority_ids}
    artifact_bytes=_view_bytes(view_path) if view_path else None
    view=_parse_view(artifact_bytes) if artifact_bytes is not None else []
    view_index=collections.defaultdict(list)
    for row in view: view_index[(row['source'],row['id'])].append(row)
    data_sources={c['source'] for c in checks if c['kind']=='identity'}
    expected={(name,r['id']):r for name in data_sources for r in tables[name]}
    conservation=(not view_path or (set(view_index)==set(expected) and
        all(len(view_index[k])==1 and canonical(view_index[k][0]['record'])==canonical(v)
            for k,v in expected.items())))
    observations=[]
    now=datetime.fromisoformat(source.manifest['as_of'].replace('Z','+00:00'))
    for c in checks:
        rows=tables.get(c.get('source'),[]); kind=c['kind']; detail={}
        if kind=='complete':
            missing=sum(any(r.get(k) is None or r.get(k)=='' for k in c['fields']) for r in rows)
            ok=bool(rows) and not missing and len({r['id'] for r in rows})==len(rows)
            detail={'rows':len(rows),'missing_rows':missing,'unique_ids':len({r['id'] for r in rows})}
        elif kind=='identity':
            unmatched=ambiguous=wrong=0
            for r in rows:
                matches=indexes[c['authority_source']].get(tuple(r[k] for k in c['keys']),set())
                unmatched+=not matches; ambiguous+=len(matches)>1
                artifacts=view_index.get((c['source'],r['id']),[])
                if view_path and (len(artifacts)!=1 or artifacts[0]['canonical'] not in matches or artifacts[0]['status']!='MATCHED'):
                    wrong+=1
                elif not view_path and r.get('canonical') not in matches:
                    wrong+=1
            ok=conservation and not (unmatched or ambiguous or wrong)
            detail={'rows':len(rows),'unmatched':unmatched,'ambiguous':ambiguous,'wrong_or_missing_artifact':wrong,'view_available':bool(view_path)}
        elif kind=='current':
            def current(r):
                t=datetime.fromisoformat(r[c['field']].replace('Z','+00:00'))
                return 0<=(now-t).total_seconds()<=c['max_age_hours']*3600 and r[c['confirmed_field']] is True
            ok=bool(rows) and all(current(r) for r in rows)
            detail={'as_of':source.manifest['as_of'],'rows':len(rows)}
        elif kind=='predicate':
            ok=bool(rows) and all(predicate(c['predicate'],r) for r in rows) and conservation
            detail={'rows':len(rows),'failing_rows':sum(not predicate(c['predicate'],r) for r in rows),'business_fields_conserved':conservation}
        elif kind=='reference':
            target=collections.defaultdict(list)
            for r in tables[c['target']]: target[r[c['target_field']]].append(r)
            def linked(r):
                matches=target[r[c['field']]]
                if len(matches)!=1: return False
                if 'identity_authority' in c:
                    index=indexes[c['identity_authority']]
                    left=index.get(tuple(r[k] for k in KEYS),set())
                    right=index.get(tuple(matches[0][k] for k in KEYS),set())
                    if len(left)!=1 or left!=right: return False
                if 'ordered_fields' in c:
                    left,right=c['ordered_fields']
                    return matches[0][left]<=r[right]
                return True
            ok=bool(rows) and all(linked(r) for r in rows)
            detail={'rows':len(rows),'unlinked_or_out_of_order':sum(not linked(r) for r in rows)}
        elif kind=='canonical_sequence':
            index=indexes[c['authority_source']]
            def ordered(row):
                identity=index.get(tuple(row[k] for k in KEYS),set())
                if len(identity)!=1:
                    return False
                matches=[r for r in tables[c['target']]
                         if index.get(tuple(r[k] for k in KEYS),set())==identity]
                return bool(matches) and all(
                    row[c['left_date']]<=r[c['right_date']] for r in matches)
            ok=bool(rows) and all(ordered(r) for r in rows)
            detail={'rows':len(rows),'missing_identity_or_invalid_sequence':
                    sum(not ordered(r) for r in rows)}
        else: raise ValueError('unknown_acceptance_kind')
        observations.append({'check_id':c['id'],'passed':bool(ok),'observations':detail})
    source.check_unchanged()
    if artifact_bytes is not None and _view_bytes(view_path)!=artifact_bytes:
        raise ValueError('artifact_changed_during_acceptance')
    return {'source_version':source.version,'conditions_version':digest(source.conditions),
            'artifact_sha256':__import__('hashlib').sha256(artifact_bytes).hexdigest() if artifact_bytes is not None else None,
            'source_unchanged':True,'records_conserved':conservation,'checks':observations,
            'passed':all(r['passed'] for r in observations),'validator':'external-readiness-v2'}


def accept_plan(source, view_path, *, acceptance_plan, requirements, execution_plan):
    """Evaluate host-frozen coverage against real bytes outside the sandbox.

The workflow verifies the host's independent-review registry before invoking
this function. Review attests coverage; only these actual checks decide data
outcomes. A source-only precheck never signs a formal artifact outcome.
"""
    from ada.domain.acceptance_plan import verify_acceptance_plan
    verify_acceptance_plan(source, requirements, execution_plan, acceptance_plan)
    result=accept(source,view_path)
    checked={item['check_id']:item['passed'] for item in result['checks']}
    held=execution_plan.get('recovery',{}).get('requirement_statuses',{})
    conditions=[]
    for item in acceptance_plan['candidate']['conditions']:
        ids=item['check_ids']
        covered=bool(ids)
        passed=(all(checked.get(key) is True for key in ids) and
                result['source_unchanged'] and result['records_conserved']) if covered else None
        conditions.append({'condition_id':item['condition_id'],
            'requirement_id':item['requirement_id'],'requirement_version':item['requirement_version'],
            'check_ids':ids,'semantic_coverage':'REVIEWED' if covered else 'UNSUPPORTED',
            'passed':passed,'formal_outcome':
                ('PASS' if passed else 'NOT_SATISFIED') if covered and view_path and item['requirement_id'] not in held else None})
    outcomes=[]
    for requirement in requirements:
        if requirement['coverage']!='deep':
            continue
        entries=[item for item in conditions if item['requirement_id']==requirement['id']]
        covered=bool(entries) and all(item['semantic_coverage']=='REVIEWED' for item in entries)
        passed=covered and all(item['passed'] is True for item in entries)
        outcomes.append({'requirement_id':requirement['id'],'requirement_version':requirement['version'],
            'semantic_coverage':'REVIEWED' if covered else 'UNSUPPORTED',
            'formal_outcome':('PASS' if passed else 'NOT_SATISFIED') if covered and view_path and requirement['id'] not in held else 'INCOMPLETE',
            'hold_status':held.get(requirement['id']),
            'check_ids':sorted({key for item in entries for key in item['check_ids']})})
    verify_acceptance_plan(source, requirements, execution_plan, acceptance_plan)
    return dict(result,acceptance_plan_id=acceptance_plan['id'],
        requirements_sha256=digest(requirements),condition_results=conditions,requirement_results=outcomes,
        formal_outcome=('PASS' if not held and result['passed'] and all(item['formal_outcome']=='PASS' for item in outcomes) else 'INCOMPLETE'),
        semantic_coverage='REVIEWED' if all(item['semantic_coverage']=='REVIEWED' for item in outcomes) else 'UNSUPPORTED')
