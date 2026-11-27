"""Replay settled draft responses without transport, filling in no missing business text."""
import json
import copy
import socket
from contextlib import closing
from unittest.mock import patch
from hashlib import sha256

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical, digest
from ada.adapters import relation_representation as wire
from ada.adapters.thin_contract import interpret
from ada.agent.readiness import validate_correction_candidate
from ada.domain.mapping_representation import GROUPED, normalize
from ada.state import priority_delivery_runtime as runtime, short_trial_review as review, short_trial_budget as budget
from scripts import short_link_diagnostic as trial

decode=json.JSONDecoder().raw_decode

def spaces(s,i):
    while i<len(s) and s[i].isspace():i+=1
    return i

def field(s,i):
    name,j=decode(s,spaces(s,i))
    if not isinstance(name,str):raise ValueError('object key')
    j=spaces(s,j)
    if s[j:j+1]!=':':raise ValueError('colon')
    return name,spaces(s,j+1)

def inspect(raw):
    out=dict(complete_requirements=[],complete_mapping_groups=None,mapping_targets=None,
             mapping_bytes=None,array_began=False,has_unfinished_row=False)
    i=spaces(raw,0)
    if raw[i:i+1]!='{':return out
    i+=1
    try:
        while True:
            key,at=field(raw,i)
            if key=='parameters':break
            _,j=decode(raw,at);i=spaces(raw,j)
            if raw[i:i+1]!=',':return out
            i+=1
        if raw[at:at+1]!='{':return out
        i=at+1
        while True:
            key,at=field(raw,i)
            if key=='new_requirements':
                if raw[at:at+1]!='[':return out
                out['array_began']=True
                j=spaces(raw,at+1)
                while raw[j:j+1] not in (']',''):
                    try:obj,end=decode(raw,j)
                    except ValueError:
                        out['has_unfinished_row']=True
                        out['unfinished_row_utf8_bytes']=len(raw[j:].encode())
                        break
                    if not isinstance(obj,dict):break
                    out['complete_requirements'].append(obj)
                    j=spaces(raw,end)
                    if raw[j:j+1]!=',':break
                    j=spaces(raw,j+1)
                return out
            obj,j=decode(raw,at)
            if key=='mappings' and isinstance(obj,list):
                out['complete_mapping_groups']=len(obj)
                out['mapping_targets']=sum(len(group.get('targets',[])) for group in obj if isinstance(group,dict))
                out['mapping_bytes']=len(raw[at:j].encode())
                out['original_mapping_rows']=obj
                out['unique_item_ids']=len({g.get('item_id') for g in obj if isinstance(g,dict)})
                out['largest_target_list']=max((len(g.get('targets',[])) for g in obj if isinstance(g,dict)),default=0)
            i=spaces(raw,j)
            if raw[i:i+1]!=',':return out
            i+=1
    except (ValueError,IndexError):
        pass
    return out


def replay():
    run='20306051cfcf4035904f77de5276b672'
    if not (review.DIRECTORY/'knowledge/corpus.json').is_file() or not (review.DIRECTORY/'paid-knowledge-grants.json').is_file():
        raise ValueError('original_normal_inputs_required')
    source,knowledge=trial.materials(review.DIRECTORY)
    with closing(entry.ReadOnlyLedger(runtime.SELECTION_LEDGER_PATH.parent)) as ledger:
        manifest=json.loads(ledger.db.execute('SELECT manifest FROM runs WHERE id=?',(run,)).fetchone()[0])
        first,second=(ledger.request(run+':ada:'+str(i)) for i in (1,2))
    state=trial.initial(source,knowledge,manifest['plan'],manifest['code'])
    assert state['manifest']==manifest and source.version==budget.SOURCE
    trial.apply(state,trial.neutral_plan(source.specification),source)
    trial.apply(state,trial.neutral_previous(trial.context(source,state)),source)
    env=trial.context(source,state);rid=second['id']
    model=trial.adapter(knowledge,state,budget.CAPS['ada:2'],None)
    model.bind_thin_request(rid)
    assert digest(model.project(env))==second['projection']
    binding=model._thin_bindings[rid]
    def adjudicate(value):
        try:
            host,_=interpret(canonical(value).decode(),binding,env,request_id=rid,audit_policy=model.audit_policy,
                        mapping_policy=model.mapping_policy,reference_policy=model.reference_policy)
            errors=validate_correction_candidate(json.loads(host),state,source.specification,source=source)
        except ValueError as exc:
            return str(exc)
        return 'DRAFT_HOST_CHECKS_PASSED' if errors==[] else getattr(errors,'feedback_json',str(errors))

    summary={}
    for label,row in [('S1',first),('S2',second)]:
        info=inspect(row['response'])
        records=info.pop('complete_requirements'); raw_mappings=info.pop('original_mapping_rows')
        try:
            normalize({'tool':'draft_related_requirements','parameters':{'mappings':wire.rename_fields(raw_mappings,wire.REVERSE)}}, GROUPED)
        except ValueError as exc:
            info['complete_mapping_block_check']=str(exc)
        else:
            raise AssertionError('observed oversized mapping unexpectedly accepted')
        try:
            json.loads(row['response'])
        except ValueError:
            info['whole_json_complete']=False
        else:
            info['whole_json_complete']=True
        summary[label]=dict(info,complete_business_rows_observable=len(records),ledger_error=row['error'],
                            response_utf8_bytes=len(row['response'].encode()),response_sha256=sha256(row['response'].encode()).hexdigest())
    raw=json.loads(second['response'])
    original=adjudicate(raw)
    assert original=='mapping_group_target_limit'
    alternatives={}
    for variant,mappings in [('first_original_group_only',raw['parameters']['mappings'][:1]),('defer_all_mappings',[])]:
        probe=copy.deepcopy(raw);probe['parameters']['mappings']=mappings
        assert probe['parameters']['new_requirements']==raw['parameters']['new_requirements'] and probe['reason']==raw['reason']
        alternatives[variant]=adjudicate(probe)
    assert not summary['S1']['whole_json_complete'] and summary['S1']['has_unfinished_row']
    assert summary['S2']['whole_json_complete'] and set(alternatives.values())=={'DRAFT_HOST_CHECKS_PASSED'}
    actual_ids={r['id'] for r in state['requirements']} | set(
        trial.incremental_drafts.slots(env['state'])[:len(raw['parameters']['new_requirements'])])
    mapped_ids={t['requirement'] for m in raw['parameters']['mappings'] for t in m['targets']}
    return dict(classification='offline_replay_of_observed_provider_text',run=run,observations=summary,
                draft_two_original_check=original,unchanged_draft_two_content_sha256=digest(raw['parameters']['new_requirements']),
                draft_two_mapping_only_variants=alternatives,unsubmitted_requirement_ids_in_original_mappings=sorted(mapped_ids-actual_ids),
                provider_calls=0,formal_acceptance=False)


def blocked(*args,**kwargs):
    raise AssertionError('response_replay_is_offline')


if __name__=='__main__':
    with patch.object(socket.socket,'connect',blocked),patch.object(entry.HTTPSJSONTransport,'post',blocked):
        print(json.dumps(replay(),ensure_ascii=False,indent=2))
