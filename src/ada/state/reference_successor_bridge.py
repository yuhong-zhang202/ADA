"""Read-only history binding for the explicitly approved reference successor.

Old requests, diagnostics and failures retain their original reference policy.
This receipt neither reinterprets historical answers nor proves new semantics.
"""
import copy
from hashlib import sha256
import json

from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel
from ada.adapters.thin_contract import expand
from ada.domain.action_audit import SEPARATED
from ada.domain.mapping_representation import GROUPED
from ada.domain.reference_policy import LEGACY, ANCHORED, policy_from_manifest
from ada.state import mapping_successor_bridge as mapping_bridge

VERSION='priority-reference-successor-bridge-v1'
OLD_FREEZE='9ebce6f773b143fbd3b80003cc99d1c5ed8955f5daea3e21b682e116a3c78da1'
FAILED_QUALIFICATION='dd269a9c2d3945b0b5f150a7047cc2e8'
FAILED_MANIFEST='028ecd5610d4d4bc31d2606225a71712918afa557ddf51dce2c5ab629c117717'
PINS=copy.deepcopy(mapping_bridge.PINS)
PINS[FAILED_QUALIFICATION]={'unit': 'priority-qualification', 'manifest_sha256': '028ecd5610d4d4bc31d2606225a71712918afa557ddf51dce2c5ab629c117717', 'requests_sha256': '97c246b265625d0c3bbab7f6b80e9c7a403d086083dcb9000619477b06d110f0', 'journal_tables': {'checkpoint': 'b83aa6febe192b205343e87c4ed3674dd284da09b15c74f1bdaa8f89ce22160b', 'events': '5e39f97a25cdc16eecb73f50590936f6ab10325cb4c0981807c36122989576de'}}
EXPECTED_FAILURE={'run_id': 'dd269a9c2d3945b0b5f150a7047cc2e8', 'request_id': 'dd269a9c2d3945b0b5f150a7047cc2e8:ada:3', 'manifest_sha256': '028ecd5610d4d4bc31d2606225a71712918afa557ddf51dce2c5ab629c117717', 'reference_policy': 'content-references-v1', 'mapping_policy': 'mapping-groups-v1', 'audit_policy': 'action-audit-v2', 'accepted_prefix_replayed': 3, 'raw_response_sha256': '513941afa299b8416a4b6aae6fbeae340c63ac4d53beac696e5dac7661d2f4ed', 'projection_sha256': '1ae877c8cc6bb6a9b71a059b59a0bd991808ef0648b5508873ddbef41fe0e8be', 'schema_sha256': 'ff1753461a7cd7450ee8a8a8256c8331e145158cbb07f1b18edec57785ecae3a', 'diagnostic_sha256': 'de862cc8f8cdda45b32578ae48a510ceb3df7b26122e06428ee4f3ad195a5005', 'error_count': 1, 'terminal': 'INCOMPLETE_MODEL_nonrepairable_contract_error', 'original_failure_preserved': True, 'new_policy_reinterpretation': False}

class NoTransport:
    def post(self,*args,**kwargs):raise AssertionError('reference_successor_cannot_send')


def _by_run(contexts,pins=None):
    pins=PINS if pins is None else pins
    result = {}
    for ctx in contexts.values():
        run_id = ctx['store'].run_id
        if run_id in result:
            raise ValueError('reference_successor_duplicate_context')
        result[run_id] = ctx
    if not set(pins) <= set(result):
        raise ValueError('reference_successor_historical_context_missing')
    return result


def _historical(ledger, contexts,pins=None):
    pins=PINS if pins is None else pins
    from ada.state import priority_delivery_runtime as runtime
    by_run = _by_run(contexts,pins)
    for run_id, pin in pins.items():
        ctx = by_run[run_id]
        ctx['source'].check_unchanged()
        if ctx['knowledge'] is not None:
            ctx['knowledge'].check_current()
        store = ctx['store']
        tables = {name: digest(store.connection.execute(
            'SELECT * FROM "' + name.replace('"', '""') + '" ORDER BY rowid').fetchall())
            for name, in store.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()}
        manifest = runtime._manifest(ledger, run_id)
        observed = {'unit': manifest['budget_window'], 'manifest_sha256': digest(manifest),
            'requests_sha256': digest(ledger.db.execute(
                'SELECT * FROM requests WHERE run_id=? ORDER BY rowid', (run_id,)).fetchall()),
            'journal_tables': tables}
        if observed != pin:
            raise ValueError('reference_successor_historical_records_changed')
    return {run_id: pin['manifest_sha256'] for run_id, pin in pins.items()}


def _failed_qualification(ledger,ctx):
    from ada.state import priority_delivery_runtime as runtime
    from ada.agent.readiness import context,validate_correction_candidate
    from ada.adapters.public_contract_checks import diagnose
    from ada.state import gate_a_delivery
    state=ctx['store'].load();events=ctx['store'].events();rid=FAILED_QUALIFICATION+':ada:3'
    if (digest(runtime._manifest(ledger,FAILED_QUALIFICATION))!=FAILED_MANIFEST
            or policy_from_manifest(state['manifest'])!=LEGACY
            or state['manifest'].get('mapping_policy')!=GROUPED
            or state['manifest'].get('audit_policy')!=SEPARATED
            or state.get('done') is not True or state.get('phase')!='relation_critique'
            or state.get('model_calls')!=3
            or state.get('stop_reason')!='INCOMPLETE_MODEL_nonrepairable_contract_error'):
        raise ValueError('latest_failed_reference_checkpoint_changed')
    gate_a_delivery._replay(ctx['source'],state,events,ctx['model'].original_request_reader,require_complete=False)
    cfg=ctx['model']._frozen_config(rid)
    adapter=ReadinessModel(cfg,NoTransport());adapter.interface_version='thin-contract-v1'
    adapter.bind_audit_policy(SEPARATED);adapter.bind_mapping_policy(GROUPED);adapter.bind_reference_policy(LEGACY)
    if ctx['knowledge'] is not None:adapter.bind_knowledge(ctx['knowledge'])
    adapter.bind_thin_request(rid)
    envelope=context(ctx['source'],copy.deepcopy(state));payload=adapter.project(copy.deepcopy(envelope))
    binding=adapter._thin_bindings[rid];row=ledger.request(rid)
    if (row is None or row['status']!='SETTLED' or row['error'] is not None or row['projection']!=digest(payload)):
        raise ValueError('latest_failed_original_projection_changed')
    ctx['model']._check_frozen_request(row,cfg,payload)
    def complete(value):
        raw=expand(json.dumps(value,ensure_ascii=False),binding,envelope,request_id=rid,
                   audit_policy=SEPARATED,mapping_policy=GROUPED,reference_policy=LEGACY)
        return validate_correction_candidate(json.loads(raw),copy.deepcopy(state),ctx['source'].specification)
    report=json.loads(diagnose(json.loads(row['response']),json.loads(binding.schema_json),
                   host_validate=complete,reference_policy=LEGACY).feedback_json)
    recorded=[e['payload'] for e in events if e['kind']=='contract_diagnostics' and e['payload'].get('parent_request_id')==rid]
    if (len(recorded)!=1 or recorded[0]['report']!=report or report['total_errors']<1
            or recorded[0]['parent_raw_sha256']!=sha256(row['response'].encode()).hexdigest()
            or any(e['kind']=='priority_candidate_frozen' for e in events)):
        raise ValueError('latest_failed_original_diagnostic_changed')
    return {'run_id':FAILED_QUALIFICATION,'request_id':rid,'manifest_sha256':FAILED_MANIFEST,
            'reference_policy':LEGACY,'mapping_policy':GROUPED,'audit_policy':SEPARATED,
            'accepted_prefix_replayed':3,'raw_response_sha256':sha256(row['response'].encode()).hexdigest(),
            'projection_sha256':digest(payload),'schema_sha256':digest(json.loads(binding.schema_json)),
            'diagnostic_sha256':digest(recorded[0]),'error_count':report['total_errors'],
            'terminal':state['stop_reason'],'original_failure_preserved':True,'new_policy_reinterpretation':False}


def validate_bridge_shape(value):
    from ada.state import priority_delivery_budget as policy
    keys={'version','current_workflow_freeze','old_freeze_sha256','code_sha256',
          'reference_policy','mapping_policy','audit_policy','preserved_manifests',
          'historical_pins_sha256','original_mapping_bridge_sha256','compatibility','failed_qualification'}
    if (not isinstance(value,dict) or set(value)!=keys or value['version']!=VERSION
            or value['old_freeze_sha256']!=OLD_FREEZE or value['reference_policy']!=ANCHORED
            or value['mapping_policy']!=GROUPED or value['audit_policy']!=SEPARATED
            or value['historical_pins_sha256']!=digest(PINS)
            or value['preserved_manifests']!={rid:pin['manifest_sha256'] for rid,pin in PINS.items()}
            or any(not policy._hash(value[k]) for k in keys if k.endswith('_sha256') or k=='current_workflow_freeze')
            or not isinstance(value['compatibility'],list)
            or any(not isinstance(row,dict) for row in value['compatibility'])
            or [row.get('unit') for row in value['compatibility']]!=list(policy.COMPATIBILITY)
            or value['failed_qualification']!=EXPECTED_FAILURE):
        raise ValueError('reference_successor_bridge_invalid')
    return value


def build(ledger,freeze,contexts):
    old=freeze.get('reference_successor',{}).get('old_freeze')
    if digest(old)!=OLD_FREEZE:raise ValueError('reference_successor_old_freeze_changed')
    preserved=_historical(ledger,contexts)
    original=mapping_bridge.bind(ledger,old,contexts)
    return validate_bridge_shape({'version':VERSION,'current_workflow_freeze':digest(freeze),
        'old_freeze_sha256':OLD_FREEZE,'code_sha256':digest(freeze['code']),
        'reference_policy':ANCHORED,'mapping_policy':GROUPED,'audit_policy':SEPARATED,
        'preserved_manifests':preserved,'historical_pins_sha256':digest(PINS),
        'original_mapping_bridge_sha256':digest(original),
        'compatibility':copy.deepcopy(original['compatibility']),
        'failed_qualification':_failed_qualification(ledger,_by_run(contexts)[FAILED_QUALIFICATION])})


def bind(ledger,freeze,contexts):
    value=build(ledger,freeze,contexts)
    existing=ledger.plan.get('reference_successor')
    if existing is not None and existing['bridge']!=value:
        raise ValueError('reference_successor_continuation_changed')
    ledger._reference_successor_bridge=copy.deepcopy(value)
    ledger._reference_successor_contexts=contexts
    ledger._reference_successor_freeze=copy.deepcopy(freeze)
    verify_bridge(ledger,value)
    return value


def verify_bridge(ledger,bridge):
    validate_bridge_shape(bridge)
    freeze=getattr(ledger,'_reference_successor_freeze',{})
    if (getattr(ledger,'_reference_successor_bridge',None)!=bridge
            or digest(freeze)!=bridge['current_workflow_freeze']
            or digest(freeze.get('code'))!=bridge['code_sha256']
            or digest(freeze.get('reference_successor',{}).get('old_freeze'))!=OLD_FREEZE):
        raise ValueError('reference_successor_host_binding_required')
    contexts=getattr(ledger,'_reference_successor_contexts',{})
    _historical(ledger,contexts)
    original=ledger.plan['mapping_successor']['bridge']
    mapping_bridge.verify_bridge(ledger,original)
    if (digest(original)!=bridge['original_mapping_bridge_sha256']
            or original['compatibility']!=bridge['compatibility']
            or _failed_qualification(ledger,_by_run(contexts)[FAILED_QUALIFICATION])!=bridge['failed_qualification']):
        raise ValueError('reference_successor_original_evidence_changed')
    return bridge
