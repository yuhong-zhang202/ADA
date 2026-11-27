"""Rebind the archived normal inputs to local paths for offline capacity audits.

No scoring files, original ledger, credentials or API are read. The generated
freeze is only for the two offline capacity scripts; it is not a paid grant.
"""
import argparse
import hashlib
import json
from pathlib import Path

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    archive = root/'docs/reports/gate_a_source_edges_qualification_inputs'
    manifest = json.loads((archive/'manifest.json').read_bytes())
    for name, expected in manifest['files'].items():
        if hashlib.sha256((archive/name).read_bytes()).hexdigest() != expected:
            raise ValueError('archived_normal_input_changed: '+name)
    environment = archive/'environment'
    full = entry.Source(environment)
    qualification = entry.Source(environment, archive/'case.json')
    if (full.version != manifest['full_source_version'] or
            qualification.version != manifest['qualification_source_version']):
        raise ValueError('archived_source_version_changed')
    def knowledge(prefix, source):
        record = entry.knowledge_inputs(archive/prefix/'corpus.json',
            archive/prefix/'capacity-grants.json', 'gate-a-synthetic', source)
        if record['identity'] != manifest['knowledge_identities'][prefix]:
            raise ValueError('archived_knowledge_identity_changed')
        return record
    freeze = {'version':'source-edges-capacity-only-materials-v1',
        'boundary':'SOFTWARE_ONLY_NO_PAID_AUTHORITY', 'paid_authorized':False,
        'environment':str(environment), 'source_version':full.version,
        'knowledge':knowledge('full',full),
        'qualification':{'case_path':str(archive/'case.json'),
            'source_version':qualification.version,'knowledge':knowledge('qualification',qualification)}}
    with args.output.open('xb') as stream:
        stream.write(canonical(freeze))
    print(json.dumps({'output':str(args.output),'paid_authorized':False,
        'normal_source_and_knowledge_versions_match':True}))


if __name__ == '__main__':
    main()
