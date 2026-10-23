"""Real Docker + external acceptance, deterministic caller (not a live ADA E2E)."""
import argparse
import json
from pathlib import Path
from ada.adapters.catalog import CatalogSource
from ada.cli_gate_a import runner
from ada.tools.readiness import ReadinessTools


def main():
    p=argparse.ArgumentParser();p.add_argument('--environment',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    source=CatalogSource(a.environment);tools=ReadinessTools(source,runner(a.output/'sandbox'))
    requirements=[{'id':'docker-probe','version':'probe-v1','coverage':'deep'}]
    params={'questions':['Confirm scoped transformation'], 'bindings':{'docker-probe':[c['id'] for c in source.conditions['checks']]},
            'mapping_source':'identities','data_sources':['orders','inventory','production','quality','dispatch'],'unresolved':[]}
    evidence=[{'id':'probe-'+name,'tool':'inspect_source','observation':source.inspect(name,{})} for name in source.ids]
    plan=tools.plan(params,requirements,evidence)
    observation,approval=tools.align(params,plan,'offline-probe',offline=True)
    before=tools.accept()
    artifact=tools.prepare(plan,approval,a.output)
    after=tools.accept(artifact['view_path'])
    receipt={'mode':'real Docker; deterministic caller/owner, not autonomous LLM evidence',
             'before':before,'artifact':artifact,'after':after,'model_api_calls':0}
    (a.output/'receipt.json').write_text(json.dumps(receipt,indent=2))
    print(json.dumps(receipt,indent=2))
    if not after['passed']: raise SystemExit(1)


if __name__=='__main__':main()
