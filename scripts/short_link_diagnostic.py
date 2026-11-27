"""Independent planning and drafting probes. Only normal business input enters the adapter."""
import copy
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from ada import cli_gate_a_priority as entry
from ada.adapters import incremental_drafts, plan_link_patch, relation_representation
from ada.adapters.catalog import canonical, digest
from ada.adapters.readiness_model import StageAccountedModel
from ada.agent.readiness import context, validate_correction_candidate
from ada.domain import relation_contract_v2
from ada.domain.contracts import Action
from ada.state import priority_delivery_budget as policy, reference_delivery, relation_reasoning
from scripts.build_requirement_knowledge import build_from_source

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT = ROOT / 'docs/reports/gate_a_source_edges_qualification_inputs/environment'
CASE = ROOT / 'docs/reports/gate_a_short_links_inputs/case.json'
FEATURES = ('audit_successor', 'mapping_successor', 'reference_successor', 'staging_successor',
            'representation_successor', 'source_edges_successor')


def materials(knowledge_dir, case=CASE):
    source = entry.Source(ENVIRONMENT, case)
    corpus = knowledge_dir / 'knowledge/corpus.json'
    grants = knowledge_dir / 'paid-knowledge-grants.json'
    if not corpus.exists():
        build_from_source(source, corpus.parent, 'gate-a-synthetic')
    if not grants.exists():
        with grants.open('xb') as out:
            out.write(canonical({'version':'knowledge-grants-v1', 'documents':{
                k:{'local_roles':['ada'], 'cloud_roles':['ada']} for k in ('analysis-method','enterprise-rules')}}))
    metadata = entry.knowledge_inputs(corpus, grants, 'gate-a-synthetic', source)
    return source, entry.load_knowledge(metadata)


def initial(source, knowledge, stage_plan, code):
    features = dict.fromkeys(FEATURES, True)
    manifest = entry.manifest_for(SimpleNamespace(plan=stage_plan), dict(features, code=code),
                                  policy.QUALIFICATION, source, knowledge)
    manifest[relation_representation.KEY] = plan_link_patch.REPRESENTATION
    state = dict(manifest=manifest, source_version=source.version, phase='requirement_analysis',
                 requirements=[], evidence=[], model_calls=0, tool_calls=0, discovered=False,
                 gate_denials=0, alignments=0, pending_effect=False, done=False)
    reference_delivery.initialize(state, knowledge)
    relation_reasoning.initialize(state)
    return state


def adapter(knowledge, state, cap, transport):
    model = entry.ReadinessModel(replace(entry.configuration(policy.QUALIFICATION), max_input_tokens=cap), transport)
    model.interface_version = 'thin-contract-v1'
    model.bind_knowledge(knowledge)
    model.bind_mapping_policy(state['manifest']['mapping_policy'])
    model.bind_audit_policy(state['manifest']['audit_policy'])
    model.bind_reference_policy(state['manifest']['reference_policy'])
    return model


def neutral_plan(specification):
    """One generic operation per clause. All rules remain open for the drafter to interpret."""
    clauses = [c['id'] for c in specification['clauses']]
    rules = [sid for sid in relation_contract_v2.sources(specification) if sid not in clauses]
    ops = [dict(id='read-'+sid, basis={'source_ids': [sid, *rules]}, clause_refs=[sid],
                action='依据当前条款和全部正常企业规则，识别该任务需要的数据。',
                input_facts=['当前条款及企业规则原文'], computed_outputs=[],
                applicability='具体条件由起草者根据原文判断。') for sid in clauses]
    rows = []
    for sid in [*clauses, *rules]:
        clause = sid in clauses
        rows.append(dict(source_id=sid, applicability='applies' if clause else 'uncertain',
                         rationale='逐项从原文判断具体需求。', available_facts=['条款原文'] if clause else [],
                         required_facts=[], computed_outputs=[], operation_ids=[
                             op['id'] for op in ops if not clause or sid in op['clause_refs']]))
    return Action('plan_relations', dict(plan=dict(operations=ops, relations=[]), source_obligations=rows),
                  '独立起草用的中性起点，具体业务含义由起草者判断。', [])


def neutral_previous(envelope):
    """A host-labeled cursor fixture only if the preceding draft failed; never graded."""
    public = envelope['state']
    sid = public['current_clause']['id']
    row = dict(id=incremental_drafts.slots(public)[0], capability='条款 '+sid+' 的占位记录',
               description='流程占位，不提供业务需求。', entities=['占位'], information=['占位'],
               relationships=[], freshness='待起草', source_conditions=['占位'], dependencies=[],
               acceptance=['占位'], criticality='normal', alternative='待起草',
               specification_refs=[sid], coverage='deep')
    return Action('draft_related_requirements', dict(requirements=[row], mappings=[]), '测试游标占位。', [])


def apply(state, action, source):
    report = validate_correction_candidate(vars(action), state, source.specification, source=source)
    if report != []:
        raise ValueError(getattr(report, 'feedback_json', str(report)))
    relation_reasoning.apply(state, action, source.specification)
    state['tool_calls'] += 1
    state['model_calls'] += 1


class RejectedCandidate(Exception):
    """The return value is unusable, and its provider request was accounted for."""


def _decode_draft(raw, state, source):
    try:
        action = Action.parse(json.loads(raw), audit_policy=state['manifest']['audit_policy'])
        if action.tool != 'draft_related_requirements':
            raise ValueError('unexpected_draft_tool')
        apply(state, action, source)
        return action.parameters['requirements']
    except ValueError as exc:
        raise RejectedCandidate(str(exc)) from exc


def draft_probes(initial_state, source, propose):
    """Always start at the same frozen neutral plan, independently of natural planning."""
    state = copy.deepcopy(initial_state)
    apply(state, neutral_plan(source.specification), source)
    results = []
    for index, clause in enumerate(source.specification['clauses']):
        env = context(source, state)
        if env['state']['current_clause']['id'] != clause['id']:
            raise ValueError('isolated_draft_cursor_changed')
        row = dict(clause=clause['id'], envelope_sha256=digest(env), prior_draft=(
            'none' if not results else 'preceding_model_draft' if results[-1]['accepted'] else 'neutral_cursor_fixture'))
        try:
            raw, _usage = propose(index+1, env)
            row.update(accepted=True, new_requirements=_decode_draft(raw, state, source))
        except RejectedCandidate as exc:
            row.update(accepted=False, error=str(exc))
            if index+1 < len(source.specification['clauses']):
                apply(state, neutral_previous(env), source)
        results.append(row)
    return results


def planning_probe(model: StageAccountedModel, store, source, state):
    """Same planning entry, correction claim and complete validation as ordinary delivery."""
    env = context(source, state)

    def live(_):
        source.check_unchanged()
        return digest(context(source, store.load())) == digest(env)

    return model.propose_checked(env, store.run_id+':ada:0', 'requirements',
             host_validate=lambda value: validate_correction_candidate(value, state, source.specification, source=source),
             live_check=live, repair_tools={'plan_relations'})
