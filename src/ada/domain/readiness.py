"""Versioned Gate A proposal contract; no business answers or source paths."""
from dataclasses import dataclass
import re

VERSION='readiness-action-v15'
MAX_REQUIREMENTS=40
HOST_DISPOSITION_REVIEW_MODE='counterexample_host_disposition_v1'
HOST_DISPOSITION_REVIEW_MODE_V2='counterexample_host_disposition_v2'
HOST_DISPOSITION_REVIEW_MODES=(HOST_DISPOSITION_REVIEW_MODE,HOST_DISPOSITION_REVIEW_MODE_V2)
COUNTEREXAMPLE_REVIEW_MODES=('counterexample_v1',*HOST_DISPOSITION_REVIEW_MODES)
CONDITION_REVIEW_MODES=('legacy',*COUNTEREXAMPLE_REVIEW_MODES)
COUNTEREXAMPLE_CHECKS=('necessity_check','sufficiency_check','outcome_independence_check')


def condition_review_check_limit(review_mode):
    """One versioned text-payload bound shared by prompt, schema and runtime."""
    if review_mode not in COUNTEREXAMPLE_REVIEW_MODES:
        raise ValueError('condition_review_mode_unknown')
    return 800 if review_mode==HOST_DISPOSITION_REVIEW_MODE_V2 else 250


TOOLS={
 'draft_requirements': {'requirements':f'list of 1..{MAX_REQUIREMENTS} requirements. Each exactly: id (identifier), capability (text), description (text), entities (list of text), information (list of text), relationships (list of text), freshness (text; unknown if unconfirmed), source_conditions (list of text), dependencies (list of requirement ids), acceptance (list of proposed checks in words), criticality (critical|normal), alternative (text), specification_refs (list of clause ids), coverage (deep|not_evaluated). All scalar text fields, including alternative, must contain 1..800 characters; if no alternative is established, explicitly state unknown and why, never use an empty string. Text lists have at most 20 items, each 1..300 characters. Derive complete data needs for every decision, constraint and operation in the specification; deep only for the requested validation scope. All requirements, including not_evaluated, need nonempty entities, information, source_conditions and acceptance. not_evaluated postpones testing, not requirement definition. Do not invent business thresholds.'},
 'discover_sources': {},
 'inspect_source': {'source':'authorized catalog id','where':'object of up to 3 field:value equality filters; {} for all. Returns counts and first 6 samples, not whole source.'},
 'profile_source': {'source':'authorized catalog id','keys':'nonempty list of known fields; counts distinct complete key tuples'},
 'test_relationship': {'source':'catalog id','target':'catalog id','keys':'list of source fields','target_keys':'same-length target fields; exact tuple equality, not a semantic match'},
 'retrieve_evidence': {'evidence_id':'previous observation id'},
 'read_requirement': {'requirement_id':'existing requirement id; returns the complete persisted definition and version, read only'},
 'align_plan': {'questions':'list of consolidated questions; this tool is for a complete executable plan, not early source discovery. Inspect every proposed data source and mapping source first; resolve factual uncertainties with authorized tools before requesting approval.','bindings':'object mapping every deep requirement id to a list of discovered acceptance check ids. Nonempty by default; authorized recovery may retain an empty binding only for an independently reviewed held requirement, never for selected repair requirements. Cover all current scoped checks; not_evaluated requirements have no binding. A related check does not establish full semantic coverage.', 'mapping_source':'catalog id matching the sole authority_source in the discovered identity acceptance checks','data_sources':'list whose distinct catalog ids exactly equal the source values of all discovered acceptance checks with kind identity. The mapping authority is read as evidence, not included here unless it also occurs as an identity check source. Do not infer this set from all discovered tables.','unresolved':'list of unresolved uncertainties; use [] only if none. By default this executable-plan tool rejects nonempty unresolved before asking the owner. Authorized recovery mode instead pauses for an independent host review before any owner approval or sandbox call. Preserve genuine unknowns rather than clearing them or assigning unrelated checks to force approval.'},
 'prepare_view': {'plan_id':'exact approved plan id; the host automatically validates the resulting artifact'},
 'accept_requirements': {},
 'finish': {'reason':'evidence-based explanation of stopping; does not sign PASS/FIXED'},
}

TOOLS['clarify_rules']={'questions':'Consolidated questions about existing documented rules only. Host returns exact cited facts, never generated business rules or repair approval. Available only under an authorized recovery workflow.'}

TOOLS['analyze_requirements']={'analyses':"One analysis per specification clause; all text lists contain at most 20 nonempty strings of at most 300 characters. Each exactly clause_id, decisions_or_actions (nonempty list of text), necessary_inputs (nonempty list of source facts, relationships, rules or authorized interfaces needed BEFORE those actions), draft_gaps (list of missing inputs in the current draft), unsupported_assumptions (list of claims lacking specification support). Derive inputs from the business actions, not by copying the draft. Do not substitute the target agent's computed results or decisions for its inputs unless the specification explicitly supplies them upstream. Do not invent installed systems or freshness thresholds. Empty gaps/assumptions allowed when justified. This is model candidate analysis, not facts or acceptance."}

TOOLS['review_requirements']={'requirements':'Before discovering sources, compare every clause of the complete specification against all draft definitions. Return the complete revised list using the draft item schema. Preserve existing ids, coverage and specification_refs; additions allowed within scope. Decompose compound capabilities into their necessary data, relationships, rules and authorized interfaces. Separate input-readiness checks from target-agent behavior. Remove unsupported assumptions or mark unknown. This is a model draft review, not independent semantic acceptance.'}

TOOLS['refine_requirements']={'requirements':'Explicit upsert: each submitted item uses the full draft_requirements item schema. Submit all existing deep requirements after checking observed operands, identities/units, relations and authority/time conditions; include other revised or new requirements only when needed. Omitted requirements are retained unchanged by the host, never deleted. Existing ids, coverage and specification_refs cannot change. This is not a replacement of the full list. Do not merely copy feature descriptions.'}
TOOLS['refine_requirements']['requirements']+=' To change an existing summarized not_evaluated item, first read_requirement and cite that current-version evidence; otherwise omit it.'

TOOLS['search_knowledge']={'query':'1..200 character keyword query over authorized reference sections, not source records',
    'offset':'integer page offset starting at zero; follow next_offset; no match does not prove business data absent'}
TOOLS['read_knowledge']={'document_id':'authorized document id from search', 'section_id':'section id from search or adjacent context',
    'document_sha256':'exact current document hash from search', 'offset':'integer character offset starting at zero; follow next_offset to read complete section and adjacent exceptions'}
TOOLS['read_knowledge_document']={'document_id':'authorized document id from an observed search result', 'document_sha256':'exact hash from that search; returns the whole document or fails without truncation'}
TOOLS['check_requirement_structure']={'requirements':TOOLS['draft_requirements']['requirements'],
    'references':'list of observed read_knowledge evidence ids; host combines the current candidate with accepted checkpoint requirements for dependency/coverage checks. Checks only structure, declared coverage, references and explicit applicability, never semantic completeness'}

@dataclass(frozen=True)
class DataRequirement:
    id: str
    version: str
    body: dict

    @classmethod
    def parse(cls, body, spec_refs):
        fields={'id','capability','description','entities','information','relationships','freshness','source_conditions','dependencies','acceptance','criticality','alternative','specification_refs','coverage'}
        if not isinstance(body,dict) or set(body)!=fields:
            missing=sorted(fields-set(body)) if isinstance(body,dict) else []
            # Only contract field names enter feedback, never arbitrary model keys.
            detail='missing_'+missing[0] if missing else 'unexpected_fields'
            raise ValueError('requirement_contract:'+detail)
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,39}',body['id']):
            raise ValueError('requirement_id')
        for name in sorted(fields-{'criticality','coverage','id'}):
            value=body[name]
            if name in {'capability','description','freshness','alternative'}:
                if not isinstance(value,str) or not 1<=len(value)<=800: raise ValueError('requirement_text:'+name+':expected_1_to_800_characters')
            elif not isinstance(value,list) or len(value)>20 or any(not isinstance(x,str) or not x or len(x)>300 for x in value):
                raise ValueError('requirement_list:'+name+':expected_at_most_20_nonempty_items_up_to_300_characters')
        if any(not body[k] for k in ('entities','information','source_conditions','acceptance')):
            raise ValueError('requirement_definition_incomplete')
        if (body['coverage'] not in {'deep','not_evaluated'} or body['criticality'] not in {'critical','normal'} or
            not body['specification_refs'] or not set(body['specification_refs'])<=set(spec_refs)):
            raise ValueError('requirement_scope')
        from ada.adapters.catalog import digest
        return cls(body['id'],digest(body),body)

    def record(self):
        return dict(self.body,version=self.version)


def validate_revision(previous,revised):
    old={r['id']:r for r in previous}; new={r['id']:r for r in revised}
    if not old.keys()<=new.keys(): raise ValueError('requirement_revision_cannot_drop_ids')
    deep_refs={ref for r in previous if r['coverage']=='deep' for ref in r['specification_refs']}
    for key,r in old.items():
        if (new[key]['coverage']!=r['coverage'] or
            set(new[key]['specification_refs'])!=set(r['specification_refs'])):
            field='coverage' if new[key]['coverage']!=r['coverage'] else 'specification_refs'
            raise ValueError('requirement_revision_scope_changed:'+key+':'+field)
    for key in new.keys()-old.keys():
        if new[key]['coverage']=='deep' and not set(new[key]['specification_refs'])<=deep_refs:
            raise ValueError('requirement_revision_scope_changed')


def validate_scope(requirements,scope):
    if not scope: return  # Legacy/offline callers; formal CLI always pins scope.
    allowed=set(scope['deep_clause_ids'])
    for r in requirements:
        if r['coverage']=='deep' and not set(r['specification_refs'])<=allowed:
            raise ValueError('deep_scope_outside_authorization:'+r['id'])
    if {ref for r in requirements if r['coverage']=='deep' for ref in r['specification_refs']}!=allowed:
        raise ValueError('authorized_deep_scope_incomplete')


def merge_revision(previous,updates):
    """Explicit upsert contract; preserve omitted definitions byte-for-byte."""
    updated={r['id']:r for r in updates}
    if len(updated)!=len(updates): raise ValueError('requirement_duplicate_updates')
    if not {r['id'] for r in previous if r['coverage']=='deep'}<=updated.keys():
        raise ValueError('requirement_deep_revision_incomplete')
    old_ids={r['id'] for r in previous}
    merged=[updated.get(r['id'],r) for r in previous]+[r for r in updates if r['id'] not in old_ids]
    if len(merged)>MAX_REQUIREMENTS: raise ValueError('requirement_count')
    validate_revision(previous,merged)
    return merged


def validate_revision_access(previous,updates,evidence,cited):
    """Do not allow a summary-only reconstruction to overwrite a full definition."""
    old={r['id']:r for r in previous}
    read={(e['observation']['requirement']['id'],e['observation']['requirement']['version'])
          for e in evidence if e['id'] in cited and e['tool']=='read_requirement'}
    for r in updates:
        prior=old.get(r['id'])
        if (prior and prior['coverage']=='not_evaluated' and prior['version']!=r['version']
                and (prior['id'],prior['version']) not in read):
            raise ValueError('requirement_revision_needs_full_definition:'+r['id'])


def validate_analysis(values,spec_refs):
    fields={'clause_id','decisions_or_actions','necessary_inputs','draft_gaps','unsupported_assumptions'}
    if not isinstance(values,list): raise ValueError('clause_analysis_incomplete: expected one analysis for every specification clause')
    ids=[]
    for item in values:
        if not isinstance(item,dict) or set(item)!=fields: raise ValueError('clause_analysis_contract')
        if not isinstance(item['clause_id'],str): raise ValueError('clause_analysis_reference')
        ids.append(item['clause_id'])
        for field in fields-{'clause_id'}:
            v=item[field]
            if not isinstance(v,list) or len(v)>20 or any(not isinstance(x,str) or not 1<=len(x)<=300 for x in v):
                raise ValueError('clause_analysis_text')
        if not item['decisions_or_actions'] or not item['necessary_inputs']: raise ValueError('clause_analysis_operands_required')
    if len(ids)!=len(spec_refs) or len(set(ids))!=len(ids) or set(ids)!=set(spec_refs):
        missing=sorted(set(spec_refs)-set(ids))
        raise ValueError(f'clause_analysis_incomplete: missing={missing}; '
                         f'duplicate_count={len(ids)-len(set(ids))}; unexpected_count={len(set(ids)-set(spec_refs))}')


def tool_contract(name, traceability=False, clause_drafting=False, reference_mode="quote", condition_review=False, review_mode='legacy'):
    if review_mode not in CONDITION_REVIEW_MODES:
        raise ValueError('condition_review_mode_unknown')
    contract=dict(TOOLS[name])
    if clause_drafting and name=='analyze_requirements':
        contract['analyses'] += ' No draft exists yet: work independently from the complete specification. draft_gaps may be empty. For comparisons identify both operands and their alignment; for each operation work backward to observable inputs, governing rules and authorized interfaces, not its computed outputs. Preserve conditional branches and uncertainty. Do not assume upstream computations exist.'
    if clause_drafting and name=='draft_requirements':
        contract['requirements']=contract['requirements'].replace('in the specification; deep', 'in current_clause; deep')
        contract['requirements'] += f' This call drafts ONLY current_clause. Append new unique requirement IDs, never repeat or rewrite prior definitions. Each specification_refs must equal [current_clause.id], with deep only when that clause is in validation_scope. Split compound operations into concrete input conditions as needed; reserve one slot per remaining clause within the total {MAX_REQUIREMENTS}. The exact per-call maximum is current_clause_requirement_limit. Dependencies may refer only to existing IDs or IDs in this batch. Carry every current-clause analysis item into explicit input/interface/rule conditions or a justified exclusion; do not merely restate capability labels.'
    if traceability and (name in {'review_requirements','refine_requirements'} or clause_drafting and name=='draft_requirements'):
        contract['resolutions']=("List of exactly {analysis_id, requirement_id, quote}. Address every supplied analysis item. "
            "quote must equal one COMPLETE information/relationship/source_condition/acceptance list item or description/alternative/freshness field "
            "of the referenced requirement, which must cover that analysis clause. It must actually express the input, gap resolution, or explicitly unknown assumption; "
            "a related label is insufficient. Several analysis items may point to the same complete condition when it addresses all of them. "
            "On review or clause drafting, supply all links for the supplied analysis items; on refinement, supply changed/new links only, with omitted links retained and rechecked against the new definitions. "
            "These are model candidate links, not semantic acceptance.")
        contract['exclusions']=("List of exactly {analysis_id, specification_quote, reason}. Use only when the earlier model analysis item is mistaken or unsupported "
            "and should not become a requirement. Quote an exact passage from its original specification clause and explain why; do not exclude a valid input "
            "merely because its source is unavailable or outside deep testing. Remove any unsupported assertion from the requirement, or explicitly retain it as unknown "
            "using resolutions instead. All unlinked items require an explicit exclusion. On refinement, omitted prior exclusions remain. No acceptance authority.")
    if reference_mode in {'field_pointer_v1','field_pointer_v2'} and 'resolutions' in contract:
        contract['resolutions']=("List of exactly {analysis_id, targets}. Each targets is a nonempty list of at most 8 distinct "
            "{requirement_id, field, index}. field is information, relationships, source_conditions, acceptance, description, alternative or freshness. "
            "index is zero-based for list fields, null for scalar fields. Select the actual complete conditions that together address the analysis item; "
            "multiple targets may span several requirements of that same specification clause. Do not copy or concatenate their text: the host extracts "
            "the exact original text. An identifier or related label alone does not establish coverage. On drafting/review address all supplied items; "
            "on refinement submit changed/new links only. Omitted links are retained and their exact prior text is rechecked, so explicitly update links "
            "after changing or moving a referenced condition. Each analysis_id must occur exactly once across resolutions and exclusions; never both. These are model candidate links, not semantic acceptance.")
        contract['exclusions']=("List of exactly {analysis_id, reason}. Only exclude a mistaken or unsupported analysis candidate, with a specific explanation "
            "against its original specification clause. The host attaches that full clause verbatim. Do not exclude a valid input because its source is "
            "unavailable or outside deep testing; retain it as unknown with a resolution instead. Omitted prior exclusions survive refinement. "
            "Every candidate must be linked OR explicitly excluded, never both; this never signs acceptance.")
    if reference_mode=='field_pointer_v2' and 'resolutions' in contract:
        contract['resolutions']=contract['resolutions'].replace(
            'index is zero-based for list fields, null for scalar fields.',
            'An integer index selects one zero-based list item. index=null selects the ENTIRE nonempty field, list or scalar; the host preserves all list elements without concatenating or rewriting them.')
    if condition_review and name in {'review_requirements','refine_requirements'}:
        contract['condition_reviews']=("One entry for every submitted requirement, exactly {requirement_id, challenge, disposition, rationale, evidence_ids}. "
            "challenge and rationale each contain 1..800 characters; evidence_ids is at most 20 distinct known ids also cited by the action. "
            "Use disposition retained for an identical definition, revised for a changed definition, added for a new id. "
            "Challenge the necessity and sufficiency of input conditions with a concrete counterexample, then explain the correction or justified retention. "
            "Distinguish input availability from a favorable business outcome and from target-agent behavior; check every operation, branch, actor and time perspective in the specification. "
            "For a derived value, identify its underlying operands and alignment or an explicitly authorized upstream calculation. "
            "Do not turn absent evidence into claims that a system is installed or an alternative is forbidden. "
            "Reconsider earlier analysis candidates that do not follow from the specification. No evaluator answers or automatic semantic acceptance. "
            "On refinement, each entry must cite an original discover_sources/inspect_source/profile_source/test_relationship evidence id and explain what it establishes and what remains unknown; "
            "a no-change submission must say retained and justify it, never claim an unchanged definition was repaired.")
        if name=='review_requirements':
            contract['requirements']=("Review ONLY review_clause against the complete specification, using full current-clause definitions. "
                "Submit all existing current-clause ids with complete definitions and any necessary new ids for that clause; "
                "do not edit other clauses or remove ids. The host preserves other definitions and checks all existing analysis links. "
                "Use the full draft_requirements item schema. This is a separate candidate self-review, not independent acceptance.")
        if review_mode in COUNTEREXAMPLE_REVIEW_MODES:
            contract['condition_reviews']=("First perform the three checks for each submitted requirement, then update its definition and explain its disposition. "
                "One entry for EVERY submitted requirement, exactly {necessity_check, sufficiency_check, outcome_independence_check, requirement_id, disposition, rationale, evidence_ids}. "
                f"Each check is nonblank text of 1..{condition_review_check_limit(review_mode)} characters; rationale contains 1..800 characters. "
                "necessity_check: could the specified operation still be correctly supported without this condition, or is the condition needed only on a stated branch? "
                "sufficiency_check: even if all proposed input conditions hold, could the operation still lack an input, relationship, rule or authorized interface? "
                "outcome_independence_check: could complete and accurate input data describe an adverse business result while remaining ready for the specified operation? "
                "Use concrete counterexamples where supported by the specification; if none is found, explain why instead of inventing a defect. "
                "These are separate checks of the proposed conditions, not three required defects. Do not invent business rules, systems or evidence. "
                "Use disposition retained for an identical definition, revised for a changed definition, added for a new id; explain correction or justified retention in rationale. "
                "evidence_ids is at most 20 distinct known ids also cited by the action. "
                "On refinement, each entry must cite an original discover_sources/inspect_source/profile_source/test_relationship evidence id and explain what it establishes and what remains unknown. "
                "Retain unconfirmed conditions as unknown rather than shrinking requirements to observed data. "
                "Checks are candidate self-review, never independent semantic acceptance. JSON key order is not an acceptance condition.")
            if review_mode==HOST_DISPOSITION_REVIEW_MODE_V2:
                contract['condition_reviews'] += ' Use one or two short sentences per check; the character limit is a ceiling, not a target.'
            if review_mode in HOST_DISPOSITION_REVIEW_MODES:
                contract['condition_reviews']=contract['condition_reviews'].replace(
                    'then update its definition and explain its disposition.',
                    'then propose its complete definition and explain the reasons.').replace(
                    'requirement_id, disposition, rationale, evidence_ids}',
                    'requirement_id, rationale, evidence_ids}').replace(
                    'Use disposition retained for an identical definition, revised for a changed definition, added for a new id; explain correction or justified retention in rationale.',
                    'Do not supply disposition or disposition_origin. Explain the proposed definition in rationale. '
                    'The host records disposition_origin=host and computes added for a new id, retained only for identical canonical bytes of complete old/new versioned records, otherwise revised. '
                    'This records exact field/version changes, not semantic improvement or acceptance; JSON key order does not change a record.')
            # Present checks before definitions without imposing an order on JSON.
            contract={'condition_reviews':contract['condition_reviews'],
                      **{k:v for k,v in contract.items() if k!='condition_reviews'}}
    return contract
