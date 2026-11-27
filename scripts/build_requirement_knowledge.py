"""Build an explicit small corpus from normal business rules; zero APIs.

No eval/report/source-record traversal. The generated grants deny ALL cloud use;
new host grants require the appropriate external-data authorization separately.
"""
import argparse
import hashlib
import json
from pathlib import Path
from ada.adapters.catalog import CatalogSource, canonical, digest
from ada.adapters.knowledge import KnowledgeCatalog


def build(environment, output, enterprise):
    source = CatalogSource(environment)
    return build_from_source(source, output, enterprise)


def build_from_source(source, output, enterprise):
    """The caller supplies normal versioned business material, never records/answers."""
    source.check_unchanged()
    method_path = Path(__file__).resolve().parents[1] / 'knowledge/analysis-method-v1.json'
    method = json.loads(method_path.read_bytes())
    # Provenance hash covers the referenced project baseline, not evaluation files.
    root = method_path.parent.parent
    expected = digest({p: hashlib.sha256((root / p).read_bytes()).hexdigest()
                       for p in ('PRODUCT_SCOPE.md', 'docs/ARCHITECTURE.md')})
    if method['source_sha256'] != expected:
        raise ValueError('knowledge_method_source_changed')
    rules = source.rules
    if rules.get('classification') != 'synthetic_business_rule':
        raise ValueError('builder_requires_explicit_synthetic_business_rules')
    rule_source = 'environment:rules.json'
    rule_hash = source.manifest['files']['rules.json']
    provenance = source.specification.get('business_reference_provenance', {})
    if provenance.get('source') == 'case:rules':
        # A qualification source keeps its original data manifest while replacing
        # the normal business rules. Bind that declared case object, not the old
        # environment file. CatalogSource retains its exact file-byte hash.
        if (provenance.get('source_sha256') != digest(rules)
                or source.specification.get('confirmed_business_reference') != rules):
            raise ValueError('knowledge_case_rules_provenance_mismatch')
        rule_source, rule_hash = 'case:rules', provenance['source_sha256']
    document = {'id': 'enterprise-rules', 'title': '已确认模拟企业业务规则',
        'kind': 'enterprise', 'version': rules['version'], 'source': rule_source,
        'source_sha256': rule_hash, 'classification': 'synthetic',
        'enterprise': enterprise, 'roles': ['ada'], 'status': 'confirmed',
        'effective_from': rules['as_of'][:10], 'effective_to': rules['as_of'][:10],
        'applicability': {}, 'conflicts_with': [],
        'sections': [{'id': f['id'], 'heading': f['id'], 'text': f['text']} for f in rules['facts']]}
    # Actor, limits and required departments are context, copied verbatim rather
    # than expanded into a developer-written correct requirement checklist.
    context = {k: v for k, v in rules.items() if k != 'facts'}
    document['sections'].append({'id': 'rule-context', 'heading': '规则版本、责任与范围',
                               'text': canonical(context).decode()})
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    corpus = {'version': 'knowledge-corpus-v1', 'documents': [method, document]}
    grants = {'version': 'knowledge-grants-v1', 'documents': {
        d['id']: {'local_roles': ['ada'], 'cloud_roles': []} for d in corpus['documents']}}
    for name, value in (('corpus.json', corpus), ('grants.json', grants)):
        (output / name).write_bytes(canonical(value))
    catalog = KnowledgeCatalog(output / 'corpus.json', output / 'grants.json',
                               role='ada', enterprise=enterprise, as_of=rules['as_of'][:10])
    return {'corpus_sha256': catalog.version, 'grants_sha256': catalog.grants_version,
            'source_version': source.version, 'model_api_calls': 0,
            'cloud_grants': 0, 'document_count': len(corpus['documents'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--environment', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--enterprise', required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.environment, args.output, args.enterprise), indent=2))


if __name__ == '__main__':
    main()
