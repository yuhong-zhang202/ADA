"""Offline standard JSON Schema check; no provider, key or stage ledger access.

Requires the pinned *audit-only* jsonschema dependency documented in the receipt.
Cross-output host constraints are intentionally not native schema guarantees.
"""
import argparse
import copy
import hashlib
import importlib.metadata
import json
from pathlib import Path
import socket


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('offline_network_denied'))
    from jsonschema import Draft202012Validator
    from tests.unit.test_relation_contract_consistency import vectors
    from ada.domain.contracts import Action
    from ada.state import relation_reasoning as workflow
    from ada.adapters.catalog import digest
    from ada.adapters.thin_contract import prepare, expand
    from ada.adapters.relation_reasoning import build_payload
    from ada.state.relation_budget import configuration
    from types import SimpleNamespace

    rows = []
    for row in vectors():
        Draft202012Validator.check_schema(row['schema'])
        native = Draft202012Validator(row['schema']).is_valid(row['action'])
        state = copy.deepcopy(row['state'])
        try:
            workflow.apply(state, Action.parse(row['action']), row['specification'])
            host = True
        except ValueError:
            host = False
            assert state == row['state'], row['name'] + ': non-atomic rejection'
        assert native == row['native_expected'], row['name'] + ': native mismatch'
        assert host == row['host_expected'], row['name'] + ': host mismatch'
        envelope = workflow.context(SimpleNamespace(specification=row['specification']), row['state'])
        payload, binding = prepare(envelope, build_payload(configuration(190000), envelope), request_id=row['name'])
        thin_schema = payload['response_format']['json_schema']['schema']
        Draft202012Validator.check_schema(thin_schema)
        wire = copy.deepcopy(row['action'])
        fields = json.loads(binding.fields_json)
        for name in fields['action']:
            wire.pop(name)
        for name in fields['parameters']:
            wire['parameters'].pop(name)
        thin_valid = Draft202012Validator(thin_schema).is_valid(wire)
        if host:
            assert thin_valid, row['name'] + ': thin schema rejected host-valid action'
            assert json.loads(expand(json.dumps(wire), binding, envelope, request_id=row['name'])) == row['action']
        rows.append(dict(name=row['name'], native_valid=native, host_valid=host,
                         thin_native_valid=thin_valid, fixture_sha256=digest(row)))
    result = dict(kind='offline_contract_audit', paid_requests=0,
                  validator='Draft202012Validator', jsonschema_version=importlib.metadata.version('jsonschema'),
                  vectors=len(rows), passed=True, results=rows,
                  limitations=['Not a provider decoder test.', 'Host validation remains mandatory.',
                               'No requirement semantic quality or data acceptance is established.'])
    with Path(args.output).open('x') as f:
        json.dump(result, f, ensure_ascii=False, sort_keys=True, indent=2)
        f.write('\n')
    print(json.dumps(dict(vectors=len(rows), passed=True, paid_requests=0)))


if __name__ == '__main__':
    main()
