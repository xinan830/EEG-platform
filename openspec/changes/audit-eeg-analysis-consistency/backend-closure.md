# 后端四项收尾｜2026-12-20

基线 c2975ff9，启动时工作区已有 168 条 Git 状态记录。保留同一 Python 3.12 环境、模型和滤波。沿用 [入口清单](g1-audit-report.md) 与 [面板能力](../unify-eeg-analysis-and-comparison/panel-linking-matrix.md)，本轮只追加受影响的服务层证据，不代替 WPF 验收。

## 修改前基线（任务 1.3）

两份授权 EDF 各自临时导入，校验源 SHA-256 前后一致。DS1 d52b02b23d89（1000 Hz，传统命名）、DS2 58bf3309e699（500 Hz，现代命名）。均从登记的导联快照解析 19 导，REF/AVG × none/reject（120 µV），保留 50 Hz 陷波，不应用 ICA。A=[10,30)、B=[35,55) 秒，静态 Alpha；动态、熵和谱分解使用 [10,70) 秒。

下表为矩阵、通道、分窗、状态和可用地图等返回字段的排序 JSON SHA-256 前 16 位，或领域阻断码。改动后要求同字段摘要和阻断码完全一致；这是服务回归，不是公式独立验证。原 PSD/RBP 对照及误差标准分别见 [历史复验](remediation-verification.md) 和 [G1 设计](design.md)。

|来源/参考/策略|wPLI A/B|PLV A/B|coherence A/B|动态|熵|Specparam|
|---|---|---|---|---|---|---|
|DS1/ref/none|ff7a961349d36594 / 8ca68b0e3e379a26|374945d2ec3f4825 / 8b52b811fc9a1d07|edefdd5f8b7369ca / 0016213211b7c4bb|0d5b3f45568513ee|fdf6f372494a5315|551e1c3c577062d6|
|DS1/ref/reject|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|INSUFFICIENT_VALID_WINDOWS|995e12487ff28f26|75ae554e682864f3|
|DS1/avg/none|e1043f6711b8972b / 51f8dbf757258a70|9977faf5c28c588c / bc6ff2e450fde3cd|c9c7c05aec5633bc / 2cf4323adae3f094|be915624917675c9|9dc056c25a80bf7d|14279f1320888128|
|DS1/avg/reject|0bca6c960b1f5d10 / REJECTED_ARTIFACT_INTERVAL|ab752df2665362b1 / REJECTED_ARTIFACT_INTERVAL|9c35b962a775310d / REJECTED_ARTIFACT_INTERVAL|5790e1512b686991|801a78fc669a4dcc|f5e4793b663f132f|
|DS2/ref/none|c32657f2ee5c2025 / 4d887d6ef9c5bf54|b5cd089ad52f2803 / d92b7862d17a4496|e2e7f73b56ea9584 / 46ee17be53656ddc|747f0aa822ed90a5|15bb65e07be648a7|f836211b051cdea1|
|DS2/ref/reject|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|f886d0c9f143ad0e|487f488625e4aec6|2db35cff55211391|
|DS2/avg/none|d081ca927db31f38 / a3edc5f6a7b984de|0c01c503c7110f98 / 3567e7b59320a905|17c828b9acdac9bb / 8adbdee03844c656|6ab6ca4e79852282|f5f545efa7df43ba|b0149ed5e3baaec3|
|DS2/avg/reject|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|REJECTED_ARTIFACT_INTERVAL / REJECTED_ARTIFACT_INTERVAL|50c5cdb95ba61722|e8f244db85a9bd79|69c70fdb83b9a03a|

## 结果与边界

1. 输入与通道：静态/动态连接、CAP、Gaussian-HMM、熵、Specparam 共用预处理构造与按原始列序筛选。重复、缺失或非单电极公式不生成头皮点或网络节点；熵与谱分解保留可计算的导联行。没有把源定位的 19 导门禁移给其他算法。
2. 缓存与溯源：熵、Specparam、微状态绑定通道顺序、公式、参考、地图及电极几何。真实录音底层也可绑定几何；新增测试固定源身份、单独改变电极，覆盖不能依赖底层失效的入口。微状态原来把起点取整到四位小数，200 Hz 下 0.00499 与 0.00501 秒会撞键；现按完整请求区分，验证首样本分别为第 0 和 1 行。命中缓存仍核对取消及适用的请求 ID。调度器在锁外记录准入等待与释放耗时。
3. 文件职责与规模：仅拆出独立逻辑，保持原接口、求解网格、坐标系、采样时钟、单位与取消所有权。已撤销下列 6 个文件的规模例外。

|原文件|前 → 后（行）|移出职责|
|---|---:|---|
|spectral_analysis.py|582 → 382|spectrum_contract.py：PSD 边界检查、单位转换、响应及溯源；批量与后部 ROI 调用相同校验|
|source_localization_service.py|432 → 373|source_localization_window.py：时间窗、间隙、重采样和有效时长检查|
|runs/runs.py|479 → 364|run_request_inputs.py：谱请求解析和导联快照校验|
|runs/run_queue.py|471 → 361|run_coverage.py：逐窗状态、采样范围及覆盖核验|
|runs/artifacts.py|448 → 397|artifact_index.py：索引格式、资源限制和摘要检查|
|windows/on_demand_dynamic.py|443 → 399|dynamic_window_recovery.py 与 dynamic_window_responses.py：恢复调度与结果来源标记；服务持有锁与资源|

4. 集中回归：

- 修改前后各跑上表 72 个服务场景，50 个输出的选定字段摘要完全一致，另 21 个静态连接窗因拒收段重叠被阻断、1 个 DS1 REF reject 动态连接窗组不足 4 状态，均与基线同码。熵与 Specparam 返回不代表每个通道均通过拟合质量门。
- 补跑两份 EDF × 四格 × 微状态、CAP、Gaussian-HMM（均 [10,70) 秒）和标准模板 Alpha 源定位（[10,30) 秒，8–13 Hz），32/32 返回。前三者均 19 导、4 状态，重复请求的状态结果一致；源定位每次 20,484 个有限非负 RMS 值，重复请求数组一致。源 EDF 未变。未验证个体解剖真值。
- 同录音 A/B、B/A、A/A 共 24 次预检与计算。所有有值行同窗零差、交换反号绝对误差 ≤1e−9，导出 CSV 与侧车联合 SHA-256 一致。A/B 每格 PSD、RBP 各 95 行，none 下连接 171 条边；reject 下 PSD、RBP 有时长警告，连接双窗不满足条件，0 行。没有替换真实样本、降低阈值或自动确认 ICA。
- 31 个测试文件共收集 307 项。首轮 268 通过、17 失败、1 跳过；修正几何夹具及 3 个原频谱私有方法调用点，补齐调度日志后按受影响范围回归。计入新增边界与调度用例、去重后 306 通过，1 项因 Windows 符号链接权限跳过。非一次全仓执行。历史报告中的 WPF 结果不计入本次。
- G1 实机联动、真实人工 ICA、跨录音同人配对及其余阶段门禁仍以 tasks.md 为准。若出现回归，按上述职责组还原调用方与对应模块，重启后清空进程内响应缓存；无数据库、模型、原始文件迁移。
