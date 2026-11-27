"""Opt-in same-run delivery and host-only requirement review registration.

A registered external review is an operator attestation, never a model tool or
actual-data PASS. Source/permission checks and the existing external artifact
acceptance remain mandatory. Legacy relation experiments are unchanged.
"""
import copy
import json
from hashlib import sha256

from ada.adapters.catalog import digest
from ada.domain.contracts import Action
from ada.domain.readiness import DataRequirement, merge_revision, validate_scope
from ada.state import reference_delivery

VERSION = 'gate-a-delivery-v1'
WAITING = 'WAITING_INDEPENDENT_REQUIREMENT_REVIEW'
PHASE = 'delivery_requirement_review'
LINEAGE = ('relation_plan', 'relation_mappings', 'relation_mapping_receipt',
           'relation_basis_receipt', 'relation_critique', 'relation_critique_receipt',
           'relation_dispositions', 'relation_versions', 'relation_initial_draft', 'relation_staging',
           'source_obligation_plan', 'source_obligation_review')


class Identity:
    id = 'gate-a-delivery-review'
    version = VERSION


def enabled(state):
    return state.get('manifest', {}).get('gate_a_delivery') == VERSION


def validate(manifest, source):
    if 'gate_a_delivery' not in manifest:
        return
    plan = manifest.get('plan', {})
    if (manifest['gate_a_delivery'] != VERSION
            or manifest.get('relation_reasoning') not in {'relation-reasoning-v2','relation-reasoning-v3'}
            or manifest.get('candidate_lineage')
            or manifest.get('recovery_review') != 'requirement-recovery-v1'
            or manifest.get('execute_approved_plan') is not True
            or manifest.get('independent_acceptance_required') is not True
            or len(source.specification['clauses']) != 8
            or type(plan.get('max_owner_calls_per_run')) is not int
            or not 1 <= plan['max_owner_calls_per_run'] <= 4
            or plan.get('max_tool_calls_per_run') != 40):
        raise ValueError('delivery_configuration_invalid')


def candidate_ready(state):
    """Called only after the model's final relation candidate validates."""
    if enabled(state):
        state.update(phase=PHASE, done=False, stop_reason=WAITING,
                     delivery_resume_phase='discovery')


def _current(source, state, knowledge):
    source.check_unchanged()
    if state['source_version'] != source.version:
        raise ValueError('delivery_source_changed')
    if state['manifest'].get('knowledge'):
        if knowledge is None or knowledge.identity != state['manifest']['knowledge']['session']:
            raise ValueError('delivery_knowledge_required')
        knowledge.check_current()
    reference_delivery.verify(state, knowledge)


def candidate(source, state):
    """Business content and provenance only; external review text is never a model input."""
    return {'version': VERSION, 'manifest_sha256': digest(state['manifest']),
            'source_version': source.version, 'specification_sha256': digest(source.specification),
            'rules_sha256': digest(source.rules), 'conditions_sha256': digest(source.conditions),
            'method_sha256': digest(state.get('method_reference')),
            'requirements': copy.deepcopy(state['requirements']),
            'relation_lineage': {k: copy.deepcopy(state[k]) for k in LINEAGE if k in state}}


MAPPING_METADATA_KEYS = ('mapping_policy', 'mapping_receipt', 'mapping_parent_receipt')


def reference_usage_metadata(original):
    """Bind the selected contract to the independently reconstructed request."""
    from ada.domain.reference_policy import LEGACY, validate_policy, metadata
    interpretation=original.get('host_interpretation',{})
    selected=validate_policy(interpretation.get('reference_policy',LEGACY))
    expected=metadata(selected)
    if {k:interpretation[k] for k in ('reference_policy',) if k in interpretation}!=expected:
        raise ValueError('delivery_reference_metadata_changed')
    binding=interpretation.get('thin_binding')
    if binding:
        bound=json.loads(binding['fields_json'])
        if validate_policy(bound.get('reference_policy',LEGACY))!=selected:
            raise ValueError('delivery_reference_binding_changed')
    return expected


def mapping_usage_metadata(original):
    """Verify temporary reconstruction from original wire before durable copy.

    Raw Action is available only from the trusted reader; do not persist or send
    this second copy. Correction parent metadata is independently reconstructed
    by that reader from the validated parent/child chain, never event labels.
    """
    from ada.domain.mapping_representation import STRICT, validate_policy, verify_receipt
    interpretation = original.get('host_interpretation', {})
    policy = validate_policy(interpretation.get('mapping_policy', STRICT))
    metadata = {k: copy.deepcopy(interpretation[k]) for k in MAPPING_METADATA_KEYS if k in interpretation}
    if policy == STRICT:
        if metadata or 'mapping_raw_action' in interpretation:
            raise ValueError('delivery_legacy_mapping_metadata_changed')
        return {}
    if 'mapping_receipt' not in interpretation or 'mapping_raw_action' not in interpretation:
        raise ValueError('delivery_mapping_provenance_missing')
    raw_action = interpretation['mapping_raw_action']
    host_action = json.loads(interpretation.get('raw', original['response']))
    verify_receipt(raw_action, host_action, interpretation['mapping_receipt'], policy)
    repaired = interpretation.get('contract_repair') is not None
    if repaired != ('mapping_parent_receipt' in interpretation):
        raise ValueError('delivery_mapping_parent_receipt_binding')
    return metadata


def canonical_settled_usage(original):
    """Derive handoff usage solely from the trusted settled-request reader.

    Provider-wide HTTP response digests and replay flags are not stored in the
    ledger, so they cannot serve as verified usage evidence here. Wire and host
    response digests below name their exact, reconstructible contents instead.
    Offline fixtures explicitly retain unavailable usage as None, never zero.
    """
    if (not isinstance(original,dict) or original.get('status')!='SETTLED'
            or original.get('error') is not None or not isinstance(original.get('id'),str)
            or not isinstance(original.get('response'),str)
            or not isinstance(original.get('projection'),str)):
        raise ValueError('delivery_usage_original_not_settled')
    interpretation=original.get('host_interpretation',{})
    if not isinstance(interpretation,dict):raise ValueError('delivery_usage_interpretation_invalid')
    raw=original['response'];host=interpretation.get('raw',raw)
    if not isinstance(host,str):raise ValueError('delivery_usage_interpretation_invalid')
    fixture=original.get('offline_fixture') is True
    usage={'version':'ledger-model-usage-v1','request_id':original['id'],
           'evidence_class':'offline_fixture_only' if fixture else 'stage_ledger_settled',
           'input_tokens':original.get('actual_input'),'output_tokens':original.get('actual_output'),
           'estimated_cost_micros':original.get('actual_cost'),
           'raw_wire_sha256':sha256(raw.encode()).hexdigest(),
           'host_action_sha256':sha256(host.encode()).hexdigest(),
           'projection_sha256':original['projection']}
    for key in ('input_tokens','output_tokens','estimated_cost_micros'):
        if fixture and usage[key] is None:continue
        if type(usage[key]) is not int or usage[key]<0:
            raise ValueError('delivery_usage_original_accounting_invalid')
    if interpretation.get('thin_binding'):
        usage['thin_binding']=copy.deepcopy(interpretation['thin_binding'])
    from ada.domain.action_audit import LEGACY, audit_metadata, action_json, validate_policy
    audit_policy = validate_policy(interpretation.get('audit_policy', LEGACY))
    expected_audit = (audit_metadata(action_json(host, audit_policy), audit_policy)
                      if audit_policy != LEGACY else {})
    if {k: interpretation[k] for k in ('audit_policy', 'audit_warnings') if k in interpretation} != expected_audit:
        raise ValueError('delivery_usage_audit_metadata_changed')
    usage.update(expected_audit)
    usage.update(mapping_usage_metadata(original))
    usage.update(reference_usage_metadata(original))
    repair=interpretation.get('contract_repair')
    if repair is not None:
        if (not isinstance(repair,dict) or repair.get('repair_request_id')!=original['id']
                or repair.get('input_tokens')!=usage['input_tokens']
                or repair.get('output_tokens')!=usage['output_tokens']
                or repair.get('estimated_cost_micros')!=usage['estimated_cost_micros']
                or repair.get('repair_raw_sha256')!=usage['raw_wire_sha256']
                or repair.get('repair_payload_sha256')!=usage['projection_sha256']
                or not isinstance(repair.get('parent_request_id'),str)):
            raise ValueError('delivery_usage_repair_receipt_invalid')
        usage['primary_request_id']=repair['parent_request_id']
        usage['contract_repair']=copy.deepcopy(repair)
    return usage


def _owner_receipt(source, action, observation, plan, owner_index, audit_policy,
                   original_request_reader, run_id, mapping_policy, reference_policy='content-references-v1'):
    """Rebuild the owner input from host records, never from audit labels.

    No owner context is added to observations (and hence future model inputs).
    The reader checks the rebuilt payload against the settled ledger projection.
    """
    from ada.adapters.cloud import ModelCallError
    tool = action['tool']; rules = source.rules
    usage = observation.get('usage')
    if not isinstance(usage, dict):
        raise ValueError('delivery_owner_usage_missing')
    binding = usage.get('thin_binding')
    request_id = binding.get('request_id') if isinstance(binding, dict) else None
    if request_id is None and run_id is not None:
        request_id = f'{run_id}:owner:{owner_index}'
    if not isinstance(request_id, str):
        raise ValueError('delivery_owner_request_binding_missing')
    owner_state = {'questions': action['parameters']['questions'],
                   'requested_scope': ('approve_sandbox_identity_view' if tool == 'align_plan'
                                       else 'clarify_documented_rules')}
    if tool == 'align_plan':
        if (not isinstance(plan, dict) or plan.get('id') != observation.get('plan_id')
                or plan.get('source_version') != source.version
                or not all(k in plan for k in ('id', 'transformation', 'source_version'))):
            raise ValueError('delivery_owner_plan_binding')
        owner_state['plan'] = {k: plan[k] for k in ('id', 'transformation', 'source_version')}
    envelope = {'role': 'planning_owner', 'specification': {}, 'observations': [],
                'state': owner_state,
                'documents': {'facts': rules['facts'], 'actor': rules['actor'], 'version': rules['version']}}
    try:
        original = original_request_reader(request_id, envelope)
    except (ModelCallError, ValueError) as exc:
        raise ValueError('delivery_owner_original_request_invalid') from exc
    if (not isinstance(original, dict) or original.get('id') != request_id
            or not isinstance(original.get('run_id'), str)
            or request_id != f'{original["run_id"]}:owner:{owner_index}'
            or (run_id is not None and original['run_id'] != run_id)
            or original.get('role') != 'planning_owner'):
        raise ValueError('delivery_owner_request_binding')
    expected = canonical_settled_usage(original)
    from ada.domain.action_audit import LEGACY
    if expected.get('audit_policy', LEGACY) != audit_policy:
        raise ValueError('delivery_owner_audit_policy_changed')
    from ada.domain.mapping_representation import STRICT
    if expected.get('mapping_policy', STRICT) != mapping_policy:
        raise ValueError('delivery_owner_mapping_policy_changed')
    from ada.domain.reference_policy import LEGACY as LEGACY_REFERENCE
    if expected.get('reference_policy',LEGACY_REFERENCE)!=reference_policy:
        raise ValueError('delivery_owner_reference_policy_changed')
    for key in ('audit_policy', 'audit_warnings', 'thin_binding', 'raw_wire_sha256',
                'host_action_sha256', 'input_tokens', 'output_tokens', 'reference_policy', *MAPPING_METADATA_KEYS):
        # Non-thin responses have no wire/host digests or thin binding in usage.
        if key in ('raw_wire_sha256', 'host_action_sha256') and 'thin_binding' not in expected:
            continue
        if (key in usage) != (key in expected) or usage.get(key) != expected.get(key):
            raise ValueError('delivery_owner_usage_' + key + '_changed')
    return original


def _replay(source, state, events, original_request_reader=None, *, require_complete=True):
    """Rebuild definitions, evidence and control state from ordered host records.

    Paid request count remains the stage ledger's responsibility. model_calls is
    the count of accepted primary proposals, not correction or owner requests.
    """
    from ada.state import relation_reasoning as relations
    from ada.domain.relation_staging import ALL_TOOLS as TOOLS
    from ada.agent.readiness import resolve_references
    from ada.domain.action_audit import LEGACY, policy_from_manifest, action_json
    audit_policy = policy_from_manifest(state['manifest'])
    from ada.domain.mapping_representation import STRICT, policy_from_manifest as mapping_from_manifest
    mapping_policy = mapping_from_manifest(state['manifest'])
    from ada.domain.reference_policy import LEGACY as LEGACY_REFERENCE, policy_from_manifest as reference_from_manifest
    reference_policy=reference_from_manifest(state['manifest'])
    if not callable(original_request_reader):
        raise ValueError('delivery_original_request_reader_required')
    replay = {'manifest': state['manifest'], 'phase': 'relation_plan', 'requirements': [],
              'model_calls': 0, 'tool_calls': 0, 'method_reference': state.get('method_reference'),
              'evidence': [], 'discovered': False, 'alignments': 0, 'contract_errors': 0,
              'gate_denials': 0}
    if state['manifest'].get('relation_reasoning')=='relation-reasoning-v3':
        replay['source_version']=state['source_version']
    actions = {}; gates = {}; responses = {}; bindings = {}; executions = {}
    usages = {}; used_usage = set(); fixture = False
    response_raw = {}; verified_usage = {}
    used_responses = set(); used_actions = set(); evidenced = set(); completed = False
    owner_plans = {}; current_gate = None; settled_run_id = None; recovery_proposal = None
    refs = {c['id'] for c in source.specification['clauses']}
    for index,event in enumerate(events):
        p = event['payload']; kind = event['kind']
        if kind == 'model_usage':
            usages[event['id']] = p
        elif kind == 'model_response':
            if p.get('usage_event_id') not in usages or p['usage_event_id'] in used_usage:
                raise ValueError('delivery_response_usage_binding')
            original = original_request_reader(p['request_id'],p.get('envelope'))
            if (not original or original.get('status') != 'SETTLED' or original.get('error')
                    or original.get('id') != p['request_id']
                    or not isinstance(original.get('response'), str)):
                raise ValueError('delivery_original_request_not_settled')
            # Event identity alone is insufficient: every persisted usage
            # value must agree with the original settled request, including
            # corrected child identity and its verified parent receipt.
            if digest(usages[p['usage_event_id']])!=digest(canonical_settled_usage(original)):
                raise ValueError('delivery_original_usage_binding')
            fixture = fixture or original.get('offline_fixture') is True
            if (audit_policy != LEGACY or mapping_policy != STRICT or reference_policy!=LEGACY_REFERENCE) and original.get('run_id') is not None:
                if settled_run_id is not None and settled_run_id != original['run_id']:
                    raise ValueError('delivery_original_run_changed')
                settled_run_id = original['run_id']
            raw = original['response']
            if (sha256(raw.encode()).hexdigest() != p.get('raw_wire_sha256')
                    or original.get('projection') != p.get('projection_sha256')):
                raise ValueError('delivery_original_request_binding')
            # The trusted reader may provide a deterministic reconstruction
            # from its fixed model configuration; never trust event hashes as
            # the source of an expanded response.
            expected = original.get('host_interpretation', {})
            if expected.get('reference_policy',LEGACY_REFERENCE)!=reference_policy:
                raise ValueError('delivery_original_reference_policy_changed')
            if {k:p[k] for k in ('reference_policy',) if k in p}!=reference_usage_metadata(original):
                raise ValueError('delivery_response_reference_metadata_changed')
            if expected.get('mapping_policy', STRICT) != mapping_policy:
                raise ValueError('delivery_original_mapping_policy_changed')
            if ({k: p[k] for k in MAPPING_METADATA_KEYS if k in p}
                    != mapping_usage_metadata(original)):
                raise ValueError('delivery_response_mapping_metadata_changed')
            if expected.get('audit_policy', LEGACY) != audit_policy:
                raise ValueError('delivery_original_audit_policy_changed')
            audit_keys = ('audit_policy', 'audit_warnings')
            if {k: p[k] for k in audit_keys if k in p} != {k: expected[k] for k in audit_keys if k in expected}:
                raise ValueError('delivery_response_audit_metadata_changed')
            interpreted = bool(expected.get('thin_binding')) or mapping_policy != STRICT
            if (p.get('thin_binding') != expected.get('thin_binding')
                    or p.get('raw_is_host_interpretation') != interpreted):
                raise ValueError('delivery_original_thin_binding')
            if interpreted:
                if expected.get('envelope_sha256') != digest(p.get('envelope')):
                    raise ValueError('delivery_original_thin_binding')
                raw = expected['raw']
            if sha256(raw.encode()).hexdigest() != p.get('host_action_sha256'):
                raise ValueError('delivery_host_response_changed')
            verified_usage[p['request_id']]=canonical_settled_usage(original)
            response_raw[event['id']]=raw
            used_usage.add(p['usage_event_id'])
            responses[event['id']] = p
        elif kind == 'model_action_bound':
            bindings[event['id']] = p
        elif kind == 'action':
            if p.get('origin') == 'model' or p.get('tool') in {*TOOLS, 'refine_requirements'}:
                binding = bindings.get(p.get('response_binding_event_id'))
                response = responses.get(binding.get('response_event_id')) if binding else None
                if (not response or binding['request_id'] != response.get('request_id')
                        or binding['action_sha256'] != digest({k:p[k] for k in ('tool','parameters','reason','evidence_ids')})
                        or binding['response_event_id'] in used_responses):
                    raise ValueError('delivery_response_action_binding')
                raw=response_raw[binding['response_event_id']]
                reconstructed = resolve_references(Action.parse(action_json(raw, audit_policy), audit_policy=audit_policy), replay)
                if vars(reconstructed) != {k:p[k] for k in ('tool','parameters','reason','evidence_ids')}:
                    raise ValueError('delivery_response_action_binding')
                replay['model_calls'] += 1
                if p.get('call') != replay['model_calls']:
                    raise ValueError('delivery_model_call_sequence')
                used_responses.add(binding['response_event_id'])
            actions[event['id']] = p
        elif kind == 'gate':
            if p.get('action_id') not in actions:
                raise ValueError('delivery_gate_action_missing')
            gates[event['id']] = p
            current_gate = p
            replay['gate_denials'] += int(not p.get('allowed'))
        elif kind == 'plan' and (audit_policy != LEGACY or mapping_policy != STRICT or reference_policy!=LEGACY_REFERENCE):
            if (not current_gate or not current_gate.get('allowed')
                    or actions[current_gate['action_id']]['tool'] != 'align_plan'
                    or current_gate['action_id'] in owner_plans):
                raise ValueError('delivery_owner_plan_order')
            owner_plans[current_gate['action_id']] = p
        elif kind == 'execution':
            action = actions.get(p.get('action_id')); gate = gates.get(p.get('gate_id'))
            if (not action or not gate or not gate.get('allowed')
                    or gate.get('action_id') != p['action_id'] or p['action_id'] in used_actions
                    or p.get('tool') != action.get('tool')):
                raise ValueError('delivery_action_chain_invalid')
            used_actions.add(p['action_id']); executions[event['id']] = p
            current_gate = None
            replay['tool_calls'] += 1
            if not p.get('success'):
                replay['contract_errors'] += 1
                # Owner response may have completed before a subsequent host
                # before-state check fails. The host records that increment.
                increment = p.get('owner_calls_completed', 0)
                if (type(increment) is not int or increment not in (0,1)
                        or (increment and p['tool'] not in {'align_plan','clarify_rules'})):
                    raise ValueError('delivery_owner_counter_invalid')
                replay['alignments'] += increment
                phase = p.get('phase_after',replay['phase'])
                if phase != replay['phase'] and not (p['tool']=='align_plan' and phase=='resolution'):
                    raise ValueError('delivery_failure_phase_invalid')
                replay['phase'] = phase
                continue
            tool = action['tool']
            if tool in TOOLS:
                parsed = Action.parse({k: action[k] for k in ('tool','parameters','reason','evidence_ids')},
                                      audit_policy=audit_policy)
                # The gate sees the count before this execution.
                replay['tool_calls'] -= 1
                if completed or not relations.gate(parsed, replay)[0]:
                    raise ValueError('delivery_relation_replay_order')
                relations.apply(replay, parsed, source.specification)
                replay['tool_calls'] += 1
                completed = tool in {'repair_relations','select_relation_targets'}
            elif tool == 'refine_requirements':
                if not completed:
                    raise ValueError('delivery_revision_before_candidate')
                updates = [DataRequirement.parse(r, refs).record() for r in action['parameters']['requirements']]
                replay['requirements'] = merge_revision(replay['requirements'], updates)
                validate_scope(replay['requirements'], state['manifest'].get('validation_scope'))
                replay['phase'] = 'investigation'
            elif tool == 'discover_sources':
                replay.update(discovered=True, phase='investigation')
            elif tool == 'clarify_rules':
                replay['alignments'] += 1
            elif tool == 'prepare_view':
                replay['phase'] = 'validating'
            elif tool == 'accept_requirements':
                replay['phase'] = 'reporting'
        elif kind == 'evidence':
            execution = executions.get(p.get('execution_id'))
            if (not execution or not execution.get('success') or p['execution_id'] in evidenced
                    or execution['tool'] != p.get('tool') or p.get('source_version') != source.version
                    or index == 0 or events[index-1]['id'] != p['execution_id']):
                raise ValueError('delivery_evidence_execution_binding')
            action = actions[execution['action_id']]
            if p['tool'] in {'inspect_source','profile_source','test_relationship','read_requirement',
                             'search_knowledge','read_knowledge','read_knowledge_document'}:
                if p.get('parameters') != action['parameters']:
                    raise ValueError('delivery_evidence_parameters_changed')
            if (p['tool'] == 'read_knowledge_document'
                    and p.get('reference_search_evidence_ids') != action['evidence_ids']):
                raise ValueError('delivery_evidence_parameters_changed')
            if (audit_policy != LEGACY or mapping_policy != STRICT or reference_policy!=LEGACY_REFERENCE) and p['tool'] in {'align_plan', 'clarify_rules'}:
                observation = p['observation']; plan = owner_plans.get(execution['action_id'])
                if p['tool'] == 'align_plan' and observation.get('independent_recovery_review_required'):
                    expected_pause = {'independent_recovery_review_required': True,
                        'uncertainties': action['parameters'].get('unresolved'),
                        'status': 'INVESTIGATING', 'approval': False}
                    if (state['manifest'].get('recovery_review') != 'requirement-recovery-v1'
                            or not expected_pause['uncertainties'] or plan is not None or recovery_proposal is not None
                            or action.get('origin') == 'harness_recovery' or observation != expected_pause):
                        raise ValueError('delivery_owner_recovery_pause_invalid')
                    recovery_proposal = action
                else:
                    if p['tool'] == 'align_plan' and ((action.get('origin') == 'harness_recovery' and recovery_proposal is None)
                            or (recovery_proposal is not None
                                and action['parameters'] != recovery_proposal['parameters'])):
                        raise ValueError('delivery_owner_recovery_proposal_changed')
                    owner_index = replay['alignments'] - int(p['tool'] == 'clarify_rules')
                    original = _owner_receipt(source, action, observation, plan, owner_index,
                        audit_policy, original_request_reader, settled_run_id, mapping_policy, reference_policy)
                    settled_run_id = original['run_id']
                    fixture = fixture or original.get('offline_fixture') is True
            entry = {k:copy.deepcopy(v) for k,v in p.items() if k not in {'execution_id','source_version'}}
            replay['evidence'].append(dict(entry,id=event['id'])); evidenced.add(p['execution_id'])
            if p['tool'] == 'align_plan':
                observation = p['observation']
                replay['phase'] = 'resolution'
                if not observation.get('independent_recovery_review_required'):
                    replay['alignments'] += 1
                    if observation.get('approved'): replay['phase'] = 'ready_for_sandbox'
        elif kind == 'delivery_review_consumed':
            if replay['phase'] != PHASE:
                raise ValueError('delivery_review_transition_invalid')
            replay['phase'] = 'investigation' if replay['discovered'] else 'discovery'
        elif kind == 'delivery_review_invalidated':
            replay['phase'] = PHASE
    # A crash may persist usage before its response/action is appended. Once
    # that same settled request is replayed, both copies must match its receipt.
    # An unmatched event can remain while resuming, but can never enter a freeze.
    for usage in usages.values():
        expected=verified_usage.get(usage.get('request_id')) if isinstance(usage,dict) else None
        if (expected is not None and digest(usage)!=digest(expected)) or (require_complete and expected is None):
            raise ValueError('delivery_unbound_usage_not_verified')
    if {key for key,value in executions.items() if value.get('success')} != evidenced:
        raise ValueError('delivery_execution_evidence_missing')
    for field in ('evidence','discovered','phase','model_calls','tool_calls','alignments','contract_errors','gate_denials'):
        if digest(replay[field]) != digest(state.get(field, 0)):
            raise ValueError('delivery_checkpoint_' + field + '_changed')
    if state['phase'] == PHASE:
        expected_resume = 'investigation' if replay['discovered'] else 'discovery'
        if state.get('delivery_resume_phase') != expected_resume or state.get('done'):
            raise ValueError('delivery_waiting_control_changed')
    if require_complete and not completed:
        raise ValueError('delivery_candidate_not_from_actions')
    if digest(replay['requirements']) != digest(state['requirements']):
        raise ValueError('delivery_candidate_not_from_actions')
    for key in LINEAGE:
        if digest(replay.get(key)) != digest(state.get(key)):
            raise ValueError('delivery_relation_lineage_changed')
    return 'offline_fixture_only' if fixture else 'stage_ledger_settled'


def verify(source, state, store, knowledge=None, original_request_reader=None):
    if not enabled(state):
        return
    _current(source, state, knowledge)
    evidence_class = _replay(source, state, store.events(), original_request_reader, require_complete=False)
    frozen = state.get('delivery_snapshot')
    from ada.state.relation_reasoning import phases
    if state['phase'] not in {*phases(state),PHASE} and not state.get('delivery_review'):
        raise ValueError('delivery_requirement_review_required')
    if frozen is None:
        if state.get('delivery_review'):
            raise ValueError('delivery_freeze_registration_missing')
        return
    if frozen.get('evidence_class') != evidence_class:
        raise ValueError('delivery_evidence_class_changed')
    events = store.events(); count = frozen['event_count']
    if (type(count) is not int or count < 1 or count > len(events)
            or digest(events[:count]) != frozen['events_sha256']
            or digest(candidate(source, state)) != frozen['candidate_sha256']
            or digest(frozen['candidate']) != frozen['candidate_sha256']):
        raise ValueError('delivery_checkpoint_changed')
    records = [e for e in events if e['kind'] == 'delivery_candidate_frozen'
               and digest(e['payload']) == digest(frozen)]
    if len(records) != 1 or events.index(records[0]) != count:
        raise ValueError('delivery_freeze_registration_missing')
    if state.get('delivery_review'):
        registered = _registered(state, events)
        if registered is None or registered != state['delivery_review']:
            raise ValueError('delivery_review_registration_changed')


def _waiting(source, state, store, knowledge, original_request_reader):
    if (not enabled(state) or state.get('phase') != PHASE or state.get('done')
            or state.get('pending_effect') or state.get('artifact') or state.get('action')):
        raise ValueError('delivery_review_checkpoint_required')
    verify(source, state, store, knowledge, original_request_reader)
    if not state.get('delivery_snapshot'):
        raise ValueError('delivery_candidate_not_frozen')


def review_packet(source, store, knowledge=None, original_request_reader=None):
    state = store.load(); _waiting(source, state, store, knowledge, original_request_reader)
    return {'candidate': copy.deepcopy(state['delivery_snapshot']['candidate']),
            'candidate_sha256': state['delivery_snapshot']['candidate_sha256'],
            'events_sha256': state['delivery_snapshot']['events_sha256'],
            'specification': source.specification, 'rules': source.rules,
            'method': state.get('method_reference'),
            'evidence_class': state['delivery_snapshot']['evidence_class'],
            'limitation': 'Requirement semantics only; never actual-data PASS or repair authority.'}


def begin_review(source, store, task_id, knowledge=None, original_request_reader=None):
    state = store.load(); _waiting(source, state, store, knowledge, original_request_reader)
    if not isinstance(task_id, str) or not task_id.strip() or len(task_id) > 200:
        raise ValueError('delivery_review_task_id')
    frozen = state['delivery_snapshot']
    payload = {'task_id': task_id, 'candidate_sha256': frozen['candidate_sha256'],
               'events_sha256': frozen['events_sha256']}
    prior = [e for e in store.events() if e['kind'] == 'delivery_review_started'
             and e['payload']['task_id'] == task_id]
    if prior:
        if len(prior) != 1 or prior[0]['payload'] != payload:
            raise ValueError('delivery_review_task_reused')
        return prior[0]['id']
    return store.append(Identity(), 'delivery_review_started', payload)


def _report(record, start):
    if (not isinstance(record, dict) or record.get('task_id') != start['task_id']
            or record.get('candidate_sha256') != start['candidate_sha256']
            or record.get('events_sha256') != start['events_sha256']
            or record.get('reviewer_kind') != 'independent_semantic_review'
            or record.get('decision') not in {'PASS', 'NOT_MET'}
            or type(record.get('unresolved')) is not int or record['unresolved'] < 0
            or not isinstance(record.get('findings'), list)):
        raise ValueError('delivery_review_report_contract')
    if record['decision'] == 'PASS' and (record['unresolved'] or record['findings']):
        raise ValueError('delivery_review_has_unresolved_findings')


def complete_review(source, store, task_id, report_bytes, *, expected_report_sha256, knowledge=None, original_request_reader=None):
    """Host operator only, after observing the external task complete."""
    state = store.load(); _waiting(source, state, store, knowledge, original_request_reader)
    if (not isinstance(report_bytes, bytes) or not 1 <= len(report_bytes) <= 1048576
            or sha256(report_bytes).hexdigest() != expected_report_sha256):
        raise ValueError('delivery_review_report_hash')
    starts = [e for e in store.events() if e['kind'] == 'delivery_review_started'
              and e['payload']['task_id'] == task_id]
    if len(starts) != 1:
        raise ValueError('delivery_review_task_not_registered')
    start = starts[0]['payload']; frozen = state['delivery_snapshot']
    if any(start[k] != frozen[k] for k in ('candidate_sha256', 'events_sha256')):
        raise ValueError('delivery_review_candidate_changed')
    record = json.loads(report_bytes); _report(record, start)
    payload = {'task_id': task_id, 'started_event_id': starts[0]['id'],
               'candidate_sha256': start['candidate_sha256'], 'events_sha256': start['events_sha256'],
               'report_sha256': expected_report_sha256, 'report_text': report_bytes.decode(),
               'decision': record['decision'], 'authority': 'host_operator_attested_external_task_completion'}
    prior = [e for e in store.events() if e['kind'] == 'delivery_review_registered'
             and e['payload']['task_id'] == task_id]
    if prior:
        if len(prior) != 1 or prior[0]['payload'] != payload:
            raise ValueError('delivery_review_completion_changed')
        return prior[0]['id']
    return store.append(Identity(), 'delivery_review_registered', payload)


def _registered(state, events):
    frozen = state['delivery_snapshot']
    starts = {e['id']: (i, e['payload']) for i, e in enumerate(events)
              if e['kind'] == 'delivery_review_started'}
    for i, event in reversed(list(enumerate(events))):
        if event['kind'] != 'delivery_review_registered':
            continue
        p = event['payload']
        if any(p.get(k) != frozen[k] for k in ('candidate_sha256', 'events_sha256')):
            continue
        item = starts.get(p.get('started_event_id'))
        if (item is None or item[0] >= i or item[0] <= frozen['event_count']
                or any(item[1].get(k) != p.get(k) for k in ('task_id', 'candidate_sha256', 'events_sha256'))
                or p.get('authority') != 'host_operator_attested_external_task_completion'
                or sha256(p.get('report_text', '').encode()).hexdigest() != p.get('report_sha256')):
            raise ValueError('delivery_review_registration_corrupt')
        record = json.loads(p['report_text']); _report(record, item[1])
        if p['decision'] != record['decision']:
            raise ValueError('delivery_review_registration_corrupt')
        return {'event_id': event['id'], 'candidate_sha256': frozen['candidate_sha256'],
                'report_sha256': p['report_sha256']} if p['decision'] == 'PASS' else None
    return None


def advance(source, state, store, knowledge=None, original_request_reader=None):
    """Freeze a candidate or consume a registered review without a model request."""
    if not enabled(state) or state.get('phase') != PHASE or state.get('done') or state.get('action'):
        raise ValueError('delivery_review_checkpoint_required')
    _current(source, state, knowledge)
    if not state.get('delivery_snapshot'):
        evidence_class = _replay(source, state, store.events(), original_request_reader)
        refs = {c['id'] for c in source.specification['clauses']}
        if len(refs) != 8 or {r for q in state['requirements'] for r in q['specification_refs']} != refs:
            raise ValueError('delivery_full_scope_required')
        events = store.events(); value = candidate(source, state)
        frozen = {'candidate': value, 'candidate_sha256': digest(value), 'evidence_class': evidence_class,
                  'event_count': len(events), 'events_sha256': digest(events)}
        store.append(Identity(), 'delivery_candidate_frozen', frozen)
        state['delivery_snapshot'] = frozen
        state['stop_reason'] = WAITING; store.save(state)
    verify(source, state, store, knowledge, original_request_reader)
    review = _registered(state, store.events())
    if review is None:
        state['stop_reason'] = WAITING; state['done'] = False; store.save(state)
        return False
    state['delivery_review'] = review
    state['phase'] = state.pop('delivery_resume_phase', 'discovery')
    state.pop('stop_reason', None)
    store.append(Identity(), 'delivery_review_consumed', review)
    store.save(state)
    return True


def revised(state, store, previous_requirements_sha256):
    if not enabled(state) or not state.get('delivery_review'):
        return
    if digest(state['requirements']) == previous_requirements_sha256:
        return
    prior = state.pop('delivery_review'); state.pop('delivery_snapshot', None)
    store.append(Identity(), 'delivery_review_invalidated',
                 {'prior_review': prior, 'requirements_sha256': digest(state['requirements'])})
    state['delivery_resume_phase'] = state['phase']
    state.update(phase=PHASE, done=False, stop_reason=WAITING)
    for key in ('plan', 'approval', 'acceptance_plan', 'acceptance', 'before', 'artifact'):
        state.pop(key, None)
