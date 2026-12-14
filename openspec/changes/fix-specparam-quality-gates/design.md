# Design

## Context

See proposal.md and the delta requirements. The current Welch, Fixed, Knee, and Gaussian model fitting implementations remain the calculation source. Backend channel eligibility currently combines role metadata and label exclusions, and the topomap uses IDW over a minimum point count and coordinate spans.

## Goals / Non-Goals

**Goals:** Apply explicit channel identity, channel-scoped artifact handling, separate fit and peak quality, conservative topomap geometry, and reproducible synthetic validation.

**Non-Goals:** Set clinical cutoffs or claim that a fitted candidate peak is statistically significant.

## Decisions

- Use the existing recording channel-role resolver as the authority for EEG eligibility. Labels provide diagnostic evidence and an exclusion guard for clearly auxiliary inputs, not a replacement role system.
- Retain the common-time Welch policy. A channel-scoped rejected interval masks a candidate segment only when its scope intersects selected EEG channels; global intervals continue to mask all channels.
- Represent channel fit quality and peak quality independently. Preserve fitted values and expose boundary conditions rather than suppressing otherwise valid exponents.
- Validate spatial support using unique positions, two-dimensional coverage and scalp-region occupancy before IDW interpolation. Keep all geometric thresholds in named constants and test them against the existing standard montage.
- Keep the HTTP endpoint and explicit response fields synchronized with the desktop DTO. Increment the algorithm version and include requested as well as effective frequency bounds in provenance.
- Use fixed-seed synthetic fixtures across multiple seeds and durations. Treat peak-count limits as engineering regression criteria, not clinical significance thresholds.

## Risks / Trade-offs

- Channel role metadata may be unconfirmed for historical recordings. Such channels will be excluded with reasons, which can reduce available results until identity is resolved.
- Spatial coverage thresholds can reject sparse but legitimate montages. Tests will cover standard and intentionally clustered montages, and the unavailable reason will expose the cause.
- Synthetic noise limits do not establish real-world false-positive rates. The UI continues to call fitted components candidates.
- Channel-scoped artifact intervals require preserving interval channel names through the service boundary. A missing scope is treated as global according to the existing artifact contract.

## Migration Plan

Deploy the backend and desktop response changes together. Newly computed results identify the incremented algorithm version. Existing results remain tagged with their original version. Rollback consists of reverting the application binaries and code together; no database migration is involved.
