"""Opt-in reference-delivery experiment in the existing readiness workflow.

No semantic answers or case IDs. Search receipts remain in the event store but
are not additional reasoning input once the common five-step prefix starts.
"""
import copy
from ada.adapters.knowledge import KNOWLEDGE_TOOLS

VERSION = 'reference-delivery-v1'
DERIVATION_PHASES = {'requirement_analysis', 'requirements', 'requirement_review'}


def config(state):
    return state['manifest'].get('reference_delivery')


def validate(manifest, knowledge):
    value = manifest.get('reference_delivery')
    if value is None:
        return
    if (not isinstance(value, dict) or set(value) != {'version', 'arm', 'document_id', 'document_sha256'}
            or value['version'] != VERSION or value['arm'] not in {'A', 'B', 'C'}
            or manifest.get('candidate_lineage') or not manifest.get('clause_drafting')):
        raise ValueError('reference_delivery_config_invalid')
    if value['arm'] == 'A':
        if knowledge is not None or value['document_id'] or value['document_sha256']:
            raise ValueError('baseline_has_method_material')
        return
    if knowledge is None or knowledge.search_mode not in {'lexical-v2', 'lexical-v3'}:
        raise ValueError('reference_delivery_catalog_required')
    if manifest.get('knowledge', {}).get('max_calls') != 3:
        raise ValueError('reference_delivery_tool_limit_required')
    observation = knowledge.read_document(value['document_id'], value['document_sha256'], audience='cloud')
    if observation['document']['kind'] != 'method' or observation['document']['status'] != 'design_convention':
        raise ValueError('reference_delivery_requires_method')


def initialize(state, knowledge):
    value = config(state)
    if not value:
        return
    if value['arm'] == 'C':
        state['phase'] = 'knowledge_preparation'
    elif value['arm'] == 'B':
        state['method_reference'] = knowledge.read_document(
            value['document_id'], value['document_sha256'], audience='cloud')['document']


def searches(state):
    return [e for e in state['evidence'] if e['tool'] == 'search_knowledge']


def search_attempts(state):
    return state.get('reference_search_attempts', len(searches(state)))


def derivation_budget_exhausted(state):
    return bool(config(state) and state['phase'] in DERIVATION_PHASES
        and state['model_calls'] - state.get('reference_preparation_calls', 0) >= 5)


def allowed(action, state):
    value = config(state)
    if not value:
        return None
    if state['phase'] != 'knowledge_preparation':
        if action.tool in KNOWLEDGE_TOOLS:
            return False, 'reference_tools_closed_during_derivation'
        return None
    seen = searches(state)
    if action.tool == 'search_knowledge':
        return search_attempts(state) < 2, 'at_most_two_reference_searches'
    if action.tool == 'read_knowledge_document':
        p = action.parameters
        supported = any(e['id'] in action.evidence_ids and any(
            hit['id'] == p.get('document_id') and hit['document_sha256'] == p.get('document_sha256')
            for hit in e['observation']['matches']) for e in seen)
        return (state.get('reference_read_attempts', 0) < 1 and supported and p.get('document_id') == value['document_id']
                and p.get('document_sha256') == value['document_sha256']), 'read_requires_observed_method_hit'
    return False, 'reference_preparation_required'


def completed(state, tool, observation):
    if not config(state) or state['phase'] != 'knowledge_preparation':
        return
    if tool == 'read_knowledge_document':
        state['method_reference'] = copy.deepcopy(observation['document'])
        state['reference_preparation_calls'] = state['model_calls']
        state['phase'] = 'requirement_analysis'
    elif tool == 'search_knowledge' and search_attempts(state) >= 2:
        value = config(state)
        if not any(hit['id'] == value['document_id'] and hit['document_sha256'] == value['document_sha256']
                   for e in searches(state) for hit in e['observation']['matches']):
            state['stop_reason'] = 'INCOMPLETE_REFERENCE_NOT_FOUND'
            state['done'] = True


def semantic_evidence(state):
    if config(state) and state['phase'] != 'knowledge_preparation':
        return [e for e in state['evidence'] if e['tool'] not in KNOWLEDGE_TOOLS]
    return state['evidence']


def projection_state(state):
    if not config(state) or state['phase'] == 'knowledge_preparation':
        return state
    result = copy.deepcopy(state)
    result['evidence'] = semantic_evidence(state)
    result['manifest'].pop('knowledge', None)
    result['knowledge_calls'] = 0
    if state['phase'] in DERIVATION_PHASES:
        result['manifest']['plan']['max_proposals_per_run'] = 5
        result['model_calls'] -= state.get('reference_preparation_calls', 0)
    return result


def verify(state, knowledge):
    value = config(state)
    if not value: return
    if value['arm'] == 'A':
        if state.get('method_reference') or any(e['tool'] in KNOWLEDGE_TOOLS for e in state['evidence']):
            raise ValueError('baseline_has_method_material')
        return
    if state['phase'] == 'knowledge_preparation': return
    observation = knowledge.read_document(value['document_id'], value['document_sha256'], audience='cloud')
    if state.get('method_reference') != observation['document']:
        raise ValueError('reference_material_changed')
    if value['arm'] == 'C':
        receipts = [e for e in state['evidence'] if e['tool'] == 'read_knowledge_document']
        if len(receipts) != 1 or receipts[0]['observation'] != observation:
            raise ValueError('reference_read_receipt_required')
        action = type('Read', (), {'tool': 'read_knowledge_document',
            'parameters': receipts[0]['parameters'],
            'evidence_ids': receipts[0].get('reference_search_evidence_ids', [])})()
        # Reconstruct authorization immediately before the recorded read, not a
        # new read attempt. Never reset the live state's consumed allowance.
        check_state = dict(state, phase='knowledge_preparation', reference_read_attempts=0)
        if not allowed(action, check_state)[0]:
            raise ValueError('reference_search_receipt_required')
