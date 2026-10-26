"""Readonly review handoff on real temporary ledger/Graph/adapter evidence.

The provider transport and independent review text are explicit software fixtures;
no original ledger, evaluation answer, credential or paid service is accessed.
The historical bridge itself is covered separately by the whole-entry checks.
"""
import copy
import hashlib
import json
from contextlib import contextmanager

import pytest

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import digest
from ada.adapters.readiness_model import ReadinessModel
from ada.domain.action_audit import LEGACY,SEPARATED
from ada.state import priority_admission as admission
from ada.state import priority_delivery_budget as policy
from ada.state import priority_delivery_runtime as runtime
from ada.state.readiness_store import ReadinessStore,ReadOnlyReadinessStore
from tests.integration.test_gate_a_delivery import case
from tests.unit.test_priority_delivery_runtime import seeded,manifest
from tests.integration import test_priority_admission as original


@pytest.fixture(params=[LEGACY,SEPARATED])
def audited_qualified(request,case,seeded,monkeypatch):
    if request.param==SEPARATED:
        case.manifest['audit_policy']=SEPARATED
        class AuditedModel(ReadinessModel):
            def __init__(self,*args,**kwargs):
                super().__init__(*args,**kwargs)
                self.bind_audit_policy(SEPARATED)
        # Only the explicitly scripted fixture's adapter class is replaced;
        # parsing, accounting, replay and independent admission stay real.
        monkeypatch.setattr(original,'ReadinessModel',AuditedModel)
    ledger,current=original.qualified.__wrapped__(case,seeded,monkeypatch)
    ctx=admission._context(ledger,current.store.run_id)
    assert ctx['model'].audit_policy==request.param
    assert not any(e['kind']=='priority_candidate_frozen' for e in current.store.events())
    return ledger,current


def reopen(ledger,case,*,readonly):
    run_id=case.store.run_id;runs=case.store.directory.parent
    old=admission._context(ledger,run_id)
    case.store.close()
    case.store=(ReadOnlyReadinessStore(runs,run_id) if readonly else ReadinessStore(runs,run_id))
    old['model'].bind_repair_store(case.store)
    admission.bind(ledger,run_id,source=case.source,store=case.store,model=old['model'],knowledge=case.knowledge)
    return admission._context(ledger,run_id)


def dumps(ledger,case):
    return list(ledger.db.iterdump()),list(case.store.connection.iterdump())


def test_unfrozen_export_rejects_without_writes_or_model_calls(audited_qualified,tmp_path):
    ledger,case=audited_qualified;ctx=reopen(ledger,case,readonly=True)
    before=dumps(ledger,case);usage=ledger.usage()
    output=tmp_path/'must-not-exist.json'
    with pytest.raises(ValueError,match='priority_candidate_freeze_required'):
        entry.review(ledger,{policy.QUALIFICATION:ctx},'qualification','export',output=output)
    assert dumps(ledger,case)==before and ledger.usage()==usage and not output.exists()
    assert case.store.connection.execute('PRAGMA query_only').fetchone()[0]==1


def test_successful_freeze_readonly_export_writer_reopen_two_reviews_admit_full(audited_qualified,tmp_path):
    ledger,case=audited_qualified;usage=ledger.usage()
    packet=admission.qualification_packet(ledger)
    frozen_events=[e for e in case.store.events() if e['kind']=='priority_candidate_frozen']
    assert len(frozen_events)==1
    ctx=reopen(ledger,case,readonly=True);before=dumps(ledger,case)
    output=tmp_path/'actual-review-packet.json'
    entry.review(ledger,{policy.QUALIFICATION:ctx},'qualification','export',output=output)
    assert json.loads(output.read_bytes())==packet and dumps(ledger,case)==before
    assert ledger.usage()==usage
    ctx=reopen(ledger,case,readonly=False);contexts={policy.QUALIFICATION:ctx}
    with pytest.raises(ValueError,match='independent_qualification_required'):
        runtime.register(ledger,manifest(ledger,policy.FULL))
    for task_id in ('software-review-one','software-review-two'):
        entry.review(ledger,contexts,'qualification','begin',task_id=task_id)
        record={'task_id':task_id,'candidate_sha256':packet['candidate_sha256'],
            'events_sha256':packet['events_sha256'],'packet_sha256':digest(packet),
            'reviewer_kind':'independent_semantic_review','decision':'PASS',
            'unresolved':0,'findings':[],'disputes':[],
            'assessment':'Explicit complete software review fixture; not business semantic evidence.'}
        report=tmp_path/(task_id+'.json');report.write_text(json.dumps(record))
        entry.review(ledger,contexts,'qualification','complete',task_id=task_id,report=report,
            report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
        if task_id=='software-review-one':
            with pytest.raises(ValueError):entry.review(ledger,contexts,'qualification','admit')
    value=entry.review(ledger,contexts,'qualification','admit')
    assert value['qualification_admitted'] and not value['gate_a_pass']
    ledger.register_run('software-full-only-registration',manifest(ledger,policy.FULL))
    assert ledger.usage()==usage
    stored=json.loads(ledger.db.execute("SELECT body FROM priority_admissions WHERE kind='qualification'").fetchone()[0])
    assert stored['packet']==packet and len(stored['reviews'])==2
    assert all(x['report_text'] for x in stored['reviews'])
    assert len([e for e in case.store.events() if e['kind']=='priority_candidate_frozen'])==1


def test_completed_qualification_resume_freezes_once_without_new_transport(audited_qualified,monkeypatch,tmp_path):
    ledger,case=audited_qualified
    ctx=reopen(ledger,case,readonly=False)
    model=ctx['model'];usage=ledger.usage()
    def forbidden(*args,**kwargs):raise AssertionError('completed qualification sent another model request')
    monkeypatch.setattr(model.model.transport,'post',forbidden)
    ctx.update(manifest=case.manifest,case=None)
    @contextmanager
    def bound_session(root,stage,freeze,runs,*,execute=False,mutate=False):
        assert execute and mutate
        yield ledger,{}, {policy.QUALIFICATION:ctx}
    monkeypatch.setattr(entry,'session',bound_session)
    import ada.cli_gate_a as cli
    monkeypatch.setattr(cli,'git',lambda *args:'')
    result=entry.execute_unit(tmp_path,ledger.directory,tmp_path/'unused-freeze.json',case.store.directory.parent,
        policy.QUALIFICATION,execute=True,resume=True)
    assert result['stop_reason']=='RELATION_CANDIDATE_COMPLETE_NOT_ACCEPTED'
    assert result['run_id']==case.store.run_id and ledger.usage()==usage
    assert len([e for e in case.store.events() if e['kind']=='priority_candidate_frozen'])==1
    # A second recovery reads the same settled run and does not duplicate freeze.
    again=entry.execute_unit(tmp_path,ledger.directory,tmp_path/'unused-freeze.json',case.store.directory.parent,
        policy.QUALIFICATION,execute=True,resume=True)
    assert again['run_id']==result['run_id'] and ledger.usage()==usage
    assert len([e for e in case.store.events() if e['kind']=='priority_candidate_frozen'])==1
    ctx=reopen(ledger,case,readonly=True)
    before=dumps(ledger,case)
    entry.review(ledger,{policy.QUALIFICATION:ctx},'qualification','export',output=tmp_path/'resumed-export.json')
    assert dumps(ledger,case)==before and ledger.usage()==usage
