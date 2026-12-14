# 标准模板 3D 源定位资产与可行性评审报告

日期：2026-12-14\
门禁版本：`template-source-gate-v2`

## 1. 仓库现有资产盘点

检查 `backend/app/assets/topomap_3d/`：
- `fsaverage_ico5_cortex_v1.npz` / `.json`：仅含 `gnm_native` 展示坐标系下的皮层三角网格与图谱分区（20,484 顶点），用于 3D 图谱展示。
- `gnm_skin_mesh.npz`：GNM v3.0 头皮展示网格（Apache-2.0）。
- `allen_vh_m_cortex_v1.npz` / `.json`：Allen 皮层展示资产。
- `colin27_1020_gnm_mapping_v4.json`：10-20 电极到 GNM 展示头表的映射。

**结论：** 仓库中 **没有** 物理米制单位的 BEM 传导模型（`-bem-sol.fif`）、皮层源空间（`-src.fif`）或头-MRI 刚体变换矩阵（`-trans.fif`）。

## 2. 开发者本机 MNE 缓存体积与资产实测

检查本机 `~/mne_data/MNE-fsaverage-data/fsaverage/bem/`：
- `fsaverage-5120-5120-5120-bem-sol.fif`：**225.70 MB**
- `fsaverage-ico-5-src.fif`：**16.72 MB**
- `fsaverage-trans.fif` / `fsaverage-fiducials.fif`：< 0.01 MB

仅标准 `fsaverage` 三层 BEM 解 + `ico-5` 源空间合计 **242.42 MB**，若直接打入当前约 472 MB 的 Windows 冻结后端，体积将膨胀约 **+51%**。

## 3. 许可证与合规边界

- `FreeSurfer fsaverage` 受 `FreeSurfer Software License Agreement Version 1.0 — Part B` 约束（已收录于 `backend/app/THIRD_PARTY_NOTICES.txt`），仅可用于科研/参考级标准模板分析，禁止宣称为临床或个体 MRI 解剖定位。
- 严禁在运行时通过 `mne.datasets.fetch_fsaverage()` 静默联网下载。

## 4. 阶段 3 门禁结论

按路线图硬门槛要求，**阶段 3 在本资产门禁处暂停（不进入逆问题求解与真实录音开放）**：
1. 后端通过 `source_localization_gate.py` 强制校验离线资产包与 SHA-256 清单；缺失时返回 `available=False`、`SOURCE_MODEL_ASSETS_UNAVAILABLE` 与“标准模板估计，非个体 MRI 定位”声明。
2. 后续若要重启源定位原型，需另立专门变更评估轻量预计算正向资产包（如 `ico-4`/`oct-5` BEM + 导联场矩阵）及打包体积预算，再执行已知偶极子仿真定位误差门禁。
3. 本门禁按路线图约定不阻塞阶段 4（PAC 相位—幅值耦合）。

## 5. 归档范围与 v2 验收（2026-12-14）

本次只归档资产可行性评审及禁用门禁，不代表阶段 3 逆问题原型已交付。
`assets_verified` 仅表示清单文件的 SHA-256 匹配，不证明内容是合法几何模型，
也不证明分发许可或定位精度。即使全部哈希匹配，`available` 仍为 `false`，
返回 `SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED`。许可证条目是后续审核输入，
不是本检查器完成了法律授权核验的结论。

定向门禁测试及与 PAC 共享链路回归结果见
[PAC 正确性验证](../2026-12-14-add-phase-amplitude-coupling-pac/validation.md)。
源定位求解器、电极/模型坐标核验、分发许可审核和已知偶极子定位误差验收均未完成，
需要后续独立变更。
