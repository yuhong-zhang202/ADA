"""Run the real interfaces offline on a new case, using explicitly artificial provider replies."""
import copy
import json
import os
import socket
import tempfile
from contextlib import ExitStack, closing
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from ada.adapters import relation_representation as wire
from ada.adapters.catalog import canonical, digest
from ada.adapters.cloud import ModelCallError
from ada.adapters.contract_repair import ContractRepairError
from ada.adapters.readiness_model import StageAccountedModel
from ada.cli_gate_a import PLAN_V22
from ada.state.short_trial_budget import CAPS
from ada.state.readiness_store import ReadinessStore
from ada.state.stage import StageLedger
from scripts import short_link_diagnostic as trial


def blocked(*args, **kwargs):
    raise AssertionError('offline_trial_cannot_open_a_connection')


class SoftwareReplies:
    """The fixtures contain no expected business requirements or scorer material."""
    def __init__(self, source, omit_link=False, reject_first_draft=False):
        self.source = source
        self.omit_link = omit_link
        self.reject_first_draft = reject_first_draft
        self.calls = []
        self.links = {}
        self.envelopes = {}

    def post(self, config, payload):
        rid = self.model._thin_request_id
        is_patch = rid.endswith(':contract:1')
        env = self.envelopes[rid.removesuffix(':contract:1')]
        self.calls.append({'slot':rid.split(':',1)[1], 'request_bytes':len(canonical(payload))})
        if is_patch:
            value = {'links':copy.deepcopy(self.links)}
            if self.omit_link:
                del value['links'][next(iter(value['links']))]
        else:
            is_plan = env['state']['phase']=='relation_plan'
            action = trial.neutral_plan(self.source.specification) if is_plan else trial.neutral_previous(env)
            if is_plan:
                rules = {f['id'] for f in self.source.rules['facts']}
                for row in action.parameters['source_obligations']:
                    if row['source_id'] in rules:
                        row.update(applicability='applies', required_facts=['软件测试占位'])
            binding = json.loads(self.model._thin_bindings[rid].fields_json)
            value = vars(action)
            for key in binding['action']:
                value.pop(key)
            for key in binding['parameters']:
                value['parameters'].pop(key)
            value = wire.output_to_wire(value, env)
            if is_plan:
                for op in value['parameters']['plan']['operations']:
                    for rule in rules:
                        if op['basis']['sources'].pop(rule, None):
                            self.links.setdefault(rule, []).append(op['id'])
            elif self.reject_first_draft and rid.endswith(':ada:1'):
                value['parameters']['new_requirements'][0]['id'] = 'injected'
        return {'model':config.model_id, 'usage':{'prompt_tokens':100, 'completion_tokens':50},
                'choices':[{'finish_reason':'stop', 'message':{'content':canonical(value).decode()}}]}


def one(directory, source, knowledge, *, omit_link, reject_first_draft):
    directory.mkdir()
    plan = copy.deepcopy(PLAN_V22)
    plan['max_proposals_per_run'] = 6
    state = trial.initial(source, knowledge, plan, {})
    fake = SoftwareReplies(source, omit_link, reject_first_draft)
    adapter = trial.adapter(knowledge, state, CAPS['ada:0'], fake)
    # Synthetic credential identity, transport, usage and database. No provider credentials loaded.
    adapter.config = replace(adapter.config, credential_ref='env:ADA_LINK_SOFTWARE_FIXTURE')
    fake.model = adapter
    with closing(StageLedger(directory/'stage', plan)) as ledger, closing(ReadinessStore(directory/'runs')) as store:
        store.save(state)
        ledger.register_run(store.run_id, dict(state['manifest'], model_config=asdict(adapter.config)))
        model = StageAccountedModel(adapter, ledger, store.run_id, lambda: None, allow_contract_repair_send=True,
                                    contract_repair_config=replace(adapter.config,max_input_tokens=CAPS['ada:0:contract:1']))
        model.bind_repair_store(store)
        parent = store.run_id+':ada:0'
        fake.envelopes[parent] = trial.context(source, state)
        try:
            _raw, _usage = trial.planning_probe(model, store, source, state)
            planning = 'accepted'
        except ContractRepairError as exc:
            planning = str(exc)
        assert planning == ('plan_link_patch_rule_set_changed' if omit_link else 'accepted')

        def propose(index, env):
            rid = store.run_id+':ada:'+str(index)
            fake.envelopes[rid] = env
            adapter.config = replace(adapter.config, max_input_tokens=CAPS['ada:'+str(index)])
            try:
                return model.propose(env, rid, 'requirements')
            except ModelCallError as exc:
                row = ledger.request(rid)
                if row and row['status']=='SETTLED' and exc.category=='thin_wire_extra_field':
                    raise trial.RejectedCandidate(exc.category) from exc
                raise

        drafts = trial.draft_probes(state, source, propose)
        expected = [not reject_first_draft, True]
        assert [d['accepted'] for d in drafts] == expected
        raw = json.loads(ledger.request(parent+':contract:1')['response'])
        assert set(raw)=={'links'} and len(fake.calls)==4
        assert all('host-rubric' not in canonical(env).decode() for env in fake.envelopes.values())
        return dict(simulated_planning=planning, simulated_submitted_rule_count=len(raw['links']),
                    simulated_drafts=[{k:v for k,v in r.items() if k!='new_requirements'} for r in drafts],
                    artificial_requests=fake.calls)


def replay():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as guards:
        guards.enter_context(patch.object(socket.socket,'connect',blocked))
        guards.enter_context(patch.object(trial.entry.HTTPSJSONTransport,'post',blocked))
        guards.enter_context(patch.dict(os.environ,{'ADA_LINK_SOFTWARE_FIXTURE':'OFFLINE_SOFTWARE_ONLY'}))
        directory = Path(tmp)
        source, knowledge = trial.materials(directory)
        good = one(directory/'good',source,knowledge,omit_link=False,reject_first_draft=False)
        failed = one(directory/'failed',source,knowledge,omit_link=True,reject_first_draft=True)
        return dict(classification='software_fixture_only', case_sha256=digest(source.case),
                    normal_clauses=len(source.specification['clauses']), normal_rules=len(source.rules['facts']),
                    source_version=source.version, positive=good, negative=failed,
                    qwen_calls=0, real_model_drafts=0, business_assessment='unmeasured')


if __name__=='__main__':
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
