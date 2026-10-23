"""Actual-file audit after an offline candidate continuation; no semantic claim."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import ada

from ada.adapters.catalog import digest
from ada.agent.readiness import run
from eval.gate_a_evidence import CODE_FILES, audit_run
from tests.integration.test_candidate_continuation import candidate_fixture
from tests.integration.test_condition_review_route import ReviewedModel
from tests.unit.test_gate_a import view


def test_candidate_continuation_artifact_is_auditable_without_promoting_parent_provenance(tmp_path):
    source, tools, store, manifest, seed = candidate_fixture(tmp_path)
    source_root = Path(ada.__file__).resolve().parent.parent
    manifest.update(
        source_manifest=source.manifest,
        specification_sha256=digest(source.specification),
        conditions_sha256=digest(source.conditions),
        code={'src/' + name: hashlib.sha256((source_root / name).read_bytes()).hexdigest()
              for name in CODE_FILES},
    )
    sandbox = tmp_path / 'sandbox'
    sandbox.mkdir()
    attempt = 'b' * 32
    output = sandbox / attempt / 'output'

    class Runner:
        """Synthetic sandbox execution; the external checker reads its real files."""
        def run_tabular(self, *args):
            output.mkdir(parents=True)
            view(source, output / 'view.tsv')
            (output / 'mapping.tsv').write_text('OFFLINE_TEST_DOUBLE')
            (output / 'boundary.txt').write_text('OFFLINE_TEST_DOUBLE')
            return SimpleNamespace(attempt_id=attempt, output_dir=output,
                                   exit_code=0, timed_out=False)

    tools.runner = Runner()
    directory = store.directory
    try:
        result = run(source, ReviewedModel(source), tools, store, manifest,
                     candidate_seed=seed, offline_owner=True)
        assert result['after']['passed'] is True
        state, events = store.load(), store.events()
        imported = [event for event in events if event['kind'] == 'candidate_import']
        assert len(imported) == 1
        assert imported[0]['id'] not in state['plan']['evidence_ids']
        fresh = [event for event in events if event['kind'] == 'source_revalidation']
        assert len(fresh) == len(seed['queries']) == 7
        assert {event['payload']['child_evidence_id'] for event in fresh} <= set(state['plan']['evidence_ids'])
    finally:
        store.close()

    database_before = (directory / 'state.sqlite').read_bytes()
    artifact_before = (output / 'view.tsv').read_bytes()
    approved = {
        'source_version': source.version,
        'validation_scope': manifest['validation_scope'],
        **{name + '_sha256': digest(getattr(source, name))
           for name in ('specification', 'rules', 'conditions')},
    }
    audit = audit_run(directory, source, sandbox, approved_environment=approved)

    assert audit['historical_comparison'] == {'before': 'MATCH', 'after': 'MATCH'}
    assert audit['actual_recheck']['before']['passed'] is False
    assert audit['actual_recheck']['after']['passed'] is True
    assert audit['candidate_continuation']['lineage'] == seed['lineage']
    assert audit['candidate_continuation']['parent_provenance'] == 'NOT_INDEPENDENTLY_AUDITED'
    assert len(audit['candidate_continuation']['source_revalidation_events']) == 7
    assert audit['formal_outcome'] == 'INCOMPLETE'
    assert audit['semantic_coverage'] == 'UNVERIFIED'
    assert audit['whole_target_ready'] is False
    assert 'independent_semantic_coverage_review_required' in audit['missing']
    assert (directory / 'state.sqlite').read_bytes() == database_before
    assert (output / 'view.tsv').read_bytes() == artifact_before
