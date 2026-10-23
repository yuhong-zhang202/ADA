> 2026-10-23 最新授权：按[收尾方案](GATE_A_CLOSEOUT_PLAN.md)继续，阶段累计预算提高至 **¥20**，保留历史用量与未知预留；Plus 不满足有限验证要求时切换固定 Max。新增窗口累计最多28run/340请求。v23已应用原总账，run26有限Plus验证完成8条款修订后因纠错上下文超限停止，独立语义诊断NOT_MET；详见[run26](reports/gate_a_run26.json)。修复和复审后按既定窗口切Max；下文v22及¥10条款为历史记录，不应作为新运行命令直接执行。

# Gate A 运行与证据边界

授权和验收条件：[Issue #30](https://github.com/yuhong-zhang202/ADA/issues/30)。本轮不是目标 Agent 开发，模型没有 PASS/FIXED 或生产写入权。

正式流程先由模型分析完整说明书，再按输入条款顺序追加完整需求及分析承接；程序保留此前定义，限制总量40项，并公开每批可用名额；为后续条款保留名额且检查阶段。全条款完成后才发现数据源，后续调查仍由模型依据观察决定。正式manifest采用field_pointer_v2：模型以requirement_id/field/index选择1～8个同条款字段，程序提取对应完整原文并保存引用快照；index=null引用完整非空字段（列表或标量）；整数index从0开始选取单个列表条目。修改引用内容或位置时需显式更新，否则拒绝。排除项由模型说明理由、程序附原条款全文；仍需独立审查是否成立。失败提议在下一上下文标为未接受；普通成功动作清除失败反馈。若重复材料造成投影超限，先进行无损去重，仍超限且当前阶段允许读取工具时，才为细化提案提供被拒候选哈希与分页索引，原件完整保留在checkpoint。现有 `read_requirement` 分别返回已接受定义与标为未接受的候选片段；读取片段不清除原失败。上下文只携带最近候选片段，其他片段可重读；宿主的完整阅读/版本证据不删减。该行为不修改候选内容、不提高输入限额、不授予执行或验收权。结构承接检查不代表独立语义验收。

## v23 独立评审与正式入口

当前收尾方案见 [GATE_A_CLOSEOUT_PLAN.md](GATE_A_CLOSEOUT_PLAN.md)。v23 代码检查与专门审查完成后，先 `gate-a amend-plan --apply` 原位升级原总账，再用原环境和候选父运行执行 `--model plus --budget-window plus_validation`。所有旧运行、用量和 UNKNOWN 预留保留。Max 仅能用 `--model max --budget-window continuation`，并提供 `--selection-record` 与 `--selection-evidence`；程序校验本轮 Plus 的实际已结算请求、切换理由、证据哈希和精确模型价格。选择记录只在宿主使用，不送入业务模型。

新候选运行先通过原 Gate 重查父模型选择的只读查询，全部观察核对一致后才做一轮完整条款复核。不是固定案例调查路线；不复制旧批准或验收。没有可重查查询的父候选在发送前拒绝。

方案对齐后，正式运行在沙盒前返回 `WAITING_INDEPENDENT_ACCEPTANCE_REVIEW`。这是可恢复检查点，不是数据缺失或 Gate A 通过。操作员使用以下零模型调用入口交接：

```sh
python -m ada.cli gate-a review export --environment .local/gate-a/environment-v4 --run-id RUN_ID --output NEW_PACKET.json
python -m ada.cli gate-a review candidate --environment .local/gate-a/environment-v4 --run-id RUN_ID --mappings MAPPINGS.json --output NEW_CANDIDATE.json
python -m ada.cli gate-a review begin --environment .local/gate-a/environment-v4 --run-id RUN_ID --candidate NEW_CANDIDATE.json --task-id REVIEW_TASK
# 实际完成独立评审并检查原报告之后，才可登记；摘要由宿主从原报告计算。
python -m ada.cli gate-a review complete --environment .local/gate-a/environment-v4 --run-id RUN_ID --task-id REVIEW_TASK --report REPORT.json --report-sha256 VERIFIED_SHA256
```

评审必须检查完整说明书的需求质量及深验条件到程序检查的充分性。每项映射包含 `condition_id/check_ids/basis_refs/reason`；无法支持时保留空检查集合，不能以泛用检查编号冒充覆盖。报告包含已登记的 `task_id/candidate_sha256`、`reviewer_kind=independent_semantic_review`、`decision=PASS|NOT_MET` 及 `findings`。PASS 必须无未解决发现。登记是操作员对真实独立任务完成的确认；文件哈希不证明语义，也不防御能改宿主代码的攻击者。仅有模型 JSON 或一份未登记报告不授予验收权。

随后以同一模型、窗口及版本 `--resume RUN_ID --execute`，宿主冻结已评审计划，计算修复前检查，再执行批准的 Docker 变换和容器外验收。`REQUIREMENT_ACCEPTANCE_COMPLETE` 只在实际产物全部深验条件通过后产生；`whole_target_ready` 仍为 false，未评估能力不会被算成就绪。

## 获取与准备

使用锁定 Python 3.12 环境（`uv sync --locked --group dev`），然后：

```sh
PYTHONPATH=. python testbed/manufacturing/acquire.py .local/gate-a/source
PYTHONPATH=. python testbed/manufacturing/prepare.py .local/gate-a/environment-v4 --source .local/gate-a/source
```

已存在的固定environment-v4无需重建或覆盖。只取 3 份已固定官方哈希的必要文件。原始文件只读、Git 忽略。`sources/` 为受控可发现数据；`evaluation/` 是离线来源链与真值，ADA 和模拟负责人不能读取。缺失的制造资料明确模拟。`--variant missing|ambiguous` 只用于负例，不改主例或真值标准。

## 调用前冻结与正式运行

代码必须干净且已提交；首次运行前复核官方价格、授权、Docker、数据许可、源哈希、出站白名单和预算。`PLAN v22` 固定最多 26 runs/293 calls/¥10（全部含历史），所有角色与重跑共用；有确定预留上界的未知计费保留全额占用后可继续。单请求等待180秒，自动重试0。总账路径由 `git --git-common-dir` 定位，不提供 CLI 重置／替代路径。每个 run 固定完整源/说明书/条件/模型/代码 Manifest。

专门Review及检查通过后，先用下文`gate-a amend-plan --apply`把有限v22写入原账本（零模型请求），不另建账本。然后在同一 shell 加载凭据并启动；不打印文件或完整环境：

```sh
set +x
source "$HOME/.config/ada/dashscope.env" >/dev/null 2>&1
set +x
if [ -n "${DASHSCOPE_API_KEY:-}" ]; then printf 'PRESENT\n'; else printf 'MISSING\n'; exit 1; fi
export DASHSCOPE_BASE_URL="https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
PYTHONPATH=src python -m ada.cli gate-a --environment .local/gate-a/environment-v4 --continue-candidates ed3b120fae64436c9b6ad75fe3672653
# 上一命令只作零调用前置检查；检查通过后正式运行：
PYTHONPATH=src python -m ada.cli gate-a --environment .local/gate-a/environment-v4 --continue-candidates ed3b120fae64436c9b6ad75fe3672653 --execute
```

凭据只存在宿主进程；Docker CLI 通过白名单新环境启动，无 API Key。使用 ADA 专用 socket、固定 Alpine digest，无网络、非 root、只读输入、8 MiB 输出卷、资源与时间上限。模型提议基于权威源的 identity view，host Gate 批准后运行固定通用变换，不执行模型任意宿主代码。

当前输入token硬上限61440；输入预算不足在发送前停止，不以实际平均费用代替预留。调查阶段省略未主动读取的未评估条款分析，但完整检查点不变；通过read_requirement可读回完整定义及该条款分析，Host仍校验全部引用。

同代码/依赖/源/条件/授权版本下 `--resume RUN_ID --execute` 可继续一致检查点。已结算请求按相同 ID 重放不重发；同一 run 仅允许一个进程持锁；已完成 run 重新读取产物验收，缺失或变化撤销当前通过状态；沙盒执行是否完成不明时拒绝重做并保留半成品。输入/批准改变拒绝旧恢复，技术修复需新 run/Manifest，保留旧证据，阶段预算不重置。

## 完整候选续做（实现与离线验证完成，真实验证待有限窗口）

`--continue-candidates PARENT_RUN_ID` 与 `--resume` 互斥：创建新运行，从同一原总账内终止父运行的 SETTLED 原响应逐次重建完整候选及追踪，不复制失败提议、审批、产物或验收。父输入、说明书和批准深验范围必须相同，数据库只读并持锁核验。首版明确拒绝格式修复历史、嵌套续做和非 legacy 父复核模式。

子运行从全部8条款重新复核开始，`counterexample_host_disposition_v1` 在现有复核次数内分别检查必要性、充分性、业务结果与数据就绪是否混淆；每项最多250字符，仍是模型自评。随后程序通过现有Gate重执行父模型实际选择的只读查询，严格比较观察摘要并生成本轮新证据。新调查仍由模型决定，调查后修订、新计划与负责人批准、Docker产物和容器外验收均须重新完成。导入记录仅说明候选来源，不进入计划的数据事实依据；外部审计独立核查子产物，明确不把父来源链接当已独立证明。

```sh
# 仅零API前检；须先完成审查及原账本v22登记，不能凭此命令追加付费轮次。
PYTHONPATH=src python -m ada.cli gate-a --environment .local/gate-a/environment-v4 --continue-candidates ed3b120fae64436c9b6ad75fe3672653
```

[v22固定窗口](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6371356885)最多新增1run/17请求，ADA14、负责人2、格式修正1共享这17次；不从头重做起草。每次仍须完整预留¥0.188496，不能据17次上限承诺剩余金额足够全部调用。正式执行须完成代码专门复审、写入原总账及运行前检查；批准范围内自主推进，¥10累计帽不变。成功续做后用新子运行ID `--resume`，要求同版本代码/Manifest，并再次核验父候选摘要；不会把旧计费或旧接受状态重新起算。

## 软件测试、真实容器和模型评估分开

```sh
PYTHONPATH=src:. python -m pytest -q tests/unit/test_requirement_pointers.py tests/integration/test_clause_drafting.py tests/unit/test_requirement_trace.py tests/unit/test_gate_a.py tests/integration/test_gate_a_route.py
PYTHONPATH=src:. python scripts/gate_a_docker_probe.py --environment .local/gate-a/environment-v4 --output .local/gate-a/docker-probe
```

测试中的 scripted model / deterministic owner 明确是替身，不能证明自主调查质量。Docker probe 实际变换和外部验收，但调用方仍为确定性程序，不能冒充真实 LLM E2E。正式结果只从 `acceptance` 的实际数据检查生成；语言模型的解释或负责人自然语言不能签发通过。当前未评估能力保持 coverage 状态，不计作数据缺失。

正式运行产物留在 `.local/gate-a/runs/RUN_ID/`：SQLite checkpoint/events、获准输入、独立 sandbox attempts、before/after acceptance、report。每次报告保留按内容哈希命名的快照，`report.json` 原子更新为当前结果。报告不能替代原产物，源/条件与产物哈希用于指定版本复核。历史失败和不明费用保留，费用是按量估算，平台账单另核。

交付前对全部 GA-AC-01～10 分项报告、提交六栏 PR 并完成专门 Review；不自动合并或关闭。单次闭环不代表稳定性或生产资格。


## 历史真实阻断（2026-10-20；继续规则已由下方新授权修订）

首次正式请求 `1d777451f3774261a53707a6ef0511d8:ada:0` 在 30 秒后超时，未收到模型结果或 usage。总账保留 UNKNOWN 及 ¥0.114768 的最坏预留；这不是平台实扣。共享全阶段总额仍 ¥10，所有新请求已停。不能换运行目录或工作树绕过，也不发送连通性探测。需要平台请求／用量记录核清状态与实际费用；没有这些证据不能将 UNKNOWN 改为 SETTLED。详见[失败收据](reports/gate_a_run1_blocked.json)和[逐项交付报告](reports/gate_a_issue30.md)。


## 正式环境固定与计费核对入口

正式入口同时核对代码内 `APPROVED_ENVIRONMENT` 和说明书／规则／条件摘要，当前对应 environment-v4。自造 manifest 即使自洽，也不能替换已审查范围；本地数据负例使用测试入口。该固定仅约束授权数据版本，不规定模型调查顺序或把 GT 放进上下文。改变业务规则、权限或验收条件需要重新取得对应授权和审查，不能只改 manifest。

取得并人工核对真实平台导出后，操作员才可准备 `record.json`（不含密钥），字段为：`request_id`（原阶段请求ID）、`usage`（整数 input_tokens、output_tokens）、`charged_cost_micros`（实际人民币微元），以及 `evidence`。后者必须包含 provider=`aliyun_bailian`、provider_request_id、model_id、record_sha256（原导出SHA256）、reference、verified_by、verified_at（带时区）、disposition（billed 或 not_billed；not_billed 要求用量和费用均0）。该结构是操作员核对记录，不声称自动验证了百炼账单真实性。

```sh
# 不加载模型凭据，不发送模型请求；先核对所选请求和导出哈希：
PYTHONPATH=src python -m ada.cli gate-a reconcile --record record.json --provider-evidence provider-export.json
# 仅在真实平台证据和用量已人工核对后写入阶段审计记录：
PYTHONPATH=src python -m ada.cli gate-a reconcile --record record.json --provider-evidence provider-export.json --apply
```

入口还会经认证核对原运行绑定的 GitHub 授权；导出只在本地读取和取哈希，不上传。核对后状态为 RECONCILED，保留原错误、操作员证明、平台证据摘要和时间；实际费用计入同一阶段总账，无响应的原请求仍不能重放。实际费用超限仍阻止新调用；同一核对记录可幂等提交，不能覆盖成另一套数字。一个平台请求ID或单请求导出哈希只能用于一个阶段请求，重复证据不能解除另一条 UNKNOWN；并发写入在同一数据库事务内互斥。此入口不暴露给 ADA／模拟负责人，也不会推进原业务运行。**当前真实 UNKNOWN 尚无平台记录，未执行任何实际核对写入。**


新版本实际发送从预留前到结算后持有同一阶段的操作系统互斥锁，崩溃由系统释放。PENDING 核对须同时满足：账本记录该请求使用了该锁协议、核对进程确实拿到排他锁、平台用量证据已人工核对。事务记录原PENDING及锁证明；正在发送时核对被拒绝。不用超时或PID猜测发送进程已死。旧版本缺少锁协议记录的 PENDING 拒绝自动恢复，需要另行查证；当前唯一真实请求已经 UNKNOWN，不属于该历史情形。报告发布使用唯一临时文件名，旧遗留临时文件保留且不阻断新报告。

## 2026-10-22 负责人批准继续

[授权补充](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6349505432)：取消未知计费必停，允许实现方自行判断，累计总额仍为¥10。采用原总账、保留全部请求/运行和原计划；不采用重置。

`gate-a amend-plan --apply` 是操作员入口，认证读取固定 Issue 和补充评论摘要，在发送排他锁内写入计划修订及历史，再切换 v2。此前旧进程会因计划变化停止。该入口不发送模型请求，不改变任何旧请求状态或费用。修改后的有限计划为：6 runs、72 calls、同一 token/人民币上限，180秒响应等待，自动传输重试0。未知 timeout/network/无用量等响应仍保留预留；PENDING、用量超限、身份异常等不能保证安全费用上界的请求仍拦截。旧 UNKNOWN ID 不重放，新运行独立记录。

```sh
PYTHONPATH=src python -m ada.cli gate-a amend-plan --apply
```

这不是平台费用核清。实际账单未知仍明确展示；不得将保守预留写为实际费用。发起前预留、跨角色累计、重复请求保护及¥10硬限继续生效。

### 真实调用诊断后的上下文合同

发现源前不提供目录或验收条件；成功发现后把该普通企业目录、规则和验收合同保留在受控上下文中，避免随最近两条观察滑出而遗忘。全量证据仍在checkpoint；输入超限时仅缩减重复行样本并显式标记省略，仍超限就停止，不静默截断业务规则。完整需求定义不因not_evaluated而省略。未请求负责人前的工具合同错误最多纠正一次；一旦负责人调用或沙盒副作用发生，错误仍停止并保留轨迹。

模型使用程序分配的短证据引用E1/E2，宿主只精确映射已存在证据到正式UUID；未知引用仍拒绝。调查后必须先提交完整refine_requirements，再进行计划批准；原需求事件和修订版本保留，不能删除原需求ID，不把LLM自查当独立验收。跨版本技术修复使用新run，不以旧检查点伪造新代码运行结果。

Qwen3.7-Plus原生JSON Schema限定动作外层必填字段、公开工具参数键和当前证据引用；宿主仍独立解析/门控，不信任供应商遵守声明。Schema也计入输入token保守预留；不移除输出上限，不自动补齐缺字段或无限格式重试。来源：[官方结构化输出](https://help.aliyun.com/zh/model-studio/qwen-structured-output)，2026-10-22核查。

### v3输入容量修订（2026-10-22）

[同预算技术修订记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6350128638)：严格Schema增加输入字节；下一次调用前冻结输入32768字节/34000 token，上界每次¥0.133616；72次全部满额为¥9.620352，累计仍硬限¥10。最多8 runs含历史，每run24次/ADA22次、工具40、沙盒1、180秒、自动重试0不变。v1/v2原计划保留在迁移历史，不清空费用、token、次数或run。输入上界调整后所有上下文与完整payload均验证能装入预留。

### v4有界格式纠正与范围保护

[执行记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6350255273)：每run最多1次针对已结算invalid_proposal的模型格式纠正，跨角色共同占用原调用次数/token/¥10。固定`:format:1`请求ID及账本查询防止重启增加额度；已成功结果重放不重发。原tool/parameters若可解析则不得变化；程序不会为模型补字段。其他模型/传输错误不走此纠正；传输重试仍0。供应商原生Schema仍保留，但实测有遗漏，宿主校验是必需的。需求修订保留旧ID的coverage和条款绑定，新增deep需求不得越出原deep条款集合；所有版本保留，语义质量仍需独立复核。


### v5 最后一次有限技术修订

[固定记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6350915251)：前8轮57次，原72次剩15次，仅增加第9个run以使用剩余调用；共同¥10、全部token/重试/输出预留保持。不再因普通失败自动提高限制。初稿deep范围也由CLI的Issue授权S1/S2绑定，其他能力完整推导但未评估。错误反馈包含工具名；旧调查证据统计持续可见、未评估定义完整保留，必要时显式省略旧样本，原证据不改。


### 当前运行状态与需求合同v2

历史v5的9run已用尽（60/72请求）；负责人随后明确授权自动推进，当前v6有限窗口见下文。不得通过换目录/重置账本或修改旧Manifest绕过。

`readiness-action-v2`：refine_requirements的requirements是显式更新集合，包含所有deep需求的完整修订；省略项由程序原样保留，不是全表替换，已有coverage/条款仍不能变。模型接收全部deep的完整定义；仅not_evaluated需求使用明确标记的有限摘要，其完整定义与版本留在checkpoint。不同调查过滤器/键/关联目标的统计分别保留，检索索引含参数；重复同查询可以去重，旧未知参数不猜。样本省略显式标记，不删除源数据/定义。当前阶段工具说明与原生Schema同步，只省略不可用动作；refine共享的完整条目合同仍提供。逐ID范围约束不在原生Schema重复，宿主严格校验不变。73项定向回归通过；实际18需求/6deep的13步离线轨迹最大预留33586<34000，20条边界为32700<34000。并不保证任意合法长文本装入，超限仍停止。未进行新的真实模型复测，旧run9失败保留。


### v6：负责人再次授权自主推进

负责人已授权自主推进（[记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6351600724)）。v6固定累计10run/84次/¥10，包含已发生9run/60请求；新增窗口最多1run/24请求。原占用¥1.618804（含UNKNOWN¥0.114768）保留，新窗口全额预留后的阶段上界¥4.825588。ca3ddd7复审发现损坏JSON的格式纠正无法核对原参数，现拒绝不可核对的纠正；78项定向回归通过（3.32秒），下一真实运行待前置检查与专门复审。

迁移持有发送锁，在事务内用已有用量估算/未知全额预留加剩余调用最坏费用核查¥10，保留所有计划及请求；每次发送仍独立原子检查总预算。空账本不能直接迁移到84次窗口，避免误用已发生用量的假设。格式纠正只接受可解析原tool和完整parameters对象，损坏JSON停止，不让第二次模型重造需求。单次及每run其他限制不变。


### v7：负责人输出合同的有限修复重跑

[固定记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6352053934)：run10消耗19请求（18 ADA/1负责人）后因负责人结构/身份不合法停止，原失败保留。当前10run/79请求、占用¥2.116822。v7累计最多11run/103请求，即新增1run/24请求，最坏累计¥5.323606；所有单次/run安全与费用规则不变，原未知预留仍保留。负责人输出只允许四个外层字段，业务答复在parameters内；actor复制资料中的id而非role，文档引用位于document_ids，决定仍有approve/unknown/deny三种。83项离线回归通过，不能替代下一真实闭环。


### v8及需求合同v3（2026-10-23）

[有限计划](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6352398983)：run11保留未细分ValueError失败，15次请求均结算，下一请求未预留。累计11run/94请求，估算加原未知预留¥2.522278。v8最多12run/118请求，即新1run/24请求，最坏¥5.729062；不改业务/验收条件，不改模型传输重试0。GitHub授权GET仅明确临时网络/502/503/504/超时最多2次，拒绝/记录变化/畸形正文不重试，始终在模型预留前检查。

readiness-action-v3增加read_requirement(requirement_id)只读原完整定义；已有未评估需求若内容变化，须先读完整当前版本并引用该证据，否则拒绝。省略项仍原样保留，deep完整定义仍持续可见；原版本不变。参数去重仅移除与known_evidence完全一致的重复副本，并保留查找位置。97项回归通过，真实18需求离线最大33631<34000，20需求边界33005<34000；不是任意长度保证。

### 2026-10-23：收紧需求验收声明，专门审查受阻

作者自检确认一个实质缺陷：向需求增加「所有客户已确认最新候选发货日期」这一没有独立检查的条件后，既有检查全部通过仍将整条需求标为FIXED。新增回归先实际失败（FIXED != INCOMPLETE），再修复报告：`data_check_outcome`只表示所列检查的PASS/FIXED；完整需求保持`INCOMPLETE`、`semantic_coverage=UNVERIFIED`，明确待独立语义覆盖核查。完成数据检查的停止原因改为`DATA_CHECKS_COMPLETE_REQUIREMENT_REVIEW_PENDING`。不是把未检查条件删掉或降低验收标准，也未建立完整需求已验收的新证据。98项相关回归通过（3.29秒），包含原真实产物检查、保留失败和新增误放行反例；全部为离线软件测试，不是新的真实E2E。

GitHub旧专门Review仍无完成结果。本地Codex专门Review启动被自动审批拒绝，理由是私有仓库代码向该外部审查服务的外发缺少明确授权；仓库可见性已实查为PRIVATE。没有启动本地审查，没有绕过拦截，已向负责人请求限定本次差异/相关源码/脱敏报告的补充授权，不包含密钥、原始数据或.local。v8记录要求先完成专门审查再重跑，故当前未迁移v8、未发起run12。阶段仍11run/94请求，占用¥2.522278，进度约68%，正式主例与独立完整需求验收未完成。

### 2026-10-23：实际产物字段类型守恒

作者追加自检复现两种误放行：产物confirmed从true变成数字1，或quantity从整数变成同值浮点数，旧Python字典相等仍认为业务字段未改。两项新增测试先失败；现以规范JSON比较完整原记录，外部验证器标识更新为external-readiness-v2，验收条件/源数据/GT均未变。100项定向回归通过（4.05秒）。

对保存的真实Docker probe v4产物独立复核：原哈希不变、23项检查通过；两份改变字段类型的副本均records_conserved=false且passed=false。见[验证收据](reports/gate_a_validator_v2_regression.json)。诊断脚本首次误假设首行有quantity而KeyError，已保留该失败；第二次按实际字段选记录后完成。没有新Docker或模型请求，旧产物不改，不能宣称新正式LLM E2E。专门审查补充授权仍待回复；GitHub既有Review无新增完成结果。进度68%，11run/94请求/¥2.522278占用不变。

### 2026-10-23：run12真实沙盒完成，模型漏验收与v9修复

目标进度76%（里程碑估计，非验收率）。run12=a8d575d89f0d4e0e8d56115532103643，代码13decb0，8项需求/2项deep。实际完成六源调查、质检→生产及发运→订单关联检查、库存状态分组检查、需求修订；第一次方案漏6项检查被拒绝并纠正。18次ADA请求（含一次格式纠正）和1次负责人请求全部SETTLED。首次取得有效受约束负责人批准并在真实受限Docker生成视图，42条业务记录，源只读，容器无网络/Key/socket。

模型随后选择finish而未调用accept_requirements，并作出充分就绪的无效判断；宿主报告保持INCOMPLETE_OR_UNRESOLVED。旧失败见[run12](reports/gate_a_run12_incomplete.json)。单独事后容器外复核真实产物23项通过，源/原产物未改，见[事后数据检查](reports/gate_a_run12_postrun_data_check.json)；它不是原运行内验收，不能补签E2E完成。

作者语义核查仍未满足：深验定义未明确列出指定日期比较的全部业务输入，把planned_dispatch称为准备时间；实时要求无确认依据，多项acceptance仍测试目标Agent行为而非输入数据。6条未评估定义虽完整保留，但较概括，尚无独立语义完整性通过证据。产品仍不签整条自由文本需求PASS/FIXED。

修复：真实产物准备后Harness自动提出accept_requirements，仍经过同一Gate/Executor与证据链，origin=harness且不增加模型调用；暂停恢复先验证，模型额度耗尽仍可完成确定性验收，验证异常停止而不自动重试。不改变源/规则/GT/条件。提示补充领域无关“到期提醒”输入条件示例，避免把Agent行为测试当数据验收，不向模型提供本案例评估答案。

[v9有限计划](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6362690134)待原账本迁移：累计13run/137请求（已有12run/113请求，新增1run/24请求），单次/每run限制不变；112次SETTLED估算¥2.931742＋UNKNOWN预留¥0.114768=¥3.046510，阶段新窗口最坏¥6.253294<¥10。迁移追加拒绝同版本改限制，保留原v5边界测试，避免用同一计划身份改写含义。实际代码复审和新run13尚待完成。


2026-10-23 v10：按负责人自动推进授权，新增有限 1 run/24 请求，保留原总账；最坏总占用 ¥8.271012。完整草案复核在源发现前进行（正式 manifest.requirement_draft_review=true），之后仍调查、细化、批准、沙盒、外部验收；模型复核不证明语义完整。旧 manifest 路径用于历史兼容回归，不重跑旧终态。详见 gate_a_issue30 报告。


2026-10-23 v11：run14有效批准后提议额度停止，无沙盒，费用占用¥4.225066。Harness自动执行已批准方案并强制验收报告；新增源发现前逐条输入依赖分析，不提供评估答案或授予自我验收权。127项回归通过，详见报告和run14原失败。新增最多1run/24请求、累计15run/179请求，最坏总费用¥8.945578，待专门审查；不重置历史。

## 2026-10-23 通用需求追踪修复，v12待专门审查

目标进度仍82%；run15完整需求NOT_MET不变。readiness-action-v6在正式manifest启用requirement_traceability：review_requirements逐项处理模型analysis_items，每项引用同条款需求中的完整条件原文，或用原说明书引文和理由显式排除错误分析。refine_requirements对resolutions/exclusions执行显式更新，省略保留，所有原链接都重新校验；条件消失即拒绝修订。分析、引用和排除理由均属模型候选，结构校验不判语义正确，报告继续INCOMPLETE/semantic_coverage=UNVERIFIED。模型提示明确区分一般需求和当前样本/计划值，未注入本案例答案。

145项定向回归通过（8.01秒）：实际run15无承接记录的复核被拒绝、漏项/重复/假引用/跨条款/截短引文/虚假说明书引文、正常修订/明确排除/暂停恢复后条件丢失、原总账迁移及所有既有回归。初次新测试1失败/142通过，是测试误读后续门控覆盖的last_error；改为核查持久失败事件及未改需求，未放宽功能断言。真实57项分析的容量诊断仅在内存合成扩充需求用于投影检查，最大载荷61286<65536、单需求最多18信息项；不是模型结果或语义通过，源/原轨迹未改。

[v12有限窗口](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6364430595)最多新增1run/24请求、累计16run/202请求。固定模型/价格/token/输出/重试/owner/工具/沙盒/每run¥3.33不变，历史¥4.902036加新增24次最坏¥4.720512=¥9.622548<¥10。PLAN_V11与旧记录保留；先完成专门Review再应用原账本和前检，不因写入计划而调用API。

### 2026-10-23 run21

v17已应用原账本。run21 c88a66535b484931b53c916eca86b205以b606480运行，19次真实ADA请求均结算；首次只分析S1/S2被拒，一次纠正后全部条款分析通过。32项需求及完整引用保存，六源调查、关联检验和深验修订完成，INCOMPLETE_CALL_LIMIT停止；未批准、未进入沙盒/验收。原账本21run/232请求占用¥6.860740含UNKNOWN，无PENDING。run21独立需求审查完成，完整需求NOT_MET（7项P2）、数据就绪UNVERIFIED；只读诊断确认R1–R8修订原样不变、源哈希均未变。下一步修复通用推导与证据修订机制；不把评估答案注入模型，不把结构通过当语义验收。

### 2026-10-23 候选需求逐条复核实现，待专门审查及有限窗口

目标进度82%，run21的7项语义问题仍未验证修复。readiness-action-v12新增可选择的clause_requirement_review：完整草案之后逐条款再检查必要性/充分性，模型提交反例、修改/保留理由及完整定义；程序限制当前条款、保留其他定义、重查全部分析引用与版本。调查后refine须逐项记录condition_reviews并引用本轮已观察的源/规则证据；原样定义只能标retained，不能冒称revised。模型理由/存在的证据引用不是语义通过，报告仍semantic_acceptance=false。

238项定向回归通过（10.56秒），包括暂停恢复、跨条款/失效引用/假修订/缺说明/伪证据拒绝、畸形回复有限纠正及原格式修正账本重放。首次合并测试发现同名模块收集冲突，改为唯一测试文件名后执行通过，没有删除断言。run21只读投影诊断最大50685<61440，源哈希未变；不是新真实运行或语义验收。固定说明书/源/规则/GT/验收条件未改，没有向业务模型提供run21审查答案。

正式manifest暂设clause_requirement_review=false：v17累计21run/232请求，原19次ADA提议上限不足以覆盖复核后的真实路线；须先完成专门审查和下一有限预算窗口，再显式启用并用新run验证，不恢复旧终态。原总账占用¥6.860740（含UNKNOWN ¥0.114768），剩余¥3.139260，无PENDING，本次新增业务API调用0。预算及验收标准未改。

### v18准备：有限调用窗口与逐请求完整预留（尚未应用）

目标进度82%。3e52c81候选逐条复核专门Review完成，无可操作缺陷；v18正式manifest启用该模式。新窗口最多新增1run/32请求，累计22run/264请求，ADA提议29、负责人2、格式修正1共享32；run/requirement调用32、金额仍¥3.33，阶段仍¥10。单请求/模型/输出/价格/重试/源/权限/验收不变。251项定向回归通过（11.45秒），包含真实Adapter发送前预算拒绝、剩余次数但余额不足、保留所有历史和UNKNOWN、旧进程计划失效、空账本/PENDING/金额或模型扩权拒绝。

[已发布有限计划](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6367877438)明确改变窗口资金检查方式：调用次数是有限上限，不保证全部执行。每请求仍先在同一账本中原子预留完整最坏¥0.188496，累计占用加新预留超过¥10就停止、不发送；只释放实际结算的预留差额，UNKNOWN全额保留。最多32次全满¥6.031872高于剩余¥3.139260，不能宣称整个窗口已全额覆盖。迁移只许历史账本新增1run/至多32次，且至少能全额预留一条。

v18预算变更1f42932专门Review完成，无新增可操作问题；准备应用原账本、没有run22；当前仍21run/232请求，占用¥6.860740含UNKNOWN，无PENDING。run21完整需求7项P2仍待真实修复验证。历史段落是对应版本快照，不代表当前开关；不合并、不关闭Issue、不启动Gate B/C。

### 当前：run22复核入口HTTP失败；v19兼容性与恢复修复待审查

目标进度82%，Gate A未完成。run22（3301180a21464a029e8046ff6256359d，manifest15e04d3）完成全部8条款29项草案，9次提议/工具；首次候选复核请求HTTP失败，未产生condition_reviews，未进入调查/负责人/沙盒/验收。终态INCOMPLETE_MODEL_http_failure，9 SETTLED＋1 UNKNOWN；旧HTTP状态未记录，无法补签具体状态/计费为已知。

原账本22run/242请求：240 SETTLED估算¥7.074676＋2 UNKNOWN全额预留¥0.303264=¥7.377940/¥10，无PENDING，剩余¥2.622060。v18已执行并用尽轮次；v19仅准备新增1run/32请求，累计23run/274请求，其余逐请求全额预留、¥10总帽、角色/重试/输入输出/源/权限/验收保持v18不变，余额不足发送前停止，不保证所有32次能执行。[v19有限记录](https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6368524048)。尚未迁移v19或启动run23。

修复：移除官方明确不支持的uniqueItems供应商Schema关键词，保留宿主重复引用拒绝；原生Schema在预留/发送前检查兼容子集，HTTP错误只保留数字状态码、不读错误正文或头。诊断中复现嵌入消息JSON未排序导致检查点重载后请求摘要变化，回归先失败后统一序列化排序修复；原版本和UNKNOWN不重放。原run22上下文重建摘要不等于原载荷，已如实记录，不能凭重建结果认定旧HTTP根因。

315项相关回归通过（12.00秒），覆盖原C3传输、Schema发送前零请求拒绝、恢复账本无重复发送、候选复核及两笔UNKNOWN保留/下一有限窗口。新HTTP事件测试首次误用测试工厂的第五返回值，修正测试夹具后通过，未放宽断言。专门代码Review待完成；run21独立语义NOT_MET仍是最新独立结论，7项P2未验证修复。没有降低语义验收或把审查答案送给业务模型。


## 终态证据审计（只读、零模型调用）

在项目虚拟环境中运行：

```sh
PYTHONPATH=src:. python -m eval.gate_a_evidence \
  --run-directory .local/gate-a/runs/RUN_ID \
  --environment .local/gate-a/environment-v4 \
  --sandbox-root .local/gate-a/runs/sandbox \
  --output NEW_REPORT.json
```

只接受已终止、无未知副作用、版本及事件链一致的运行；输出文件必须不存在。锁、SQLite只读事务、源和产物快照限制并发变化。验证器/合同源码改变时拒绝把新版检查套回旧运行。匹配历史前后检查只证明这些具体检查仍可复现，不证明自然语言需求完整；字段条目和模型选择的检查ID仅作为待审计材料。缺少历史验收不会由新检查补签，默认完整需求语义仍UNVERIFIED、正式结果INCOMPLETE。该模块不调用模型、不修改账本、不能替代Gate A阶段验收。

2026-10-23：v21实际run25在S6因模型变更类别错误而终止，34项需求均未变；独立审查NOT_MET（5 P1/4 P2），见[失败与审查](reports/gate_a_local_review_run25.json)。v22新模式不接受模型的`disposition`或`disposition_origin`字段，由宿主比较完整旧/新版本的规范JSON并写入`disposition_origin=host`。三个反例检查仍由模型提出，语义验收仍为False。旧模式保留，旧失败不改写。两条实际失败回复仅做显式去除旧模型类别字段的[离线结构回放](reports/gate_a_run25_host_disposition_replay.json)，不能视为真实成功执行。


### 2026-10-23 run27 文字载荷契约修复

目标进度75%。Max首条响应7项检查超过旧版250字符上限（最大334），整条拒绝；纠错投影超限后停止，未进行语义验收。新 `counterexample_host_disposition_v2` 将三项检查文本上限统一为800字符，要求一至两句短句；原v1保持250，其他字段、证据、语义与数据验收规则不变。合同升级readiness-action-v13，正式CLI选择v2。184项定向测试通过。原响应未修改的完整离线runtime回放通过S1并可继续S2，输入投影47260/43706均小于61440；原总账/运行/父候选哈希未改。见[run27原失败](reports/gate_a_run27.json)及[回放收据](reports/gate_a_run27_v2_replay.json)。这是程序载荷修复，不证明模型语义合格。专门Review通过后才使用v23已有final_repair窗口；预算及轮次不增加。


### 2026-10-23 run28：实际Max运行与未完成项

目标75%。run28完成8条款复核、34项需求及自主调查细化，但align_plan两次合同错误停止，未批准/未进沙盒。最终需求独立诊断NOT_MET（4 P1/5 P2）；容器外只读审计INCOMPLETE，源未改、没有产物。累计占用¥14.676750/¥20（含UNKNOWN全额¥0.303264），无PENDING，剩余¥5.323250；v23轮次已用尽，停止付费工作。见[运行](reports/gate_a_run28.json)、[独立诊断](reports/gate_a_local_review_run28.json)、[外部审计](reports/gate_a_run28_evidence.json)及[根因与后续边界](reports/gate_a_run28_diagnosis.json)。

公开align_plan描述现明确data_sources必须等于已发现identity检查的source集合，mapping_source是其唯一authority_source；不是将所有发现的表都纳入视图。未改变实际校验、权限、预算、数据或验收标准。非空unresolved仍会在请求负责人前被拒，不能清空未知来通过。修复这一更深的工作流缺口须先区分未查清、真实受阻和不受影响的修复范围，不能仅删掉校验。
