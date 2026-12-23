# 开发入口与A组执行证据

> 本页记录早期工程环境。文中的目录、验证结果和操作权限限于当时工作副本。请先读[当前进展](CURRENT_SPRINT.md)，再按需查[历史工程记录](SPRINT_HISTORY.md)。

本文件记录Issue #3授权范围内的入口与验证，不证明ADA业务、模型效果、沙盒隔离或恢复通过。检查日期2026-10-07；对应交付提交在PR六栏第4栏记录。

阶段计划写入错误更正：原始`apply_patch`只返回`Failed to write file .../docs/CURRENT_SPRINT.md`，没有`ENOSPC`或`EACCES`，因此无法从该报错确认根因。失败后计划仍为0字节，其他架构／决策文件未被当次失败修改；后续写入成功。本轮重新核对目录／文件权限和全文，目标卷约25GiB可用，已保留现有内容并追加核对说明；不把历史资源压力直接当作该次文档写入错误的已证实原因。

## 正式工作副本

原材料目录没有`.git`，未覆盖它。长期工作副本为`/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development`，origin为`https://github.com/yuhong-zhang202/ADA.git`，任务分支`issue-3-development-foundation`，起始main为`889a0d59e911a2d8ce84ed44326593932b1ec859`。

由于CLI凭据无效，通过已认证GitHub连接器读取真实Git对象并导入，核对完整可达历史及对象SHA，不用临时假提交代替真实基线：init `485e73e` →上传`ea471b4`；`19d2663`和合并`889a0d5`。基线tree `2c2c8be3df168df7ca826d56fe54880b785e6f22`，`git fsck --full`无缺失对象，重建时的试验对象仅为不可达对象。日常CLI远端fetch/push仍需恢复有效登录；本任务通过连接器发布任务分支，不更改main。

## Python隔离与基础测试

实际机器：Apple M3、arm64、8,589,934,592字节（8GiB），macOS15.3（24D60）。uv0.11.18安装官方CPython3.12.13；`.python-version`指定补丁版本，`pyproject.toml`限定3.12系列，`uv.lock`锁定直接／传递依赖及哈希，构建后端固定setuptools68.2.2。

```sh
uv sync --locked --python 3.12.13 --group dev
.venv/bin/python -m pytest -q
UV_PROJECT_ENVIRONMENT=.local/reinstall-venv uv sync --locked --python 3.12.13 --group dev
.local/reinstall-venv/bin/python -m pytest -q
sh scripts/get_enterprise_data.sh
git diff --check
```

只新增既定LangGraph框架及pytest开发测试，不叠加第二框架。实际锁定LangGraph1.2.14、pytest9.1.1；测试覆盖真实包／框架导入、精确Python版本、临时SQLite事务，以及开发侧解析器正常读取、哈希错误、恶意路径、非法JSON、记录形状、无法关联和展开大小上限。测试使用显式合成小样本，不把它称作真实基准或智能体质量评估。官方Enterprise数据另做真实读取。

配置复测：两个环境均按`uv sync --locked`成功安装；增加MaDI合成正常／错误配对及资源不足检查后，最终各22项通过、0失败、0跳过（0.30／0.39秒，退出0）。配置检查确认Python与实际解释器一致、示例无模型／云／付费默认；获取脚本、Shell语法及`git diff --check`退出0。真实MaDI读取独立执行，输出仅标识／计数／哈希，详见数据来源记录；合成单测不冒充真实GT。完整提交号及后续审查结果以PR第4栏为准，不用早期12／14项结果证明最终版本。

专门审查首轮指出下载中断重试和阶段末尾Docker旧状态两项P2，均接受并修正。下载先暂存、校验后提升，不覆盖现有目标，不删除失败暂存；新增3项实际Shell流程回归检查（显式合成传输／校验替身，非真实网络集成），覆盖中断后可重试、校验失败不发布和旧文件保留；真实ZIP读取另行通过。修订后两个环境各25项通过、0失败／跳过、退出0（1.04／1.03秒），状态表与当前Docker成功证据一致，C仍未验证。最终受检提交及重审记录以PR为准，不用初版22项结果证明新版本。

第二轮审查指出MaDI写入中断也可能留下正式路径半成品，接受并修复为同目录独立暂存、flush／fsync、实际长度与Git blob校验后原子硬链接发布；目标已存在则不覆盖，成功及失败暂存均保留。新增4项显式合成回归：写入中断后无需清理可重试、摘要错误不发布、原有文件保留、并发出现目标时拒绝覆盖。两个环境最终各29项通过、0失败／跳过、退出0（0.97／1.06秒）；真实官方MaDI文件另行读取验证，不以合成替身替代A-AC-06。

`.env.example`只有占位／禁云／禁付费配置，不是已经实现的产品权限门控；`LANGSMITH_TRACING=false`不启动外发追踪。数据库、权重、原始数据与日志忽略，不能强制加入Git。

## 原生Ollama：入口已运行，模型未验证

官方[Ollama v0.40.0 macOS发布包](https://github.com/ollama/ollama/releases/tag/v0.40.0)，`ollama-darwin.tgz`167,494,179字节，官方发布摘要和实际文件SHA-256一致：`b490b4925a95c5f3dfcd889e566cf3dcd727848d59057fb00b03f1d6630326dc`。解包到`.local/bin/ollama-v0.40.0/`，没有系统级安装或模型下载。已校验的压缩包后因磁盘压力删除，可按官方入口重新获取并校验。

```sh
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$PWD/.local/models" OLLAMA_NO_CLOUD=1 .local/bin/ollama-v0.40.0/ollama serve
# 在另一个终端检查，只读端点，不发送generate或pull
curl --noproxy '*' --fail http://127.0.0.1:11434/api/version
curl --noproxy '*' --fail http://127.0.0.1:11434/api/tags
lsof -nP -iTCP:11434 -sTCP:LISTEN
```

实际返回`{"version":"0.40.0"}`和`{"models":[]}`，监听为127.0.0.1:11434。服务日志显示云端禁用；首次运行生成Ollama正常用户配置的本地身份密钥，未读取、上传或把它写入项目。GPU发现超时，服务报告CPU计算入口，因此不声称Metal/GPU或候选模型可用；必须留给B/C实测。资源压力出现后仅停止本任务启动的服务，不启用自动启动。

## Docker：保留历史失败，现有实例最小容器已通过

实际Docker CLI29.7.2、Colima0.10.3；默认Docker daemon不可用。尝试ADA独立profile，不修改已有`memory-pilot`实例、全局Docker上下文或自动启动设置，拟配置1CPU、2GiB内存、10GiB数据盘、vz、无主机目录挂载。

第一次Lima socket路径107字节超过104字节限制，失败；缩短路径／profile后进程进入创建，但Lima实际系统盘配置为20GiB，与10GiB数据盘并非同一限制，文件分配约16GiB后导致宿主可用空间不足。TERM未立即停止处于系统等待的limactl；对本任务进程发送KILL、停止Ollama，移除新生成且无用户数据的VM系统盘和下载缓存后空间恢复，后续确认该进程已退出。未删除任何其他项目数据；VM缓存可重新下载／生成，非用户备份。

**历史结果：** 当时daemon与小容器未通过，A-AC-05受阻；保留该失败，不用它代表后续状态。上述磁盘压力是实际观察，不是缺少底层错误码的阶段计划写入报错的已证实根因。

**后续解除（2026-10-07）：** 负责人要求检查现有结果并实测，不安装另一环境或清理文件。现有`a`实例Stopped、另一`memory-pilot`Running；未触碰后者。重试明确报原官方镜像缓存缺失，恢复Colima-core v0.10.4官方arm64 Docker镜像，SHA-512核对官方声明后解压，保留压缩包及现有10GiB数据盘；用官方`--root-disk 5`限制尚未生成的系统盘。1CPU／2GiB、5GiB系统盘／10GiB数据盘、vz、无主机目录挂载；同一实例启动退出0。没有新安装、删除数据、清理环境或切换默认Docker上下文。

Colima v0.10.3[配置源码](https://github.com/abiosoft/colima/blob/v0.10.3/config/files.go)显示只有目录已存在时才采用`COLIMA_HOME`，初次未创建目录，故配置实际位于`~/.colima/a/`，Lima状态仍位于本项目`.local/l/`；不掩盖这项正常用户配置写入，不声称全部状态都在项目目录。

```sh
# 本次沿用现有profile与已恢复缓存，未重新创建或删除实例
LIMA_HOME="$PWD/.local/l" COLIMA_CACHE_HOME="$PWD/.local/cache/colima" DOCKER_CONFIG="$PWD/.local/docker-config" colima start --profile a --root-disk 5 --activate=false --ssh-config=false
# socket来自实际colima status；其他机器应按实际路径设置，不复用用户名
DOCKER_HOST=unix:///Users/yuhongzhang/.colima/a/docker.sock DOCKER_CONFIG="$PWD/.local/docker-config" docker run --name ada-a-smoke-20261007 --platform linux/arm64 --network none --read-only --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges --pids-limit 32 --cpus 0.25 --memory 64m alpine@sha256:5291449c3df73caf6ed85e649dec1b9e818b39a5d8c871e97afc13e9cd5e8fa8 sh -c 'uname -m && id -u && printf "%s\n" ADA_DOCKER_SMOKE_OK'
```

实际Docker服务29.5.2（CLI29.7.2）、linux/arm64、1CPU、2,053,799,936字节内存。容器返回`aarch64`、用户65534、成功标记；退出0、非OOM；inspect核对64MiB、0.25CPU、32进程、无网络、只读根、无挂载、非特权。镜像与已退出容器保留，复测使用新的容器名称，不要求清理它们。只证明入口和本次配置，不证明C的负向沙盒安全测试、真实模型或整机负载已通过。

## B实际运行记录（2026-10-07）

A已验收合并，B在实际main `5a80ed69b3da77da3c5f574eb1b61679fb8ae717` 的独立分支执行。沿用两个既有3.12.13隔离环境，LangGraph1.2.14、pytest9.1.1；锁文件未变。最小只读图／程序门控／SQLite证据／独立验收与CLI接通；当前非完整产品。

```sh
# 已有原生二进制与本地权重，按需启动；没有自启动或云端兜底
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS="$PWD/.local/models" OLLAMA_NO_CLOUD=1 OLLAMA_NOPRUNE=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_CONTEXT_LENGTH=4096 .local/bin/ollama-v0.40.0/ollama serve
# 主测实际顺序执行，前一个结束／卸载后才启动后一个；不要作为自动重跑命令
.venv/bin/python scripts/compare_local_models.py qwen3.5:4b-q4_K_M
.venv/bin/python scripts/compare_local_models.py qwen3:4b-instruct-2507-q4_K_M
# 软件自检，不调用真实模型
.venv/bin/python -m pytest -q
.local/reinstall-venv/bin/python -m pytest -q
.venv/bin/python -m ada.cli --help
git diff --check
```

Qwen3.5实际首批中断后仅续跑未完成项，冻结运行时、案例和配置核对一致，原20轮和孤立事件不改。当前审查修正脚本不自动恢复缺完整评估侧身份的旧批次；两批已结束，不需要再次续跑。主测60轮之外还有一次未完成尝试。原评分19/30和7/30；修正任意错误误算成功后对全60轨迹重算18/30和6/30，保留原分数及全部失败，未更改模型输入或新增模型试验。

追加审查回归、脱敏证据及导出案例哈希保护检查后，两环境各78通过、0失败、0跳过；CLI help退出0，diff检查无错误。真实M3/8GiB Metal识别成功，旧GPU超时未重现但历史原因未证明。性能受宿主swap／中断前后压力变化影响，不做纯模型速度结论；完整[报告](reports/local_model_comparison.md)及[逐例证据](../eval/results/b_local_models_20261007.json)。

比较结束确认api/ps无模型后退出本次Ollama进程；仅临时暂停的原Colima a已恢复Running，start退出0，既有容器／镜像／数据盘保留。DNS端口53占用转发警告没有阻止start，不擅自处理其他服务。本次未新增C负载／隔离测试，B待专门复查与云端／负责人验收，PR #7不合并、#4不关闭、C不启动。
