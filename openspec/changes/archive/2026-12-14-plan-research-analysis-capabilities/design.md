# Design

## Context

See `proposal.md` for the motivation and scope. The repository already has implemented analysis capabilities and active OpenSpec changes, so the roadmap must distinguish current product behavior from future work. This is a documentation-only change; it does not create a product capability or alter scientific behavior.

## Goals / Non-Goals

**Goals:**

- Keep one durable, dated roadmap in `docs/科研分析能力升级路线图.md` and link it from the existing OpenSpec roadmap.
- Make Python 3.12.0 the fixed primary Windows x64 environment and constrain any dependency selection to that environment without silently changing the declared support range.
- Give each future scientific method a separate implementation and acceptance boundary.

**Non-Goals:**

- Implement any planned algorithm or UI in this change.
- Add a roadmap capability spec for documentation that does not change runtime behavior.
- Replace or supersede the current ordered work in `openspec/roadmap.md`.

## Decisions

1. **Use OpenSpec as the planning record and a durable docs page as the long-lived roadmap.** The change uses `skip_specs: true` because no product requirement changes. A new behavior spec would falsely imply runtime support. The docs page carries the complete phased plan; the OpenSpec proposal/design/tasks capture its scope and review record.

2. **Treat Python 3.12.0 as an explicit environment constraint.** Dependency candidates are evaluated against the actual Windows x64 runtime and current lock. The `requires-python` declaration remains unchanged so existing 3.10/3.11 compatibility is not removed as a side effect. If future evidence shows that declared compatibility is false, that needs an explicit separate decision.

3. **Audit existing implementations before scheduling feature work.** ICLabel, microstates, sleep microstructure, FOOOF and static connectivity already have code and/or completed changes. Future work first verifies the end-to-end product state, then addresses only proven gaps. It does not duplicate completed scientific engines.

4. **Separate methods that can look similar in the UI.** Entropy, source estimation, PAC, dynamic connectivity, envelope clustering and HMM receive distinct names, result identities, parameter snapshots and validation. Source visualization is not source localization; sliding-window clustering is not automatically FCμstates; Gaussian-HMM is not TDE-HMM.

5. **Gate source localization on asset provenance and simulation evidence.** A standard template estimate is allowed only after geometry, model source, licensing, offline distribution and coordinate transforms are verified. An unresolved asset gate stops that phase without replacing results with illustrative data.

6. **Scale verification to risk.** Use synthetic and independent numerical references for each scientific method, targeted integration tests for affected paths, and one broad suite at phase/release gates. Real recordings are supplemental and authorized, never substitutes for white-box validation.

## Risks / Trade-offs

- **Pinned Python can constrain dependency choices** → Prefer the newest compatible stable package set, record exceptions, and do not change the interpreter implicitly.
- **Existing UI may already satisfy some ICLabel workflow items** → Make the first stage an evidence-based walkthrough and implement only demonstrated gaps.
- **A standard template can be mistaken for subject-specific localization** → Label the template basis and limitation in the result and export; block use until simulation thresholds pass.
- **Unsupervised state labels are not stable semantic classes** → Record seeds and stability, use data-driven identifiers, and avoid fixed A/B/C/D or causal labels without validated mapping.
- **Full dependency refresh can shift numerical outputs** → Upgrade in small groups, compare to independent references, explain differences, and only then update reviewed baselines.

## Migration Plan

No runtime or data migration occurs. The documentation change adds the roadmap page and a pointer from `openspec/roadmap.md`. Each future phase will have its own proposal, spec where behavior changes, implementation, verification report and archive. Rollback for this change is limited to reverting those documentation edits.
