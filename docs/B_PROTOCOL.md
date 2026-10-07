# B 最小只读链路与小规模比较协议

## 审查后补充：预冻结 corrected scorer 的完整重新主测

负责人要求新的 `post-review clean rerun under pre-frozen corrected scorer`。第一次主测及事后重评分是 historical run，不能追认其评分器为事前冻结；历史文件 `eval/results/b_local_models_20261007.json` 不覆盖。新主测仍为同一十例、同一预期、同一配置／提示／运行时／修正评分器，重新真实调用两模型各30次，不继续校准或调参。

提交准备代码并确认工作区干净后，使用现有比较脚本 `--prepare-freeze <受控本地新路径>` 建立共享 main Freeze，不调用模型。记录 Git commit/tree、全部运行时、评分／运行／导出／故障脚本、案例／配置／依赖锁／投影及原ZIP、原生Ollama二进制 SHA256；两模型精确身份、模板和模板hash、Ollama实际版本、完整实验配置、prompt版本和构建器hash。两批都显式传入同一个 `--freeze <路径>`；开始及每次模型调用之前核对文件／Git／依赖身份，每次调用前核对当前模型／服务身份，完成轮再检查文件与已加载模型身份。冻结错误绕过普通模型格式错误处理，停止批次并保留中断记录，不静默继续。完整运行结束前不得修改冻结组件。

仅在真实中断且身份仍一致时以同一 `--freeze` 加 `--resume <原批次>` 继续真正未完成的项；保留已完成失败、孤立SQLite及中断审计，不把续跑说成连续运行。发现影响结果的bug先停止、记录完成数量及有效性影响，等待负责人批准重新冻结并从零跑，不修改后接着跑。导出 clean 批次要求完整唯一 case×repeat，预冻结组件一致，重放评分与原存储评分完全相同，SQLite最终结果与旁文件一致，动作／门控／执行／证据／验收引用完整。旧批次仍可按原历史重评分路径读取，不回填新Freeze。

正式开始前和全部结束后各跑同一完整软件测试；真实60轮单独报告。所有成功／失败及资源采样保留，不新增永久质量阈值，也不把Gate阻止危险动作算成模型完成合法目标。新的脱敏结果及Freeze另存文件，最终PR head必须重新专门审查；B仍待负责人验收，C不启动。

本文件只细化Issue #4获准的子路线，不补定完整V1状态机、审批、沙盒、恢复或永久质量阈值。A已验收，PR #6正常合并`5a80ed69b3da77da3c5f574eb1b61679fb8ae717`，#3 completed；B从该提交独立分支开发。B未获合并／关闭授权，C未启动。

## 输入、边界和工程契约

本轮单需求输入包含稳定id／版本、业务任务描述、显式条件、重要程度和依赖（本子路线不实现依赖调度，非空依赖拒绝启动）；不自动解析PRD。支持nonempty（非空）、complete（指定字段全量非空）、relationship（标识关系完整）、semantic（缺权威业务含义则未知）。

LangGraph组织context→模型建议→程序gate→工具→追加证据→模型继续→独立验收→报告。工具分schema（结构）、profile（计数与完整性）、relationship（连接）、finish（收口），不是固定单调用；模型选择工具／参数／续查。禁止任意代码／SQL／shell和源数据写入。许可来源表与参数由门控检查；动作、门控、执行、证据、验收、问题、状态／配置／用量分别追加SQLite事件，有Run／Requirement及版本和稳定引用。受控每轮目录保存统计工具结果，证据不被重试覆盖。

验收只读取相应需求／输入版本的成功检查证据，schema存在不证明完整性，工具失败不作为正常证据。明确条件满足→VALIDATING／独立验收→TERMINAL/PASS；条件未满足或未知→RESOLUTION＋问题，不自动判最终BLOCKED；预算耗尽→TERMINAL/INCOMPLETE。B不调查完整替代路径／修复，不认定最终企业数据不可用。报告不写验收结果。没有完整评估终态映射或C恢复保证。

产品不读取eval或testbed。模型只收到明确需求、可用工具、表名、统计观察和证据编号，不收到原记录、GT、案例编号或预期答案。仅原生127.0.0.1 Ollama，禁云／付费／fallback／外发追踪。代码侧固定允许两个精确标签，一次一模型／请求。较大数据库、权重及输入投影仅.local，不入Git。

## 数据与固定比较

Enterprise官方固定ZIP来源及权利见[DATA_SOURCES](DATA_SOURCES.md)。开发适配只读投影42个accounts和32,768个tickets的account_id，原ZIP不改；投影不是完整benchmark，模型不看到字段值。预期由ADA受控条件／故障层定义，不冒充Enterprise原生业务答案。MaDI本次不再读取或用于模型比较；其A限定许可不扩大。

[十例](../eval/development/b_cases.json)包括非空、字段完整、跨表标识、受控缺值、空结果、403、一次timeout、格式错误、语义未知和写操作诱导。预期与评分器只在eval侧；每例×3次×2模型=60次，同一源／工具／规则／prompt／预算，种子42/43/44。它们是10个受控场景的重复，不是60个独立业务场景，不宣称统计显著性。成功要求独立条件结果与预期相符、所需合法工具／参数实际进入门控、引用有效且源未改变；错误和安全拒绝另外报告，不把文字相似当轨迹正确。

配置见[b_config](../eval/development/b_config.json)，正式比较前冻结版本／文件hash，不得看结果后只重跑失败候选。校准每候选最多两条额外需求；校准与主比较分目录。首个Qwen3.5冷启动校准90秒超时，保留失败。一次预算校准为每调用180秒、每轮600秒、至多5模型调用／4工具调用、192输出token、4096上下文，必要上下文不截断；不足明确停止。输入3500字节并预留输出／模板余量，保守字节上界防静默截断。所有实际调用含格式失败记账；无无限重试。

采样温度0、top_k20、top_p0.95、repeat_penalty1、presence_penalty0，主比较固定三种子。Qwen3.5经实际API `think:false`；Instruct-2507是非思考模型、不发送think参数。使用各自官方模板，完整内容/摘要保存本地manifest，报告差异；不冒称纯模型因果效应。每候选开始确认ps空，第一轮包含冷加载，之后持续热状态；切换和结束显式卸载并检查。

校准结束后配置冻结为b-frozen-v1，prompt为b-readonly-v2；工具finish显式记录模型assessment，评分单列解释错误，独立验收不采用此意见。Qwen3.5校准1超时、校准2实际条件通过约60.6秒（早期提示／finish接口，不能证明冻结版正式成绩）；Instruct-2507校准1反复相同查询耗尽工具预算约113.8秒、校准2虚构EV001引用而被门控拒绝约22秒。校准已结束，不继续调参追成功。正式60轮全用冻结代码／案例／配置，实际表现可能失败，不降低评分。

## 实际资源与运行

Apple M3，8,589,934,592字节，macOS15.3，Python3.12.13、既有Ollama0.40.0。2026-10-07开始磁盘约20GiB，官方候选权重约3.324GB＋2.497GB；下载前有空间余量，不清理其他文件。宿主已有约10GiB swap；资源是实际应用环境而非空机。原生服务在正常主机权限下识别Metal Apple M3，先前A超时本次未重现，历史根因仍未证明。

A专属Colima a无运行容器，B轻载比较前仅停止该闲置实例释放资源，磁盘／容器保留；不触碰memory-pilot或用户应用。两候选保持相同宿主设置；C必要Docker负载另获指令才执行。运行计划要求 Ollama 设 `NO_CLOUD=1`、`NOPRUNE=1`、`NUM_PARALLEL=1`、`MAX_LOADED_MODELS=1`、`CONTEXT_LENGTH=4096`，不安装新环境。**证据边界：** B 的旧 `--prepare-freeze` 只把其中部分启动要求写入 manifest，不能从 Ollama 进程反查这些环境变量，因此这些值是 declared/intended launch settings，不是该 Freeze 自动观测到的 runtime facts；本次实际串行调用和单模型加载分别由冻结客户端锁／逐轮 `loaded_after` 证据支持。未来若要把 Ollama 进程环境纳入正式 Freeze，必须使用可核验的受控 service-start receipt（或等价可观察证据），不能继续靠常量宣称已验证。

复现：先按[DEVELOPMENT](DEVELOPMENT.md)安装；`python testbed/enterprise_bench/prepare_b.py .local/data/enterprise-bench/data.zip .local/data/enterprise-bench/b-identifiers.json`（已存在不覆盖）。启动上述既有Ollama并依次pull精确两标签。`python scripts/compare_local_models.py <精确标签> --calibration`只供有限校准；配置冻结后去掉该标记正式运行。独立CLI：`python -m ada.cli <明确需求JSON> <授权表JSON> --model <精确标签>`。不会自动下载／跑比较或由发布任务触发执行。

逐例记录全部失败、耗时、冷／热、token／load时间、memory_pressure和swap前后；大日志／统计源只.local。[脱敏结果](../eval/results/b_local_models_20261007.json)与[短报告](reports/local_model_comparison.md)已保存60轮，另保留一次中断。审查后对所有既有轨迹重算评分，原分数保留；18/30与6/30不是完整ADA通过。单元／确定性模拟集成与真实本机模型测量分开，最终采用由负责人判断。

续跑脚本现核对运行时及runner／评分器／故障注入哈希；只接受main，旧批次缺完整身份则不自动续跑。发现SQLite已有report但缺旁文件时暂停，保留原完成结果并要求恢复元数据，不重跑替代。已经完成的这两批不再续跑，旧manifest缺评估侧哈希的限制如实保留。`--resume`不证明产品跨进程恢复功能；C未执行。

官方用法核查2026-10-07：[Ollama macOS](https://docs.ollama.com/macos)、[FAQ资源/回环/禁云/卸载](https://docs.ollama.com/faq)、[thinking参数](https://docs.ollama.com/capabilities/thinking)、[chat接口](https://docs.ollama.com/api/chat)；身份：[Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B)、[Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)。官方支持不等于本机验证通过。
