# Phase 1 覆盖清单

审计基线：工作区 `0e4e0c6e`，未提交文件 146 个。环境为 Windows x64、Python 3.12.0、NumPy 2.5.5、SciPy 1.18.1、.NET 10。工作区包含其他未提交变更，本文件只记录本变更涉及的分析入口。

| 面板/算法 | 执行模式 | 入口 | 联动能力 | 说明 |
| --- | --- | --- | --- | --- |
| PSD | 全段查表或显式按窗 | Review adapter / PSD API | 时间、频段、焦点通道 | 全段结果沿游标查表，锁定窗口按窗重算 |
| RBP | 全段查表或显式按窗 | Review adapter / RBP API | 时间、频段、焦点通道 | 显式窗口可作为持续联动来源 |
| STFT | 全段查表或显式按窗 | Review adapter / STFT API | 时间、焦点通道 | 频率轴保持面板自身设置 |
| FOOOF/Specparam | 按窗求解 | 专用 Review API | 时间、频段、焦点通道 | 质量门拒绝时保留原因 |
| 熵值 | 按窗求解 | 专用 Review API | 时间、频段、焦点通道 | 最短窗口由面板能力声明 |
| PAC | 按窗求解 | 专用 Review API | 时间、频段、焦点通道 | 置换与显著性配置属于面板字段 |
| 静态功能连接 | 按窗求解 | Connectivity API | 时间、频段 | 网络使用有效多导集合，不继承单导焦点 |
| 动态连接 | 区间状态 | Dynamic Connectivity API | 时间、频段 | 游标读取已有状态，显式应用才重算 |
| CAP | 区间状态 | Envelope CAP API | 时间、频段 | 播放只移动状态游标 |
| Gaussian-HMM | 区间状态 | HMM API | 时间、频段 | 状态编号不作为跨结果差值键 |
| 微状态 | 区间状态 | Microstates API | 时间、频段 | 依赖有效多导输入 |
| 模板源定位 | 按窗求解 | Source Localization API | 时间、频段、观察焦点 | 焦点通道只用于观察，逆解保留完整有效导联 |
| FAA/IAPF/Theta-Beta/BrainBeat | 全段查表 | Scalar API | 观察通道 | 不创建游标求解请求 |
| 睡眠分期 | 全段查表 | Sleep staging API | 游标显示 | 分期结果按整段运行 |
| HAI/个体化指标 | 全段或依赖窗口 | Individualized API | 面板声明字段 | 依赖 IAPF 或完整输入时保持独立质量门 |

`ReviewPanelCursorPolicy` 是执行模式的唯一分类入口。没有联动能力的面板只保留自身结果和游标显示，不伪造可联动字段。播放期间不提交按窗求解，拖动结束或显式应用才提交。
