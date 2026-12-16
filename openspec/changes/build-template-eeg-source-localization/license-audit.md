# 阶段 3 标准模板 EEG 源定位资产来源与许可审核

**审核对象**：`backend/app/assets/source_model/`、`fsaverage_ico5_cortex_v1.*` 与 `fsaverage_ico6_cortex_v2.*`
**审核结论（2026-12-15）**：**未完成再分发权审核，当前不得将该模型包加入发布物。** 仓库含有 FreeSurfer Software License v1.0 Part B 的 MGH 权利授权文本；该文本第 3 条明确说明，MGH 未获授权的第三方权利不包含在授权内，使用方需另行确认。当前没有找到覆盖 MNE `MNE-fsaverage-data` 中这三个派生 FIF 文件的独立权利确认。因此不把“包含许可文本”或“本机可读取”当作再分发授权。

代码中的 `APPROVED_SOURCE_MODEL_LICENSE_REVIEWED` 固定为 `False`。Windows 冻结运行和模型打包继续要求逐文件权利审核。本地源代码运行可对操作者已准备的离线资产进行独立的完整性、几何和科学校验。状态字段 `license_verified` 记录再分发审核结果。`LICENSE_NOTICE.txt` 随离线模型目录保存完整的项目第三方声明。

---

## 1. 逐文件来源、许可与体积清单（Tasks 1.3）

| 目标资产路径 | 来源文件 | 字节数 | 体积 | 许可证 | 再分发与限制说明 |
|---|---|---:|---:|---|---|
| `backend/app/assets/source_model/fsaverage-bem-sol.fif` | MNE `MNE-fsaverage-data/fsaverage/bem/fsaverage-5120-5120-5120-bem-sol.fif` | 236,668,040 | 225.7 MiB | MGH/FreeSurfer Part B 对 MGH 所有权部分的授权；第三方权利待核 | 已固定来源与 SHA-256；**未批准再分发**。 |
| `backend/app/assets/source_model/fsaverage-src.fif` | MNE `MNE-fsaverage-data/fsaverage/bem/fsaverage-ico-5-src.fif` | 17,532,127 | 16.7 MiB | MGH/FreeSurfer Part B 对 MGH 所有权部分的授权；第三方权利待核 | 已固定来源与 SHA-256；ico-5 皮层源空间（20,484 顶点，MRI 坐标系）；**未批准再分发**。 |
| `backend/app/assets/source_model/fsaverage-trans.fif` | MNE `MNE-fsaverage-data/fsaverage/bem/fsaverage-trans.fif` | 212 | < 1 KiB | MGH/FreeSurfer Part B 对 MGH 所有权部分的授权；第三方权利待核 | Head (`4`) -> MRI (`5`) 刚体变换矩阵；**未批准再分发**。 |
| `backend/app/assets/source_model/manifest.json` | 离线构建脚本生成 | 约 3 KiB | — | 本项目自有 | 记录文件 SHA-256、版本、几何和未完成的科研验收状态；`license_verified=false`。 |
| `backend/app/assets/source_model/LICENSE_NOTICE.txt` | 离线构建脚本从 `THIRD_PARTY_NOTICES.txt` 生成 | 约 42 KiB | — | 声明/许可文本副本 | 携带完整项目第三方声明；文本存在不构成权利审核通过。 |
| `backend/app/assets/topomap_3d/fsaverage_ico5_cortex_v1.npz/.json` | 仓库已有 `fsaverage` ico-5 显示网格 | 514,095 | ~0.49 MiB | FreeSurfer v1.0 Part B + CBIG MIT | 仓库既有资产，已完成 `THIRD_PARTY_NOTICES.txt` Section 3 登记。 |
| `backend/app/assets/topomap_3d/fsaverage_ico6_cortex_v2.npz/.json` | 本机 FreeSurfer `fsaverage/surf/{lh,rh}.pial` 与 `label/{lh,rh}.{aparc,Yeo2011_7Networks_N1000}.annot` 派生；ico-6 显示网格及 ico-5 重心映射 | 2,913,519 | ~2.78 MiB | FreeSurfer Part B + CBIG MIT（Yeo-7 标签） | NPZ SHA-256 `0e5bcb1f6d234fcebbb4b35445801e878027a8569a602fc62e65d16da145d743`；来源已登记，第三方再分发审核未通过；**不得随发行包分发**。 |
| `colin27_1020` 电极坐标（MNE 内置） | `mne/channels/data/montages/colin27_1020.elc` | — | 随 MNE 包 | MNE-Python BSD-3-Clause | 已在 `THIRD_PARTY_NOTICES.txt` Section 2 登记，离线可用。 |

**核心源模型总计**：**254,200,379 字节（242.42 MiB / 254.2 MB）**。

---

## 2. 仓库存储与 Windows 离线发布体积预算

1. **Git 仓库策略**
   - `fsaverage-bem-sol.fif`（225.7 MiB）超过 GitHub 单文件 100 MB 硬限制，因此 `backend/app/assets/source_model/*.fif` 列入 `.gitignore`，不直接提交二进制大文件到 Git。
   - 仓库内提交可复现的离线构建脚本 `backend/scripts/build_source_model_assets.py`，从本机离线 MNE `fsaverage` 数据集生成并校验 `backend/app/assets/source_model/` 与 `manifest.json`。
2. **Windows x64 发布包体积预算**
   - 源定位核心资产增量预算上限：**`<= 270 MiB`**（实测 242.42 MiB，留有 ~27 MiB 余量）。
   - `build_release.ps1` 要求再分发批准和固定科学报告摘要。当前再分发审批待完成，发布校验应明确失败。授权通过后仍须逐文件核对固定 SHA-256，运行时保持禁止网络下载。
3. **合规义务**
   - `THIRD_PARTY_NOTICES.txt` Section 3 列出了三个派生文件及 MGH Part B 全文；后续还须取得可审阅材料，确认 MNE 数据包是否授予这三个精确派生文件的再分发权。
   - 应用内界面与导出报告须保留非临床、标准模板限制声明：`"标准模板估计，非个体 MRI 定位"`。

## 3. 发布授权复核

- FreeSurfer 文档确认随软件提供 fsaverage。Part B 的授权范围取决于 MGH 拥有或获授权转授的权利，并要求分发时保留规定条款及归属信息。[模板来源](https://surfer.nmr.mgh.harvard.edu/fswiki/FsAverage) · [FreeSurfer Part B](https://surfer.nmr.mgh.harvard.edu/fswiki/FreeSurferSoftwareLicense)
- MNE 1.13.2 文档确认单独下载包包含 BEM、头表面和坐标变换。该页面未列出本项目固定哈希对应的三个 FIF 文件各自的再分发条款。[MNE fsaverage 文件说明](https://mne.tools/stable/generated/mne.datasets.fetch_fsaverage.html)
- 随包分发仍需要覆盖固定文件哈希的授权依据及审批记录。发布脚本继续拒绝未批准资产。
