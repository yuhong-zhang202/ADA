# Issue #12：资源盘点后的一次 Qwen Phase 0 重试

**结果：RESOURCE_BLOCKED，等待负责人验收。** [负责人 #6109340931 授权](https://github.com/yuhong-zhang202/ADA/issues/12#issuecomment-6109340931)的一次新 cold 加载已执行；再次触发系统 swap 增量硬停止，模型未就绪、S00 请求为 0、warm 为 0。工具、Thinking/parser、final JSON 和 token 用量均 NOT VERIFIED，不能据此评价 Qwen 推理能力。Granite 本次暂缓。正式 Smoke、R01–R08 和 C 未执行。

## 资源盘点与安全处置

2026-10-11 13:11:31 UTC 只读盘点：free 39%、swap used 3640 MiB，可用磁盘 7,690,656 KiB（约 7.33 GiB）。完整 PID/父 PID/用户/RSS/命令行保留在受控本地；未发现残留模型服务，ADA 路径下只见本次资源采集器。最大的宿主进程为当前用户的 ChatGPT/Codex（PID 76799，RSS 636,736 KiB），其次有 Chrome（PID 9493，RSS 282,368 KiB）。它们是保留的用户应用，不能作为 ADA 闲置实验进程停止。

**清理动作 0 次。** 没有可证明应终止的 ADA 残留实验进程，没有删除文件/权重/缓存，没有操作 swap，没有终止其他应用或重启。静置实际 120.13 秒，以五秒间隔获得 25 次有效采样：free 30%–44%，swap 从 3640 降到 3600 MiB，观测缺失 0；静置后重新盘点 free 40%、swap 3600 MiB，仍无模型服务。未观察到持续 free ≤15% 或 swap 增量达到 2 GiB，因此允许唯一一次加载。静置波动不作为可归因的清理收益；已有 swap 未人为归零。全系统资源未与其他宿主应用隔离。

## 执行身份与固定配置

远端 main 再次 fetch 后仍为 `138e6999269303ca95df65b8730d227e48fa8729`；使用 PR #13 独立分支 `issue-12-phase0-compat` 的干净、已审查执行提交 `47a0351bcd1d299d767a42f6cda4a69a01116698`。模型实际大小 2,497,281,152 B，重新实算 SHA256 `ddd52e18200baab281c5c46f70d544ce4d4fe4846eab1608f2fff48a64554212`，固定 GGUF revision `f40adb104d4d44aee52f398b60597c5866a973a3`；架构 `qwen3`、内嵌模板 SHA256 `b988b9412541bc21aae0ee65ec1b8d5999940d6deb295265e7ac6cbff38f63bd`。

原生 `llama-server` 为此前核验的 0.5.0-dev / commit `631109b34`，本次重新核对二进制 SHA256 `80700a06a9c5d833066e57c6b1d23466c9a25f809f210dce8b2620212ffbb8fc`。没有升级或替换。CPU-only `gpu_layers=0`、context 8192、thinking+final 共享输出最多 4096、parallel 1；temperature 0.6、top_p 0.95、top_k 20、min_p 0、repeat_penalty 1、presence_penalty 0、seed 1729；600 秒尝试上限、1800 秒候选上限和原资源停止规则不变，沿用 runner 的 60 秒清理预留。模板、S00 Prompt/工具/契约/共享 final parser 均未更改。

模型加载前建立独立操作 ID `qwen-retry-20261011-authorized-6109340931`，保存执行 commit/tree、代码/配置/S00/模型/运行器身份和资源观测。已审查 runner 另创建唯一模型 run `qwen-20261011T131538Z-7d4dfc51`，在创建服务前保存实际 baseline。两层记录通过[新脱敏收据](../../eval/results/issue12_qwen_retry_20261011.json)及各自 manifest SHA 关联；这不是正式 Resource Smoke Freeze。

## 唯一一次真实结果

实际启动前 baseline 为 13:15:38 UTC、free 34%、swap 3631.12 MiB；它与静置后的读数不同，硬停止以这个真实启动前 baseline 为准。共四次离散样本，free 观察最低 32%、swap 最高 6244.06 MiB，增量 **2612.94 MiB ≥2048 MiB**；RSS 观察最高 1,918,576 KiB。约 **15.49 秒**时由 watchdog 执行 terminate，服务 PID 96725 已 wait/reap，退出码 −15，未需 kill。没有 `/health` 就绪或 `/v1/models` identity 成功记录，也没有任何 S00 请求/回复文件、token 或 final 结果。

卸载后的即时读数为 free 65%、swap 6228.06 MiB；13:16:26 UTC 再盘点 free 68%、swap 5619.69 MiB、模型服务 0，localhost 18082 已关闭，可用磁盘 5,592,264 KiB（约 5.33 GiB）。采样极值不是连续峰值，swap 是系统级数值，不能把全部增量无证据地归因于 Qwen。内存和磁盘变化没有通过删除数据或清 swap 人为改善。

本次结果与[此前 Phase 0](issue12_phase0_20261011.md)分开：旧 run、Freeze、收据、raw 和哈希均未覆盖。再次资源触线后停止，无 transport/parser 重试、无 warm，也无进一步候选调用。当前 CPU/8GB/原配置下，Qwen 最小工具交互仍不可验证；这不是模型能力结论。

## 软件自检与交接

在真实加载前，对执行提交运行现有 Python 3.12 venv 的 `python -m pytest -q tests/unit/test_issue12_phase0.py tests/unit/test_issue10_run.py`：**49 passed in 1.26s**；`git diff origin/main --check` 通过。本次未修改软件、参数或模型，只新增证据和报告并同步 CURRENT_SPRINT；没有 CI 执行证据。原始宿主命令行、脚本、采样、日志仅本地 `.local/issue12/`，Git 保存脱敏摘要及逐文件 SHA。交付提交需在 PR #13 完成专门 Codex Review，受审提交与结果写入 PR 六栏和 Issue；不拿原执行提交审查代替交付提交审查。

此后停止，等待负责人决定验收与后续资源条件。若希望进一步减少后台负载，应由用户自行关闭需要保留的应用，再另行授权新的实验；本次不会自动追加尝试、切 Metal、启动正式 Smoke/资格/C，或更改默认模型。
