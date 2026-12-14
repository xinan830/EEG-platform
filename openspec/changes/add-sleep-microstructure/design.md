## Context

Staging already resolves the montage, calibrated EEG channel and 30-second epochs, and caches the result. Event detection uses the same continuous raw EEG view in physical volts. YASA expects microvolts for its array API and applies its own detector filters.

## Goals / Non-Goals

Deliver single-channel spindle and slow-wave inspection. Multichannel detection, coupling and clinical interpretation are outside the scope.

## Decisions

- Keep detection opt-in and separate from staging. Require the staging digest, then check source and signal-view identity when reading the scored prefix.
- Use YASA 0.7.0 detector defaults with N2/N3 for both event types. Exclude configured bad intervals from eligibility, reject overlaps, and count stage exposure only over eligible samples. Convert voltage exactly once. Display absolute recording seconds and microvolts.
- Use the selected event peak for seeking. Preserve the hypnogram if detection fails. Clear event results on staging changes and when bad-segment settings change.

## Risks / Trade-offs

Density depends on the selected channel, quality settings and automatically estimated stages. YASA filters the continuous input, so nearby artifacts can still affect detection. Use of the original rate and a single EEG channel keeps timing precise and bounds the input to one signal.

## Migration Plan

Deploy backend and desktop together. Rollback withdraws the endpoint and panel section without rewriting data.
