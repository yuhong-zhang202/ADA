"""Bind the exact old evidence to the approved staged window, without rewriting it."""
import copy
from ada.adapters.catalog import digest
from ada.state import reference_successor_bridge as previous

VERSION='priority-staging-successor-bridge-v1'
OLD_FREEZE='4b57a0ca7d5dd0c8ca35aa0d70861d8dd4a83f5a620c794984b8dfba7e29e53f'
FAILED_QUALIFICATION='c0cc14caa8e84ef6a8c93fc58c8680f0'
PINS=copy.deepcopy(previous.PINS)
PINS[FAILED_QUALIFICATION]={
    'unit':'priority-qualification',
    'manifest_sha256':'e131ab19fa88416ac3ed79766cc6adeafb56dd39085bc4b6b33cf7b5d9522196',
    'requests_sha256':'35c106c01ae95b66401b7240d6266b3cb8e67a5a99531937dc8bcd5bcfb52688',
    'journal_tables':{'checkpoint':'ff23547f70174eff0f7e0af5a8dac33529fc9f798f4e8f0de25aee2b5f2d9217',
                      'events':'cababeffc51a387e5d5dd84c226c35350cec71677203ed473f5ecd2a23763bf1'},
}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    keys={'version','current_workflow_freeze','old_freeze_sha256','code_sha256',
          'preserved_manifests','historical_pins_sha256','original_reference_bridge_sha256','compatibility'}
    if (not isinstance(value,dict) or set(value)!=keys or value['version']!=VERSION
            or value['old_freeze_sha256']!=OLD_FREEZE
            or value['historical_pins_sha256']!=digest(PINS)
            or value['preserved_manifests']!={rid:p['manifest_sha256'] for rid,p in PINS.items()}
            or any(not policy._hash(value[k]) for k in keys if k.endswith('_sha256') or k=='current_workflow_freeze')
            or not isinstance(value['compatibility'],list)
            or [row.get('unit') for row in value['compatibility'] if isinstance(row,dict)]!=list(policy.COMPATIBILITY)):
        raise ValueError('staging_successor_bridge_invalid')
    return value


def bind(ledger,freeze,contexts):
    old=freeze['staging_successor']['old_freeze']
    if digest(old)!=OLD_FREEZE:raise ValueError('staging_successor_old_freeze_changed')
    preserved=previous._historical(ledger,contexts,PINS)
    original=previous.bind(ledger,old,contexts)
    # The frozen journal retains the original failed fifth action and diagnostics.
    # Replay its accepted prefix with the old contract; no reinterpretation as v3.
    from ada.state import gate_a_delivery
    ctx=next(c for c in contexts.values() if c['store'].run_id==FAILED_QUALIFICATION)
    gate_a_delivery._replay(ctx['source'],ctx['store'].load(),ctx['store'].events(),
                          ctx['model'].original_request_reader,require_complete=False)
    value=validate_bridge_shape({'version':VERSION,'current_workflow_freeze':digest(freeze),
        'old_freeze_sha256':OLD_FREEZE,'code_sha256':digest(freeze['code']),
        'preserved_manifests':preserved,'historical_pins_sha256':digest(PINS),
        'original_reference_bridge_sha256':digest(original),'compatibility':copy.deepcopy(original['compatibility'])})
    if 'staging_successor' in ledger.plan and ledger.plan['staging_successor']['bridge']!=value:
        raise ValueError('staging_successor_continuation_changed')
    ledger._staging_successor_bridge=value
    ledger._staging_successor_contexts=contexts
    ledger._staging_successor_freeze=copy.deepcopy(freeze)
    return value


def verify_bridge(ledger,bridge):
    # Called by the existing ledger boundary before amendments or spending.
    if (getattr(ledger,'_staging_successor_bridge',None)!=bridge
            or digest(getattr(ledger,'_staging_successor_freeze',{}))!=bridge['current_workflow_freeze']):
        raise ValueError('staging_successor_host_binding_required')
    previous._historical(ledger,ledger._staging_successor_contexts,PINS)
    original=ledger.plan['reference_successor']['bridge']
    previous.verify_bridge(ledger,original)
    if digest(original)!=bridge['original_reference_bridge_sha256']:
        raise ValueError('staging_successor_original_evidence_changed')
    return bridge
