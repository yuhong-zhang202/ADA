# Issue #8：两个旧 B 模型的正常清理收据

授权：[Issue #8 §10](https://github.com/yuhong-zhang202/ADA/issues/8) 与负责人本次明确清理指令。2026-10-07 UTC，实际 main `5a80ed69b3da77da3c5f574eb1b61679fb8ae717`，任务起点 `74c4bfb2b228ffbc39bc1c17d09b029dae5a6a86`；不代表 B 已合并。

## 执行与清单

原生 Ollama 二进制 `.local/bin/ollama-v0.40.0/ollama`，实际版本 0.40.0。仅为管理清单启动已有服务，显式 `OLLAMA_MODELS=<本仓库>/.local/models`、HOST=127.0.0.1:11434、NO_CLOUD=1、NOPRUNE=1、NUM_PARALLEL=1、MAX_LOADED_MODELS=1。启动前无监听；确认是该受控仓库，不操作用户默认模型目录或其他服务。

删除前 `ollama list` 和 `/api/tags` 只有：

| 精确标签 | 完整 digest | size bytes |
| --- | --- | --- |
| `qwen3.5:4b-q4_K_M` | `d8b0f5e9760cd1682034f292d7ef72ec46f432149be0df7574bf2d6e92e38c04` | 3,324,173,934 |
| `qwen3:4b-instruct-2507-q4_K_M` | `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0` | 2,497,293,803 |

两个身份与 B Freeze 一致；`ollama ps` / `/api/ps` 为零模型。未加载推理，无需人工停模型。用同一回环 HOST 执行：

```sh
.local/bin/ollama-v0.40.0/ollama rm qwen3.5:4b-q4_K_M
.local/bin/ollama-v0.40.0/ollama rm qwen3:4b-instruct-2507-q4_K_M
```

两条各退出 0，分别显示 deleted 对应精确标签；正常 CLI 自动做卸载请求，再 DELETE 模型。服务日志中的 `/api/generate` 是 CLI 删除的卸载管理请求，不是发送 prompt 推理；删除前／后 ps 均空，没有候选推理或下载。接口依据：[Ollama Delete](https://docs.ollama.com/api/delete)。未手工操作 blob、共享缓存、其他模型、Docker／Colima、Enterprise／MaDI 或其他项目文件。

删除后 `ollama list` 仅表头，`/api/tags={"models":[]}`、`/api/ps={"models":[]}`。本次服务正常退出，11434 无监听。模型 already absent 情况：无，两个均实际存在并删除。

## 磁盘与保留证据

| 采样 | UTC | 磁盘 available bytes | 模型目录 `du -sk` |
| --- | --- | --- | --- |
| 前 | 2026-10-07T20:50:48.855605+00:00 | 22,860,001,280 | 5,685,100 KiB |
| 后 | 2026-10-07T20:51:13.123476+00:00 | 28,673,138,688 | 4 KiB |

观测可用空间增加 **5,813,137,408 bytes ≈5.414 GiB**；模型目录分配占用减少 **5,821,538,304 bytes ≈5.422 GiB**。前后磁盘差会受宿主后台写入／APFS 影响，不能把二者混成毫无误差的因果计量；两标签 nominal size 合计 5,821,467,737 bytes 也不等于独占文件系统占用。

删除前／后，对 `.local/b-comparison` 和 `.local/data` 的全部 **642 个文件**（107,447,437 bytes）按相对路径排序，逐文件 SHA256 后将 `path:digest\n` 拼接再哈希；整体均为 `31a88441c95f0dc3030b15e2fd2bbde6e0337ee8823979e4f503fbdeec41480a`。SQLite、旁文件、模型原输出、本地原 Freeze、原 ZIP／投影与 MaDI 均保留且内容无变；不回传原记录或答案。

Git 内原历史 JSON SHA256 `0c8e28e414c1a56ed2b84422dc9b547a963540889c62e02d0c03ec79ccaba899`；clean JSON `b4e47e0fb77e5df3c213cf46864d680848ebab79462d4bb536b9f651c77b8c71`；Freeze 发布包装 `1234a6b20a16e1ed321356a7afcb2bc9e908884527e11c10860d73d3ccb0f836`。全部继续保存并由 B 收据测试核对。模型 digest／config／完整模板与 hash 仍在 [Freeze](../../eval/results/b_clean_freeze_20261007.json) 和 [比较报告](local_model_comparison.md)，没有改写 B 成绩或评分 bug 历史。

完全复现 B 需重新取得**相同 digest**权重并核对模板／运行器／Freeze；旧 tag 名称今后可漂移，不能仅凭同名认定可复现。本次未重新下载。
