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

运行前再次校验原 GGUF 大小2,497,281,152 B、SHA256 `ddd52e18200baab281c5c46f70d544ce4d4fe4846eab1608f2fff48a64554212`、qwen3/内嵌模板，以及原运行器 SHA256 `80700a06a9c5d833066e57c6b1d23466c9a25f809f210dce8b2620212ffbb8fc`。事前记录commit/tree、组件/锁文件/S00/模板/模型/运行器及配置；身份在创建服务前重新核对。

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
