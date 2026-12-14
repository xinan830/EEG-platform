# Design

## Context

Phase 2 delivers normalized Permutation Entropy (PE) and normalized Spectral Entropy (SE) over explicit analysis reference and preprocessing configurations. `antropy 0.2.3` is already present in `uv.lock` as a transitive dependency of YASA and must be promoted to an explicit direct dependency in `backend/pyproject.toml`.

## Goals / Non-Goals

**Goals:** Exact 10 s window / 5 s step sliding windows cut cleanly by bad samples; `>= 3` clean windows per channel; PE via `antropy.perm_entropy(..., order=3, delay=1, normalize=True)`; SE via 4 s Hann 50%-overlap demeaned Welch PSD over `1–40 Hz` normalized by `log2(bin_count)`; cortical-only 2D topomaps; explicit Review panel with CSV export and provenance.
**Non-Goals:** No composite "complexity score", no clinical/pathological interpretation, no zero-filling or splicing across bad segments, no non-cortical channels painted onto the cortical map.

## Decisions

- **Window & quality semantics:** Any window overlapping a bad interval or non-finite sample is skipped cleanly. Flat windows (`ptp <= 1e-12` or `std <= 1e-12`) are rejected for PE (`FLAT_SIGNAL`). Spectral entropy checks `sfreq / 2.0 > spectral_high_hz` (`NYQUIST_BELOW_SPECTRAL_BAND`) and requires `bin_count >= 2` and positive finite total power.
- **Cortical topomap gating:** Reuse `idw_geometry` + 4-quadrant / hull-area gating (`specparam_topomap.py` pattern); only confirmed cortical EEG channels (`resolve_recording_roles` + `excluded_non_cortical_channels`) with valid finite metric medians enter the map.
- **Channel-scoped bad intervals:** Global intervals reject windows on every selected channel; a channel-specific interval rejects windows only on that channel (case-insensitive identity). Auxiliary and other-channel artifacts never reject a clean EEG channel's windows. Intervals use half-open sample indices, clipped and shifted from recording time to the selected analysis segment; per-channel non-finite samples remain an independent rejection mask.
- **Quality correction version:** `entropy-complexity-v2-channel-quality` replaces v1 and invalidates its result cache; PE/SE formulas, window sizes, units and channel order are unchanged.
- **UI separation:** WPF presents separate PE and SE topomaps/columns and displays an explicit non-diagnostic boundary footer.
