# Issue #12：唯一 Qwen 固定 Metal Phase 0

授权：[负责人 #6109596250](https://github.com/yuhong-zhang202/ADA/issues/12#issuecomment-6109596250)。main 为 `138e6999269303ca95df65b8730d227e48fa8729`；PR #13 分支 `issue-12-phase0-compat`，准备起点 `991c458391be8f78f5ad49eece9e0adbd4f6adc1`。

## 预检协议与软件准备

仅新增 eval-only `run-metal qwen` 固定入口；原 CPU 入口和历史证据保留。命令明确 `--gpu-layers 37 --fit off --device MTL0 --cache-type-k f16 --cache-type-v f16`；原生二进制、GGUF、内嵌模板、Thinking、S00 prompt/parser/只读枚举、qualification 资产不变。`--offline` 禁止运行器网络获取；日志 verbosity=5 仅用于核实实际设备/缓冲，raw 仍只保存在本地。

原运行器 `0.5.0-dev / 631109b34` 的只读设备枚举识别 `MTL0: Apple M3`；CLI 支持上述参数。GPU 显示约5461 MiB recommended working set，不是额外物理内存。保持 8192 context、4096 thinking+final 共享生成预算、parallel=1、temperature 0.6/top_p 0.95/top_k20/min_p0/repeat1/presence0/seed1729。1 cold、完整 PASS 才≤1 warm，无自动重试；每次600s、两次总1200s，沿用60s清理预留，实际上候选上限收紧至1200s。

前置静置120s、五秒离散采样；所有样本无缺测/其他模型，磁盘≥10GiB，最后3次free≥40%。在观察前定义“swap持续增长”为任意3个连续样本严格递增，或整个静置窗口净增长；符合任一项便 BLOCKED，不延长观察追求门槛。宿主进程/RSS保存在本地，不自动停止用户应用或Docker。

运行中free≤15%连续两次、相对实际baseline swap+2048MiB、磁盘<8GiB、OOM/OS kill/测量缺失/监控异常/超时安全停止。服务ready后，在任何S00请求前必须核对日志实际37/37、8192和FP16；缺证据或降级即PROTOCOL_BLOCKED。Metal/CPU/KV/计算缓冲日志按实际保存，缺失明确列出。新身份包括commit/tree、代码/测试/锁文件、S00、模型/运行器、配置及运行环境hash；首次launch前再次核对。授权claim用独占创建保护唯一加载，不覆盖旧run或结果。

相关确定性测试覆盖CLI、配置变更拒绝、运行身份日志拒绝、磁盘/测量停止、资源前提、唯一claim、BLOCKED不加载及CPU历史不覆盖；执行准备提交后复测并在实际调用前保存收据。软件测试不代表模型兼容成功。

## 真实结果

待上述准备提交和资源门槛核对后记录；此处尚不声称模型加载或S00通过。正式Smoke、R01–R08、Granite新实验、C、云端/付费模型和默认切换不在授权范围。
