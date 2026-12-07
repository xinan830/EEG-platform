# Tasks

## 1. Backend signal identity and timing

- [x] 1.1 Resolve formula provenance once and exclude invalid channel-reference/specified-pair signals; preserve explicit legacy EDF fallback state.
- [x] 1.2 Derive actual coverage from complete analysis epochs and reject fewer than five clean epochs with structured unavailability.
- [x] 1.3 Add focused service tests for bipolar-looking names, valid mean reference, missing formulas, incomplete trailing samples, and insufficient Delta.

## 2. Metric verification

- [x] 2.1 Declare and implement one half-open convention for adjacent frequency bands without changing unrelated estimators.
- [x] 2.2 Add independent numeric references for wPLI, coherence, and PLV using a small deterministic signal.

## 3. Review playback and spatial display

- [x] 3.1 Change connectivity refresh to one in-flight request plus one latest pending target; preserve stale-response and lifecycle guards.
- [x] 3.2 Deduplicate after actual window clamping and constrain Delta controls to feasible durations.
- [x] 3.3 Use canonical electrode positions and expose unmapped valid channels instead of silently losing edges.
- [x] 3.4 Add focused playback coalescing and electrode-label mapping tests.

## 4. Verification

- [x] 4.1 Run focused backend connectivity tests and desktop connectivity tests.
- [x] 4.2 Run relevant JS syntax, OpenSpec validation, file-size policy, and diff hygiene checks.
- [x] 4.3 Record manual-review limitations: no real-recording review or interactive WebView playback was performed.
