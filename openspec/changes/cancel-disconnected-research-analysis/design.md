# Design

## Scope and invariants

Apply request-scoped cancellation to the standalone entropy, specparam, and microstates endpoints. Keep scientific outputs byte/numerically unchanged for requests that complete. Preserve internal float64 volts, seconds on the recording time axis, and the exact prepared channel ordering.

## Request lifecycle

Each endpoint creates a cancellation control backed by a thread-safe event, runs the synchronous service in `asyncio.to_thread`, and polls `Request.is_disconnected()`. Both disconnect and asyncio task cancellation signal the event. The endpoint awaits the worker to completion before returning or unwinding. Cancellation maps to HTTP 499 and a stable endpoint-specific code.

Keep the monitor/join implementation in one API-layer helper so endpoints do not drift. The helper must not import scientific code or own algorithm-specific error mapping.

## Cooperative checkpoints

- Pass the control as `execution_context` into continuous preprocessing, which already checks cancellation during preparation and filtering.
- Entropy checks before each channel and analysis window; its Welch helper checks between subsegments. An active `antropy.perm_entropy`/FFT call completes before the next check.
- Specparam checks between channel fits and block-spectrum work. A single `SpectralModel.fit`/optimizer call is non-interruptible; check immediately before and after it.
- Microstates checks between preparation and MNE operations, after filtering/resampling, after GFP extraction, around clustering, prediction, and before response construction. Native MNE/PyCrostates calls are bounded only by their own completion.
- Every service checks cancellation immediately before response-cache publication; cancelled work is never cached.

## Shared work and exclusions

Do not retrofit cancellation into sleep staging or sleep microstructure in this change. Sleep staging uses single-flight futures: one request may be a waiter for work owned by another request. Its per-waiter cancellation needs a separate subscriber-count/ownership design. Existing PAC, dynamic connectivity, CAP, and HMM request semantics remain unchanged.

## Compatibility and risks

Successful request/response schemas and scientific parameters remain unchanged. A newly explicit HTTP 499 may be observed by clients that disconnect and continue polling. Cancellation is cooperative, so one in-progress native fit/filter/classification operation may finish before the worker exits. No data migration or dependency change is required.

## Validation

Add endpoint tests proving disconnect sets the cancellation signal and joins the worker; service/core tests proving checks propagate through preprocessing and algorithm loops and cancelled results are not cached. Run only the affected entropy, specparam, and microstate tests plus `git diff --check` and OpenSpec validation.
