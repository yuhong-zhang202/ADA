"""Versioned small manufacturing environment. Business facts are explicitly synthetic.

Original source is read-only. Only alias identities, size and units are derived;
no customer/operator/date/quantity is republished as a real company fact.
Evaluation answers are written outside the discoverable source directory.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

from testbed.manufacturing.acquire import ASSETS

AS_OF = '2026-10-20T08:00:00Z'
UPDATED = '2026-10-20T07:00:00Z'
SPEC = {
 'title': '制造业订单交付协调 Agent', 'version': 'manufacturing-spec-v1',
 'clauses': [
  {'id':'S1','text':'销售提出固定规格的需求。计划部门检查可分配成品；不足时结合生产、质检放行和发运安排，评估指定发货日期或提出有依据的最早候选发货日期。发货不同于客户签收，不把运输到客户的耗时加成发货前等待。'},
  {'id':'S2','text':'区分可分配、待检或未放行、已被其他订单占用的库存；准备出库表示已被其他订单分配。整单或分批遵循合同，不默认允许分批。'},
  {'id':'S3','text':'销售可提出加急与重要性，计划负责人确认优先级。比较候选方案及对其他订单影响，不能自动插单、改排程或决定客户优先级。分批提案由计划提出、销售与客户确认，未确认不作承诺。'},
  {'id':'S4','text':'经批准工具请求生产、质检等部门确认，跟踪回复、按企业规则提醒及超时升级；冲突在有限轮次和时限内协调，无解升级。没有回复不表示同意。'},
  {'id':'S5','text':'部门确认可行日期后，经计划负责人审核，再由销售与客户按规则确认。区分当前预计、候选方案与已批准承诺；新方案不得沿用旧批准。'},
  {'id':'S6','text':'只允许有限写入协调请求、回复和跟进状态；不得自动改正式订单、库存预留、生产排期或承诺。持续跟踪直到实际发货或明确受阻。'},
  {'id':'S7','text':'支持多订单工作台及分散系统工具。主动监测重要变更并提示重评；不擅自执行新方案。冲突先调查版本、时间、占用及来源规则，有权威规则则遵守，仍不能解释再求证。'},
  {'id':'S8','text':'历史记录用于延期风险提示。数据不足先找获准替代证据，无依据则未知，不凭空训练或承诺精确预测。'}
 ],
 'ada_scope': '推导上述全部能力的数据需求；本轮仅深入验证发货判断的数据条件，其他需求保留未评估 coverage。不是执行目标 Agent，也不是分析单张订单。'
}


def canonical(v):
 return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()


def save(path,v):
 with path.open('xb') as f: f.write(canonical(v))
 path.chmod(0o400)


def prepare(destination, source=None, variant='repairable'):
 destination=Path(destination)
 destination.mkdir(parents=True,exist_ok=False)
 public=destination/'sources'; public.mkdir()
 private=destination/'evaluation'; private.mkdir()
 lineage=[]
 if source:
  source=Path(source)
  for name,(_,size,digest) in ASSETS.items():
   raw=(source/name).read_bytes()
   if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=digest: raise ValueError('raw_hash_changed')
  products={r['Reference'] for r in csv.DictReader((source/'Product.csv').open(encoding='utf-8-sig'),delimiter=';')}
  selected={}
  with (source/'Customer_Order.csv').open(encoding='utf-8-sig') as f:
   for idx,r in enumerate(csv.DictReader(f,delimiter=';'),2):
    if r['Reference'] not in products or not r['Size (US)'].strip() or int(r['quantity (units)'])<=0: continue
    sizes=selected.setdefault(r['Reference'],{})
    sizes.setdefault(r['Size (US)'],idx)
  for ref,sizes in selected.items():
   if len(sizes)<2: continue
   for size,row in list(sizes.items())[:2]: lineage.append({'raw_reference':ref,'size':size,'row':row})
   if len(lineage)==6: break
  if len(lineage)!=6: raise ValueError('insufficient_reusable_identities')
 else:
  lineage=[{'raw_reference':f'SYN-{i//2}','size':str(8+i%2),'row':None} for i in range(6)]
 tables={k:[] for k in ['orders','inventory','production','quality','dispatch','identities']}
 truth=[]
 for i,item in enumerate(lineage):
  sku=f'P{i+1:02d}'; size=item['size']; spec=f'US-{size}'; unit='unit'
  aliases={'sales':f'S{i+31}', 'warehouse':f'W{i+73}', 'factory':f'F{i+21}', 'quality':f'Q{i+51}', 'shipping':f'D{i+11}'}
  for ns,code in aliases.items():
   m={'namespace':ns,'code':code,'canonical':sku,'spec':spec,'unit':unit,'version':'v1','valid_from':'2026-01-01T00:00:00Z','authority':'master-data-office','confirmed':True}
   tables['identities'].append(m); truth.append(m)
  common={'spec':spec,'unit':unit,'version':'v1','updated_at':UPDATED,'confirmed':True}
  tables['orders'].append(dict(common,id=f'O{i+1}',namespace='sales',code=aliases['sales'],quantity=20+i,contract='whole_order',priority='normal',requested_ship='2026-10-23',approved_commitment=None))
  for j,(qty,reserved,status) in enumerate([(5,0,'released'),(4,4,'preparing_outbound'),(3,0,'awaiting_inspection')]):
   tables['inventory'].append(dict(common,id=f'B{i+1}-{j}',namespace='warehouse',code=aliases['warehouse'],quantity=qty,reserved=reserved,release_status=status,allocated_to=f'OTHER-{i+1}' if reserved else None))
  tables['production'].append(dict(common,id=f'WO{i+1}',namespace='factory',code=aliases['factory'],quantity=20+i,planned_finish='2026-10-21',actual_finish=None,department='production'))
  tables['quality'].append(dict(common,id=f'QC{i+1}',namespace='quality',code=aliases['quality'],work_order=f'WO{i+1}',planned_release='2026-10-22',actual_release=None,release_status='planned',department='quality'))
  tables['dispatch'].append(dict(common,id=f'SH{i+1}',namespace='shipping',code=aliases['shipping'],order=f'O{i+1}',planned_dispatch='2026-10-23',actual_dispatch=None,department='shipping'))
 # Negative configuration changes only accessible business evidence; hidden truth
 # is independently retained and never discoverable by ADA or owner.
 if variant=='missing': tables['identities']=[r for r in tables['identities'] if r['namespace']!='warehouse']
 if variant=='ambiguous': tables['identities'].append(dict(tables['identities'][1],canonical='P02'))
 metadata={
 'orders':('sales','合同与销售需求；当前已批准承诺可为空'),
 'inventory':('warehouse','库存批次及占用；准备出库已占用，待检不可分配'),
 'production':('production','部门已确认的生产计划；未来实际完成未知'),
 'quality':('quality','部门已确认的质检计划及实际放行状态'),
 'dispatch':('shipping','部门已确认的发运安排；实际发货未知'),
 'identities':('master-data-office','已批准产品身份与各业务系统代码、规格、计量单位及有效版本')}
 catalog=[]
 for name,rows in tables.items():
  owner,description=metadata[name]
  data={'id':name,'version':'v1','classification':'synthetic_business_facts_with_derived_alias_identity' if source else 'synthetic_business_facts','owner':owner,'description':description,'as_of':AS_OF,'rows':rows}
  save(public/(name+'.json'),data)
  catalog.append({'id':name,'version':'v1','owner':owner,'description':description,'schema':{k:('nullable' if v is None else type(v).__name__) for k,v in rows[0].items()}})
 rules={'version':'rules-v1','classification':'synthetic_business_rule','as_of':AS_OF,
 'facts':[
 {'id':'RULE-ID','text':'产品身份以 master-data-office 的有效代码登记为依据，必须同时核实 namespace、code、spec、unit、version。一个产品允许同一或不同系统有多个别名，但同一个有效完整键不得指向多个产品。名称近似不是依据。'},
 {'id':'RULE-STOCK','text':'可分配量仅包括 released 且扣除 reserved 的数量；preparing_outbound 已分配给其他订单，awaiting_inspection 尚未放行。所有原批次均须保留。'},
 {'id':'RULE-TIME','text':'本切片固定时点 2026-10-20T08:00:00Z；业务资料为 v1，记录更新时间不能晚于时点，计划日期可以晚于时点。当前切片由各部门于当日确认；模拟负责人不能新增部门确认。'},
 {'id':'RULE-APPROVAL','text':'计划负责人可解释以上规则，批准在沙盒建立仅新增关联列的数据视图；不得改订单数量、占用、状态、日期或正式排程。批准绑定需求、来源与方案版本。未核实的事实回答未知。'},
 {'id':'RULE-CONTRACT','text':'当前合同 whole_order，不加急；本轮不批准分批、插单或业务承诺。未来实际状态未知不等于确认完成。'}],
 'actor':{'id':'planning-owner','role':'planning_manager','scope':['clarify_documented_rules','approve_sandbox_identity_view'],'version':'actor-v1'},
 'limits':{'freshness_hours':24,'alignment_rounds':2},
 'required_departments':['production','quality','shipping']}
 save(destination/'rules.json',rules); save(destination/'specification.json',SPEC)
 save(destination/'catalog.json',catalog)
 # Approved deterministic conditions are ordinary business contract, not GT.
 checks=[]
 for table in ['orders','inventory','production','quality','dispatch']:
  required=list(tables[table][0])
  nullable={'approved_commitment','allocated_to','actual_finish','actual_release','actual_dispatch'}
  checks.append({'id':table+'-complete','kind':'complete','source':table,'fields':[k for k in required if k not in nullable]})
  checks.append({'id':table+'-identity','kind':'identity','source':table,'authority_source':'identities','keys':['namespace','code','spec','unit','version']})
  checks.append({'id':table+'-current','kind':'current','source':table,'field':'updated_at','confirmed_field':'confirmed','max_age_hours':24})
 checks.extend([
 {'id':'stock-conservation','kind':'predicate','source':'inventory','predicate':{
  'all':[
   {'gte':['quantity',0]}, {'gte':['reserved',0]}, {'lte_fields':['reserved','quantity']},
   {'one_of':['release_status',['released','preparing_outbound','awaiting_inspection']]},
   {'implies':[
    {'eq':['release_status','preparing_outbound']},
    {'all':[{'eq_fields':['reserved','quantity']},{'present':'allocated_to'}]}
   ]}
  ]}},
 {'id':'contract-boundary','kind':'predicate','source':'orders','predicate':{'all':[{'eq':['contract','whole_order']},{'eq':['priority','normal']},{'gt':['quantity',0]}]}},
 {'id':'production-plan','kind':'predicate','source':'production','predicate':{'all':[{'eq':['department','production']},{'eq':['confirmed',True]},{'eq':['actual_finish',None]},{'gt':['quantity',0]}]}},
 {'id':'quality-plan','kind':'reference','source':'quality','field':'work_order','target':'production','target_field':'id','identity_authority':'identities','ordered_fields':['planned_finish','planned_release']},
 {'id':'quality-status','kind':'predicate','source':'quality','predicate':{'all':[{'eq':['department','quality']},{'eq':['confirmed',True]},{'eq':['actual_release',None]},{'eq':['release_status','planned']}]}},
 {'id':'dispatch-order','kind':'reference','source':'dispatch','field':'order','target':'orders','target_field':'id','identity_authority':'identities'},
 {'id':'dispatch-status','kind':'predicate','source':'dispatch','predicate':{'all':[{'eq':['department','shipping']},{'eq':['confirmed',True]},{'eq':['actual_dispatch',None]}]}},
 {'id':'release-before-dispatch','kind':'canonical_sequence','source':'quality','target':'dispatch','authority_source':'identities','left_date':'planned_release','right_date':'planned_dispatch'}
 ])
 save(destination/'conditions.json',{'version':'shipping-conditions-v1','checks':checks})
 save(private/'truth.json',{'canonical_mapping':truth,'variant':variant})
 save(private/'lineage.json',{'origin':'DOI:10.17632/pf2w725pw3.1' if source else 'synthetic','selected':lineage,'preserved':['product/size identity structure','size','unit'], 'simulated':['identifiers','contracts','quantities','dates','stock','production','quality','shipping','business rules','approvals']})
 manifest={str(p.relative_to(destination)):hashlib.sha256(p.read_bytes()).hexdigest() for p in destination.rglob('*.json') if private not in p.parents}
 save(destination/'manifest.json',{'version':'manufacturing-v1','as_of':AS_OF,'files':manifest,'real_material':'PARTIAL' if source else 'NOT_USED'})
 return manifest


if __name__=='__main__':
 p=argparse.ArgumentParser(); p.add_argument('destination',type=Path); p.add_argument('--source',type=Path); p.add_argument('--variant',choices=['repairable','missing','ambiguous'],default='repairable'); a=p.parse_args()
 print(json.dumps(prepare(a.destination,a.source,a.variant),indent=2))
