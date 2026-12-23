# Phase 1 输入与执行差异矩阵

本表用于逐入口复核请求值和实际值。公共字段来自录音登记、导联快照和预处理快照，面板只覆盖其声明字段。

| 维度 | 公共规则 | 允许的面板差异 | 失败/阻断语义 | 证据 |
| --- | --- | --- | --- | --- |
| 时间 | 文件绝对秒 `[start,end)`，按采样率落到样本边界 | 最短窗口、epoch、滑窗步长由算法契约决定 | 越界、零长度、完整窗不足返回结构化原因 | `ReviewLinkedWindow.OnSampleGrid`、各 API request |
| 通道 | 使用 montage 有效输出顺序，保留角色和单位 | 单导观察面板可选焦点，多导网络保留完整集合 | 缺导、重复别名、非 EEG 或共同集合不足时阻断 | montage snapshot / provenance |
| 参考 | REF、AVG 和在线导联由预处理快照明确记录 | 源定位保留求解投影字段 | 参考缺失或不兼容时拒绝静默回退 | preprocessing payload |
| 预处理 | 滤波、陷波、坏段策略、ICA 决定进入输入摘要 | 仅支持相应质量门的算法读取该字段 | ICA 缺失/过期/未人工确认只阻断依赖项 | preprocessing provenance |
| 单位 | 内部 V/float64，显示单位由响应契约声明 | PSD、带功率、RBP、源值各自保持原定义 | 单位缺失不得输出可比数值 | response contract |
| 缓存 | 录音摘要、输入摘要、算法版本和配置参与键 | 纯显示切换不应创建新求解 | 输入变化、取消或版本变化必须失效 | generation cache / request revision |
| 取消 | 新窗口提升 revision，旧请求不得发布结果 | 慢速源定位不阻塞独立目标 | 协作取消返回取消状态并清理暂存 | per-panel cancellation source |
| 导出 | 只导出已核实当前结果和输入摘要 | 图像、CSV、JSON 按面板字段输出 | 过期、阻断、缺证据结果不可导出 | export snapshot validation |

已确认的设计差异包括静态连接的完整分段规则、动态状态的滑窗规则、源定位的 4–60 秒限制和 RBP/PSD/STFT 的显式窗口结果。它们属于算法契约差异，不通过表面统一消除。
