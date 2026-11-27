"""Build only the offline normal-input fixture. Run from the repository root."""
import argparse
import json
from pathlib import Path

from ada import cli_gate_a_priority as entry
from ada.adapters.catalog import canonical
from scripts.build_requirement_knowledge import build_from_source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    directory = parser.parse_args().output.resolve()
    directory.mkdir(exist_ok=False)
    here = Path(__file__).resolve().parent
    common = here.parent / 'gate_a_source_edges_qualification_inputs'
    environment = common / 'environment'
    case = here / 'case.json'
    full = entry.Source(environment)
    qualification = entry.Source(environment, case)
    corpus = directory / 'knowledge'
    build_from_source(qualification, corpus, 'gate-a-synthetic')
    def knowledge(source, corpus_path, grants_path):
        return entry.knowledge_inputs(corpus_path, grants_path, 'gate-a-synthetic', source)
    material = {
        'version': 'source-edges-capacity-only-materials-v1',
        'boundary': 'SOFTWARE_ONLY_NO_PAID_AUTHORITY', 'paid_authorized': False,
        'environment': str(environment), 'source_version': full.version,
        'knowledge': knowledge(full, common/'full/corpus.json', common/'full/capacity-grants.json'),
        'qualification': {
            'case_path': str(case), 'source_version': qualification.version,
            'knowledge': knowledge(qualification, corpus/'corpus.json', common/'qualification/capacity-grants.json')}}
    receipt = json.loads((here.parent/'gate_a_plan_link_window_preparation.json').read_bytes())
    assert qualification.version == receipt['qualification_source_version']
    for name in ('corpus_sha256', 'grants_sha256', 'identity'):
        assert material['qualification']['knowledge'][name] == receipt['qualification_capacity_knowledge'][name]
        assert material['knowledge'][name] == receipt['full_capacity_knowledge'][name]
    (directory/'freeze.json').write_bytes(canonical(material))


if __name__ == '__main__':
    main()
