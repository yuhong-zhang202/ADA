# Issue #12：唯一 Qwen 固定 Metal Phase 0

授权：[负责人 #6109596250](https://github.com/yuhong-zhang202/ADA/issues/12#issuecomment-6109596250)。main 为 `138e6999269303ca95df65b8730d227e48fa8729`；PR #13 分支 `issue-12-phase0-compat`，准备起点 `991c458391be8f78f5ad49eece9e0adbd4f6adc1`。

## 预检协议与软件准备

仅新增 eval-only `run-metal qwen` 固定入口；原 CPU 入口和历史证据保留。命令明确 `--gpu-layers 37 --fit off --device MTL0 --cache-type-k f16 --cache-type-v f16`；原生二进制、GGUF、内嵌模板、Thinking、S00 prompt/parser/只读枚举、qualification 资产不变。`--offline` 禁止运行器网络获取；日志 verbosity=5 仅用于核实实际设备/缓冲，raw 仍只保存在本地。

原运行器 `0.5.0-dev / 631109b34` 的只读设备枚举识别 `MTL0: Apple M3`；CLI 支持上述参数。GPU 显示约5461 MiB recommended working set，不是额外物理内存。保持 8192 context、4096 thinking+final 共享生成预算、parallel=1、temperature 0.6/top_p 0.95/top_k20/min_p0/repeat1/presence0/seed1729。1 cold、完整 PASS 才≤1 warm，无自动重试；每次600s、两次总1200s，沿用60s清理预留，实际上候选上限收紧至1200s。

前置静置120s、五秒离散采样；所有样本无缺测/其他模型，磁盘≥10GiB，最后3次free≥40%。在观察前定义“swap持续增长”为任意3个连续样本严格递增，或整个静置窗口净增长；符合任一项便 BLOCKED，不延长观察追求门槛。宿主进程/RSS保存在本地，不自动停止用户应用或Docker。

运行中free≤15%连续两次、相对实际baseline swap+2048MiB、磁盘<8GiB、OOM/OS kill/测量缺失/监控异常/超时安全停止。服务ready后，在任何S00请求前必须核对日志实际37/37、8192和FP16；缺证据或降级即PROTOCOL_BLOCKED。Metal/CPU/KV/计算缓冲日志按实际保存，缺失明确列出。新身份包括commit/tree、代码/测试/锁文件、S00、模型/运行器、配置及运行环境hash；首次launch前再次核对。授权claim用独占创建保护唯一加载，不覆盖旧run或结果。

相关确定性测试覆盖CLI、配置变更拒绝、运行身份日志拒绝、磁盘/测量停止、资源前提、唯一claim、BLOCKED不加载及CPU历史不覆盖；执行准备提交后复测并在实际调用前保存收据。软件测试不代表模型兼容成功。

## 真实结果

**结果：SOFTWARE_VALIDITY_BLOCKED；唯一加载已使用，S00未执行，等待负责人决定。** 新 run `qwen-metal-20261011T135025Z-5a824021`，实际执行提交 `0c21bb076267c6609d3c29419cd5db2927472ee3`；此前 CPU 两次历史结果和本次原始 summary/manifest 均未覆盖。[独立脱敏收据](../../eval/results/issue12_qwen_metal_20261011.json)同时保留原门控判断及离线校正，不能用校正后代码冒充此次真实执行版本。

### 身份与资源前提

运行前再次校验原 GGUF 大小2,497,281,152 B、SHA256 `ddd52e18200baab281c5c46f70d544ce4d4fe4846eab1608f2fff48a64554212`、qwen3/内嵌模板，以及原运行器 SHA256 `80700a06a9c5d833066e57c6b1d23466c9a25f809f210dce8b2620212ffbb8fc`。事前记录commit/tree、组件/锁文件/S00/模板/模型/运行器及配置；旧执行版本在创建服务前重新比较了冻结记录与软件/运行器身份，但未重算静置后的GGUF，缺口见下文Review修订。事后模型SHA再次匹配；没有发现文件替换，但前后校验不能证明整个间隔持续不变。

静置120.058秒、25次五秒采样：free37%–51%，最近3次均51%；swap全程3993.00MiB，无增长；磁盘19.049–19.058GiB，无缺测、其他模型服务或已发现的并发模型/Colima负载。用户应用仍在，系统指标不是模型独占口径。预检门槛PASS后实际baseline为13:52:25 UTC、free51%、swap3993MiB、磁盘19.049GiB。本轮没有文件删除、Swap操作、强退应用或重启；此前独立授权的权重/缓存清理属于另一项已完成工作。

### 唯一加载与有效性缺陷

`/health`与`/v1/models`就绪，alias=qwen，cold load **7.813秒**。日志明确记录实际 **offloaded37/37**、ctx8192、K/V均f16；模型文件身份匹配，未发现自动CPU降级/上下文截断。运行器初始化日志识别Thinking TAG_BASED与JSON_NATIVE工具模板，但这只是模板初始化，不是模型生成或完整工具链成功。

新增核验器错误地要求日志包含大小写精确的单词`Metal`，而该固定二进制实际用`MTL0`/`MTL0_Mapped`命名设备缓冲。原门控因此返回NOT VERIFIED，在**任何S00请求之前**报PROTOCOL_BLOCKED并卸载，总wall **8.953秒**。这是作者引入的软件核验假阴性，不能判为模型推理、工具或资源失败。首次真实加载暴露后立即停止，未追加warm、重试或新的cold。原始summary/error/hash原样保留。

离线修正只识别已核实的MTL0/MTL0_Mapped设备模型、KV及计算缓冲，继续拒绝CPU/缺失缓冲/错误层数/非FP16/错误context。补充与实际脱敏日志同形的deterministic regression；**没有以修正代码重新加载或追认S00 PASS**。后续完整S00若继续，需要负责人新授权与新的执行版本/独立cold，不复用此次ready状态。

### 资源与卸载

实际日志缓冲分配（MiB）：CPU_Mapped模型304.28、MTL0_Mapped模型2375.91、MTL0 KV1152.00（K/V各576）、MTL0计算96.33、CPU计算18.01、CPU输出0.58；日志卸载统计GPU self约3624MiB、Host约322MiB。映射与共享缓冲存在重叠，不能简单相加为物理内存或峰值；GPU resident peak为NOT MEASURED。

仅两次during离散样本：启动样本free51%，5秒样本**free1%**、swap5334MiB（+1341MiB）、RSS1,185,312KiB（约1.13GiB）、磁盘18.048GiB。没有第二个连续free≤15%样本，故不能声称触发该停止条件；+2GiB与disk<8GiB均未触发。软件门控停止先于下一采样。这个极低free样本是显著资源风险，不能凭加载快就推荐正式Smoke或宣称更省内存。

服务PID5355已terminate→wait/reap，退出0、未需kill。立即after为free57%、swap5540.19MiB（较baseline+1547.19MiB）；稍后只读检查无模型进程、端口已关闭，free67%、swap5508.19MiB、磁盘约18.05GiB。swap为全系统指标，无OOM证据，不能全部归因于模型。离散极值不是峰值；首token、thinking/final token及完整请求latency均未观测。

**S00请求0、warm0；Thinking生成解析、inspect_schema工具回合、final严格契约和token用量全部NOT VERIFIED/NOT OBSERVED。** 未选出合格模型，也没有正式Smoke、R01–R08、Granite新实验、C、云端/付费模型或默认切换。

## 软件验证与交接

实际执行准备提交上相关pytest **61 passed in1.04s**，`git diff origin/main --check`通过。事后只做核验器离线修正及回归：**62 passed in0.94s**；不是新版本真实模型验证，无CI实跑声明。原CPU/Granite三次run的manifest逐文件hash重核一致，本次原始manifest/日志/summary/idle/during hash一致，无请求文件。唯一授权claim保留，阻止再次launch。

PR#13新增交付head需专门Codex Review；审查及六栏同步到PR/Issue。当前停止等待负责人验收及是否另授权完整S00；不自行合并、关闭Issue或启动下一阶段。

## 暂停期间的Review修订与下次测试限制

[Codex Review（受审bb0eb851f4）](https://github.com/yuhong-zhang202/ADA/pull/13#pullrequestreview-5483591468)指出一项[P1意见](https://github.com/yuhong-zhang202/ADA/pull/13#discussion_r4241853112)：120秒静置后，冻结比较复用了此前metadata和预期SHA，没有检查当前磁盘上的GGUF。已在独占claim及Popen之前重新执行真实size/SHA/architecture校验，并比较路径及完整metadata；拒绝时保留独立summary/manifest，明确model_launches=0，不消耗授权claim。

仅运行确定性回归：在模拟静置期间替换同大小文件、替换不同大小文件、改变内嵌架构均拒绝，claim/Popen不得触达；未变身份在claim前重新核对，已有claim仍拒绝。相关两组pytest共**66 passed in0.97s**。这些是软件测试，无模型启动；Qwen暂停、原授权claim与全部原始证据保留，新代码没有真实S00验证。修订后的最终head及专门复审状态以PR六栏与后续Issue交付记录为准。

**free=1%意味着下一次同配置测试的安全余量尚未证明。** 这是`memory_pressure -Q`的系统指标，不能直接换算为精确可用字节，也不是模型独占内存。低值出现在加载阶段、尚未生成任何Thinking/final；约7.8秒ready不证明完整工具回合和4096共享输出预算能安全完成。Apple M3统一内存下，Metal不会增加物理RAM；进程RSS也不代表所有GPU/系统占用。

此次软件停止约8.95秒，早于下一次五秒采样；只有一个低free样本，不能追认连续两次阈值触发、OOM或持续低内存。若门控修复后运行继续，后续样本可能触发停止，但这只是待验证风险。卸载后free恢复57%/随后67%支持加载与资源压力有关，仍不能排除并行用户应用影响。

建议负责人先决定是否另批新cold，而不是因代码修好自动重复：用户手动减少后台负载后，重新满足原120秒/最近三次free≥40%、swap无增长、磁盘≥10GiB门槛，再为新版本建立独立身份和预算。即使门槛满足，也不保证加载后安全；仍须原五秒采样和全部停止规则。更早的低free保护、GPU层数/context/KV/输出预算调整均属于待批准协议变化，本修订不实施。当前不能推荐进入正式Smoke，cold/warm S00和生成资源证据仍缺失；不请求或执行新的加载。

### 0e91497专门复审的后续修订（仍暂停模型）

[复审结果](https://github.com/yuhong-zhang202/ADA/pull/13#pullrequestreview-5483625289)追加两项意见：[P1文件实例绑定](https://github.com/yuhong-zhang202/ADA/pull/13#discussion_r4241887763)、[P2 manifest模式](https://github.com/yuhong-zhang202/ADA/pull/13#discussion_r4241887764)。重复按路径重校验仍有校验后被替换的时间窗口；现在Metal入口在资源静置前准备独立文件快照，用macOS fchflags将该新文件设为immutable，对保留的只读描述符所指文件核对size/SHA及真实GGUF元数据。冻结命令使用`/dev/fd/N`，Popen通过`pass_fds`传递同一描述符，直到卸载/reap后关闭；源文件替换不改变子进程的文件实例。不能封存/身份不符均BLOCKED、不消耗claim，保留失败收据，不自动删除新快照或源文件。描述符继承依据[Python subprocess文档](https://docs.python.org/3.12/library/subprocess.html#subprocess.Popen)，本机实际小文件子进程读取也已验证。

现有Metal授权已消耗，准备快照前检查旧claim并拒绝；本次实际模型复制/模型调用均0，仅在临时测试目录使用约百字节合成GGUF。未来如另获授权，完整快照预计额外占2,497,281,152 B（约2.326 GiB），复制前要求可用空间≥10 GiB+固定文件size，复制后再静置/采样并按原门槛判断；不删除旧文件腾空间、不降低原资源停止线。快照文件SHA与原批准模型相同，但`/dev/fd`路径在真实llama-server上的完整加载/S00尚未验证，需后续负责人授权；不把小文件OS测试冒充模型验证。新准备步骤的磁盘与时间成本须纳入下一次配置/预算决定，当前不启动。

新增确定性测试覆盖CPU/Metal manifest模式、复制中源文件原地改变导致拒绝、hash期间源路径替换后仍读取批准快照、immutable拒绝写入/替换、真实子进程继承描述符、runner在reap前保持描述符/之后关闭、空间不足和已用claim拒绝。新两组pytest **73 passed in1.02s**；测试曾因小文件缓冲预读未实际改变复制内容而失败，已明确通过pread模拟读取修改后的后半段，不放松身份断言。

新manifest由实际CONFIG派生mode；**旧Metal manifest的mode=phase0_compat是历史软件误标**，其summary/compatibility-identity和37层命令仍记录phase0_metal_compat，应据这些证据识别，不能归类为CPU运行。旧manifest/脱敏收据/hash不改写，本报告公开更正口径。原模型实验仍绑定0c21bb0，新软件仅离线验证；最终head、测试日志及复审结果同步PR/Issue，Qwen继续暂停。

[d968d9c复审](https://github.com/yuhong-zhang202/ADA/pull/13#pullrequestreview-5483666916)唯一[P2](https://github.com/yuhong-zhang202/ADA/pull/13#discussion_r4241930593)指出磁盘门槛单测在非Darwin先被平台前提挡住。测试已模拟Darwin/immutable标志前提，独立验证磁盘不足拒绝；实际OS封存/子进程继承测试仍限定Darwin。仅测试及交付文档修订，生产runner/协议不变；本机相关73测试通过，未宣称Linux或CI实跑。最终受审head与结果继续记录在PR六栏。
