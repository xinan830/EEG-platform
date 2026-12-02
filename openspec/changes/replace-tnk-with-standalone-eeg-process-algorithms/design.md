# Design: TNK 退役与独立参考算法接入

## Context

修订日期：2026-12-01。动机与算法范围见 `proposal.md`；本文件定义实施顺序、职责、数据与验收边界，当前不表示功能已经实现。

现有可复用入口包括 `algorithms/builtin_modules.py`、`algorithm_runtime/registry.py`、`services/analysis/algorithm_recording_context.py`、`services/analysis/posterior_roi_source.py`、`services/analysis/windows/`、`services/live_analysis/live_analysis_coordinator.py` 和 WPF 现有官方卡片注册。优先扩展这些入口，不复制另一套 Run/Review/采集运行时。

核对参考源码后，原计划存在以下必须修正的问题：

| 问题 | 源码证据 | 本轮规划决定 |
| --- | --- | --- |
| 虚拟 Oz 合成顺序与现有 IAPF 不一致 | `posterior_roi_source.py` 先预处理来源再合成 | 保持现有顺序，抽共享底座不能悄悄改变已发布 IAPF |
| 三个候选被描述成连续合格 | 参考 `processor.py:912-985` 坏窗跳过，不清空候选 | 累计三个合格候选、相隔至少 5 s，锁定中位数 |
| “端到端 1:1”忽略了滤波差异 | 参考短窗指标为带状态 `sosfilt`；本平台为零相位分析 | 验证分为核心公式 parity 和本平台流水线验收 |
| BrainBeat 同时声明保留与删除双入口 | 目录 delta 删除了两个独立入口的 Requirement | 保留 classic 与 individualized 两个 ID，只升级后者 |
| 所有 BrainBeat 仍被旧规范要求 4 s Welch/独立窗口 | 目录及 `analysis/official-brainbeat` 仍有旧约束 | 新个体化路径明确升级至 2 s Welch/状态递推，补齐 delta 后才实施 |
| FAA 静态默认丢弃不一致 | 提案/设计写 12 s；旧普通静态 API 不丢弃 | 普通静态/滚动动态默认 0 s；时段报告默认 12 s |
| 参考会复用旧值或中性值掩盖当前窗失败 | `processor.py:1153-1243,1388-1480` | 当前值不可用时断线，历史内部状态可以按规则保留 |
| 参考综合分还含 UI 随机种子及惯性平滑 | `eeg_biofeedback.py:287-352,2138` 附近 | 仅迁移后端确定性综合公式，不迁移随机首分/前端 DSP |
| RBP 不能称为相同算法口径 | 参考四频段到 30 Hz；本平台五频段到 50 Hz | 保留当前五频段，列出差异，不强行数值对齐 |
| 检查点并不保证首次随机定位只重算 30 帧 | 冷缓存不存在前序检查点 | 明确冷算与热定位成本及取消机制 |

## Goals / Non-Goals

**Goals:** 交付三个新官方 ID（`cortical_hai`、`meditation_feedback`、`fatigue_index`），升级两个现有模块（`faa`、`brainbeat_individualized`），打通算法页/回顾/实时；退役 TNK 可执行路径，保留历史元数据、录音、产物与冻结证据。

**Non-Goals:** 不迁移 Qt、SDK 或参考工程的全局处理器；不新增数据库表；不改 classic BrainBeat、Theta/Beta、PSD、STFT、RBP 的既有科学语义；不重做已经收口的独立 IAPF；不把测试一致性当作临床证据。

## Decisions

### 1. 参考来源、复刻边界与可复现证据

本地 `设计/` 为忽略目录，仅用于阅读，正式模块、测试与构建不得 import 它，也不得要求 CI 检出它。实施第一步保存独立合成输入/输出夹具、生成说明、源位置/文件 SHA-256、许可证/来源核对和实际 NumPy/SciPy/MNE/specparam 版本；不复制整个参考项目作为生产依赖。

本次读取文件签名（SHA-256）：

| 相对 `设计/eeg-process-main/` 路径 | SHA-256 |
| --- | --- |
| `src/processing/processor.py` | `64fac13099370b5e51c59a26489409ab65cc7a770e2f4b21ada5ec63ab2be8ce` |
| `src/processing/iapf_estimator.py` | `9dca3b79c45af8ef05e65e5df4dc31da7e72605ce3c1a95f45d156e76c2bf169` |
| `src/app/eeg_biofeedback.py` | `1f7adcea61f93c0076f920b39c46a86b49337604edee7652611235562bf17fd2e` |
| `uv.lock` | `e60f45aa39d15c5e14bc0a32be9c524253d3ec32909fc81f20dbd5ca27146007` |

比较分层：

- 核心层：完全相同的已滤波波形/PSD、频率栅格、IAPF 与状态序列；参考掩码端点积分（频点 `>=low && <=high` 后梯形，不插值）、`epsilon=1e-20` 的位置、`std(ddof=0)`、log-EMA 初值和递推均逐项核对。
- 流水线层：验证本平台 V/float64、滤波、窗口边界、角色映射、质量门与输出，不拿因果参考滤波与本平台零相位输出要求逐位相同。
- 纯公式按输出尺度使用 `rtol=1e-10, atol=1e-12`；拟合结果在冻结同环境/同输入下使用 `rtol=1e-6, atol=1e-4`，诊断指标另列单位与容差。微小功率不能使用笼统 `1e-6` 绝对误差放过数量级错误。
- 同一实现的全量/检查点重放使用相同运算顺序与输入，数值要求 `rtol=0, atol=1e-12`，离散质量/状态/来源字段完全相等。不得根据实际失败扩大容差来结案。

### 2. 共享角色与信号底座

统一科学流水线固定为：

```text
原始信号 (V / float64)
  ↓
导联角色解析与公式校验（REF / AVG / 指定参考）
  ↓
方案 A 虚拟 Oz：Oz(t) = (O1(t) + O2(t)) / 2（仅在物理 Oz 缺失且两源合格时）
  ↓
共享科学预处理：1–50 Hz 零相位 Butterworth + 50 Hz 陷波
  ↓
各算法按自身科学口径截谱、积分、拟合或状态递推
```

共享预处理结果按录音内容身份、分析导联快照、虚拟来源、滤波/陷波配置和采样率缓存；PSD、RBP、IAPF 及新模块不得各自重复执行平台级 1–50 Hz/陷波。算法专属的频谱截取（例如 IAPF 的 1–30 Hz、HAI 的 1–8/13–25 Hz、FAA 的 8–13 Hz）不属于重复预处理。

已发布 IAPF 的内部来源预处理顺序是兼容冻结例外：抽取共享角色代码时必须保持现有 IAPF 数值与证据不变；若未来改为统一流水线，必须单独提升 scientific/implementation identity、更新缓存键和冻结回归证据，不能在本变更中伪装成纯重构。

职责方向：API/WPF → 应用服务（I/O/配置/调度）→ 算法模块（公式/状态）→ 科学原语（角色解析、虚拟信号、PSD/拟合）。科学原语不访问 HTTP、录音仓储或私有服务字段。`posterior_roi_source.py` 继续承担 I/O 编排。

- 从现有 IAPF 抽取纯角色/公式/虚拟信号逻辑，扩展 F3/F4；不要把整个 ROI 加载服务搬进 `scientific/`，也不将 TNK 处理器改名成为新公共基类。
- 角色有公式时校验 positive 的实际电极与 negative 类型；无公式原始录音只接受明确标签，标记验证级别为 label-only。禁止双极冒充单极、顺序推断、同名错误公式经 fallback 重入。
- 需要成对/合并的角色必须参考一致：有公式比较规范化负输入集合、类型与硬件参考身份；无公式至少后缀一致，并声明参考身份无法由标签独立证明。不同 AVG 负输入集合不能只因后缀相同就合并。
- 确定性选择同参考组：完整合格物理 Oz 优先；不存在合格物理 Oz 才使用合格 O1/O2。公式拒绝或缺源不得静默使用其他电极替代。
- 读取实际需要的源列，在共享导联层完成 `virtualOz(t)=0.5*(O1(t)+O2(t))`，再对角色解析后的完整分析导联一次性执行本平台统一预处理并计算 PSD。共同采样点、共同参考、相同滤波上下文必不可少。
- 虚拟来源的质量证据保留 O1/O2，不能因反相坏信号相互抵消而隐藏源伪迹；pooled PSD 只平均同一有效时间支持的 Pz/Oz 线性谱，不能混合各自不同干净时间集合。
- 不依赖 F3/F4 的算法忽略其坏值；多输出中 Fz 失败不能抹掉合格 Pz/Oz 的单通道结果。共享谱缓存键必须包含来源集合、质量掩码/策略、预处理和谱设置。
- 已发布 IAPF 的 ROI 选择/回退/合成顺序与证据不得因抽取改变；加强跨模块参考匹配若确实改变 IAPF 输出，必须单独显式推进其科学/实现身份并保存新证据，不能标成纯移动。

### 3. 科学参数与输出边界

共同输入 `(samples, channels)` float64 V；样本区间采用 `[start_sample,end_sample)`。所有图表 x 为数据时间秒，动态点标在窗口末端，绝不以墙钟刷新次数推进。窗样本数/丢弃秒数取整策略写入配置/证据，非法低采样率显式拒绝。

固定平台 1–50 Hz 带通与既有陷波配置。离线按既有连续预处理后切窗；实时保留窗口局部零相位作用域，并声明不等价。新短窗模块的 2 s Welch 是参考算法自身参数，不修改全平台默认 4 s Welch，更不新增 75% 重叠。

除兼容冻结的既有 IAPF 路径外，所有新模块都必须消费共享预处理输出，不得在算法包内重新设计带通、陷波或隐式重参考。各算法的差异只体现在窗口、Welch/FFT、频谱截取、质量门、拟合和状态递推，并须在 provenance 中同时声明共享预处理契约与算法专属谱范围。

共享预处理后的频谱职责按以下范围记录，范围表示算法读取/拟合/积分的数据，不代表额外滤波：

| 算法 | 共享预处理后的算法专属频谱范围 |
| --- | --- |
| RBP | `1–50 Hz`，五频段 δ/θ/α/β/γ |
| IAPF | `1–30 Hz`；`specparam` 拟合 `3–30 Hz`，寻峰 `7–13 Hz`；既有计算身份与数值冻结 |
| `cortical_hai` | `1–30 Hz`；`specparam` 拟合 `3–30 Hz`；HAI 分子 `13–25 Hz`、分母 `1–8 Hz` |
| FAA | 2 s 成对 `rfft` 密度，积分 `8–13 Hz` |
| `meditation_feedback` | `1–30 Hz`；以锁定 IAPF 为中心分别积分窄 α `±1 Hz`、宽 α `±2 Hz` |
| `brainbeat_individualized` | `1–30 Hz`；个体化 θ/α 窗按锁定 IAPF 定义，flat 分支拟合 `3–30 Hz` |
| `fatigue_index` | `1–30 Hz`；θ=`[max(4,IAPF−6), IAPF−2]`，β=`[IAPF+2,30]` |

| ID | 默认窗口/步长、谱方法 | 结果及质量语义 |
| --- | --- | --- |
| `cortical_hai` | 30/5 s，4 s Hann、50%、density | Fz/Pz/Oz 与 pooled Pz+Oz 的 exponent/offset；三通道 HAI。按 2 s 不重叠振幅标注、吸收不足 4 s 干净片段，以可用样本时间/总样本时间计算 >=75% 门。pooled 使用共同干净时间支持；不能把 75% 段数称为 75% 时间。IAPF 寻峰门不拦 HAI/有效 aperiodic 参数 |
| `faa` | 普通静态请求区间；滚动默认20/1 s；2 s Hann成对rfft、50% | 逐 epoch 去均值后任一侧 >150µV 成对剔除；至少10 clean epochs；8–13 Hz 积分、ln(P_F4)-ln(P_F3)。普通/滚动 discard默认0；时段默认12 s |
| `meditation_feedback` | 4/1 s，2 s Hann、50%、density，3子段 | 四条0–100曲线与就绪/降级权重；当前无效分量断线，10帧历史/8帧预热按通道隔离 |
| `brainbeat_individualized` | 4/1 s，2 s Hann、50%、density，3子段 | raw相对θ_Fz/相对α_Pz与flat各自log-EMA；Fz/Pz当前窗±150µV门；flat额外需要两通道当前PSD有效拟合，不用30s旧拟合 |
| `fatigue_index` | 4/1 s，2 s Hann、50%、density，3子段 | Fz/Pz/Oz逐通道θ/β及独立log-EMA；非法/零分母与非有限值为null。不得自动继承BrainBeat的整对幅度拒绝策略 |

谱单位为 V²/Hz；FAA功率若公开为µV²必须后端显式乘1e12，并记录单位。aperiodic exponent 是无量纲正指数，log-log斜率是它的负值；offset依赖功率单位，记录拟合输入为V²/Hz及log10约定。

具体核心：

- `cortical_hai`：specparam fixed、3–30 Hz、宽度[1,8]、最多4峰、peak_threshold1.5；HAI=`log10(P[13,25]/P[1,8])`，不去1/f。拟合失败不阻断仍有有效原始谱的HAI，HAI分母失败不伪造零。
- `meditation_feedback`：后枕窄α `[IAPF-1,IAPF+1]/[1,30]` → logistic(center=.15,slope=.055)；空间为额叶/后枕宽α `[IAPF-2,IAPF+2]`相对功率比 → logistic(.45,.15)，posterior占比>=.02才可靠。每通道窄α历史10帧、至少8有效帧，`1/(1+std/mean)`，Fz/Pz/Oz权重.2/.4/.4在可用通道间重归一化，再按[.40,.90]映射。未预热的.65/50分仅诊断，不能当作ready趋势点。
- 综合分：两个分量都可靠=.8稳定+.2空间；仅一个可靠权重1；两个都不可靠=null。放松度不进入综合分。参考“两者均未就绪仍用空间分”作为明确工程差异记录。
- `brainbeat_individualized`：θ=`[max(4,IAPF-6),IAPF-2]`、α=`[IAPF-2,IAPF+2]`，各通道分母`P[1,30]+epsilon`，log输入严格复刻`log(theta_rel+epsilon)-log(alpha_rel+epsilon)`。flat各通道3–30Hz拟合，背景`10**(offset-exponent*log10(f))`外推至完整正频率后线性减、clip>=0，再按残差1–30Hz作相对功率；零有效能量不能用epsilon制造有效比值。两个分支分别预热与递推，坏flat不阻断raw。
- `fatigue_index`：θ同上，β=`[IAPF+2,30]`，逐通道`log(Pθ+epsilon)-log(Pβ+epsilon)`，前三个有效log值均值作初值，之后`.15*log_raw+.85*previous`并exp。间断/坏帧处理见状态表。
- classic `brainbeat`保持现有固定4–8/8–12Hz绝对功率、20/1s、4s Welch与插值端点积分。新个体化使用参考的离散频点掩码积分，配置/证据清楚标识，不改共享积分原语的默认行为。
- RBP保留本平台五频段与通道选择；另列参考四频段及不同分母/谱设置对照，不缩到三通道或伪装为同源等价。

候选版本：新模块各`official-<id>-v1`/对应runtime-v1；FAA推进`official-faa-v3`；个体化BrainBeat推进`official-brainbeat-individualized-v3-raw-and-flat-ema`/`brainbeat-individualized-runtime-v4`；live实现另有明确身份。精确ID集中在manifest/authority，不在WPF再维护一份科学默认值。

### 4. IAPF锁定、状态所有权与顺序

不改变独立IAPF图表：仍显示每次30/5s估计。锁定是依赖算法的频段状态，不得把独立IAPF趋势冻结。

| 事件 | 状态变化与可见结果 |
| --- | --- |
| 新session/新分析范围 | 从该范围起点建立canonical样本网格，候选、EMA、历史为空；数据不得向范围之前或未来偷看 |
| 首次30s之前 | 锁前先验10Hz可产生标为`provisional`的预览；`iapf_source=prior_10hz`、`iapf_locked=false`；主个体化科学值保持null |
| 合格30s IAPF窗到达 | 时间递增且距上一候选>=5s才加入，坏候选跳过不清空；累计3次取中位数，最早约40s |
| IAPF窗与4s指标同一endpoint | 必须先提交该时刻依赖IAPF状态，再计算该帧指标；工作线程完成先后不得改变使用的IAPF |
| 首次锁定 | 冻结global；清空旧频段稳定性与EMA历史，重新预热后才发布已锁个体化值；此前provisional曲线不回写 |
| 当前幅度/功率/拟合坏帧 | 当前对应series=null且给reason，内部已有效EMA不更新；不把last有效值当本帧结果 |
| 普通单窗拒绝 | 不计入有效warmup计数；保留已有有效历史并记录missing-frame数 |
| 源数据缺口/无法追回的调度遗漏 | 显式discontinuity并重建受影响历史/EMA；禁止跳过帧后声称与完整序列等价 |
| montage/参考/滤波/采样率/依赖配置变化 | generation递增、旧结果围栏拒绝、锁和各算法状态重建 |
| 算法卡片隐藏或重开 | 不影响已有其他依赖模块的锁定；结果由会话/分析epoch与配置拥有，不能由UI订阅顺序决定 |

实时每个acquisition session内，按角色/来源/参考/预处理/依赖配置身份共享锁定。仅有依赖模块开启也能驱动依赖计算，不要求用户额外打开IAPF卡。既有registry adapter不得持有跨会话可变EMA。

锁定前不发布三个依赖模块的正式数值，也不推进EMA/稳定性历史；界面显示等待锁定。理想连续合格输入在30/35/40s提交候选，40s指标帧可计入有效历史，三帧EMA最早42s、八帧稳定性最早47s就绪。冥想放松度、空间分布及其降级综合分没有额外EMA门，可在锁定当帧有效；坏帧会推迟相应分量。静态末帧与短区间遵循相同状态规则，分析区间不足40s无正式个体化数值。

本次不放宽声明的Fz/Pz/Oz完整角色：个体化BrainBeat虽然指标分子分母使用Fz/Pz，仍需Pz/Oz完成依赖锁；cortical_hai保持三角色输出。实时硬件参考身份取导联内嵌ChannelConfigurationSnapshot.HardwareReferenceElectrodeLocation，缺失则明确为unknown/null，不能用session UUID代替电极名称。

算法模块用纯`state + frame -> next_state + result`或明确会话实例实现；coordinator只调度与持有生命周期，不能变成各算法公式的集中容器。

### 5. 全量、按需、缓存与实时过载

优先使用现有Run全段后台计算与分页展示；状态算法按完整canonical网格顺序推进。取消按现有execution context传递，取消后不能发布成功结果/检查点。独立窗口任务不能并发修改同一状态。

检查点为缓存而非权威历史：仅序列化原始可验证状态（processed endpoint、IAPF候选/锁/epoch、EMA值与warmup数组、稳定性历史、状态schema与generation），不pickle任意对象，不写新增表。由analysis/windows应用层拥有，复用既有缓存清理入口与原子产物写入。

缓存键包含recording内容身份、完整参考/公式/导联指纹、全部预处理与坏段配置、算法科学/实现身份、依赖IAPF身份、规范化参数、采样率、分析范围起点与终点、窗口步长/网格原点、状态schema；绝不只按recording_id缓存。相同起点区间才允许比较状态一致性。

默认每30个状态步持久化一个checkpoint，实例与磁盘缓存都有上限。热定位从不晚于目标的最近已验证checkpoint重放；只有相邻checkpoint都已建立才可能重放<=30帧。冷定位或checkpoint缺失/损坏则从范围起点或更早有效checkpoint顺序推进，有进度/取消；不能借未来checkpoint、不能捏造预热。

实时继续使用有界worker与非阻塞采集。状态模块每个generation串行；欠账在源保留范围内按网格补算，超过窗口保留范围则显式报告skipped/gap并重预热，不能无限队列。共享锁候选只提交一次，使用帧幂等身份抵抗重试/重复包。并发完成前检查generation，丢弃旧结果与旧next_state。

### 6. FAA滚动与时段控制

保留现有静态/20s滚动趋势，discard默认0；增加显式period报告，默认discard12，先对本period全段预处理再丢弃开头，不能先切掉12s再重新滤波。两种作用域证据区分。2s/1s epoch至少10段实际需要11s完整干净数据，时段丢弃12s后至少23s总数据才可能合格，不把45s样例当作最低时长。

沿现有live recording会话路由族增加有类型period start/finish操作：请求携带period_id、标签、边界sample、montage_revision，支持幂等结束与可重试读取结果；已有采集事件命令仅转发权威边界，后端不按中文label猜测或自动配对任意事件。静息/冥想/评估/睁眼为UI预设标签，普通事件写入行为不改。

每个session仅一个活动FAA period；嵌套开始、无开始结束、跨session、越界/非递增sample明确拒绝。montage变化或源缺口终止该period并给结构化原因，禁止跨参考拼接。暂停录制时不得把预览独有样本混入录制时段。

原始F3/F4独立buffer上限1800s，按样本数精确截断最后chunk（不是可能超限的整chunk追加），记录truncated与实际范围，关闭session立即释放。period结束后后台计算，采集线程不等待。新增HTTP控制/结果响应与现有WebSocket更新一起更新C#请求/DTO/错误映射，并用契约测试锁定具体URI、状态码和字段。

实施接口固定为 `/api/live-recordings/sessions/{session_id}/faa-periods`：POST 开始返回201，`/{period_id}/finish` POST结束和 `/{period_id}` GET读取返回200，DELETE取消/释放返回204。请求分别声明 `faa-period-start-v1`、`faa-period-finish-v1`，结果为 `faa-period-result-v1`。嵌套/重复开始、冲突结束和换导联返回409，未知时段/会话返回404，越界或参数错误返回422；错误沿用code/message/request_id。

桌面时段开始/结束与上传共用串行门，边界采用已确认批次的 exclusive end，结束重试保留首次边界。上传新增 `recording` 查询参数（默认false）；批次聚合在录制/预览状态改变时断开。`source_scope=recording` 只接受同一连续录制段，暂停后的预览样本中断报告；`preview` 可以跨录制状态但不能跨数据缺口。一个会话仅一段collecting，全局collecting+running最多8段，2线程后台计算。关闭卡片取消缓冲并以generation挡住迟到响应；关闭会话删除全部时段。

FAA current科学身份为 `official-faa-v3`，静态/按需/动态实现 `faa-runtime-v3-shared-roles`，滚动实时为 `faa-live-window-v1-shared-roles`，时段为 `faa-period-v1-shared-roles`。时段独立返回实际样本范围、duration_s/discard_s/analyzed_s、clean_ratio及Alpha功率µV²；普通静态/滚动不继承时段的12秒丢弃。

### 7. 数据载荷与WPF职责

新多输出用现有structured/group结果契约，显式声明axes、shapes、series单位、每条series质量/预热/reason与provenance。JSON用null，不发送NaN/Infinity；内部数值数组允许NaN作缺值，序列化边界转换。没有全量结果时不得将单条最新值假装完整历史。

live外层保留`live-analysis-update-v2`共同字段；新模块payload声明独立schema（如`live-metric-series-v1`），以有类型模型表示series/value/unit/state，不把新增字典塞进现有scalar payload而没有版本。`montage_revision`、generation/状态epoch、sample范围、数据time_s、scientific/implementation身份必须可追溯；C#同步消费。

共享视图仅复用展示组件；模块VM仍负责自己的请求、取消、分页和序列投影。三处展示使用同一后端值：

- Cortical/HAI一张卡：exponent与HAI分区，offset单独数值/诊断并写明单位；不同量纲不共用一条轴；实际ROI/virtualOz只读徽章。
- Meditation一张卡：综合+三分量，0–100固定轴，就绪/先验/降级权重清晰；无效系列断线，预热诊断50不画成ready。
- 个体化BrainBeat一张卡两条曲线，raw与flat可各自不可用；经典卡身份保持独立。
- Fatigue一张卡三通道，逐通道状态、单位与缺值；FAA滚动趋势与时段结果明确区分。
- 切录音/范围/参数/导联及关闭卡片取消旧请求；仅当前generation可更新图表；独立IAPF双谱界面保持现状。

### 8. TNK退役与删除边界

先实现通用历史安全处理，再禁用TNK新执行入口；第一/第二批替代模块通过测试后删除TNK实现，不在首个提交先删掉整个可用产品。

| 范围 | 最终动作 |
| --- | --- |
| 注册/科学运行时 | 移除builtin TNK factory、`algorithms/tnk/`、`tnk_reference/`和对应preprocessing/scope特判，不留下退役执行器 |
| API/结果/窗口 | 移除`api/tnk_workbench.py`及main挂载、TNK artifacts/workbench/playback delivery；通用结果访问先识别retired再尝试旧模型解析 |
| 类型/目录/构建 | 清理`OfficialAlgorithmRunConfig`的TNK输入、可执行ID、Definition安装工厂、`pyproject.toml` TNK package-data、打包脚本与规模登记；审计`ai-edge-litert`唯一消费者后移除无用依赖，其他模型依赖不连带删除 |
| 桌面 | 移除Tnk详情/工作台/Review面板/注册/快捷入口，保留共享RecordingSessionManager；历史行经通用retired投影呈现 |
| 历史与证据 | 不删除录音、Run/Definition历史行、历史artifacts、schema迁移、冻结JSON/NPZ和归档规范；旧执行测试可移除，但历史证据不因“零TNK字符串”目标而删除 |

列表/单条Run元数据读取继续成功，不改写持久化status；退役可用性是read projection。新创建/重算/旧科学结果详情用结构化`RETIRED_ALGORITHM_UNAVAILABLE`（HTTP410）；不知道的ID仍用现有unknown语义。旧专用workbench URI在路由删除后404，这是已声明breaking行为，不为它恢复一层旧读取器。只读通用artifact元数据不应触发科学计算。

启动时旧TNK排队/运行中的任务也不能触发registry未捕获错误；通过现有任务恢复边界转成可读失败，不删行、不重写旧科学结果。此处理在删除实现之前先用旧数据库夹具验证。

“无遗留”指无活动运行/打包/WPF依赖；允许历史夹具、retired ID识别、文档与归档出现TNK。扫描分清这些类别，不以简单grep零命中作为验收。

## Risks / Trade-offs

- 状态化升级改变个体化BrainBeat科学语义 → 推进科学/实现身份与缓存键，保留旧证据，不能仅更新测试期望。
- 多算法参考与质量掩码不同 → 不跨不等价配置共享谱或状态；独立IAPF回归作为共享底座提取门禁。
- 首次长录音随机定位仍需顺序计算 → 全段Run先算并分页，冷/热分别实测，不承诺固定毫秒。
- 4s短窗每秒两通道specparam可能拖累实时 → 测量每窗口P95、跳窗/欠账和内存；先复用同窗谱，不为追求速度改公式或换窗长。
- 旧规范覆盖不全 → 当前更新技能仅修订已存在的6份delta；`analysis/official-brainbeat`等遗漏delta必须在实施前通过规范生成步骤补齐。不能直接覆盖主规范掩盖冲突。

## Migration Plan

依赖顺序：冻结参考/补规范 → retired历史读取与入口控制 → 共享角色/typed结果 → cortical_hai → FAA → 状态锁与重放 → meditation → individualized BrainBeat → fatigue → TNK实现/资产清理 → 三端集成验收。

每个批次包含自己的公式/边界/契约测试与能力说明，后续批次不能首次替前批补基本验证。提交按职责分组，每个提交可构建，不将全量改动压成不可回退的单点。

验收矩阵：

1. 同输入核心parity、单位换算、离散积分边界、flat外推与epsilon位置；合成纯1/f、窄峰、弱峰、零功率、NaN与±150µV边界。
2. 通道置换/大小写、混参考/伪标签/缺源、虚拟Oz相位与源伪迹、未使用坏通道隔离。
3. 锁候选好/坏/好/好、重复候选、30/35/40s边界、先验标识、首次锁清历史、不同卡片开启次序。
4. 全量/冷定位/热定位/倒序定位/损坏checkpoint/取消/缓存清理一致；epoch与范围起点不同不能串状态。
5. FAA 22/23s、150µV、F3/F4同片成对剔除、重复start/finish、1800s精确封顶、断流/换导联/暂停与重开。
6. WebSocket/HTTP类型、有限值、旧generation拒绝；WPF BAML/绑定/卡片生命周期、缺值断线与旧TNK历史。
7. 180s和1800s固定合成录音，另用用户本地录音只保存匿名汇总；全段冷算关闭结果缓存，热结果读取与状态缓存分别报告；每算法时间/峰值内存、实时单开与同时开启P95/跳窗数。性能目标由基线比较给出，不先承诺倍数。
8. 后端全量与gate、桌面Release全量、文件规模、diff与OpenSpec严格验证；跳过/警告/真实硬件未验收逐项写明。

归档前逐项同步所有受影响主规范并核对旧scenario保留；不能仅凭CLI planning-complete或strict格式通过宣布语义完整。新增业务文件目标<=400行，超过按职责评估登记，不压缩换行躲门禁。

回滚使用按批次Git提交与原发布版本/环境，停止并清理当前session和派生状态缓存；不回滚或删除真实录音/历史DB、不把新版本结果标成旧版本。无需数据库schema回滚，不同时安装旧TNK与新结果转换器。
