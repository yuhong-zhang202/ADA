"""Provider-native shape constraints from the public action contracts, no business answers.

Host policy and actual-data acceptance remain authoritative even with strict decoding.
"""
from ada.domain.readiness import (TOOLS,tool_contract,MAX_REQUIREMENTS,COUNTEREXAMPLE_CHECKS,
                                 COUNTEREXAMPLE_REVIEW_MODES,HOST_DISPOSITION_REVIEW_MODES,
                                 condition_review_check_limit)


def requirement_schema(envelope):
    text={'type':'string','minLength':1,'maxLength':800}
    strings={'type':'array','maxItems':20,'items':{'type':'string','minLength':1,'maxLength':300}}
    fields={k:text for k in ('capability','description','freshness','alternative')}
    fields.update({k:dict(strings,minItems=1) for k in ('entities','information','source_conditions','acceptance','specification_refs')})
    fields.update({k:strings for k in ('relationships','dependencies')})
    fields.update(id={'type':'string','pattern':'^[A-Za-z][A-Za-z0-9_-]{0,39}$'},
                  coverage={'enum':['deep','not_evaluated']},criticality={'enum':['critical','normal']})
    schema={'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}
    # Per-id revision invariants are checked by the host against full checkpoint
    # definitions. Repeating each one in the provider schema consumes context
    # without replacing that authoritative check.
    scope=envelope['state'].get('validation_scope')
    state=envelope['state']
    reviewing=state.get('condition_review_required') and state.get('phase')=='requirement_review'
    current=state.get('review_clause') if reviewing else state.get('current_clause')
    if (reviewing or state.get('clause_drafting') and state.get('phase')=='requirements') and current and scope:
        fields['specification_refs']={'type':'array','minItems':1,'maxItems':1,'items':{'const':current['id']}}
        fields['coverage']={'const':'deep' if current['id'] in scope['deep_clause_ids'] else 'not_evaluated'}
    elif scope:
        schema.setdefault('allOf',[]).append({'if':{'properties':{'coverage':{'const':'deep'}}},
            'then':{'properties':{'specification_refs':{'items':{'enum':scope['deep_clause_ids']}}}}})
    return schema


def action_format(envelope):
    string={'type':'string'}
    strings={'type':'array','items':string}
    if envelope['role']=='planning_owner':
        parameter_sets={'owner_response':{'actor':string,'scope':string,'document_ids':strings,
            'decision':{'type':'string','enum':['approve','unknown','deny']},'explanation':string}}
        owner=parameter_sets['owner_response']
        documents=envelope.get('documents',{})
        if documents.get('actor',{}).get('id'):
            owner['actor']={'const':documents['actor']['id']}
        if envelope['state'].get('requested_scope'):
            owner['scope']={'const':envelope['state']['requested_scope']}
        owner['document_ids']={'type':'array','minItems':1,'items':{'type':'string',
            'enum':[d['id'] for d in documents.get('facts',[])]}}
        if envelope['state'].get('requested_scope')=='clarify_documented_rules':
            owner['decision']={'enum':['clarified','unknown','deny']}
            owner['document_ids']['minItems']=0
        refs=[]
    else:
        limit=MAX_REQUIREMENTS
        state=envelope['state']
        if state.get('clause_drafting') and state.get('phase')=='requirements':
            limit=state.get('current_clause_requirement_limit',MAX_REQUIREMENTS)
        types={'requirements':{'type':'array','minItems':1,'maxItems':limit,'items':requirement_schema(envelope)},
               'where':{'type':'object'},'bindings':{'type':'object','additionalProperties':strings}}
        analysis_fields={'clause_id':string,**{k:{'type':'array','maxItems':20,'items':{'type':'string','minLength':1,'maxLength':300}} for k in ('decisions_or_actions','necessary_inputs','draft_gaps','unsupported_assumptions')}}
        for k in ('decisions_or_actions','necessary_inputs'):analysis_fields[k]['minItems']=1
        types['analyses']={'type':'array','items':{'type':'object','properties':analysis_fields,'required':list(analysis_fields),'additionalProperties':False}}
        clause_ids=[c['id'] for c in envelope.get('specification',{}).get('clauses',[])]
        if clause_ids:
            # Coverage derives from the public specification, never the subset
            # selected for deep data testing or an evaluator's expected inputs.
            analysis_fields['clause_id']={'type':'string','enum':clause_ids}
            types['analyses'].update(minItems=len(clause_ids),maxItems=len(clause_ids),
                description='Exactly one analysis for EVERY specification clause, including clauses outside deep validation. No duplicates.')
        for name,fields in {'resolutions':('analysis_id','requirement_id','quote'),
                            'exclusions':('analysis_id','specification_quote','reason')}.items():
            types[name]={'type':'array','items':{'type':'object','properties':{k:{'type':'string','minLength':1,'maxLength':800} for k in fields},
                'required':list(fields),'additionalProperties':False}}
        if state.get('analysis_reference_mode') in {'field_pointer_v1','field_pointer_v2'}:
            from ada.domain.requirement_trace import FIELDS
            target={'type':'object','properties':{'requirement_id':{'type':'string','minLength':1,'maxLength':40},
                'field':{'type':'string','enum':list(FIELDS)},'index':{'type':['integer','null'],'minimum':0,'maximum':19}},
                'required':['requirement_id','field','index'],'additionalProperties':False}
            types['resolutions']={'type':'array','items':{'type':'object','properties':{
                'analysis_id':string,'targets':{'type':'array','minItems':1,'maxItems':8,'items':target}},
                'required':['analysis_id','targets'],'additionalProperties':False}}
            types['exclusions']={'type':'array','items':{'type':'object','properties':{
                'analysis_id':string,'reason':{'type':'string','minLength':1,'maxLength':800}},
                'required':['analysis_id','reason'],'additionalProperties':False}}
        note_fields={'requirement_id':{'type':'string','minLength':1,'maxLength':40},
            'challenge':{'type':'string','minLength':1,'maxLength':800},
            'disposition':{'enum':['retained','revised','added']},
            'rationale':{'type':'string','minLength':1,'maxLength':800},
            'evidence_ids':{'type':'array','maxItems':20,'items':string}}
        if state.get('condition_review_mode','legacy') in COUNTEREXAMPLE_REVIEW_MODES:
            note_fields={**{k:{'type':'string','minLength':1,'maxLength':condition_review_check_limit(state['condition_review_mode'])} for k in COUNTEREXAMPLE_CHECKS},
                         **{k:v for k,v in note_fields.items() if k!='challenge'}}
        if state.get('condition_review_mode','legacy') in HOST_DISPOSITION_REVIEW_MODES:
            note_fields.pop('disposition')
        types['condition_reviews']={'type':'array','minItems':1,'maxItems':MAX_REQUIREMENTS,
            'items':{'type':'object','properties':note_fields,'required':list(note_fields),'additionalProperties':False}}
        types.update({k:strings for k in ('keys','target_keys','questions','data_sources','unresolved')})
        types['offset']={'type':'integer','minimum':0,'maximum':16000}
        types['references']={'type':'array','maxItems':20,'items':string}
        phase=envelope['state'].get('phase')
        if phase=='requirements': names=['draft_requirements']
        elif phase=='requirement_analysis': names=['analyze_requirements']
        elif phase=='requirement_review': names=['review_requirements']
        elif phase=='discovery': names=['discover_sources']
        else:
            names=[n for n in TOOLS if n not in {'draft_requirements','analyze_requirements','review_requirements','discover_sources'}]
            if not envelope['state'].get('plan_id'):
                names=[n for n in names if n not in {'prepare_view','accept_requirements'}]
            if envelope['state'].get('requirements_review_required',True):
                names.remove('align_plan')
                if not any(e.get('tool')=='inspect_source' for e in envelope['state'].get('known_evidence',[])):
                    names.remove('refine_requirements')
            else: names.remove('refine_requirements')
            if phase in {'validating','reporting'}:
                names=[n for n in names if n not in {'align_plan','prepare_view'}]
        from ada.adapters.knowledge import KNOWLEDGE_TOOLS,KNOWLEDGE_PHASES
        names=[n for n in names if n not in KNOWLEDGE_TOOLS]
        if state.get('knowledge') and phase in KNOWLEDGE_PHASES and state.get('knowledge_calls_remaining',0)>0:
            names.extend(sorted(KNOWLEDGE_TOOLS-{'read_knowledge_document'}))
        if not state.get('recovery_review') or phase not in {'investigation','resolution'} or state.get('plan_id'):
            names=[n for n in names if n!='clarify_rules']
        if state.get('reference_preparation'):
            names=['read_knowledge_document']
            if state.get('reference_searches_remaining',0)>0: names.insert(0,'search_knowledge')
        parameter_sets={name:{key:types.get(key,string) for key in tool_contract(name,envelope['state'].get('requirement_traceability_required',False),envelope['state'].get('clause_drafting',False),envelope['state'].get('analysis_reference_mode','quote'),envelope['state'].get('condition_review_required',False),envelope['state'].get('condition_review_mode','legacy'))} for name in names}
        refs=[e['id'] for e in envelope['state'].get('known_evidence',[])]
    schema={'type':'object','properties':{
        'tool':{'type':'string','enum':list(parameter_sets)},
        'parameters':{'type':'object'},
        'reason':{'type':'string','minLength':1,'maxLength':600},
        'evidence_ids':{'type':'array','items':{'type':'string','enum':refs} if refs else string,
                        'minItems':1 if refs else 0}},
        'required':['tool','parameters','reason','evidence_ids'],'additionalProperties':False,
        'allOf':[{'if':{'properties':{'tool':{'const':name}}},
                  'then':{'properties':{'parameters':{'type':'object','properties':properties,
                           'required':list(properties),'additionalProperties':False}}}}
                 for name,properties in parameter_sets.items()]}
    if len(parameter_sets)==1:
        # A single available action needs no conditional indirection. Keep its
        # complete nested contract directly under parameters.
        schema['properties']['parameters']=schema.pop('allOf')[0]['then']['properties']['parameters']
    schema['properties']={k:schema['properties'][k] for k in ('reason','evidence_ids','tool','parameters')}
    schema['required']=['reason','evidence_ids','tool','parameters']
    if not refs: schema['properties']['evidence_ids']['maxItems']=0
    return {'type':'json_schema','json_schema':{'name':'ada_action','strict':True,'schema':schema}}


# Conservative native-schema subset documented by the configured Qwen service.
# https://help.aliyun.com/en/model-studio/qwen-structured-output
# Host validation remains responsible for invariants such as reference uniqueness.
def validate_native_schema(schema):
    supported={'type','enum','const','$defs','$ref','anyOf','oneOf','allOf','not',
        'if','then','else','title','description','default','examples','$schema','$id','$comment',
        'deprecated','readOnly','writeOnly','minLength','maxLength','pattern','format',
        'contentMediaType','contentEncoding','minimum','maximum','exclusiveMinimum','exclusiveMaximum',
        'items','prefixItems','minItems','maxItems','unevaluatedItems','properties','required',
        'additionalProperties','minProperties','maxProperties','dependentRequired','dependentSchemas','unevaluatedProperties'}
    if isinstance(schema,bool): return
    if not isinstance(schema,dict) or set(schema)-supported:
        from ada.adapters.cloud import ModelCallError
        raise ModelCallError('unsupported_native_schema')
    for key,value in schema.items():
        if key in {'properties','$defs','dependentSchemas'}:
            for child in value.values(): validate_native_schema(child)
        elif key in {'anyOf','oneOf','allOf','prefixItems'}:
            for child in value: validate_native_schema(child)
        elif key in {'not','if','then','else','items','additionalProperties','unevaluatedItems','unevaluatedProperties'}:
            validate_native_schema(value)
