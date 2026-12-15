# Design

## Context

See `proposal.md` for the user-visible failure. The affected panels receive channel lists from refreshed analysis responses. A selection must stay tied to the channel identity while a new response is projected.

## Goals / Non-Goals

**Goals:** Keep channel selection stable across option refreshes and make missing result channels explicit.

**Non-Goals:** Change backend channel availability, montage selection, scientific inputs, EEG processing, or API contracts.

## Decisions

- Share one Review-local selection-state helper across PAC, entropy, specparam, and PSD. This avoids four subtly different event-order implementations while leaving algorithm-specific result projection in each panel.
- Keep an unavailable selected channel represented in the selector when the result refresh omits it. This lets the panel show the chosen identity and its missing-result message. An alternative was to clear the selector, but that hides the user's prior choice and can resemble an automatic channel change.
- Leave other analysis panels with distinct channel-role or parameter semantics outside this helper until their refresh contracts match.

## Risks / Trade-offs

- A selected item may be absent from the latest result. The panel must report that state and must not project another channel's values.
- Observable collection refreshes may emit transient binding clears. The shared helper suppresses those transient notifications while preserving deliberate user changes.

## Migration Plan

No persisted data or API migration is required. Rollback consists of reverting the shared selector integration and its tests; existing Run results remain readable.

## Validation

Run focused WPF tests for shared selection, PAC, entropy, specparam, and PSD. Confirm the selected channel remains in the outgoing request/result projection and missing channels do not display another channel's data.
