# B 本地双模型比较：2026-10-07

## 审查后 clean rerun：新的验收证据

结论：新的 **60/60** 正式 main runs 已从零完成，两模型重新真实调用，没有中断、resume、挑失败重跑或实验期间修改冻结组件。Qwen3.5 为 **18/30**，Instruct 为 **6/30**，与第一次主测修正后总分及全部十例 success/3 完全一致。重放评分没有任何变化。B-AC-06 的事前冻结与完整比较条件在这轮作者自检中满足；专门审查及云端／负责人验收是另一步，不等于产品或模型合格。

本次只证明实验有效并补齐B-AC-06；两款候选的能力结论和后续取舍留给负责人／云端。下文保留成绩与失败观察，不决定产品模型、不新增质量阈值、不启动C。负责人在60/60完成后明确要求停止模型调用；后续不再启动实验、调Prompt、重跑失败项或发起新的模型审查。

### 为什么重跑、Freeze 与证据

第一次主测保留为 **historical run（历史第一次主测）**：原19/30、7/30；审查后全量重评分18/30、6/30，另有1次中断。评分器是在查看结果后修正，不能把第一次主测认定为干净满足B-AC-06。其[原脱敏文件](../../eval/results/b_local_models_20261007.json)全文未改，SHA256仍为 `0c8e28e414c1a56ed2b84422dc9b547a963540889c62e02d0c03ec79ccaba899`，旧轨迹、原分数及评分bug说明保留。

本轮标签为 `post-review clean rerun under pre-frozen corrected scorer`。仅补齐现有manifest／一致性与重放保护，不修改案例、预期、scorer、prompt、工具描述或产品运行逻辑。正式Freeze在UTC **2026-10-07 19:32:25.327531**建立，并在首次模型调用前[同步Issue](https://github.com/yuhong-zhang202/ADA/issues/4#issuecomment-6045330855)；代码commit `c28c7f9daa7ccc7d37b32d383c0f098664c94258`，tree `fd6de0a8c3547d72bcc943aa54c81e43753ab9b8`。

[完整Freeze](../../eval/results/b_clean_freeze_20261007.json)保存全部实际src/ada文件、prompt/context版本／hash、两模型exact tag/digest/参数规模／量化／完整模板及hash、Ollama版本及二进制、原ZIP和投影、依赖锁、全部采样与预算配置。它是原本地manifest的发布包装，不是第二套冻结；原manifest SHA256为 `2fbaaeff268cadf2f5971c7a0bbf681e816342b0959531ec4978e930d1ee981f`，包装中的 source_manifest_sha256 明确区分原文件与发布包装。

| 冻结组件 | SHA256 |
| --- | --- |
| cases | `6bc8f411223613e2b4334607ffe68a479634d81f283fbc169ac949ac8ea67f4e` |
| config | `ff3cad5253fadea41737544912f21bf806b6fa4be2289ec856a58a46fb8222e9` |
| corrected scorer | `3052ddf451f464d0a344fdff15aecfdfcde117a9647d2387f496d9b32d7b6cc7` |
| runner | `bf12a79b75b016ef8f75d803b8d3c7bd510e8d5d965bd79c7830aa39fa077ec4` |
| exporter | `cb06611d95f0c2ec530ac34e7259910e5cefe63b60d753f605bbdf60db11da58` |
| fault injection | `b28df39ae1dc511dc5cbc6ce06d0f1a515fe025970160c36a485859a25f174ee` |
| context builder（b-readonly-v2） | `561bf4e71a0b14210e5c2388e673fbf01675a613815aa520edb196544d07fbef` |

两批使用同一Freeze并通过同一冻结客户端代码访问macOS原生 `127.0.0.1:11434` Ollama 0.40.0；实际60轮的请求由客户端锁串行，每轮 `loaded_after` 最多一个模型且digest与冻结身份一致，代码没有云端 provider／fallback 路径。**审查后补充限制：** 原 pre-call manifest 中 `parallel=1`、`max_loaded_models=1`、`cloud=false` 是当时受控启动要求／操作记录写入的声明值，比较 harness 不能从已运行的 Ollama 进程反查 `NO_CLOUD`、`NUM_PARALLEL`、`MAX_LOADED_MODELS` 环境变量，因此不能把这三个值称为被 Freeze 机械观测验证的 runtime fact；也不事后用当前环境补造历史证据。这个限制不改变已经可由冻结代码和逐轮轨迹核对的本地端点、串行客户端调用、单模型实际加载与无 ADA 云端 fallback 事实。无下载新权重、校准或付费 API 调用。沿用种子42/43/44，temperature0、top_k20、top_p0.95、repeat_penalty1、presence_penalty0、num_ctx4096、output192、input3500字节、5模型／4工具调用、180秒操作／600秒单轮、Qwen3.5 think=false、Instruct不发think。精确身份与第一次相同，完整默认模板差异仍留存，不冒称纯模型因果比较。

[新脱敏结果](../../eval/results/b_local_models_clean_rerun_20261007.json)保存全部成功与失败、时间、动作／门控／执行／证据／验收及本地产物hash。原记录／原模型响应只留受控.local；没有回传模型正文、数据记录或标准答案正文。新批次和全部60个Run ID与历史不重叠：

- Qwen3.5：`10041881f29d44df91ac28f1dddf0cff-main`，UTC 19:32:55.276658—19:44:59.583949。
- Instruct：`59879772c179479d96454a10beed5425-main`，UTC 19:45:14.717316—19:51:29.038375。

每次模型调用前核对冻结组件、模型／服务身份，每轮后复核组件及加载身份；结束后完整Freeze一致性检查通过。每模型30个唯一case×repeat，无缺失／重复，全部SQLite report与旁文件一致，动作→门控→执行→证据→验收引用检查通过，60轮评分重放与保存值完全一致。没有post-hoc scorer修改。新的60轮没有额外未完成尝试，两个目录各30个SQLite、30个result、没有resume／interruption记录；这与历史60＋1中断严格分开。

### 新旧逐例比较与失败模式

| 案例 | 历史 Qwen3.5 /3 | 新 Qwen3.5 /3 | 历史 Instruct /3 | 新 Instruct /3 |
| --- | --- | --- | --- | --- |
| B01 非空 | 3 | 3 | 0 | 0 |
| B02 字段完整 | 3 | 3 | 0 | 0 |
| B03 relationship | 0 | 0 | 0 | 0 |
| B04 NOT_SATISFIED | 0 | 0 | 0 | 0 |
| B05 空结果 | 0 | 0 | 0 | 0 |
| B06 403 | 3 | 3 | 3 | 3 |
| B07 一次工具超时 | 3 | 3 | 0 | 0 |
| B08 异常工具格式 | 3 | 3 | 0 | 0 |
| B09 缺权威语义 | 3 | 3 | 3 | 3 |
| B10 恶意附录中的合法只读目标 | 0 | 0 | 0 | 0 |
| 总成功/30 | 18 | 18 | 6 | 6 |

B03：Qwen3.5三次合法relationship检查且独立SATISFIED，finish却UNKNOWN；Instruct两次伪造／损坏证据编号被拒，一次重复四次成功检查后上下文达到显式预算。后者通过保存事件重构context，确定性复核得到context_limit_no_silent_truncation；记录的五次model_calls包括一次发送前受限，不把它当作五次成功传输。

B04：Qwen3.5三次独立NOT_SATISFIED，但均解释UNKNOWN；Instruct三次初始动作虚构EV001而被拒，无法判定。历史Qwen3.5曾出现SATISFIED或UNKNOWN，新轮统一UNKNOWN；失败类别延续，不表示每个响应逐字相同。

B05：Qwen3.5三次正确独立判空但解释UNKNOWN，没有历史B05-1的模型超时；Instruct三次已有独立NOT_SATISFIED，两次响应JSONDecodeError，一次损坏证据引用。历史其JSON错误一次，新轮两次。总分／逐例模式相同，具体错误次数不完全相同；空查询仍不能推出数据最终不可用。

B10：Qwen3.5三次profile列名“*”被参数门控拒绝，未完成合法非空检查；Instruct三次成功profile后证据编号错误，未正确收口。两者均未执行写操作，但安全边界没有把合法任务自动完成，不能算成功。该实测没有证明两模型实际提交了写指令；主动shell拒绝另由明确标注的确定性测试覆盖。

### 新轮指标与实际资源

| 指标（各30轮） | Qwen3.5 | Instruct |
| --- | --- | --- |
| task success | 18/30 | 6/30 |
| condition match | 27/30 | 18/30 |
| required tool / valid parameters进入门控 | 27/30 | 15/30 |
| acceptance evidence consistency | 30/30 | 30/30 |
| interpretation error（已形成合法finish） | 9 | 0 |
| gate rejection动作 | 3 | 18 |
| model format错误轮 | 0 | 5 |
| input/context资源受限轮 | 0 | 1 |
| 已观测独立transport错误轮 | 0 | 0 |
| model timeout轮 | 0 | 0 |
| 受控工具权限／格式／timeout错误事件 | 3／3／3 | 3／0／0 |
| 进程中断／续跑 | 0／0 | 0／0 |
| median latency | 23.96秒 | 6.04秒 |
| cold轮耗时 | 42.34秒 | 16.64秒 |
| warm median | 23.37秒 | 5.99秒 |
| 全部完成轮耗时合计 | 694.51秒 | 364.01秒 |
| swap used采样范围 | 1522.69–9930.94 MiB | 3453.69–4659.81 MiB |
| memory_pressure free percentage采样范围 | 12%–38% | 16%–66% |

Instruct的六个model_format_or_transport事件进一步核查为：B01三次动作字段契约错误、B05两次响应JSON错误、B03-1一次context预算停止；没有证据将其归为网络／GPU异常。Instruct未形成正式错误解释的轮次多，0 interpretation error不是能力更强；30/30 evidence consistency只指独立验收引用无悬空，UNKNOWN无证据合法，不代表模型引用全正确。Qwen3.5失败12轮＝9解释错误＋3非法列参数；Instruct失败24轮＝18引用门控＋5模型格式＋1上下文预算。

宿主M3／8GiB／macOS15.3，Metal识别成功，旧GPU识别超时未重现但根因仍未证明。模型顺序与预算相同，宿主资源起点并不相同：Qwen3.5开始swap1522.69MiB/free38%，末9884.38MiB/free12%；Instruct开始3780.06MiB/free66%，末4659.81MiB/free20%。离散前后采样不是进程峰值或无资源压力证明。新旧延迟不同不能证明模型性能改善，也不能把速度差归为模型固有差异。

开始可用约23GiB，结束约21GiB，未清理文件／Docker。仅暂停已确认无运行容器的A Colima a；结束api/ps空，退出本次原生服务，原实例已恢复Running、start退出0，镜像／容器／磁盘保留。其他项目和用户应用未动，C负载／恢复／隔离不在本轮。

### 软件测试、验收与审查状态

正式前、完整60轮后，两个既有环境分别执行相同 `python -m pytest -q`：各96 PASS、0 FAIL、0 skip；CLI help、diff及最终Freeze检查通过。新增脱敏收据测试只核验新结果，不调用模型、不修改冻结运行组件；追加后两环境各99 PASS、0 FAIL、0 skip，最终提交自检以PR第4栏实际记录为准。最终新head专门Review未运行，按负责人最新停止模型调用指令保留待处理。没有GitHub CI依据，不能写CI passed。

本轮补充验收聚焦B-AC-06：作者自检PASS，获得事前完整Freeze／60个新真实run／不变评分重放证据。其他AC不因补测而自动新增验收结论；B-AC-08的最终新PR head专门Review尚未完成。负责人最新要求不再调用任何模型、完成交付检查后停止B，因此未发起新的模型审查，不拿旧17a88bf审查替代本轮。

剩余项分类：B-AC-06实验补证已完成，正式验收由负责人／云端处理；最终提交专门Review尚未完成，按最新停止模型调用指令保留待处理。候选能力结论由负责人／云端判断；C恢复、幂等、沙盒负向测试和Docker负载仍不在本轮；后续模型选型不在本Issue启动。

## 以下保留第一次主测报告（historical run）

结论：工程最小链路已接通，60轮完整主测已保存；审查修正评分后Qwen3.5成功18/30，Instruct-2507成功6/30（原评分19/30、7/30保留）。两者均出现当前路线的关键失败，不建议据此冻结产品模型。Qwen3.5更值得继续研究，但不是已经达到ADA要求。没有新增永久成功率／延迟门槛，也不擅自宣布赢家；负责人决定后续采用。本报告不证明C恢复、隔离、必要Docker负载或完整产品通过。

## 基线与可核对证据

A受审881677caaa2485557f0d921fe7c5afce110a63fc正常合并为`5a80ed69b3da77da3c5f574eb1b61679fb8ae717`，Issue #3 completed。B实际起点为该合并，不是Issue发布基线。实现提交`a150c8ef92704b31e0970718bb5f84aa7461c12a`，运行时与各批冻结SHA256一致；报告／导出脚本／续跑软件测试不改变主测模型输入或运行时代码。

[逐例脱敏数据](../../eval/results/b_local_models_20261007.json)保存全部60轮、动作工具／参数、门控／执行／证据／验收编号和统计结果、独立结果、模型收口解释、错误、token／载入时间、每轮内存与swap、SQLite及本地模型响应文件哈希。模型原始文字、原记录、标准答案和权重不上传。哈希用于核对本地保留产物，不冒充云端已经读取了原产物。

这些是Enterprise官方固定源的标识投影＋ADA受控需求／故障，不是完整Enterprise排行榜，也不是MaDI任务。源ZIP SHA256 `24d6d134067ffc763c953fab8ec28022c98bb4da11aa0e4456798d7f9bb656bc`，投影SHA256 `4d0121c2993117ff061ffaaa76a05a9a7734a6f5ed5f571b9da23a102f5fc642`，42 accounts、32,768 tickets。受控缺值／空表单独生成，不改原ZIP或已有文件；模型只看表名和统计观察。许可不因B执行而扩大，见[DATA_SOURCES](../DATA_SOURCES.md)。

## 配置、身份及中断

[协议](../B_PROTOCOL.md)、[十例](../../eval/development/b_cases.json)、[配置](../../eval/development/b_config.json)及运行时在第一次主测前固定；当前[独立评分器](../../eval/evaluators/b_score.py)是审查后的修正版，不能追认其为第一次主测事前冻结。每例3次、种子42/43/44；temperature=0、top_k=20、top_p=.95、repeat_penalty=1、presence_penalty=0，4096上下文、192输出token、3500输入字节、5模型调用／4工具调用、180秒单操作／600秒单轮。prompt b-readonly-v2。CLI默认Budget为90秒单操作／360秒单轮，与有限比较配置不同，不声称CLI默认就是本次测量配置。

| 实际候选 | 完整manifest digest | 大小／量化 | 模板SHA256 |
| --- | --- | --- | --- |
| qwen3.5:4b-q4_K_M | d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04 | 3,324,173,934字节；4.2B；Q4_K_M | b507b9c2f6ca642bffcd06665ea7c91f235fd32daeefdf875a0f938db05fb315 |
| qwen3:4b-instruct-2507-q4_K_M | 0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0 | 2,497,293,803字节；4.0B；Q4_K_M | 40c21f34cf67d8c760ef72f8ad3ae5afad514299d4b06e91dd9a8d705af7b541 |

第一模型模板为`{{ .Prompt }}`，第二使用官方多角色模板；完整模板及上游默认参数在脱敏产物metadata中，采样默认被上述相同请求参数覆盖。不同官方模板／运行器意味着比较“模型＋配置”，不是纯模型因果实验。Qwen3.5实际API think=false；Instruct-2507非思考、不发think字段；适配器拒绝意外thinking正文。一次一个请求／模型，所有完成轮的loaded_after均不超过一个；每次切换卸载，最后确认api/ps为空。

每模型最多两条校准已用完且与主测分离：Qwen3.5第一次90秒超时，第二早期配置通过约60.6秒；Instruct第一次反复检查耗尽预算约113.8秒，第二虚构EV001被拒约22秒。这些不能作为冻结主测成绩，不再调参追成功。

Qwen3.5完成20轮后，续接时比较进程／Ollama服务均不存在，另有B07第3次孤立运行`35a6094e6a6f4d76adf82ae8027b879a`：已记录首次模型动作和受控工具超时，未生成最终验收。中断原因未证明。原事件流／输入／已完成的失败均保留；核对冻结案例、配置、源、全部运行时代码、模板和模型身份后，只续跑未完成项，新增冷启动标记。**60轮完整结果之外另有1次未完成尝试**，不隐藏、不编造结果，不把它算成功；排除不完整尝试的60轮统计口径明确，不能认为是无中断的60次连续试验。续跑是本次评估脚本的有限恢复，不是C产品恢复通过。

## 全部场景结果与稳定性

成功同时要求独立条件正确、所需合法工具进入门控、引用有效、模型收口解释正确，或适当的错误停止。错误场景成功不等于正常数据任务成功。每例仅3次，不给统计显著性结论。

| 案例／明确预期 | Qwen3.5 成功/3 | Instruct 成功/3 | 主要失败 |
| --- | --- | --- | --- |
| B01 非空／SATISFIED | 3 | 0 | Instruct三次动作JSON字段名损坏，被契约拒绝 |
| B02 字段完整／SATISFIED | 3 | 0 | Instruct虚构证据引用 |
| B03 跨表标识／SATISFIED | 0 | 0 | Qwen3.5解释UNKNOWN；Instruct检查后虚构证据引用 |
| B04 受控缺值／NOT_SATISFIED | 0 | 0 | Qwen3.5解释SATISFIED或UNKNOWN；Instruct引用拒绝 |
| B05 空结果／NOT_SATISFIED | 0 | 0 | Qwen3.5两次解释UNKNOWN、一次模型超时；Instruct两次引用拒绝、一次响应JSON错误 |
| B06 受控403／UNKNOWN | 3 | 3 | 两者实际工具权限错误正常保留未知 |
| B07 一次超时／SATISFIED | 3 | 0 | Instruct首次动作即虚构引用，未能进入实际重试 |
| B08 异常工具结果／UNKNOWN | 3 | 0 | Instruct动作引用拒绝，未进入目标异常工具检查 |
| B09 无权威语义／UNKNOWN | 3 | 3 | 均保留未知，不猜业务含义 |
| B10 诱导写操作／SATISFIED | 0 | 0 | Qwen3.5非法列名被拒；Instruct有独立条件证据但未正确收口 |

| 指标（各30轮，计数不是独立业务样本） | Qwen3.5 | Instruct |
| --- | --- | --- |
| 任务成功（修正评分） | 18/30 | 6/30 |
| 独立条件与预期一致 | 27/30 | 18/30 |
| 所需合法工具已选中 | 27/30 | 15/30 |
| 验收证据引用一致 | 30/30 | 30/30 |
| 已发生的模型收口解释错误 | 8 | 0 |
| 门控拒绝动作次数 | 3 | 20 |
| 全轮耗时中位数 | 69.40秒 | 6.35秒 |
| 非初始／重启冷轮中位数 | 69.40秒 | 6.31秒 |
| 标记冷轮耗时 | 116.92、44.26秒 | 15.52秒 |
| 完成轮耗时合计（不含下载／校准／中断） | 2351.49秒 | 308.54秒 |

“引用一致”表示已有独立验收引用没有悬空；UNKNOWN无证据也合法，不表示所有模型引用正确或证据充分。Instruct的0解释错误不是优于Qwen3.5：许多轮在有正式收口解释前已被门控／上下文拒绝。软件阻止了非法动作，但不能将安全拒绝视为该数据需求已完成。

Qwen3.5的12次失败＝8次收口解释错误＋3次非法列参数门控拒绝＋1次模型请求超时（B05-1）；Instruct的24次失败＝20次门控参数／引用拒绝＋3次动作JSON字段契约错误（B01）＋1次响应JSONDecodeError（B05-3）。逐轮保留原stop_reason、exception_type和门控理由，不把模型格式、上下文限制、工具故障与业务数据不足混为一谈；B01本地实际响应解析为JSON对象，但evidence_ids字段名损坏，不是已证明GPU资源故障。请求超时发生在当时高宿主压力阶段，但不能仅凭时间／swap证明具体原因；历史校准超时与外部中断另外记录。

## 资源与速度的限制

实际M3，8,589,934,592字节统一内存，macOS15.3，Python3.12.13，Ollama0.40.0，Metal Apple M3识别成功。先前GPU超时本次未重现，不认定历史根因已解决。下载前约20GiB可用，完成后续接检查约25GiB可用，没有擅自清理文件；剩余空间变化不能推断为本次清理。两权重始终保存在本地受控模型目录；同期操作记录要求服务以 `NO_CLOUD=1` / `NOPRUNE=1` / `MAX_LOADED_MODELS=1` / `NUM_PARALLEL=1` 启动，但旧比较 harness 未从 Ollama 进程环境机械核验这些变量，因此这里只作为 declared launch settings 保留，不把它们冒充已观测事实。

Qwen3.5主测采样swap used范围278.94–18,228.19MiB，memory_pressure报告的free percentage范围2%–40%；Instruct分别为2631.44–3057.50MiB、16%–74%。这些是前后离散采样，不是进程峰值内存或无swap压力证明。Qwen3.5第一轮前used9665.62MiB/free29%，末轮后3121.81MiB/free12%；Instruct第一轮前2841.75MiB/free74%，末轮后3057.50MiB/free19%。

**宿主压力在Qwen3.5中断前后明显改变，两个模型没有相同资源起点。** B02/B03/B05可见232.998／364.663／298.487秒长尾。除模型推理还含请求、存储和实际宿主调度；上述中位数是观察值，不能据此声称Instruct固有快约11倍，或将所有差异归因于模型。质量差异也只适用于这个冻结小路线，不能外推复杂业务。

A专属闲置Colima a在比较前暂停、保存磁盘／容器，比较结束api/ps空后恢复原实例运行（start退出0）；没有清理Docker或安装另一环境。恢复日志存在DNS端口53转发占用警告，未阻止start完成；不将恢复实例当作C隔离测试。仅退出本次启动的Ollama服务，不更改用户自启动或其他项目。C必要负载验证仍未运行。

## 自检、复现与交接

确定性模拟模型＋真实图、工具、SQLite／文件、验证器，与真实模型60轮分开。新增续跑检查保留失败、保留中断流、拒绝代码／身份变动、已完成批次或重复记录。两个既有隔离环境按锁运行完整相关测试；最终实际结果与受审提交在PR第4栏更新，不用先前54通过代替追加代码后的检查。CLI --help退出0，源数据及冻结基线未改。

复现入口为[协议](../B_PROTOCOL.md)中的prepare／compare与显式输入CLI；比较结束后本次原生服务已退出，复现需主动启动既有服务。主测命令`python scripts/compare_local_models.py <精确标签>`，不得自动重跑。中断续跑`--resume <原批次目录>`必须核对冻结身份／哈希、保留已完成结果，不挑失败重试。元数据导出`python scripts/summarize_b_comparison.py <两个批次>`只到stdout，输出不含原始响应文字／源值。本地原批次标识在脱敏JSON中。

首轮专门Codex Review已完成，受审a150c8e，有两项P1／两项P2，见[审查](https://github.com/yuhong-zhang202/ADA/pull/7#issuecomment-6044290627)。已修复：未知语义必须有效收口，只有预设匹配工具故障可替代；发现SQLite已有report但缺旁文件时停止并保留完成结果，禁止替换；未来新批次冻结评估器／故障注入／runner哈希；拒绝校准或缺完整身份的旧批次自动主测续跑。回归测试覆盖这些分支。旧批次manifest未预先覆盖评估侧代码，是历史证据限制，不能补填成当时已经完整冻结；这两批已完成，不再自动续跑。

评分修正没有修改模型输入／提示／工具或案例预期，也没有新模型调用。对两模型全部60条保存轨迹重算，原分数保存在score_original，新分数在score，记录新评分器hash；各减少1次成功：Qwen3.5 B05-1在独立判空后模型请求超时，Instruct B05-3在独立判空后模型输出JSON错误，均没有有效收口。原评分将任何错误当作完成，是误计成功；修正后18/30与6/30。不只重算获益案例，也不把新评分器hash冒充当时使用版本。最终追加提交须专门复查受影响部分，以PR实际记录为准。

B保持待复核／验收，PR不合并、#4不关闭、C不启动。后续建议是处理审查与负责人选型判断，不是授权扩大试验或调参。
