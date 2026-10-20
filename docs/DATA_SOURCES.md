# 官方数据入口：Issue #3 A

只做最小获取／解析，不开展智能体评估。基准脚本位于`testbed/`，标准答案只能留在评估侧；`src/ada/`没有导入它们。原始数据、模型与日志不提交Git，下载目录为`.local/data/`。

## Enterprise-Bench：核心数据已实际读取

- 作者仓库：[devrev/enterprise-bench](https://github.com/devrev/enterprise-bench)，固定提交`c921345cb64f8045d70f79a3f99717008d68f366`；核对原始README、数据结构说明及根[Apache-2.0 LICENSE](https://github.com/devrev/enterprise-bench/blob/c921345cb64f8045d70f79a3f99717008d68f366/LICENSE)。不以相似名称的数据集替代。
- 文件：[artifacts/data.zip](https://github.com/devrev/enterprise-bench/blob/c921345cb64f8045d70f79a3f99717008d68f366/artifacts/data.zip)，Git blob `8c12908af7b283589a8eb3ac0bdc00b3cc74edaa`；3,084,199字节，SHA-256 `24d6d134067ffc763c953fab8ec28022c98bb4da11aa0e4456798d7f9bb656bc`。
- `sh scripts/get_enterprise_data.sh`获取后校验并在ZIP内解析，不解压、不改源数据。实际79个归档成员、展开总量33,417,412字节，12份JSON均是对象列表；42个账户、32,768条工单，全部工单的`account_id`可对应账户。此为数据读取证据，不是ADA调查结果或评估得分。
- 完整上游环境要求Docker分配8GB，并包含评估服务／云模型费用。8GB整机不能等同于可分配8GB容器内存，因此A采用Issue允许的核心数据读取路径，不启动全服务或付费judge，不声称完整上游环境通过。
- 原始版权和许可证随原项目保留；本PR不重新发布数据或标准答案。
- 审查修订：下载先写独立暂存文件，成功且SHA-256／解析验证通过才以不覆盖方式提升为`data.zip`；中断或校验失败不会发布损坏的正式文件，下次可重新获取。失败暂存保留，不自动清理；已有文件也不覆盖，若其校验失败则明确停止。

## MaDI-Bench：限定本地配对读取完成，非统一开放许可

- 作者仓库：[wbsg-uni-mannheim/MaDI-Bench](https://github.com/wbsg-uni-mannheim/MaDI-Bench)，核对提交`655faa751536b0c33150f681adc1a305c570a114`，上游Python包版本0.2.0。已核对README、pyproject和递归树；未找到覆盖基准整体及标准答案的根许可证。第三方组件的LICENSE不覆盖这些资产。
- [DBpedia源元数据](https://github.com/wbsg-uni-mannheim/MaDI-Bench/blob/655faa751536b0c33150f681adc1a305c570a114/use%20cases/companies/base/input/data/dbpedia_metadata.json)标注该源子集CC BY-SA 3.0，但不能据此认定`sm_mapping_gold.json`或其他GT获相同授权。公开可读不是重新使用／分发许可证明。
- **原阻塞记录：** 初次未定位覆盖整体／标准答案的许可证，暂停获取；负责人说明没有额外许可。这个历史记录保留，不把根LICENSE缺失本身当作全部资源不可用的结论。
- **解除理由／使用依据（2026-10-07）：** 负责人补充限定本地读取安排，不代替第三方版权。实际直接读取[官网](https://wbsg-uni-mannheim.github.io/MaDI-Bench/)的公开下载与评估用途说明，Artifacts per Task明确列出源表、目标schema、gold schema mapping；[固定版本README](https://github.com/wbsg-uni-mannheim/MaDI-Bench/blob/655faa751536b0c33150f681adc1a305c570a114/README.md)“What is in the repository”及schema matching评分章节对应到`use cases/companies/base/input/`具体文件。来源元数据保留DBpedia署名与CC BY-SA3.0声明；未发现与本次必要文件限定本地配对解析冲突的条款、额外同意／费用或访问限制。此判断只覆盖本次操作，不认定全部资产可商用。
- **实际读取：** 下载前本机约21GiB可用，所选四文件合计1,183,503字节；仅存`.local/data/madi-bench/companies-base/`。10,085条源记录、9列、9个目标schema属性；gold共有21项对应，其中所选源的9项全部在源列／目标属性中存在，目标数据集一致，找到非空记录与gold对应，配对通过。未输出原记录、字段对应正文或答案；未下载其他来源／测试集、全量数据或完整评测流水线。
- **复现：** `.venv/bin/python testbed/madi_bench/inspect_pair.py .local/data/madi-bench/companies-base --download`；至少64MiB剩余空间才下载，核对固定文件长度及Git blob，再报告SHA-256、计数和布尔校验。不覆盖已有数据、不删除文件。来源URL固定为上述提交的`use%20cases/companies/base/input/`，下表给出后缀。
- **写入恢复：** 必要文件先写同目录独立暂存，flush／fsync并校验长度与Git blob后以原子硬链接发布，已有目标（含并发创建）不覆盖。中断或摘要错误不发布正式文件，下一次可重试；成功和失败暂存均保留在受控本地目录，不自动清理。已有正式文件不符合校验则明确停止，不能静默修复／覆盖。

| 文件后缀 | 字节 | SHA-256 |
| --- | --- | --- |
| `data/dbpedia.csv` | 1171597 | `c3e154fdd068d939b1724b57b4b2cd84b157a977a532646004a206cd2b418a37` |
| `data/dbpedia_metadata.json` | 2917 | `beb102f80e8f592f47b300590a23049f3f888ea7d384193e87b0e828a747e9cf` |
| `schemamatching/target_schema.json` | 4333 | `2b198a554bab5d2f72fcf6e5972d3855e9ac47bd1ae88ccacebbb1a6c5601e81` |
| `schemamatching/sm_mapping_gold.json` | 4656 | `e43ee4bdc6bbcbd60edee930d3e8847477d8892fd51d78d90311a8eb4df7ca01` |

**权利边界：** 依据官方基准下载及评估说明，完成限定的本地配对读取；未确认覆盖全部资产的统一开放许可，未开展再分发或商业使用。不用于训练／微调、公开演示数据包或商业服务，不上传原始数据／标准答案；DBpedia、PyDI及组件许可不扩展到全部人工标注。明确冲突、额外同意／费用／绕过限制或具体第三方权利／隐私／来源争议出现时，只暂停受影响文件／操作并请求必要澄清，不擅自联系作者。这不是“许可证检查全部通过”或“负责人授予第三方版权”。

## BPI Challenge 2019：官方页面可访问，未下载

- 作者入口：[4TU官方DOI](https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1)；实际跳转到[版本1页面](https://data.4tu.nl/articles/_/12715853/1)，2026-10-07 HTTP200，页面标题BPI Challenge 2019、作者Boudewijn van Dongen、Version 1、CC BY4.0。
- 官方元数据给出下载入口`https://data.4tu.nl/ndownloader/items/35ed7122-966a-484e-a0e1-749b64e3366d/versions/1`；页面同时提示存储维护期间上传／下载暂不可用。仅证明数据介绍页和官方入口存在，不证明实际下载可用。
- A不下载完整数据集、不做跨域流程。不声称取得文件或已算文件哈希；维护恢复后若后续任务需要下载，须重新核实。

## B组限定使用记录（2026-10-07）

本次B沿用A已核实的Enterprise固定ZIP，仅在本地投影account_id连接标识：accounts 42条、tickets 32,768条。原ZIP SHA256 `24d6d134067ffc763c953fab8ec28022c98bb4da11aa0e4456798d7f9bb656bc`；投影SHA256 `4d0121c2993117ff061ffaaa76a05a9a7734a6f5ed5f571b9da23a102f5fc642`。prepare_b.py仅新建输出、不覆盖原文件；主测受控缺值／空表另存，仅统计结果进入模型。不是完整基准评测，不使用Enterprise业务标准答案训练／提示模型。

两模型官方权重仅.local；Git仅保存模型身份、哈希、统计轨迹与[比较报告](reports/local_model_comparison.md)。MaDI本次B不新增下载或模型使用，A的限定本地配对读取声明及统一许可未明确等限制保持，不扩大为商用、再分发或云端权限。


## Gate A 制造业候选：实际核验，真实全流程 PARTIAL（2026-10-20）

[Order Picking Dataset v1](https://data.mendeley.com/datasets/pf2w725pw3/1)，Rodrigo Furlan de Assis，2024-12-24，DOI 10.17632/pf2w725pw3.1，CC BY 4.0。发布方说明为 WMS SQL 提取后匿名化/随机化，并非未经处理的企业原始台账。实际下载 README、Product、Customer_Order 三个必要文件共 9,468,999 bytes，均匹配官方 SHA256；未下载 CAD、导航、全量环境。标准 Python 下载曾遇 403，普通 curl 官方重定向成功；没有绕过登录/权限。

[脱敏核验记录](reports/gate_a_source_inspection.json)保存下载入口、大小、哈希和实际统计：208 唯一产品引用；122,370 订单行、32,634 订单号、2,517 产品/尺码组合；引用无未匹配，16 行缺尺码、33 行数量非正数。单位是 units，不推断为双。原记录完整只读保存；异常不消除或假装通过。

只选择 3 个各含两个合法尺码的产品结构作为小切片，派生别名，不外发原客户/操作员/产品代码。来源行链只留本地 evaluation 目录；模型工具无法访问。模拟合同、数量、库存占用/待检、生产、质检、发运和时间/权限规则全部显式标记，模拟时点 2026-10-20T08:00:00Z；不从仓库存储策略推断可分配量。缺少真实制造过程数据，所以只证明公开身份结构的部分复用，GA-AC-04 PARTIAL，不是原企业全流程验证。

复现：`PYTHONPATH=. python testbed/manufacturing/acquire.py .local/gate-a/source`，然后 `PYTHONPATH=. python testbed/manufacturing/prepare.py .local/gate-a/environment --source .local/gate-a/source`。首次下载核验、不覆盖已有文件；环境目标必须新建。实际 alias/size/units 与模拟事实在 lineage 区分。来源署名与 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)保留；不声称发布者认可 ADA。
