# 阶段 3 标准模板 EEG 源定位科研验收口径与契约

**变更标识**：`build-template-eeg-source-localization`
**算法版本**：`SOURCE_LOCALIZATION_ALGORITHM_VERSION = "source-localization-v1"`
**模型标识**：`SOURCE_MODEL_ID = "fsaverage-ico5-bem3-sloreta-v1"`
**门禁版本**：`SOURCE_LOCALIZATION_GATE_VERSION = "template-source-gate-v5"`

---

## 1. 科学口径与边界声明（Tasks 1.1）

1. **物理模型与显示表面**
   - 模板头模：MNE `fsaverage` 三层 BEM（脑 0.3 S/m、颅骨 0.006 S/m、头皮 0.3 S/m；5120 三角面/层）。
   - 皮层源空间：`fsaverage` ico-5（左半球 `lh` 10,242 顶点，右半球 `rh` 10,242 顶点，共 20,484 顶点，MRI 坐标系，单位 m）。
   - 显示表面：`backend/app/assets/topomap_3d/fsaverage_ico5_cortex_v1.npz`（`model_id = "fsaverage-ico5-pial-gnm"`，20,484 顶点与源空间 `0..10241` 一一对应）。**严禁**将 `fsaverage` 估计值映射至 `Allen` 表面（`allen-vh-m-cortex-v1`）。
   - 模板声明：所有响应与界面必须固定标注 `"标准模板估计，非个体 MRI 定位"`。

2. **逆解家族与输出量纲**
   - 当前代码候选方法：`sLORETA`。现有单种子、10 个源位置的探索性对照不足以完成方法冻结：该轮报告中的 `dSPM` 中位误差为 `40.86–48.79 mm`，sLORETA 名义浅层中位误差为 `0.00 mm`，四层解析球基准中位误差为 `17.07 mm`。这些结果只用于定位后续验证范围，不能宣称算法已获科研验收或开放生产门禁。
   - 输出量纲：`sLORETA (dimensionless standardized score)`（无量纲标准化皮层活动分数，严禁以 `nA·m` 或 `A·m` 等物理电流单位呈现）。
   - 冻结求解参数：`loose = 0.2`、`depth = 0.8`、`snr = 3.0`（`lambda2 = 1/9`）、皮层表面法向松弛约束（`surf_ori=True`）、基于分析清洁片段（或对角先验回退）的正则化噪声协方差。

3. **19 导模板传感器集合与通道顺序**
   - 标准集合（MNE `colin27_1020`）：`Fp1, Fp2, F7, F3, Fz, F4, F8, T3, C3, Cz, C4, T4, T5, P3, Pz, P4, T6, O1, O2`。
   - 允许的 10-10 别名映射：`T7 -> T3`、`T8 -> T4`、`P7 -> T5`、`P8 -> T6`（去 `-REF` / `-AVG` 后缀后匹配）。
   - 准入要求：仅限具备标准坐标且确认为皮层 EEG 的通道参与；`M1/M2/A1/A2/EOG/ECG/EMG` 等非皮层/参考通道严格排除；至少 12 个有效皮层通道。
   - 输入列和溯源按快照顺序解释。求解前按电极身份对齐到标准 19 导顺序，协方差两轴同步变换，禁止补全缺失通道。

4. **参考导联边界（REF / AVG 契约）**
   - 上游预处理与 WPF 波形显示继续保留用户选择的 `selected_reference`（`REF` / `AVG` / `montage_id`）。
   - MNE EEG 最小范数逆解要求平均参考空间，因此源定位求解阶段显式构造平均参考投影矩阵：
     $$P = I_N - \frac{1}{N}\mathbf{1}\mathbf{1}^T$$
     并**完全一致地**同时作用于传感器信号 $P X$ 与正向增益矩阵 $P G$。
   - API 与 WPF 必须同时展示 `selected_recording_reference`（录音所选参考）与 `effective_solver_reference = "average_reference_projection"`（源定位求解参考）。
   - 不变性校验仅针对**同一组物理传感器电位**构造的等价 `REF` 与 `AVG` 表示；真实录音若因上游预处理结果不同产生差异，按敏感性记录，不强行要求结果一致。

5. **输入信号与时间轴契约**
   - 内部信号：`float64`，单位 `V`，形状 `(n_samples, n_channels)`。
   - 时间轴：录音绝对秒（`[start_s, end_s]`）；坏段按预处理快照剔除并保留绝对时间间隙，禁止跨坏段滤波或拼接压缩。
   - 若降采样，必须使用带抗混叠滤波的重采样并在 provenance 中记录目标采样率与滤波器参数。
   - 默认时间采样策略：选定区间内均匀/代表性稀疏时间帧（`max_time_points` 上限 `25`，避免返回全录音全采样点高密度矩阵）。

---

## 2. 预注册数值验收门槛（Tasks 1.2，实现前冻结）

以下数值门槛在运行任何完整已知源仿真前预注册；任一指标未达标时，源定位求解门禁必须保持 `available = false`：

| 验证类别 | 指标 | 预注册通过门槛 | 说明 |
|---|---|---|---|
| **数学不变量** | 投影一致性误差 | `<= 1e-12` | 信号与 leadfield 经同一投影矩阵 $P$ 后的等价性 |
| **数学不变量** | 通道顺序置换不变性 | `<= 1e-10` | 任意置换输入通道顺序与对应行后的 sLORETA 差异 |
| **数学不变量** | 等价 REF/AVG 传感器表示不变性 | `<= 1e-10` | 同一物理信号不同参考表示经 $P$ 投影后的 sLORETA 差异 |
| **BEM 已知偶极子（名义条件, SNR >= 5）** | 定位误差 (DLE) 中位数 | `<= 25.0 mm` | 19 导模板受限于空间采样率的标准预期 |
| **BEM 已知偶极子（名义条件, SNR >= 5）** | 定位误差 (DLE) P90 | `<= 40.0 mm` | 覆盖额/中/颞/顶/枕与左右半球 |
| **BEM 已知偶极子（名义条件, SNR >= 5）** | 半球判别准确率 | `>= 90%` | 峰值顶点所在半球与真值一致比例 |
| **BEM 已知偶极子（名义条件, SNR >= 5）** | 求解失败率 | `== 0%` | 无 NaN/Inf 或奇异崩溃 |
| **BEM 扰动（5 mm 电极抖动 / 颅骨电导率扰动）** | 定位误差 (DLE) 中位数 | `<= 30.0 mm` | 非理想模板误差敏感度门禁 |
| **BEM 扰动（5 mm 电极抖动 / 颅骨电导率扰动）** | 半球判别准确率 | `>= 85%` | 扰动下不发生系统性左右翻转 |
| **BEM 低信噪比（SNR = 3）** | 定位误差 (DLE) 中位数 | `<= 35.0 mm` | 低信噪比退化边界 |
| **独立四层解析球模型基准** | 半球判别准确率 | `>= 85%` | `mne.make_sphere_model`（脑脊液、脑、颅骨、头皮；`0.33/1.0/0.0042/0.33 S/m`）正向 -> fsaverage 逆解 |
| **独立四层解析球模型基准** | 定位误差 (DLE) 中位数 | `<= 35.0 mm` | 与三层 BEM 逆解独立的解析球正向模型 |
| **独立四层解析球模型基准** | 空间扩散 (SD) 中位数 | `< 65.0 mm` | $\text{SD} = \sqrt{\frac{\sum_i s_i^2 d_i^2}{\sum_i s_i^2}}$ |
| **独立四层解析球模型基准** | 求解失败率 | `== 0%` | 全部测试偶极子稳定收敛 |

### 指标定义
- **DLE（Dipole Localization Error）**：$\|\mathbf{r}_{\text{peak}} - \mathbf{r}_{\text{true}}\|_2 \times 1000\text{ mm}$，其中 $\mathbf{r}_{\text{peak}}$ 为重建 sLORETA 绝对活动最大值所在皮层顶点在 `fsaverage` MRI 空间的位置。
- **空间扩散（Spatial Dispersion, SD）**：以激活强度平方为权重的距真值均方根距离（单位 `mm`）。
- **半球准确率**：$\text{hemi}(\text{argmax } |s|) == \text{hemi}_{\text{true}}$（跨中线偶极子除外）。
