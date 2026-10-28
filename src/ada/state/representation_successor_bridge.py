"""Preserve the completed, semantically failed qualification as sealed history."""
import copy
import json
from ada.adapters.catalog import digest
from ada.state import staging_successor_bridge as previous
from ada.state.reference_successor_bridge import _historical

VERSION='priority-representation-successor-bridge-v1'
OLD_FREEZE='2911c27b5cc7e7d5bd633e00c0968dcf213ee80389fe512c40a6ac9533087964'
FAILED_QUALIFICATION='0c2999a2f1854779ad88889e50c5b19d'
PINS=copy.deepcopy(previous.PINS)
PINS[FAILED_QUALIFICATION]={
    'unit':'priority-qualification',
    'manifest_sha256':'c26de5d26bf19e508c0741db392f0ff5a53352576e0e74e03e5094b02044ddc9',
    'requests_sha256':'2209bd631a6c5dbdd3217afcf90fa29690b5b030d049f499402d75ff1951879d',
    'journal_tables':{'checkpoint':'ad7f544c2a56279b119b6021f2cdfcf826c49827926841cd1d2fd28c8ec713a3',
                      'events':'8ba0f291a183dade6b0c8d7be27cb6c4a01e88db6e37d0790a3e6f5eee044f3b'},
}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    keys={'version','current_workflow_freeze','old_freeze_sha256','code_sha256',
          'preserved_manifests','historical_pins_sha256','original_staging_bridge_sha256','compatibility'}
    if (not isinstance(value,dict) or set(value)!=keys or value['version']!=VERSION
            or value['old_freeze_sha256']!=OLD_FREEZE
            or value['historical_pins_sha256']!=digest(PINS)
            or value['preserved_manifests']!={rid:p['manifest_sha256'] for rid,p in PINS.items()}
            or any(not policy._hash(value[k]) for k in keys if k.endswith('_sha256') or k=='current_workflow_freeze')
            or not isinstance(value['compatibility'],list)
            or [row.get('unit') for row in value['compatibility'] if isinstance(row,dict)]!=list(policy.COMPATIBILITY)):
        raise ValueError('representation_successor_bridge_invalid')
    return value


def bind(ledger,freeze,contexts):
    old=freeze['representation_successor']['old_freeze']
    if digest(old)!=OLD_FREEZE:raise ValueError('representation_successor_old_freeze_changed')
    preserved=_historical(ledger,contexts,PINS)
    original=previous.bind(ledger,old,contexts)
    from ada.state import gate_a_delivery,priority_admission
    ctx=next(c for c in contexts.values() if c['store'].run_id==FAILED_QUALIFICATION)
    state=ctx['store'].load();events=ctx['store'].events()
    gate_a_delivery._replay(ctx['source'],state,events,ctx['model'].original_request_reader)
    frozen=[e['payload'] for e in events if e['kind']=='priority_candidate_frozen']
    candidate=gate_a_delivery.candidate(ctx['source'],state)
    if (len(frozen)!=1 or frozen[0]['candidate']!=candidate
            or frozen[0]['candidate_sha256']!=digest(candidate)):
        raise ValueError('representation_successor_old_candidate_changed')
    _,latest,pending=priority_admission._review_records(frozen[0],events)
    if len(latest)!=2 or pending or any(json.loads(r['report_text'])['decision']!='NOT_MET' for r in latest.values()):
        raise ValueError('representation_successor_semantic_failure_required')
    value=validate_bridge_shape({'version':VERSION,'current_workflow_freeze':digest(freeze),
        'old_freeze_sha256':OLD_FREEZE,'code_sha256':digest(freeze['code']),
        'preserved_manifests':preserved,'historical_pins_sha256':digest(PINS),
        'original_staging_bridge_sha256':digest(original),'compatibility':copy.deepcopy(original['compatibility'])})
    if 'representation_successor' in ledger.plan and ledger.plan['representation_successor']['bridge']!=value:
        raise ValueError('representation_successor_continuation_changed')
    ledger._representation_successor_bridge=value
    ledger._representation_successor_contexts=contexts
    ledger._representation_successor_freeze=copy.deepcopy(freeze)
    return value


def verify_bridge(ledger,bridge):
    if (getattr(ledger,'_representation_successor_bridge',None)!=bridge
            or digest(getattr(ledger,'_representation_successor_freeze',{}))!=bridge['current_workflow_freeze']):
        raise ValueError('representation_successor_host_binding_required')
    _historical(ledger,ledger._representation_successor_contexts,PINS)
    original=ledger.plan['staging_successor']['bridge']
    previous.verify_bridge(ledger,original)
    if digest(original)!=bridge['original_staging_bridge_sha256']:
        raise ValueError('representation_successor_original_evidence_changed')
    return bridge
