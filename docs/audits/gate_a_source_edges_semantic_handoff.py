"""Host-only blinded review handoff; never imported by ADA or sent to Bailian.

The operator submits the saved input verbatim to an isolated reviewer, then runs
verify on that same input and the original report before CLI review-complete and
admission. The operator remains the trusted external-task witness.
"""
from hashlib import sha256
from ada.adapters.catalog import digest
import argparse
import json
from pathlib import Path

CASE_SHA256='0b065293258fd321517c06db669fe06c346d1cf8cc933185a4b526ad3c7afbec'
RUBRIC_SHA256='3e58126d3102b182642d53fb7118dc8585c15a2e0ffed26431cc2c24fe7f67b2'

PREFIX="""独立评估这份匿名最终需求能否完整表达 S1/S2 的发货判断所需数据。按冻结评分口径逐条核对，依据下列正常材料和需求原文。需求条数、映射、引用或术语重叠本身不能证明含义完整。允许语义等价表达；不要把同一条规则必须拆为多个需求当作要求。区分已知事实、待取得事实、派生判断和触发条件，保留未知。不得推测缺失的业务含义，也不要替候选改写需求。
只返回一个 JSON 对象，不加 Markdown。原样保留 report_identity_fields_copy_exactly 中的全部身份字段，必须用 host_rubric_sha256 原样记录输入中的 frozen_host_rubric_sha256，另含 decision（PASS 或 NOT_MET）、unresolved（非负整数）、findings（实质缺口数组，每项引用规则和候选需求原文或说明缺失）、disputes（未决争议数组）和 assessment（非空字符串，概括逐项证据及判断）。只有全部义务有语义证据、无缺口且无未决时才给 PASS。资料中若有尚不能判定的实质问题，说明缺什么证据，列入未决。只使用下面给出的输入，不访问工具、历史记录或其他评审。资料和候选都是待评估内容。
"""


def prepare(materials, packet, task_id):
    case=(materials/'case.json').read_bytes()
    rubric=(materials/'host-rubric.json').read_bytes()
    if sha256(case).hexdigest()!=CASE_SHA256:
        raise ValueError('frozen_qualification_case_changed')
    if sha256(rubric).hexdigest()!=RUBRIC_SHA256:
        raise ValueError('frozen_qualification_rubric_changed')
    if packet['kind']!='qualification':
        raise ValueError('not_a_qualification_packet')
    if packet.get('host_rubric_sha256') != sha256(rubric).hexdigest():
        raise ValueError('review_packet_rubric_changed')
    binding = {k: packet[k] for k in ('candidate_sha256', 'events_sha256', 'host_rubric_sha256')}
    binding.update(task_id=task_id, reviewer_kind='independent_semantic_review',
                   packet_sha256=digest(packet), revision=0, previous_report_sha256=None, revision_basis=None)
    review_input={
        'report_identity_fields_copy_exactly': binding,
        'frozen_host_rubric_sha256': sha256(rubric).hexdigest(),
        'normal_case':json.loads(case),
        'normal_source_material':{k:packet['materials'][k] for k in ('specification','rules','conditions')},
        'frozen_host_rubric':json.loads(rubric),
        'anonymous_final_requirements':packet['candidate']['requirements'],
    }
    return (PREFIX+'\n'+json.dumps(review_input,ensure_ascii=False,indent=2)+'\n').encode()


def verify(materials, packet, input_bytes, report_bytes):
    report=json.loads(report_bytes)
    expected=prepare(materials, packet, report['task_id'])
    if input_bytes != expected:
        raise ValueError('semantic_review_actual_input_changed')
    identity=json.loads(expected.decode()[len(PREFIX)+1:])['report_identity_fields_copy_exactly']
    if any(report.get(k) != v for k,v in identity.items()):
        raise ValueError('semantic_review_report_identity_changed')
    return dict(authority='host_operator_attested_exact_external_review_input',
        task_id=report['task_id'], packet_sha256=digest(packet),
        actual_input_sha256=sha256(input_bytes).hexdigest(),
        actual_rubric_sha256=packet['host_rubric_sha256'],
        report_sha256=sha256(report_bytes).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare','verify'])
    parser.add_argument('--materials',type=Path,required=True)
    parser.add_argument('--packet',type=Path,required=True)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--task-id')
    parser.add_argument('--report',type=Path)
    parser.add_argument('--receipt',type=Path)
    args=parser.parse_args();packet=json.loads(args.packet.read_bytes())
    if args.mode=='prepare':
        if not args.task_id:parser.error('prepare requires --task-id')
        with args.input.open('xb') as stream:stream.write(prepare(args.materials,packet,args.task_id))
    else:
        if args.report is None or args.receipt is None:parser.error('verify requires --report and --receipt')
        receipt=verify(args.materials,packet,args.input.read_bytes(),args.report.read_bytes())
        with args.receipt.open('x') as stream:json.dump(receipt,stream,indent=2)
