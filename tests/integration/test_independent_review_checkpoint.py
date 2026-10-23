"""Host review checkpoints do not consume model calls or prepare unreviewed data."""
from ada.agent.readiness import run
from ada.state.readiness_store import ReadinessStore
from tests.integration.test_gate_a_route import setup


def test_required_review_waits_before_sandbox_and_resumes_without_model(tmp_path):
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    first=run(source,model,tools,store,manifest,offline_owner=True)
    assert first['stop_reason']=='WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
    assert runner.calls==0 and first['artifact'] is None
    assert store.load()['done'] is False
    calls=model.calls
    run_id=store.run_id
    store.close()
    store=ReadinessStore(tmp_path/'runs',run_id)
    second=run(source,model,tools,store,manifest,offline_owner=True)
    assert second['stop_reason']=='WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
    assert runner.calls==0 and model.calls==calls
    assert not any(e['kind']=='acceptance_plan_frozen' for e in store.events())
    store.close()


def register_offline_review(source,store,*,decision='PASS',unsupported=False):
    """Explicit reviewer test double; does not establish actual semantic adequacy."""
    import json
    from hashlib import sha256
    from ada.adapters.catalog import digest
    from ada.domain.acceptance_plan import acceptance_conditions,build_acceptance_candidate
    from ada.state.readiness_review import begin_review,complete_review
    state=store.load()
    mappings=[{'condition_id':item['condition_id'],
        'check_ids':[] if unsupported else [c['id'] for c in source.conditions['checks']],
        'basis_refs':['S1'],'reason':'OFFLINE REVIEW TEST DOUBLE; no semantic claim'}
        for item in acceptance_conditions(state['requirements'])]
    candidate=build_acceptance_candidate(source,state['requirements'],state['plan'],mappings)
    begin_review(source,store,candidate,'offline-review-task')
    report={'task_id':'offline-review-task','candidate_sha256':digest(candidate),
        'reviewer_kind':'independent_semantic_review','decision':decision,
        'findings':[] if decision=='PASS' else ['Unresolved requirement gap']}
    raw=json.dumps(report).encode()
    complete_review(source,store,'offline-review-task',raw,expected_report_sha256=sha256(raw).hexdigest())
    return candidate,raw


def test_registered_review_freezes_before_side_effect_and_actual_checks_decide(tmp_path):
    from ada.state.readiness_review import registered_acceptance_review,verify_review_registration
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    calls=model.calls
    register_offline_review(source,store)
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert runner.calls==1 and model.calls==calls
    assert result['deep_scope_ready'] and result['requirements'][0]['outcome']=='FIXED'
    assert result['stop_reason']=='REQUIREMENT_ACCEPTANCE_COMPLETE'
    assert result['whole_target_ready'] is False
    assert result['requirements'][1]['outcome'] is None
    verify_review_registration(source,store.load(),store.events())
    replay=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert replay==result and runner.calls==1 and model.calls==calls
    events=store.events()
    frozen=next(i for i,e in enumerate(events) if e['kind']=='acceptance_plan_frozen')
    prepare=next(i for i,e in enumerate(events) if e['kind']=='action' and e['payload']['tool']=='prepare_view')
    assert frozen<prepare
    store.close()


def test_rejected_independent_review_never_enters_sandbox(tmp_path):
    from ada.state.readiness_review import registered_acceptance_review
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True)
    register_offline_review(source,store,decision='NOT_MET')
    calls=model.calls
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert result['stop_reason']=='WAITING_INDEPENDENT_ACCEPTANCE_REVIEW'
    assert runner.calls==0 and model.calls==calls and not result['deep_scope_ready']
    store.close()


def test_registered_review_does_not_turn_unsupported_conditions_into_pass(tmp_path):
    from ada.state.readiness_review import registered_acceptance_review
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True)
    register_offline_review(source,store,unsupported=True)
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert result['after']['passed'] and result['after']['formal_outcome']=='INCOMPLETE'
    assert not result['deep_scope_ready'] and result['requirements'][0]['outcome']=='INCOMPLETE'
    store.close()


def test_report_without_registered_external_task_has_no_authority(tmp_path):
    import pytest
    from hashlib import sha256
    from ada.state.readiness_review import complete_review
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True)
    raw=b'{"decision":"PASS"}'
    with pytest.raises(ValueError,match='review_task_not_registered'):
        complete_review(source,store,'invented-task',raw,expected_report_sha256=sha256(raw).hexdigest())
    assert runner.calls==0
    store.close()


def test_report_bytes_and_registered_event_order_checked_again_on_resume(tmp_path):
    import json
    from ada.state.readiness_review import registered_acceptance_review
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True)
    register_offline_review(source,store)
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert result['deep_scope_ready']
    event=next(e for e in store.events() if e['kind']=='independent_review_registered')
    event['payload']['report_text']+=' '
    store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(event['payload']),event['id']))
    store.connection.commit()
    result=run(source,model,tools,store,manifest,offline_owner=True,acceptance_review=registered_acceptance_review)
    assert result['stop_reason']=='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
    assert not result['deep_scope_ready'] and runner.calls==1
    store.close()


import pytest

@pytest.mark.parametrize('attack',['checkpoint','event','event_order'])
def test_resume_rechecks_actual_before_data_and_post_freeze_event(tmp_path,attack):
    import json
    from ada.state.readiness_review import registered_acceptance_review
    source,runner,tools,store,model=setup(tmp_path)
    manifest={'independent_acceptance_required':True,'execute_approved_plan':True}
    run(source,model,tools,store,manifest,offline_owner=True)
    register_offline_review(source,store)
    assert run(source,model,tools,store,manifest,offline_owner=True,
               acceptance_review=registered_acceptance_review)['deep_scope_ready']
    state=store.load()
    event=[e for e in store.events() if e['kind']=='before_acceptance'][-1]
    if attack=='checkpoint':
        state['before']['checks'][0]['passed']=not state['before']['checks'][0]['passed']
        store.save(state)
    elif attack=='event':
        event['payload']['checks'][0]['passed']=not event['payload']['checks'][0]['passed']
        store.connection.execute('UPDATE events SET payload=? WHERE id=?',(json.dumps(event['payload']),event['id']))
        store.connection.commit()
    else:
        store.connection.execute('UPDATE events SET rowid=(SELECT max(rowid)+1 FROM events) WHERE id=?',(event['id'],))
        store.connection.commit()
    calls=model.calls
    result=run(source,model,tools,store,manifest,offline_owner=True,
               acceptance_review=registered_acceptance_review)
    assert result['stop_reason']=='SYSTEM_BLOCKED_ACCEPTANCE_ARTIFACT_CHANGED'
    assert not result['deep_scope_ready'] and runner.calls==1 and model.calls==calls
    store.close()
