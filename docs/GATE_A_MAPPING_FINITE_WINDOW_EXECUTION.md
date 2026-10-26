# Gate A 归组有限窗口执行记录

2026-10-26。负责人明确回复「批准有限窗口，按门槛连续推进（建议）」，批准对象为 `2171dcd3bc5cc6e1922cdb48207bb8f909ff84d5` 的[有限窗口决定](GATE_A_MAPPING_FINITE_WINDOW_DECISION.md)。批准文档原样保留，SHA256 `ec1a959b94296aac8ab187aa6f7c6266daafc4332649fa3c49d1fe3a3996d20a`。本记录追加执行状态，不把原待决文本改写成历史授权。

## 已批准的边界

先完成新版本与预算接线的副本测试和定向 Review，再运行唯一一次资格，最多6请求；最终候选完整且两份独立语义评审通过，才进入唯一一次完整八条款 Gate A，最多38总请求。负责人最多4次、ADA合同纠错最多1次，均共享38请求；不追加run，不重启两个旧失败资格，不释放两笔UNKNOWN。新UNKNOWN、计费不明、安全问题或资金不足停止受影响调用。不可修合同错误、唯一纠错失败、语义不达标终止窗口。

固定 qwen3.7-plus-2026-05-26、原位置输入上限／输出12288＋10预留、360秒、零传输重试不变。2026-10-26重新核实[官方北京价格](https://help.aliyun.com/zh/model-studio/model-pricing)：256k以内输入¥2／百万token、输出¥8／百万token；[输出上限](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions)包括思考与回答，官方说明最多有10token误差。不按缓存、折扣或赠金估算。

原407请求／57runs，输入2,200,092、输出1,223,886token，占用¥22.579296；405SETTLED、2UNKNOWN、0PENDING。新最多44请求／2runs，输入6,280,000、输出541,112token，最高¥16.888896，累计最高¥39.468192／¥40，余¥0.531808。新累计帽451请求／59runs，旧UNKNOWN预留¥0.303264不释放。这是程序保守估算，不是平台最终账单。

## 接线与离线证据

新增 `mapping_successor`，只对新资格／完整run启用 `mapping-groups-v1`＋`action-audit-v2`。九个旧run按固定ID、原manifest、原请求和原日志只读重建；两个失败资格有独立退休身份，未用槽不得重新消费。旧七接口原父子纠错链与新解释后的业务／权限结果逐一核对，不把离线兼容说成模型遵守过新提示。

[实际账本副本演练](reports/gate_a_mapping_window_copy.json)通过：复制原账本及九run，断网执行新freeze准备、只读预检、一次迁移、只读及可写重开；副本仅plan和plan_amendments改变，重复打开不重复迁移。原文件／表、历史日志和费用完全不变。正式迁移将在本轮Review闭合后执行。

[完整容量复核](reports/gate_a_mapping_window_capacity.json)使用当前实现：所有可完成路线和预算合法但未完成路线满足原额度及10%余量；不可达额外压力仍保留真实拒绝。有限夹具不是任意输出容量保证，真实超限仍为未完成。

[真实Docker零API检查](reports/gate_a_mapping_window_docker.json)完成软件模型驱动的完整流程、独立审核暂停、受限Docker及容器外实际文件检查，源不变。模型、负责人和语义评审为明确软件替身，不计作正式Gate A业务验收。

[本次组合回归](reports/gate_a_mapping_window_tests.json)：822项通过，95.32秒；先前定向51／80／148项为重叠检查，不相加。[专门Codex Review](reports/gate_a_mapping_window_review.json)已完成，固定检查 `2171dcd..157762f` 实际差异、相关调用与测试，无可操作发现；审查者未重跑作者测试。代码、容量、费用接线通过不代表需求语义达标。主机评分标准只绑定在评审侧，不加入业务模型输入。

## 仍须真实验证

Gate A约77%工程估计，未验收。GA-AC-03、05～08仍缺同版真实最终需求、调查、负责人、有依据的编码关联修复、沙盒及外部验收闭环；GA-AC-04真实素材PARTIAL边界不变。GA-AC-01／02／09／10沿用既有证据并由本次接线补强，最终仍须真实运行结果、适用head审查和负责人验收。

模型可见 `calls_remaining` 仍表示ADA提议上限余额；预算程序按ADA＋负责人共享普通槽检查。因此尾部剩余ADA提议额度不保证还能完成需负责人参与的动作，程序会在发送前拒绝超额并保留未完成。此次不改变提示语义。

不合并PR、不关闭Issue、不启动Gate B/C。

## 资格运行前核对

新freeze `9ebce6f773b143fbd3b80003cc99d1c5ed8955f5daea3e21b682e116a3c78da1` 与副本演练一致；桥收据 `93b05f31e56f49dbd468c1838e54f699b00f214fcdf5808052f4d2ec439f419b`。评分侧原rubric-v2 SHA256仍为 `f3670b30a08d58981d024f7b7a7ccfd95e235ccff8f7b05891098cf7eeffc20e`，仅核hash，没有加入业务模型输入。所有离线启动门槛闭合；本记录写入时尚未修改原总账或发送资格请求。

批准的启动命令：`ada gate-a priority run --freeze .local/gate-a-mapping-paid-20261026/freeze.json --runs .local/gate-a-priority-paid-20261025/runs --unit priority-qualification --execute`。先在同shell关闭跟踪、source用户指定凭据文件，仅输出PRESENT/MISSING；不额外发连通性测试。
