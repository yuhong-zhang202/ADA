"""Bounded original-ledger diagnostic, with separate read-only and paid entry points."""
import argparse
import json
from contextlib import ExitStack, closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from ada import cli_gate_a_priority as entry
from ada.adapters import plan_link_patch
from ada.adapters.catalog import canonical,digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractRepairError, RepairPlan, build_repair_payload
from ada.adapters.readiness_model import StageAccountedModel
from ada.adapters.thin_contract import interpret
from ada.state import short_trial_budget as budget, short_trial_review as review
from ada.state import priority_delivery_runtime as runtime, priority_delivery_budget as policy
from ada.state.contract_repair_session import SESSION_KEY, _check_session
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from scripts import short_link_diagnostic as trial


def check_materials(source, knowledge):
    source.check_unchanged()
    knowledge.check_current()
    if (digest(source.case)!=budget.CASE or source.version!=budget.SOURCE
            or sha256((review.DIRECTORY/'knowledge/corpus.json').read_bytes()).hexdigest()!=budget.CORPUS
            or sha256((review.DIRECTORY/'paid-knowledge-grants.json').read_bytes()).hexdigest()!=budget.GRANTS):
        raise ValueError('diagnostic_normal_material_changed')


class Admission:
    def __init__(self, ledger, store, source, knowledge, attestation):
        self.ledger,self.store,self.source,self.knowledge = ledger,store,source,knowledge
        self.review = attestation

    def check(self):
        if review.verify()!=self.review:
            raise PermissionError('diagnostic_review_changed')
        check_materials(self.source,self.knowledge)
        if self.ledger.plan.get('version')==budget.VERSION:
            record=self.ledger.plan['short_trial']
            if record['run']!=self.store.run_id or record['review']!=self.review:
                raise PermissionError('diagnostic_reviewed_run_changed')

    def initial(self):
        return trial.initial(self.source,self.knowledge,self.ledger.plan,self.review['reviewed_commit'])

    def wire(self, suffix, env, state):
        rid=self.store.run_id+':'+suffix
        adapter=trial.adapter(self.knowledge,state,budget.CAPS[suffix],None)
        adapter.bind_thin_request(rid)
        payload=adapter.project(env)
        return payload,adapter._thin_bindings[rid],adapter

    def prior_draft(self, suffix, env, state):
        rid=self.store.run_id+':'+suffix
        row=self.ledger.request(rid)
        if not row or row['status']!='SETTLED':
            raise ValueError('diagnostic_draft_not_settled')
        payload,binding,adapter=self.wire(suffix,env,state)
        if row['projection']!=digest(payload):
            raise ValueError('diagnostic_previous_draft_projection_changed')
        if row['error']:
            raise trial.RejectedCandidate(row['error'])
        try:
            return interpret(row['response'],binding,env,request_id=rid,audit_policy=adapter.audit_policy,
                             mapping_policy=adapter.mapping_policy,reference_policy=adapter.reference_policy)
        except ValueError as exc:
            raise trial.RejectedCandidate(str(exc)) from exc

    def projection(self, suffix):
        state=self.initial()
        if suffix.startswith('ada:0'):
            parent_id=self.store.run_id+':ada:0'
            env=trial.context(self.source,state)
            parent,_,_=self.wire('ada:0',env,state)
            if suffix=='ada:0':
                return digest(parent)
            journal=self.store.load(); session=journal[SESSION_KEY]
            _check_session(self.store,journal,{k:v for k,v in session.items()
                                            if k not in {'claim_event_id','rejection_event_id'}})
            row=self.ledger.request(parent_id)
            plan=RepairPlan(**session['plan'])
            if (not row or row['status']!='SETTLED' or row['projection']!=digest(parent)
                    or session['parent_row_sha256']!=digest(row) or plan.parent_request_id!=parent_id
                    or plan.version!=plan_link_patch.VERSION or plan.snapshot_sha256!=digest(env)
                    or plan.parent_raw_sha256!=sha256(row['response'].encode()).hexdigest()):
                raise ValueError('diagnostic_parent_claim_changed')
            return digest(build_repair_payload(parent,plan))
        class Captured(Exception):
            pass
        def get(index,env):
            current='ada:'+str(index)
            if current==suffix:
                raise Captured(digest(self.wire(current,env,state)[0]))
            return self.prior_draft(current,env,state)
        try:
            trial.draft_probes(state,self.source,get)
        except Captured as caught:
            return str(caught)
        raise ValueError('diagnostic_unknown_draft_slot')


def execute(ledger, auth, transport):
    state=auth.initial()
    model=trial.adapter(auth.knowledge,state,budget.CAPS['ada:0'],transport)
    correction=replace(model.config,max_input_tokens=budget.CAPS['ada:0:contract:1'])
    accounted=StageAccountedModel(model,ledger,auth.store.run_id,auth.check,
                                   allow_contract_repair_send=True,contract_repair_config=correction)
    accounted.bind_repair_store(auth.store)
    prefix=auth.store.run_id+':'
    try:
        raw,usage=trial.planning_probe(accounted,auth.store,auth.source,state)
        plan=dict(accepted=True,request=usage.get('request_id',prefix+'ada:0'),action=json.loads(raw))
    except (ContractRepairError,ModelCallError) as exc:
        parent=ledger.request(prefix+'ada:0')
        if not parent or parent['status']!='SETTLED':
            raise
        # A funding, source or authority failure is never attributed to the model.
        policy.check_unknowns(runtime.unknowns(ledger))
        report=[e for e in auth.store.events() if e['kind']=='contract_diagnostics']
        child=ledger.request(prefix+'ada:0:contract:1')
        if not ((child and child['status']=='SETTLED') or (report and isinstance(exc,ContractRepairError)) or parent['error']
                or (report and isinstance(exc,ModelCallError) and exc.category=='contract_repair_tool_not_supported')):
            raise
        # Replaying a rejected child returns a generic no-resend sentinel. The
        # first terminal event holds the diagnosis for that exact frozen plan.
        session = auth.store.load().get(SESSION_KEY, {})
        stops = [e['payload']['code'] for e in auth.store.events()
                 if e['kind']=='contract_repair_stopped' and e['payload'].get('terminal') is True
                 and e['payload'].get('plan_sha256')==session.get('plan',{}).get('plan_sha256')
                 and e['payload'].get('parent_request_id')==prefix+'ada:0'
                 and e['payload'].get('repair_request_id')==prefix+'ada:0:contract:1']
        plan=dict(accepted=False,error=stops[0] if stops else str(exc),
                  diagnostics=[e['payload']['report'] for e in report])

    def propose(index,env):
        suffix='ada:'+str(index);rid=prefix+suffix
        model.config=replace(model.config,max_input_tokens=budget.CAPS[suffix])
        try:
            return accounted.propose(env,rid,'requirements')
        except ModelCallError:
            # Independently reconstruct a settled response. Errors in the ledger,
            # authority or source are propagated, as are successful reconstructions.
            auth.prior_draft(suffix,env,state)
            raise
    drafts=trial.draft_probes(state,auth.source,propose)
    requests=[row for suffix in budget.CAPS if (row:=ledger.request(prefix+suffix)) is not None]
    return dict(run=auth.store.run_id,case_sha256=budget.CASE,model=model.config.model_id,planning=plan,
                drafts=drafts,requests=requests,formal_acceptance=False)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    # No credential or writable connection is needed for the complete preflight.
    attestation=review.verify()
    source,knowledge=trial.materials(review.DIRECTORY)
    check_materials(source,knowledge)
    stage=runtime.SELECTION_LEDGER_PATH.parent
    with closing(entry.ReadOnlyLedger(stage)) as ro:
        current=ro.plan
        if current['version']==budget.VERSION:
            budget.verify_history(ro)
            if current['short_trial']['review']!=attestation:
                raise ValueError('diagnostic_reviewed_run_changed')
        else:
            budget.budget(current,runtime.snapshot(ro),'0'*32,attestation)
    if not args.execute:
        print('READY',attestation['reviewed_commit'],budget.CASE)
        return
    runtime.require_selection_credential(entry.configuration(policy.QUALIFICATION).credential_ref)
    with ExitStack() as stack:
        ledger=stack.enter_context(closing(StageLedger(stage,current)))
        resume=current['short_trial']['run'] if current['version']==budget.VERSION else None
        store=stack.enter_context(closing(ReadinessStore(runtime.SELECTION_RUNS_DIRECTORY,resume)))
        auth=Admission(ledger,store,source,knowledge,attestation)
        ledger._short_trial=auth
        if not resume:
            ledger.amend_plan(budget.budget(current,runtime.snapshot(ledger),store.run_id,attestation),attestation)
        budget.verify_history(ledger)
        state=auth.initial()
        recorded=store.load()
        if recorded is None:
            store.save(state)
        elif recorded['manifest']!=state['manifest']:
            raise ValueError('diagnostic_checkpoint_changed')
        ledger.register_run(store.run_id,state['manifest'],store=store)
        result=execute(ledger,auth,entry.HTTPSJSONTransport())
        budget.verify_history(ledger)
        dest=review.DIRECTORY/'actual-private.json'
        data=canonical(result)
        if dest.exists():
            if dest.read_bytes()!=data:
                raise ValueError('diagnostic_final_artifact_changed')
        else:
            with dest.open('xb') as f:
                f.write(data)
        print('COMPLETED',store.run_id,len(result['requests']),[r['accepted'] for r in result['drafts']])


if __name__=='__main__':
    from scripts.run_short_link_diagnostic import main as launch
    launch()
