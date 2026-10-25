"""Temporary neutral rule files only; no ledger, model, records or evaluation."""
import copy
import hashlib
import json

import pytest

from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.cli_gate_a_priority import Source
from scripts.build_requirement_knowledge import build_from_source


@pytest.fixture
def sources(tmp_path, monkeypatch):
    root = tmp_path / 'environment'
    root.mkdir()
    rules = {'version': 'neutral-base-v1', 'classification': 'synthetic_business_rule',
             'as_of': '2026-10-25T00:00:00Z',
             'facts': [{'id': 'RULE-A', 'text': 'The source records a neutral label.'}]}
    clauses = [{'id': 'S1', 'text': 'Read the documented label.'},
               {'id': 'S2', 'text': 'Report if the label is unknown.'}]
    files = {'catalog.json': [], 'rules.json': rules,
             'conditions.json': {'checks': []},
             'specification.json': {'version': 'neutral-spec-v1', 'clauses': clauses}}
    hashes = {}
    for name, value in files.items():
        # Deliberately noncanonical: existing CatalogSource provenance is the
        # real file hash, not a canonical in-memory rule digest.
        raw = json.dumps(value, ensure_ascii=False, indent=2).encode()
        (root / name).write_bytes(raw)
        hashes[name] = hashlib.sha256(raw).hexdigest()
    (root / 'manifest.json').write_bytes(canonical({'files': hashes}))
    original = CatalogSource(root)
    import ada.cli_gate_a as cli
    monkeypatch.setattr(cli, 'APPROVED_ENVIRONMENT', original.version)
    monkeypatch.setattr(cli, 'APPROVED_COMPONENTS', {
        k: digest(getattr(original, k)) for k in ('specification', 'rules', 'conditions')})
    new_rules = copy.deepcopy(rules)
    new_rules['version'] = 'neutral-case-v2'
    new_rules['facts'][0]['text'] = 'The qualification case uses a different neutral label rule.'
    case = {'version': 'neutral-case-v1', 'classification': 'synthetic_business_input',
            'case_id': 'neutral-provenance-test', 'base_source_version': original.version,
            'clauses': clauses, 'rules': new_rules}
    case_path = tmp_path / 'case.json'
    case_path.write_bytes(canonical(case))
    return original, Source(root, case_path), Source(root)


def _document(source, target):
    result = build_from_source(source, target, 'neutral-test')
    corpus = json.loads((target / 'corpus.json').read_bytes())
    grants = json.loads((target / 'grants.json').read_bytes())
    assert result['model_api_calls'] == result['cloud_grants'] == 0
    assert all(not grant['cloud_roles'] for grant in grants['documents'].values())
    return next(d for d in corpus['documents'] if d['id'] == 'enterprise-rules'), corpus


def test_qualification_rules_bind_case_origin_and_exact_rule_digest(sources, tmp_path):
    original, case, _ = sources
    assert case.manifest == original.manifest
    assert digest(case.rules) != original.manifest['files']['rules.json']
    document, _ = _document(case, tmp_path / 'case-knowledge')
    assert document['source'] == 'case:rules'
    assert document['source_sha256'] == digest(case.rules)
    assert document['version'] == case.rules['version']
    assert document['sections'][0]['text'] == case.rules['facts'][0]['text']


@pytest.mark.parametrize('index', [0, 2])
def test_normal_catalog_and_priority_full_source_keep_file_provenance(sources, tmp_path, index):
    source = sources[index]
    assert digest(source.rules) != source.manifest['files']['rules.json']
    document, corpus = _document(source, tmp_path / f'normal-{index}')
    assert document['source'] == 'environment:rules.json'
    assert document['source_sha256'] == source.manifest['files']['rules.json']
    assert document['sections'][0]['text'] == source.rules['facts'][0]['text']
    from pathlib import Path
    method = json.loads((Path(__file__).parents[2] / 'knowledge/analysis-method-v1.json').read_bytes())
    assert corpus['documents'][0] == method


@pytest.mark.parametrize('mutation', ['hash', 'reference_body', 'missing_reference'])
def test_case_provenance_must_match_actual_rules_before_writing(sources, tmp_path, mutation):
    source = sources[1]
    if mutation == 'hash':
        source.specification['business_reference_provenance']['source_sha256'] = '0' * 64
    elif mutation == 'reference_body':
        source.specification['confirmed_business_reference']['facts'][0]['text'] = 'Different body'
    else:
        source.specification.pop('confirmed_business_reference')
    # Freeze the edited software source to exercise the builder's own binding
    # check, rather than relying solely on Source.check_unchanged's guard.
    source.version = digest(source.material())
    output = tmp_path / 'rejected'
    with pytest.raises(ValueError, match='knowledge_case_rules_provenance_mismatch'):
        build_from_source(source, output, 'neutral-test')
    assert not output.exists()


def test_changed_case_file_rejected_by_real_source_guard(sources, tmp_path):
    source = sources[1]
    value = json.loads(source.case_path.read_bytes())
    value['rules']['facts'][0]['text'] = 'Changed after constructing the source'
    source.case_path.write_bytes(canonical(value))
    output = tmp_path / 'changed'
    with pytest.raises(ValueError, match='priority_qualification_input_changed'):
        build_from_source(source, output, 'neutral-test')
    assert not output.exists()
