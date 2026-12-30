## Purpose

为不同来源的脑电录音提供可核验的信号身份、采集参考证据和派生导联规则，使用户能从任一科学结果追查到来源及实际参与运算的信号，并能识别无法安全计算的情况。

## ADDED Requirements

### Requirement: Preserve source columns independently of presentation

系统 SHALL 按来源和列唯一标识原始信号，保留标签、单位、采样率、校准、事件、时间基准和可用区间。界面 SHALL 区分原始通道标签、可编辑的通道映射、只读导联预览、生理身份和显示选择。原始通道标签旁的说明图标提示该列保留文件中每条信号自带的标签。

#### Scenario: Rename and hide

- **WHEN** 用户将 EEG Fp1 规范为 Fp1，隐藏该行并重新打开
- **THEN** 原文始终可见，波形隐藏，合格科学输入的源列、数值和顺序保持不变
- **AND** 仅修改显示设置不改变科学指纹，电极身份实际改变则更新相关修订

#### Scenario: Preview an electrode correction

- **WHEN** 用户编辑导入表中的 EEG 电极映射或切换共同参考声明
- **THEN** 导联预览立即按当前映射刷新，保留源文件标签、单端或双极结构及已有参考提示
- **AND** 有效的双极编辑按正端到负端显示，共同参考预览不替代导入校验，修改不改变源列、波形样本或采样信息

#### Scenario: Resolve corrected electrodes at every read

- **WHEN** 原始 T4 或 T4-REF 经核实映射为 F4，另有 C4、T6
- **THEN** 保存、重开、参考验证和派生公式使用 F4，纵向双极按 F4-C4 配对，保留源列和参考提示
- **AND** 同名非 EEG 源列保留独立读取名称，已确认 EEG 的位置冲突禁止派生。设备和导出快照遵从已验证的采集公式
- **AND** 同一录音已有有效临时确认时，另一请求不能覆盖它，撤销必须匹配确认凭据

#### Scenario: Multiple source formats

- **WHEN** 读取 EDF、BDF、支持的 MAT 转换结果或设备记录中的等效输入
- **THEN** 请求顺序和绝对半开样本区间一致，内部按 float64 伏特交付，缺口、事件和校准依据可追溯
- **AND** 转换记录可回查原始来源、单位选择和产物，未知单位或不明确轴向不得猜测

#### Scenario: Conflicting labels

- **WHEN** 两列映射到同一必需电极，或匿名列尚未完成映射
- **THEN** 可区分的原始列仍可查看，依赖唯一位置的操作报告源列冲突，禁止按行号或邻近电极替代

### Requirement: Distinguish signal structure and reference evidence

系统 SHALL 独立记录单端、双极、辅助或未解析结构，及采集参考点、共同参考组、依据和冲突。标签建议不得自动成为采集事实。

#### Scenario: Unknown reference

- **WHEN** 用户将 CH001 确认为 Fp1，或文件仅注明 REF
- **THEN** 系统保留未知信息，不能单凭名称、导联候选 ID 或客户端声称的参考放行依赖共同参考的操作

#### Scenario: Original bipolar input

- **WHEN** 文件中的 Fp1-F7 被改名为 Fp1
- **THEN** 仍保留原始正负端和差分属性，不得提供独立 Fp1 或 F7 电位

#### Scenario: Import declaration is bound to the recording

- **WHEN** 导入明确声明共同参考且后端通过单端结构、唯一电极及参考标签冲突校验
- **THEN** 参考依据记录为导入用户声明，绑定原始录音摘要与 EEG 源列集合
- **AND** 关闭窗口不会撤销录音声明，原有无依据录音继续保留未知参考状态

#### Scenario: Mixed references

- **WHEN** 原始通道分别注明 M1 和 M2，或用户声明与可信快照冲突
- **THEN** 系统拒绝将冲突组声明为同一参考，提示冲突来源并保留上次有效配置

### Requirement: Derive only supported signals from verified dependencies

系统 SHALL 验证正负端、参考集合、单位和输出顺序，提供原始、平均、双耳、纵向及横向双极和已支持的自定义导联。各输出以独立 ID 和公式识别。

#### Scenario: Validate derived values

- **WHEN** 同参考下某采样点 Fp1、F7、Cz、M1、M2 分别为 10、4、1、2、6 µV，平均池明确选前三项
- **THEN** 原始 Fp1 为 10，Fp1-AVG 为 5，Fp1-(M1,M2) 为 6，Fp1-F7 为 6，F7-Fp1 为 -6，单位均为 µV
- **AND** 显示与计算都保留实际公式，数值偶合不能合并公式，切换参考不改采集证据

#### Scenario: Required member absent or unusable

- **WHEN** 双耳缺 M2、参考成员不可用、源列不唯一或自定义公式循环
- **THEN** 不可验证的输出不可选，明确列出原因，禁止静默变成单耳、补零或更换集合

### Requirement: Enforce input eligibility per computation

系统 SHALL 按每项计算的明确输入条件核验源列、角色、参考、有效时长和质量，区分原始、公共科学预处理、专用模型、生理信号及实时输入。后端独立验证。

#### Scenario: Spectrum and spatial eligibility differ

- **WHEN** 同一时间段只有可用原始 EEG 信号，缺少可信共同参考或标准位置
- **THEN** 合格的单通道频谱可算，不能验证的空间输出显示具体缺项，禁止将失败显示为零

#### Scenario: Dedicated inputs

- **WHEN** 用户改变显示滤波、隐藏通道或更换仅显示导联
- **THEN** 模型原始列及专用参数、睡眠生理输入和公共科学输入不因此改变
- **AND** 科学预处理或身份真正改变时只重算受影响路径，保留坏道、坏段、ICA 审核与质量限制

### Requirement: Preserve execution evidence across sessions

运行、比较、批处理和导出 SHALL 记录来源、选择依据、公式、通道序列、实际采样率、单位、预处理、请求及实际区间、有效样本、质量和失败状态，区分历史事实与本次确认。

#### Scenario: Stale request

- **WHEN** 计算期间更改身份、撤销确认或切换参考，旧请求晚到
- **THEN** 旧响应和缓存不能成为当前结果，重放过期选择须拒绝并提示重新读取

#### Scenario: Reopen historical data

- **WHEN** 重开有完整、缺失或损坏证据的历史记录
- **THEN** 分别恢复已验证选择、限制依赖项或报告损坏，旧运行不得获得事后虚构的参考依据
- **AND** 原始文件、历史采集快照、已完成结果保持不变
