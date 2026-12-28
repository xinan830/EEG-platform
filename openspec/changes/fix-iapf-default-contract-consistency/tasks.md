> Historical change. The current IAPF contract uses 30-second windows and a 5-second step by default. The 20-second window and 2-second step below describe the earlier implementation and remain available explicitly. For current display and execution rules, see [the official algorithm specification](../../specs/analysis/official-algorithm-execution/spec.md).

# Tasks

## 1. Defaults and execution
- [x] 1.1 Add failing omitted/default/explicit IAPF configuration and Run regressions; verify six default windows and unchanged explicit steps.
- [x] 1.2 Complete request normalization and verify persisted parameters, snapshots, cache isolation and actual live coordinator cadence.

## 2. Presentation and specifications
- [x] 2.1 Restore shared IAPF 8–13 Hz axes and test live/review low estimates without changing numeric values or Peak/COG separation.
- [x] 2.2 Reconcile current execution specifications, live-change text and algorithm documentation with 20 s / 2 s defaults; validate OpenSpec strictly.

## 3. Integration validation
- [x] 3.1 Run affected backend suites, backend gate, desktop scalar/workspace/registration tests, file-size and diff checks; record results and limitations.
