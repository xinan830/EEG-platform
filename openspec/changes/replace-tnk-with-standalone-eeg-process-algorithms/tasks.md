# Tasks: 清除 TNK 指标组并 1:1 复刻 `eeg-process-main` 独立官方算法体系

## 0. Phase 0 — 冻结共享科学契约、历史安全与替代前置条件

- [x] 0.1 冻结参考源码 SHA-256、依赖版本、合成输入/输出夹具和单位/窗口/通道顺序说明；把“原始信号 → 导联角色/虚拟 Oz → 共享 1–50 Hz + 50 Hz 陷波 → 算法专属截谱/积分”的契约写入 `docs/algorithms/` 与 provenance schema。
- [x] 0.2 实现历史 `tnk_biofeedback` / `tnk_*` Run 的只读退役投影：保留 SQLite 记录、录音、产物和迁移，查询/详情返回 `RETIRED_ALGORITHM_UNAVAILABLE`，不重算、不改写持久化状态；用历史数据库夹具覆盖列表、单条读取、旧任务恢复和通用 artifact 元数据读取。
- [x] 0.3 在替代模块完成前禁止新的 TNK 创建、重算与专用 workbench 进入执行队列；未知算法继续使用现有 unknown 语义，旧专用 workbench 路由按计划在最终删除后返回 404。此阶段不删除唯一可用的 TNK 实现。

## 1. Phase 1 — 共享电极角色/虚拟 Oz 底座 + 第一批独立算法

- [x] 1.1 抽出共享导联公式感知角色解析、方案 A 时域虚拟 `Oz = (O1 + O2) / 2`、统一 1–50 Hz/陷波预处理入口和通道隔离质量契约；新模块只消费共享预处理结果，并以调用/过滤计数回归测试证明模块不重复平台级滤波。IAPF 复用角色校验但保留已发布内部顺序，验证现有 IAPF 测试全绿。
- [x] 1.2 实现 `cortical_hai`（30 s / 5 s、4 s Hann/50% Welch、±150 µV、≥75% 干净时间门）后端官方模块与静态/动态/按需/实时执行；输出 Fz/Pz/Oz（或虚拟 Oz）及 pooled Pz+Oz 的 3–30 Hz `specparam` 1/f 与原始谱 HAI，并完成参考公式/单位/质量边界单测。
- [x] 1.3 为 `cortical_hai` 新增 WPF 算法详情、录音回溯和实时卡片；一张卡片联动展示 1/f 与 HAI，使用只读 ROI/虚拟 Oz 徽章，零前端 DSP；补充投影、绑定和生命周期单测。
- [x] 1.4 收口增强 `faa`：接入共享 F3/F4 公式校验，保留 2 s/50% Hann 成对 epoch、±150 µV 成对剔除、≥10 clean epochs、8–13 Hz 与 `ln(P_F4)-ln(P_F3)`；普通静态/滚动默认 `discard_s=0`，事件时段默认 `12 s`，并完成实时 period 契约、1800 s 精确上限和 WPF 证据展示。

## 2. Phase 2 — 共享 IAPF 锁定/状态回放 + 第二批独立算法

- [x] 2.1 实现共享 `LiveIapfLockState`（3 个合格 30 s/5 s 窗中位数锁定，坏窗跳过，导联变更重置）与离线顺序检查点回放；验证全量、冷定位、热定位、倒序定位、取消和损坏检查点的结果/状态一致性。锁前 10 Hz 只能是显式 `provisional`，不能作为个体化科学值。
- [x] 2.2 实现 `meditation_feedback`（4 s / 1 s、2 s/50% Welch）后端离线+实时与 WPF 单卡：综合分、放松度、空间分布、节律稳定性及 `sd_valid`/`stability_ready`/降级权重；两个分量都无效时返回 null，预热中性值只作诊断。
- [x] 2.3 升级 `brainbeat_individualized`（4 s / 1 s、±150 µV、raw + 3–30 Hz `specparam` 残差 flat 双分支、独立 log-EMA α=.15/warmup=3），保留 classic `brainbeat` 独立 ID、公式和版本；接入实时与 WPF 双曲线卡片并完成数值/状态契约测试。
- [x] 2.4 实现 `fatigue_index`（4 s / 1 s、Fz/Pz/Oz 或虚拟 Oz、IAPF 个体化 θ/β、逐通道 log-EMA α=.15/warmup=3）离线+实时与 WPF 三通道卡片，覆盖非法功率、断流、预热和导联切换。

## 3. Phase 3 — 口径核对与工程契约

- [x] 3.1 核对现有独立 `rbp` 与参考工程的频段/分母/谱设置差异，保留本平台五频段（含 Gamma）契约，更新 `docs/algorithms/` 对照说明与冻结验证基线，不把两者宣称为数值等价。
- [x] 3.2 为所有新 live payload 锁定类型化 schema：有限值/null 边界、单位、时间轴、montage revision、generation、scientific/implementation identity、来源通道和质量/预热状态；同步 C# DTO 与契约测试。

## 4. Phase 4 — 通过替代验收后退役 TNK 并收口

- [x] 4.1 只有在 Phase 1–3 的替代模块、历史读取和回放测试通过后，删除 TNK builtin factory、算法包、旧模型资产、专用 API/workbench、桌面 Tnk 视图/VM/注册和无用依赖；保留历史夹具、退役 ID 识别、迁移、文档与归档证据。
- [x] 4.2 运行全量验收：后端专项与 `pytest -m gate -q`、桌面 `dotnet test`、`python backend/scripts/check_file_sizes.py`、`git diff --check`；超过 400 行的新增/修改业务文件按职责拆分或登记评估，超过 600/1000 行执行高风险评审。确认无活动运行/打包/WPF TNK 依赖，且旧历史数据仍可安全读取。

验收进度（2026-12-02）：15/15完成。后端最终完整运行1986 passed / 0 failed / 2 skipped（571.89 s，包含Gate）；桌面最终完整运行1852 passed / 0 failed / 1 skipped（1 min 19 s）。按需预览、窗口测试宿主、资源依赖、校准跨线程通知、真实快照参考身份和通用分页空元数据已修复。规模检查、Diff格式、回放架构边界、依赖锁与OpenSpec严格校验通过。未执行真实硬件与安装包人工验收；具体日志、跳过项和科学边界见 `docs/algorithms/eeg-process-phase2-verification-20261202.md`。
