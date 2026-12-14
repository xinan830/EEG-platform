# 科研能力阶段 0–4 收口记录

日期：2026-12-14。范围：依赖基线、ICA 审查闭环、熵值地图、源定位可行性门禁、静态 PAC。
本轮收口只修改规范、验证记录、路线状态及本地临时目录忽略规则，没有修改科学计算或 API。

## 归档与主规范

五项变更均使用 `spec-driven`，任务分别为 7/7、8/8、8/8、4/4、9/9。
已逐一确认主规范与对应增量的 Purpose、全部需求及场景一致，保留元数据后移入同日归档。

| 阶段 | 主规范 | 已归档的验收证据 |
| --- | --- | --- |
| 0 | `scientific-runtime-baseline` | [依赖、模型与打包记录](validation.md) |
| 1 | `preprocessing/iclabel-review-loop` | [确认闭环与节律保护](../2026-12-14-complete-iclabel-review-loop/validation.md) |
| 2 | `analysis/eeg-entropy-complexity-map` | [独立数值参考与通道质量](../2026-12-14-add-eeg-entropy-complexity-map/validation.md) |
| 3 | `analysis/template-source-localization-gate` | [资产评审与禁用边界](../2026-12-14-review-standard-template-source-localization/feasibility-review.md) |
| 4 | `analysis/phase-amplitude-coupling` | [数值与生命周期修复](../2026-12-14-add-phase-amplitude-coupling-pac/validation.md) |

阶段 3 只完成评审与禁用门禁，`available` 保持 false；源定位求解器未交付。
阶段 0 保留 specparam 预发布与 YASA 序列化例外；不宣称全稳定版或全解释器运行验收。

## 验证结果

- 本轮 ICA/熵值/干净源定向后端检查：11 passed，3 warnings，11.96 秒。
- 本轮 ICA/熵值定向桌面检查：9 passed，0 failed，Release 编译成功。
- 复用此前 PAC/源门禁/共享预处理检查：74 passed；PAC 桌面 5 passed，未重复执行。
- 五项变更归档前 `openspec validate <change> --strict --no-interactive` 全部通过。
- 五份主规范分别 `openspec validate <capability> --type spec --strict --no-interactive` 全部通过。
- `uv lock --project backend --check` 通过；锁文件本轮未修改。
- `git diff --check` 通过；Git 的 LF/CRLF 提示不代表空白错误。
- `check_file_sizes.py` 退出码 0，规模策略通过；27 份相关文档的相对链接、归档任务和主规范一致性检查通过。
- `backend/.tmp/` 已被 `.gitignore` 覆盖；未删除环境修复备份，也未把备份或生成产物加入 Git。

## 全仓校验限制

归档后执行 `openspec validate --all --strict --no-interactive --json`：
**138 项，65 通过、73 未通过**。本次五份主规范全部通过，未通过项为未修改的既有内容：

- 72 份既有主规范：共 54 条 Purpose 占位警告、64 条需求描述超过 500 字符警告；严格模式将警告视为未通过。
- 既有变更 `fix-iapf-default-contract-consistency`：MODIFIED 需求遗漏当前主规范的
  `Advance complete IAPF windows every five seconds by default` 场景，不能直接归档该变更。

这些问题没有通过修改科学需求、放宽校验或重写大量历史规范来隐藏。
因此本轮已完成指定范围的主规范同步和归档，但**全仓严格门禁尚未通过，不能据此宣称可直接发布整仓**。
完整本地机器输出位于被忽略的 `backend/.tmp/openspec-closeout-2026-12-14.json`；
本文件保留可随仓库提交的摘要。

未运行全仓 pytest/dotnet 测试、手动 WPF 冒烟、真实长录音性能基准或最终集成包验收。
既有导出工具栏测试路径失败仍独立记录在 PAC 验证报告中，没有混入通过结论。
本轮没有提交或推送 Git。阶段 5 仍为方案状态，未启动实现；CAP/HMM 未开始。
