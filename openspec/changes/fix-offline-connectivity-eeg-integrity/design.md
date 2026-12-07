# Design

## Existing boundaries

The backend owns all EEG computations. Inputs are `float64` volts with shape `(samples, channels)`, sample rate in Hz, original channel ordering, file-absolute window start in seconds, and the selected preprocessing/montage snapshot. WPF only submits requests and renders returned values. The connectome is an electrode-level projection and does not perform source localization.

## Corrections

1. Resolve analysis signal provenance once for the selected recording. A node is eligible only when its formula is a valid single-electrode signal: an original hardware-reference signal with no negative labels, or a validated mean-reference signal with one positive electrode and at least two negative inputs. Channel-reference and specified-pair formulas are excluded regardless of their display name. Preserve EDF recordings with no formula metadata by using the existing channel inventory and non-cortical exclusions; record this as unavailable formula provenance rather than pretending it was validated.
2. Treat `start_s` as file-absolute. Floor it to the first sample. Round the requested duration to a sample count, truncate at recording end, then use only complete 5-second epochs. Return the range covered by those epochs, not the unused trailing samples. Require at least five clean epochs for every band; Delta's 1 Hz lower edge is thereby not presented as reliable from shorter data. The UI filters impossible Delta durations and the API rejects them with the existing structured-unavailable mechanism.
3. During playback, permit one request at a time per review slot. While it runs, overwrite a single pending target with the newest playback position. On completion, publish only if the slot, recording, montage/preprocessing, metric, band, cancellation token, and lifecycle generation still match; then service the latest pending target. Compare actual clamped request windows so repeated edge windows are deduplicated.
4. Map API electrode labels through the canonical electrode location resolver already used by the topomap. A missing or ambiguous coordinate is explicitly reported as spatially unavailable; do not silently drop a valid connection edge or attach it to an arbitrary endpoint.

## Scientific semantics held constant

Keep the declared preprocessing (1–50 Hz zero-phase band-pass and optional 50 Hz notch), the existing connectivity estimators and clean-epoch quality gates. Frequency bands use half-open intervals `[low, high)`, so a bin at 30 Hz belongs to Gamma, not Beta. Thresholding remains a display filter and does not imply statistical significance. Add independent reference calculations for wPLI, coherence, and PLV; tests must compare formulas/results, not reuse the production helper as the oracle.

## Compatibility and migration

No persisted data or schema migration is needed. The existing request/response fields remain stable. New exclusions and actual coverage use the current response fields where possible; if a new response field is required, update the typed Pydantic and C# contracts together and identify consumers in the task. Existing data may now yield fewer eligible nodes or a shorter `actual_end_s`, which accurately reflects the data used. The WPF viewer continues to show its existing empty/error state for insufficient windows.

## Scope limits

No source localization, new connectivity metric, algorithm-parameter redesign, background tab optimization, or broad refresh refactor.
