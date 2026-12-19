# Spec Delta

## Purpose

用两份冻结的分析快照描述同一被试在不同条件或日期下的指标变化，提供逐指标质量判断、可复核差值及可供批量、统计和报告消费的稳定数据。

## ADDED Requirements

### Requirement: Independently frozen pair
工作台 SHALL 独立固定 A/B 的录音、内容摘要、文件绝对秒、原始样本区间、参考、预处理和算法身份。跨录音确认同一被试，拒绝身份冲突。

#### Scenario: Replace one side
- **WHEN** 用户更换 B 或 B 侧审核失效
- **THEN** 保留 A，立即使旧差值及其导出失效，不借用 A 的 ICA 决策

### Requirement: Metric level comparability
后端 SHALL 在预检和执行时逐项校验有效参数、规范通道顺序、单位、网格、算法版本与质量。结果只允许同语义的 B−A，保留两侧依据。

#### Scenario: Permuted electrodes
- **WHEN** 两侧通道仅顺序不同且身份唯一
- **THEN** 按规范身份对齐后计算并返回两侧原索引；重复身份阻断受影响项

#### Scenario: Partial mismatch
- **WHEN** PSD 频率格不同、状态未匹配或模板顶点身份不一致
- **THEN** 相应差值为空并显示原因，其他可比项继续，禁止零填充和隐式插值

#### Scenario: Direction and unit
- **WHEN** 同分母 RBP 的 A 为 20%、B 为 25%
- **THEN** 返回 +5 个百分点；交换后为 −5 个百分点，不标注统计显著性

### Requirement: Traceable presentation and export
工作台 SHALL 共用绝对图色标、差图使用零对称色标，导出带方向、单位、条件及质量原因的长表和双侧可追溯清单。

#### Scenario: Reconstruct a difference
- **WHEN** 用户导出包含有效和受阻指标的比较
- **THEN** 每个有效差值可从未显示舍入的 A、B 和规则复算，受阻值为空附原因，清单可回查实际窗口、通道、参数、模型版本和有效时长
