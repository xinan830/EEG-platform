## ADDED Requirements
### Requirement: 录音输入及结果边界
系统 SHALL 独立解析原始列映射，由分析运行层负责核验和恢复频谱，并在文件导入及重新打开时验证非连续格式的实际时间。

#### Scenario: 外周心电
- **WHEN** 电压列使用 P EKG 标签
- **THEN** 默认识别为心电，保留显式身份配置。

#### Scenario: 不连续的记录时间
- **WHEN** EDF+D 或 BDF+D 的时间标记存在跳跃或缺失
- **THEN** 拒绝将其解释为连续采样，返回明确的时间诊断。
