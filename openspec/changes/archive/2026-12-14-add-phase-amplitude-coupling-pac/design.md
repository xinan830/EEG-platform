# Design

## Context

Phase 4 implements static Tort Modulation Index (MI) comodulograms over explicit analysis reference, preprocessing, phase/amplitude frequency grids, filter parameters, and surrogate settings.

## Goals / Non-Goals

**Goals:** Exact 18-bin Tort MI normalized to `[0, 1]`; zero-phase Butterworth SOS bandpass + Hilbert inside contiguous clean segments only; 2-cycle edge trimming per segment; explicit `PHASE_AMP_BAND_OVERLAP` and `NYQUIST_EXCEEDED` cell rejection (`null`, never `0`); segment-preserving circular-shift surrogates with explicit `random_seed` and `min_shift_s = max(1/f_p, 0.5)`; BH-FDR `q` across all testable `(channel, phase_freq, amp_freq)` cells in the request; separate effect-size and significance presentation.
**Non-Goals:** Dynamic time-varying PAC, cross-channel PAC, or clinical/diagnostic claims.

## Decisions

- **Filter & Hilbert isolation:** Never zero-fill or splice across bad intervals. Extract maximal contiguous finite clean runs per channel (respecting global and channel-scoped bad intervals when `policy == "reject"`). Filter each run independently with `sosfiltfilt`, check `seg_len > 3 * (2 * filter_order + 1)`, extract Hilbert phase/envelope, and trim `edge_trim_cycles / f_p` seconds from both ends.
- **Band validity:** For each `(f_p, f_a)` pair, `bw_p = phase_bandwidth_hz` (default `2.0 Hz`), `bw_a = amp_bandwidth_hz or max(4.0, 2.0 * f_p)`. Require `f_p - bw_p/2 > 0`, `f_a - bw_a/2 > f_p + bw_p/2`, and `f_a + bw_a/2 < sfreq / 2.0`.
- **Surrogates & FDR:** Within each contributing trimmed segment of length `L`, require `L > 2 * min_shift_samples` where `min_shift_s = max(1.0 / f_p, 0.5)`. Generate `n_surrogates` deterministic circular shifts per segment, aggregate `bin_sums` via vectorized `np.bincount`, compute empirical `p = (1 + count(MI_surr >= MI_obs)) / (n_surrogates + 1)`, and apply Benjamini-Hochberg FDR across the full request's testable `(channel, f_p, f_a)` family.
- **Interactive performance:** Requests declare their channel family explicitly. WPF requests the selected channel and labels the resulting family as request-local; changing the display of an already calculated channel does not silently change that family's statistics. No fixed latency is promised.

## Correctness remediation (2026-12-14)

- Advance to `pac-tort-mi-v2`; retain full float64 precision and fixed 18 bins. Validate numeric parameters at both API and pure-science boundaries. Use per-channel/frequency deterministic RNG identities so selecting/reordering other channels does not change a cell's empirical p value (q still depends on the explicit family).
- Introduce opt-in `contiguous_clean_segments` preparation, separately keyed from existing continuous analyses. Detect QC on unfiltered projected samples, apply rejected masks before filtering, and filter each finite run independently; preserve annotation-only policy semantics. Spatial reviewed ICA application remains unchanged, never refits silently, and its review fingerprint is checked as before. Auxiliary references share conservative rejected-row boundaries in this scope.
- Reject cells whose full phase/amplitude support exceeds the requested preparation passband or intersects notch ± notch_hz/(2Q), with Q=30 recorded. Keep existing frontend 1–50 Hz request explicit; affected cells become unavailable instead of silently expanding the user's ICA/filter snapshot.
- Record raw parameters, effective preprocessing contract, source SHA, source view identity, applied artifact-removal evidence, sample indices and inference status. CSV exports backend provenance as JSON metadata without desktop formulas.
- HTTP runs scientific work on a cancellable worker with a disconnect monitor. An Event-backed control is checked while acquiring the shared compute lease, preparing sample blocks, filtering runs and iterating cells/surrogates. Cache publication is generation-checked; cached provenance is copied with the current request ID.
- Desktop pending requests carry latest refresh options, not the obsolete request's playback flag. Error/close clears the effective result identity; outdated frames cannot be exported as a new result.

## Public response and family contract

- API `channel_scope=all` retains an explicitly requested channel set, or all cortical channels when omitted. `channel_scope=selected` with no explicit channel resolves the first eligible cortical channel deterministically. WPF always uses `selected`, including its first request, so initial and subsequent requests use the same single-channel family.
- `unavailable_reason_matrix` describes MI availability; `inference_status_matrix` separately reports `ok`, `disabled`, `mi_unavailable`, `insufficient_segment_length`, `sparse_phase_bins`, or `invalid_surrogate_envelope`. `tested_cell_count` and response `family_size` count only empirical p values actually computed. An untested cell is never described as evidence of no coupling.
- Preprocessing rejection policy `annotate` retains samples by design; `reject` masks manual intervals before automatic QC and masks all resulting intervals before temporal filters. Both scopes preserve non-finite boundaries. This does not retroactively remove contamination already present in imported data or undo preprocessing previously applied outside this request.
- Continuous preparation uses the existing mapped allocator and stateful block filtering inside each finite run, retaining cancellation checks between blocks without joining across gaps. Waiting for a coalesced preparation is cancellable independently of its owner.
- Disconnected HTTP returns code `PAC_REQUEST_CANCELLED` (499 when a response is still possible). A completed/in-flight result invalidated during analysis is not cached. Cancellation is cooperative between numerical calls, not an OS thread termination.
- CSV numerical cells use round-trip double precision. Metadata includes the complete response contract except channel matrices, including requested/effective provenance and inference settings. No desktop scientific formulas are involved.
