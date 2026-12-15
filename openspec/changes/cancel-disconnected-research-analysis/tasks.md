## 1. Shared request lifecycle
- [x] 1.1 Add a shared API helper that monitors disconnect/task cancellation, signals a thread-safe control, and joins the worker.
- [x] 1.2 Add endpoint-specific structured HTTP 499 error mapping and verify exception handling remains stable.

## 2. Entropy and specparam cooperation
- [x] 2.1 Pass cancellation control through continuous preprocessing and add safe checks to entropy channel/window/Welch-segment loops.
- [x] 2.2 Add safe checks between specparam channel/block operations and around non-interruptible model fitting.
- [x] 2.3 Check cancellation before cache publication and preserve cancellation checks on cache-hit paths.

## 3. Microstate cooperation
- [x] 3.1 Propagate cancellation through preparation and check between MNE/PyCrostates stages without claiming native-call interruption.
- [x] 3.2 Check before response-cache publication.

## 4. Verification
- [x] 4.1 Add focused HTTP disconnect/join and service/core cooperative cancellation regressions.
- [x] 4.2 Run affected backend tests, OpenSpec validation, file-size check, and `git diff --check`.
- [x] 4.3 Record limitations for non-interruptible native calls and the sleep single-flight exclusion.
