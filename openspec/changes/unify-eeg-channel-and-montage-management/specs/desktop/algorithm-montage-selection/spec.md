## MODIFIED Requirements

### Requirement: Expose historical analysis montage choices

算法详情 SHALL 展示采集历史目录和显式提交、后端验证后持久化的兼容分析配置快照，并默认选择采集时保存的导联配置。回放工作区 SHALL 为当前录音提供唯一导联选择，波形与所有算法面板共同读取该选择；算法面板不得保留独立的导联选择。对本身未附带采集导联的文件，系统 SHALL 默认使用经源列验证的原始输入，并独立判定派生和空间分析资格。两类工作区的选择都 MUST 绑定对应记录的通道快照及实际源信号，不得根据当前全局设置隐式替换历史映射。

#### Scenario: Register current compatible alternatives for a record without a saved catalogue

- **WHEN** 客户端显式提交与记录通道兼容的完整导联配置定义
- **THEN** 后端独立验证设备、通道配置身份、物理映射、硬件参考及地、公式依赖和 V 单位
- **AND** 验证通过的定义单独保存为记录范围内的不可变分析快照，内容变化生成不同身份
- **AND** 下拉框返回新配置及其分析输出，重新加载仍可解析相同快照
- **AND** provenance 区分采集快照与分析配置快照，原始 manifest 和样本文件不变

#### Scenario: Open a record with a saved acquisition montage

- **WHEN** 用户在算法列表选择一条具有有效通道配置和导联映射快照的已完成记录
- **THEN** 页面显示导联配置下拉框
- **AND** 默认值是采集时保存的导联配置
- **AND** 页面不修改原始采集数据

#### Scenario: Open a recording-review workspace

- **WHEN** 用户打开具有已验证导联目录的完成记录
- **THEN** 回放工作区使用记录文档规定的采集默认导联初始化唯一选择
- **AND** 波形与所有算法面板读取相同的导联快照
- **AND** 原始采集数据保持不变

#### Scenario: Historical montage choices are incomplete

- **WHEN** 记录所需的历史导联目录遗失、源通道映射不唯一或快照与原始通道表不一致
- **THEN** 页面显示结构化不可用原因
- **AND** 不允许提交依赖该配置的算法 Run
- **AND** 不得使用当前全局配置或通道位置猜测替代映射

#### Scenario: The selected review montage is unavailable

- **WHEN** 记录声明的导联目录无效或当前选择与记录通道不匹配
- **THEN** 回放工作区报告结构化不可用原因
- **AND** 依赖该映射的波形或算法操作不得替换为其他导联

#### Scenario: Ordinary file has no acquisition catalogue

- **WHEN** 导入文件有唯一可读的 EEG 源列且未提供采集导联
- **THEN** 回溯和独立详情默认显示原始导联及实际参考状态，允许符合条件的原始通道分析
- **AND** 无可切换配置时禁用配置选择并显示原因，禁止构造虚假的采集快照

#### Scenario: Declare a shared reference during import

- **WHEN** 用户在导入时依据采集记录明确声明各 EEG 源列共用参考
- **THEN** 后端校验源列与参考冲突，将声明与录音摘要及 EEG 列集合一并保存，具体参考点仍可为未知
- **AND** 重新打开录音即加载经验证的导联目录，回溯仅管理当前导联选择
- **AND** 更换身份或当前导联后，过期选择及在途结果不得覆盖当前结果

#### Scenario: Display overlay does not change analysis

- **WHEN** 用户启用临时在线显示导联
- **THEN** 界面同时说明临时显示和实际分析输入，退出覆盖后恢复工作区选择
- **AND** 临时选择不得写入科学请求或改变采集默认值
