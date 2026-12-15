# Proposal

## Why

Entropy, specparam, and microstate analysis can keep using CPU after the HTTP client disconnects, even though their scientific processing already has safe phase or channel boundaries. This wastes compute and makes their request lifecycle inconsistent with PAC, dynamic connectivity, CAP, and Gaussian-HMM.

## What Changes

- Add a shared request-scoped disconnect monitor and cooperative cancellation signal for entropy, specparam, and microstate analysis.
- Propagate cancellation through continuous preprocessing and algorithm-specific safe checkpoints; do not claim interruption inside native MNE, SciPy, antropy, or specparam calls.
- Return a stable structured cancellation response and prevent cancelled requests from publishing response-cache entries.
- Preserve sleep staging single-flight behavior; cancellation of one waiter must not cancel shared work for other callers.

## Capabilities

### New Capabilities
- `analysis/interactive-research-analysis-lifecycle`: request-owned cancellation, safe worker shutdown, and publication rules for interactive research analyses.

### Modified Capabilities
- `analysis/eeg-entropy-complexity-map`: entropy requests stop cooperatively after disconnect and never publish cancelled results.

## Impact

Affected FastAPI endpoints and analysis services for entropy, specparam, and microstates; shared request lifecycle helper; scientific entropy/specparam/microstate loops; focused backend API and cancellation tests. No numerical formula, input unit, sampling rate, time basis, channel ordering, response schema for successful requests, preprocessing meaning, or sleep single-flight contract changes. Cancellation uses HTTP 499 with a stable error code. Existing clients that remain connected see unchanged success behavior.
