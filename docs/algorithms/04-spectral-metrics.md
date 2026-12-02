# 频谱与离线指标

## 当前执行与版本

当前 10 个独立算法的身份、科学版本、参数、输出和策略能力由 `backend/app/algorithms/<id>/manifest.py` 声明；TNK 指标组由组 manifest 和运行时适配器提供一个目录项。共享运行时协调 full、on-demand 和 combined，算法模块负责科学计算；各方向的复用支持以 manifest 和验证矩阵为准，不能从 dynamic 模式推断。

共享离线频谱基线当前为 `offline-spectral-v4`：分析预处理默认 1–50 Hz、50 Hz/Q=30 陷波、零相位；可用算法配置显式关闭陷波。Review 显示滤波不进入分析输入或身份。v3 保持冻结，仅用于解释历史结果。算法可因科学定义声明更窄或更宽的滤波范围，但必须记录有效范围；共享基线不统一算法窗口、Welch 参数、输出频段、频带和质量规则。新增算法流程见 [统一管理基线](official-algorithm-management.md)。

| 算法 | 实际预处理 | 估计窗口 / 输出 | 算法自有目标与证据 |
| --- | --- | --- | --- |
| PSD | 1–50 Hz；默认 50 Hz/Q=30，可关或选 60 Hz | 4 s Hann Welch，50% overlap、2 s step；输出轴由配置决定 | Delta/Theta/Alpha/Beta/Gamma 按各自边界积分；Review 地形图从 PSD 密度积分选中频带并输出 `uV^2`；Run 保存输出范围、预处理与质量证据 |
| Peak Frequency、Band Ratio、Theta/Beta、IAPF、Brainbeat、TNK | 1–50 Hz；默认 50 Hz/Q=30，可显式关闭或选 60 Hz | 窗口由算法策略声明；共享 PSD 消费者使用 4 s Hann Welch、50% overlap | 搜索频段、分子/分母、个体化频带、IAPF 拟合范围及子模块频段均保留算法定义并写入快照/结果 evidence |
| RBP | 1–50 Hz；默认 50 Hz/Q=30，可关或选 60 Hz | 4 s Hann Welch，50% overlap、2 s step；使用完整轴 | Delta、Theta、Alpha、Beta、Gamma；每通道质量、相对比例与绝对功率分别记录 |
| STFT | 1–50 Hz；默认 50 Hz/Q=30，可显式关闭或选 60 Hz | 4 s 内窗、1 s step；输出频率轴由配置决定，预处理使用有限上下文 | 目标/读取样本范围、零相位和逐窗质量随矩阵返回 |
| FAA | 固定共享 1–50 Hz；默认 50 Hz/Q=30，可关或选 60 Hz | 请求范围内成对 2 s epoch，50% overlap；不使用 Welch | F3/F4 公式/参考校验、配对质量与 Alpha 功率 evidence 保留 |

## 频谱与单位

离线预处理与频谱由 `backend/app/scientific/primitives/spectral.py` 提供。内部 EEG 为 V/float64，PSD 为 `V^2/Hz`；输出展示单位必须显式转换。通道顺序和实际样本范围随结果保留。

默认频谱契约使用 4 阶 Butterworth SOS 零相位滤波与独立的 50 Hz/Q=30 零相位陷波。PSD 的 Welch 段长、重叠和算法特定频率输出由各模块声明；当前 PSD 使用 4 s Hann 段和 50% 重叠。只平均通过质量检查的片段；非有限值、幅度异常、平线、削顶或缺样保留明确证据。质量门失败返回不可用，不伪造零值。

所有调用共享 `scientific/primitives/spectral.py::band_power` 的频带积分：将边界 PSD 线性插值到精确频率，再做梯形积分。BrainBeat 现有两个当前身份：经典风格 `brainbeat` 使用 Fz 4–8 Hz 与 Pz 8–12 Hz 绝对功率比；`brainbeat_individualized` 保留 IAPF 相对频带和各通道 1–30 Hz 分母。两者默认动态窗均为 20 s、每 1 s 更新，支持完整 10/20/30 s 窗口且不输出部分预热值。主文献页面当前可确认算法名称与研究背景，但可访问摘要没有足够方法细节证明经典身份是 Holm 等人完整方法的精确复现；该频带/绝对功率定义仍需对照论文全文验证。历史 Run 不重算或改写。

## 当前指标

- Peak Frequency：在声明频段内选择峰值频率，单位 Hz。
- IAPF（`official-iapf-v7-specparam`）：共享 1–50 Hz 零相位与陷波、4 s Hann / 50% Welch；默认完整 30 s 窗 / 5 s 步长，显式 20 s 窗与 1/2 s 步长仍可选。后枕 ROI 优先同后缀 Pz+Oz，缺 Oz 时滤波后在时域合成 virtualOz=0.5*(O1+O2)，再 Welch 并在线性 PSD 域平均；缺源可退 Oz、virtualOz、Pz 或合法首选单通道。导联公式必须正输入角色相符，硬件参考无负标签或 Mean 至少两标签；否定来源不可经回退重入，实时窗口缺已验证来源则不可用。后缀一致不证明 AVG 的完整参考公式相同。3–30 Hz specparam fixed+Gaussian 联合拟合，搜索含端点 7–13 Hz；R²>=0.80、MAE<=0.20 log10，最高 Gaussian 高度>=0.20 采用峰中心，否则 CoG 要求正线性残差、最大 log10 超额>=0.05 且残差/背景和>=0.02。两项 CoG 门为项目策略；无有效证据返回 null，不能用 10 Hz 或上次值代替。独立详情/回顾只显示后端保存的双谱拟合与实际 ROI；采集默认 Peak 采用值趋势、CoG 回退分轨，拒绝窗全部断线，轴固定 8–13 Hz，7–8 Hz 数值仍可读。
- Band Ratio：按配置的分子、分母频段功率计算比值，实际积分范围与中间功率写入 evidence。
- Theta/Beta（`official-theta-beta-v6-specparam`）：指标功率仍来自所选单通道；标准模式 theta=4–8 Hz、beta=13–30 Hz，不依赖 IAPF。个体化模式通过共享后枕 ROI 估计 IAPF，theta=[IAPF-6,IAPF-4]、beta=[IAPF+2,30]；依赖拒绝返回 `IAPF_UNAVAILABLE`。自身默认仍为 20 s / 1 s，不要求与独立 IAPF 使用相同总窗。
- 独立 RBP（`official-rbp-v4`）：结构化结果输出 Delta、Theta、Alpha、Beta、Gamma 五频段相对比例（`ratio`）及绝对功率（`uV^2`）；绝对功率与比例来自同一 PSD 积分，地形图可切换显示类型而不重跑算法。频段边界和相对功率总分母由 RBP 模块声明。质量按通道独立评估，幅值超限、疑似削顶和低幅值等保留有限数据的计算值并标注警告，不再受 75% 干净片段比例限制。缺失/非有限样本、无效五频段总功率仍令该通道不可用；不插值、不补零。保留伪迹会改变数值含义，不能解释成经过伪迹剔除的干净脑电。TNK 和其他指标的质量策略不随之改变。
- FAA（`official-faa-v3`）：经公式与同参考校验的 F3/F4，使用请求绝对范围内成对 2 s epoch、50% overlap 和质量门，至少十个 clean paired epochs；计算 `ln(P_F4_alpha)-ln(P_F3_alpha)`。普通静态/滚动 `discard_s=0`；独立时段报告默认在整段零相位预处理后丢弃开头12秒，原始时段精确封顶1800秒。默认时段至少23秒才可能留下10个clean epochs。结果注明时长、丢弃、实际分析范围与功率单位；时段报告、滚动窗口及离线连续预处理作用域分别解释。
- 经典风格 BrainBeat（`official-brainbeat-v6-classic-absolute`）：共享 4 s Hann Welch / 50% overlap；指标为 Fz 4–8 Hz 绝对功率除以 Pz 8–12 Hz 绝对功率，V²/V² 为无量纲 ratio，不依赖 IAPF。研究背景见 [Holm et al. (2009)](https://pmc.ncbi.nlm.nih.gov/articles/PMC5823228/)；当前工程尚未依据论文全文逐项核实频带、功率定义和频谱估计细节，因此不宣称精确复现。
- 个体化 BrainBeat（`official-brainbeat-individualized-v2-specparam-relative`）：每窗用共享后枕 ROI 核心估计 IAPF；指标仍为 `relative_theta(Fz)/relative_alpha(Pz)`，各通道分母为 1–30 Hz。theta=[max(4,IAPF-6),IAPF-2]、alpha=[IAPF-2,IAPF+2]；拒绝依赖则不可用，不跨窗锁定或 EMA。

### IAPF 拟合诊断与版本

模型参数固定为 fixed aperiodic、Gaussian、width limits 1–8 Hz、max peaks=4、peak threshold=1.5。Gaussian 第三列明确为 sigma，非 converted bandwidth；MAE 是 log10 PSD 误差，R² 不是临床准确率。上图显示 1–30 Hz 观测 log10 PSD（V²/Hz 为基准）及 3–30 Hz 模型/背景，下图是 log10(P/background)；CoG 权重是正线性残差，不用下图数值计算。

`GET /api/runs/{run_id}/iapf-fit` 读取已保存的 `iapf-fit-v1` 数组，单窗最多 2048 cells；动态 `cursor_s` 为文件绝对秒，首窗前 `not_reached`，不借未来窗。无当前诊断为 409 `IAPF_FIT_UNAVAILABLE`，损坏为 409 `ARTIFACT_INTEGRITY_FAILED`，不改写有效标量 Run；读取不重新拟合、不读 EEG，但仍需解析 Run JSON 和窗口边界。实时只推紧凑证据，实时窗口滤波与离线连续滤波非等价。

实现身份：`iapf-runtime-v12-specparam-posterior-roi`、`theta-beta-runtime-v7-iapf-roi`、`brainbeat-individualized-runtime-v3-specparam-roi`；live IAPF 为 `iapf-live-window-v6-specparam-roi`，live Theta/Beta 为 `theta-beta-live-window-v3-specparam-roi`。本轮在 specparam 2.0.0rc7 验证；历史 v6/OLS 与 TNK 冻结证据保留，不重写历史 Run。验证与部署限制见 [收口记录](../validation/2026-12-01-iapf-specparam-closeout.md)。

## 时间、质量与追溯

### 回放自定义频率核查

自定义频率面板扩展已有 PSD/RBP 回放窗口，保留原五频段面板和地形图。当前 RBP 科学身份仍为 `official-rbp-v4`，实现身份为 `rbp-runtime-v9-private-projection-source`、Definition `2.0.9`、按需窗口策略为 `rbp-dynamic-window-v4-custom-spectrum`。当前按需 RBP 窗口额外保存同一次 Welch 得到的 `frequency_hz` 与 `[channel, frequency]` 的 `spectral_psd`（`V^2/Hz`），不增加算法 ID、不改历史 Run 或原五频段数值。

保存频谱是后端专用投影源，由 manifest 的 `projection_fields` 声明；普通 ensure/status、五频段标量和地形图读取不解压、不返回这两个字段。自定义投影在校验项目范围后读取相同不可变窗口，数值矩阵在后端保持 NumPy 形式；产物所有者以最多 32 项/32 MiB 复用已校验解码结果，每次访问仍校验文件内容指纹，文件或数据库 manifest 摘要变化会失效。四组 bin 数值仍由后端计算并一次返回当前面板，游标移动只选值；范围请求仍执行后端积分，但不重复解压相同窗口，也不重跑 Welch。

`/api/analysis-windows/custom-frequency/bins` 与 `/range` 只投影匹配的已保存 PSD/RBP 窗口，不重新读取 EEG、执行 Welch 或准备地形图空间坐标。配对必须核对录制来源、半开样本区间、采样率、参考/滤波、Welch/分析窗设置及导联顺序；频率轴采用 1–50 Hz 内共同支持的实际网格，不静默外推或裁剪用户范围。

- 单频点：游标吸附实际 bin；PSD 直接读取 PSD 结果。bin 区间由相邻频率中点分界，边缘限制在可选域内；绝对功率由 RBP 保存频谱在该区间按既有精确边界梯形积分得到。谱形变化时，这不严格等于中心 PSD 乘 bin 宽度，尤其 PSD 与 RBP 质量保留规则可能不同。
- 自定义范围：RBP 绝对功率仍调用同一积分原语；相对功率分母始终是完整五频段 1–50 Hz 绝对功率之和，响应单位为百分数。PSD 列是 PSD 结果的范围积分除以完整范围宽度，即平均密度。
- 振幅：后端对 RBP 绝对功率（`µV²`）开方，返回该 bin/范围的等效 RMS（`µV`），不是正弦峰值或时域峰峰值。PSD 响应为 `µV²/Hz`；桌面不再计算积分、比例或振幅。
- PSD 与 RBP 质量独立保留；未知、不可用或来源不匹配时保留原因和 null，不补零、不拿另一来源代替。拖单频点仅选择已返回值，范围请求采用防抖与过期响应隔离。

真实保存窗 API 测试使用 4 s Welch，得到 0.25 Hz 间隔、1–50 Hz 共 197 点；内部 bin 宽 0.25 Hz，首末 bin 宽 0.125 Hz。实际 UI 必须读取响应网格/边界，不能硬编码该示例。完整业务交付与 UI 绑定说明见 [验证记录](../validation/2026-11-06-review-custom-frequency-inspection.md)。

### 通用时间约定

静态请求范围、动态计算窗和显示历史长度分别管理。范围使用录制相对样本坐标，秒数由采样率推导；预热、实际范围和拒绝状态必须显式返回。各算法的最小长度和质量规则以自身参数与执行快照为准。

WPF 仅呈现后端结果。完整 STFT 窗口缺少当前预处理范围或内部时间轴证据时，返回 `FULL_WINDOW_CONTRACT_UNAVAILABLE` 并要求重新计算，不推断 provenance。原始记录、Run 和 artifact 字节不会因此被删除或改写。

数值验证使用独立参考及受控 JSON/NPZ 基线；工程验证通过不代表临床有效性或医学诊断能力。
