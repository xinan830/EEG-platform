## ADDED Requirements

### Requirement: Preserve time scope and result validity
回溯面板 SHALL 在重建输入时保留显式锁定的绝对时间窗，禁止将无效结果用于对比。
#### Scenario: Reconfigure a locked spectrum
- **WHEN** PSD、RBP、STFT 锁定 [50,70) 秒后修改预处理
- **THEN** 请求使用新配置和原锁定时间，解除后使用新配置
#### Scenario: Invalid result
- **WHEN** 参数改变、请求取消、失败或未完成
- **THEN** 不能将旧时间窗与新参数冻结在一起

### Requirement: Schedule cursor operations consistently
按窗算法 SHALL 在播放和拖动中延迟游标重算，暂停后只补算变化的窗口。
#### Scenario: Resume on release
- **WHEN** 播放时拖动再松手
- **THEN** 只更新时间指示，暂停后按开关补算且同窗去重
#### Scenario: Independent fields
- **WHEN** 只联动 STFT 通道或锁定 PSD 时间
- **THEN** STFT 的通道锁不阻止时间跟随，独立频段面板仍可读取最新配对窗口

#### Scenario: Open a linked target
- **WHEN** 目标面板尚未打开且请求联动时间窗
- **THEN** 首次计算直接使用目标时间窗，避免重复请求

### Requirement: Parallel filter cancellation
后端 SHALL 在并行滤波期间允许同一窗口的各工作线程安全检查取消和租约状态。
#### Scenario: Multi-channel recording
- **WHEN** 长录音触发并行通道滤波
- **THEN** 各线程可读取已提交的执行状态，无线程归属异常，任务结束后关闭连接

### Requirement: Independent interactions and verified reuse
回溯工作台 SHALL 保留联动等待期间的独立操作，按实际完成的输入判断结果可否复用、导出和冻结。
#### Scenario: Slow target
- **WHEN** 动态连接未完成时在功能连接移动游标、暂停或选频段
- **THEN** 功能连接按新参数更新，不得把旧结果标为新参数
#### Scenario: Restore layout and reapply a link
- **WHEN** 载入保存的频段和窗长或手动改频段后再次应用原联动
- **THEN** 实际请求、完成结果及对比参数一致
#### Scenario: Pause between ticks
- **WHEN** 两次计时器更新之间暂停
- **THEN** 未锁定的图表游标同步到最后采样位置，跟随关闭时不触发按窗求解
