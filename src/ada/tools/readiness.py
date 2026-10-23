"""Five tool families, scoped owner observations, and approved Docker preparation."""
import base64
import json
import re
from pathlib import Path
from ada.adapters.catalog import canonical,digest
from ada.domain.contracts import Action
from ada.tools.validation.readiness import identity_index,KEYS,accept,accept_plan


def encoded(value):
    return base64.b64encode(canonical(value)).decode('ascii')


TRANSFORM = r'''set -eu
awk -F '\t' 'BEGIN {OFS="\t"} $1=="M" {m[$2]=$3; print $2,$3 > "/output/mapping.tsv"} $1=="D" {split($3,a,"/"); if ($2 in m) {print a[1],a[2],$4,m[$2],"MATCHED"} else {print a[1],a[2],$4,"bnVsbA==","UNMATCHED"}}' /input/approved.json > /output/view.tsv
test "$(id -u)" = 65534
test ! -e /var/run/docker.sock
test -z "${DASHSCOPE_API_KEY:-}"
test -z "${OPENAI_API_KEY:-}"
if touch /input/should_not_write 2>/dev/null; then exit 71; fi
awk 'NR>2 {gsub(/:/,"",$1); if ($1!="lo") exit 1}' /proc/net/dev
printf 'NONROOT_NO_KEYS_NO_SOCKET_READONLY_NETWORK_NONE\n' > /output/boundary.txt
'''


class ReadinessTools:
    def __init__(self,source,runner,owner_model=None,*,knowledge=None):
        self.source,self.runner,self.owner_model=source,runner,owner_model
        self.knowledge=knowledge

    def plan(self,parameters,requirements,evidence):
        source=self.source; source.check_unchanged()
        deep={r['id'] for r in requirements if r['coverage']=='deep'}
        bindings=parameters['bindings']; checks={c['id'] for c in source.conditions['checks']}
        if set(bindings)!=deep or any(not isinstance(v,list) or not v or not set(v)<=checks for v in bindings.values()):
            raise ValueError('incomplete_requirement_bindings')
        if set(x for values in bindings.values() for x in values)!=checks:
            raise ValueError('scoped_acceptance_coverage_missing')
        expected={c['source'] for c in source.conditions['checks'] if c['kind']=='identity'}
        authorities={c['authority_source'] for c in source.conditions['checks'] if c['kind']=='identity'}
        if set(parameters['data_sources'])!=expected or authorities!={parameters['mapping_source']}:
            raise ValueError('plan_sources_outside_conditions')
        inspected={e['observation'].get('source') for e in evidence if e['tool']=='inspect_source'}
        if not expected|authorities<=inspected:
            raise ValueError('investigation_not_completed')
        if parameters['unresolved']:
            raise ValueError('unresolved_semantics_return_to_investigation')
        authority=source.read(parameters['mapping_source'])
        idx=identity_index(authority['rows'],authority['owner'],source.manifest['as_of'])
        for name in expected:
            for row in source.read(name)['rows']:
                if len(idx.get(tuple(row[k] for k in KEYS),set()))!=1:
                    raise ValueError('reliable_identity_basis_missing_or_ambiguous')
        plan={'transformation':'identity_view_v1','mapping_source':parameters['mapping_source'],
              'data_sources':sorted(expected),'bindings':bindings,'source_version':source.version,
              'requirement_versions':{r['id']:r['version'] for r in requirements},
              'conditions_version':digest(source.conditions),'rules_version':digest(source.rules),
              # Imported candidates explain lineage, not current data facts.
              'evidence_ids':[e['id'] for e in evidence if e['tool']!='candidate_import']}
        return dict(plan,id=digest(plan))

    def align(self,parameters,plan,request_id,offline=False):
        rules=self.source.rules
        actor=rules['actor']; scope='approve_sandbox_identity_view'
        docs=rules['facts']; ids={r['id'] for r in docs}
        context={'role':'planning_owner','specification':{},'observations':[],
                 'state':{'questions':parameters['questions'],'plan':{'id':plan['id'],
                     'transformation':plan['transformation'],'source_version':plan['source_version']},
                     'requested_scope':scope}, 'documents':{'facts':docs,'actor':actor,'version':rules['version']}}
        if offline:
            proposal=Action('owner_response',{'actor':actor['id'],'scope':scope,
                'document_ids':sorted(ids),'decision':'approve','explanation':'Deterministic documented-rule test double.'},'Documented scoped approval',[])
            usage={'offline':True}
        else:
            if self.owner_model is None: raise ValueError('owner_model_unavailable')
            raw,usage=self.owner_model.propose(context,request_id,'alignment')
            proposal=Action.parse(json.loads(raw))
        p=proposal.parameters
        if (proposal.tool!='owner_response' or set(p)!={'actor','scope','document_ids','decision','explanation'} or
            p['actor']!=actor['id'] or p['scope']!=scope or scope not in actor['scope'] or
            not isinstance(p['document_ids'],list) or not p['document_ids'] or not set(p['document_ids'])<=ids or
            p['decision'] not in {'approve','unknown','deny'} or not isinstance(p['explanation'],str)):
            raise ValueError('owner_authority_contract')
        observation={'actor':actor['id'],'scope':scope,'document_ids':p['document_ids'],
                     'decision':p['decision'],'explanation':p['explanation'],'usage':usage,
                     'natural_language_is_not_authority':True}
        approval=None
        if p['decision']=='approve':
            approval={'plan_id':plan['id'],'actor':actor['id'],'actor_version':actor['version'],
                      'scope':scope,'source_version':self.source.version,
                      'rules_version':digest(rules),'requirement_versions':plan['requirement_versions']}
        return observation,approval

    def prepare(self,plan,approval,directory):
        source=self.source; source.check_unchanged()
        if (not approval or approval['plan_id']!=plan['id'] or approval['source_version']!=source.version or
            approval['rules_version']!=digest(source.rules) or approval['actor_version']!=source.rules['actor']['version'] or
            approval['requirement_versions']!=plan['requirement_versions'] or
            approval['scope'] not in source.rules['actor']['scope']):
            raise ValueError('approval_changed_or_missing')
        authority=source.read(plan['mapping_source'])
        index=identity_index(authority['rows'],authority['owner'],source.manifest['as_of'])
        lines=['ADA_TABULAR_V1']
        for key,values in sorted(index.items()):
            if len(values)!=1: raise ValueError('ambiguous_identity')
            lines.append('\t'.join(['M',encoded(key),encoded(next(iter(values))),'-']))
        for name in plan['data_sources']:
            for row in source.read(name)['rows']:
                key=tuple(row[k] for k in KEYS)
                if len(index.get(key,set()))!=1: raise ValueError('identity_without_evidence')
                if not re.fullmatch(r'[A-Za-z0-9_-]+',row['id']): raise ValueError('invalid_record_id')
                lines.append('\t'.join(['D',encoded(key),name+'/'+row['id'],encoded(row)]))
        path=Path(directory)/('approved-'+plan['id']+'.tsv')
        payload=('\n'.join(lines)+'\n').encode()
        if path.exists():
            if path.read_bytes()!=payload: raise ValueError('prepared_input_changed')
        else:
            with path.open('xb') as f: f.write(payload)
            path.chmod(0o400)
        if self.runner is None: raise ValueError('docker_runner_required')
        result=self.runner.run_tabular(path,TRANSFORM)
        source.check_unchanged()
        if result.exit_code or result.timed_out:
            raise ValueError('sandbox_execution_failed:'+result.attempt_id)
        view=result.output_dir/'view.tsv'
        if not view.is_file(): raise ValueError('sandbox_output_missing')
        return {'attempt_id':result.attempt_id,'view_path':str(view),
                'mapping_path':str(result.output_dir/'mapping.tsv'),
                'boundary':(result.output_dir/'boundary.txt').read_text().strip(),
                'source_version':source.version}

    def accept(self,view_path=None,*,acceptance_plan=None,requirements=None,execution_plan=None):
        if acceptance_plan is not None:
            if requirements is None or execution_plan is None:
                raise ValueError('acceptance_plan_context_required')
            return accept_plan(self.source,view_path,acceptance_plan=acceptance_plan,
                               requirements=requirements,execution_plan=execution_plan)
        return accept(self.source,view_path)
