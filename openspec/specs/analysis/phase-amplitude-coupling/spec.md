# analysis/phase-amplitude-coupling Specification

## Purpose

交付静态 Tort Modulation Index 相位—幅值耦合（PAC）分析能力（`pac-tort-mi-v2`），在连续清洁片段内独立滤波与提取 Hilbert 相位/包络，结合片段内循环移位 surrogate 与同族 BH-FDR 校正，分别呈现效应量与显著性。

## Requirements

### Requirement: Numerical precision and inference status remain explicit
The backend SHALL retain float64 precision through MI, empirical p and BH-FDR decisions, reject non-finite or non-positive frequencies, and return per-cell inference status separately from effect availability.

#### Scenario: A cell has enough data for MI but not for surrogates
- **WHEN** a contributing segment cannot support the requested circular shift
- **THEN** MI remains available, p and q are null, and the cell reports an explicit inference-unavailable reason

### Requirement: Preparation preserves clean-segment boundaries
PAC SHALL use an explicit clean-segment preparation identity. Rejected intervals and non-finite samples SHALL split temporal filtering before PAC extraction; all contributing frequency bands SHALL lie inside the declared preprocessing band and avoid the declared notch exclusion interval.

#### Scenario: Samples inside a manual rejected interval change
- **WHEN** the same valid samples and fixed rejected interval are analyzed with different contents inside that interval
- **THEN** valid filtered samples and PAC results are unchanged

### Requirement: Cancellation and scientific provenance cover the complete request
PAC SHALL admit work through bounded scientific compute coordination, propagate disconnect cancellation to preparation and surrogate loops, suppress obsolete result publication, and export source identity, effective processing, numerical parameters and inference status.

#### Scenario: A newer desktop request supersedes an active request
- **WHEN** the user changes parameters while cursor-follow analysis is active
- **THEN** obsolete work is cancelled and the latest pending request executes with its own refresh intent

### Requirement: Tort MI PAC computes phase-amplitude coupling strictly inside contiguous clean segments
The backend SHALL compute 18-bin normalized Tort Modulation Index (`MI`) strictly inside contiguous clean segments after bandpass SOS zero-phase filtering, Hilbert transform, and edge trimming without zero-filling or splicing across bad intervals, and SHALL return `available=false` (`null` MI) for overlapping phase/amplitude bands (`PHASE_AMP_BAND_OVERLAP`), Nyquist violations (`NYQUIST_EXCEEDED`), or insufficient clean cycles.

#### Scenario: Overlapping bands, Nyquist violations, or bad segments never fabricate zero MI
- **WHEN** a phase/amplitude pair overlaps, exceeds Nyquist, or lacks sufficient trimmed cycles after bad-segment cutting
- **THEN** the affected cell returns `mi=null` with an explicit `unavailable_reason` instead of fabricating `0.0`

### Requirement: Circular-shift surrogates and BH-FDR are evaluated and presented separately from raw MI
The backend SHALL run segment-preserving circular-shift surrogates with explicit `random_seed` and `min_shift_s = max(1/f_p, 0.5)`, compute empirical `p` values and Benjamini-Hochberg `q` values across the explicit `(channel, phase_freq, amp_freq)` family, and the UI SHALL display raw MI separately from BH-FDR significance without presenting untested significance heatmaps.

#### Scenario: Coupled signal yields significant FDR-corrected PAC while uncoupled signal does not
- **WHEN** a synthetic coupled signal (e.g., 6 Hz phase modulating 32 Hz amplitude) and an uncoupled control signal are analyzed with surrogates enabled
- **THEN** the coupled pair exhibits elevated `MI` with `q < 0.05` while the uncoupled control remains non-significant and all surrogate/FDR provenance fields are recorded

### Requirement: Requested channel family is stable and reproducible
The desktop SHALL explicitly request selected-channel scope from the first calculation. Cell RNG identities SHALL depend on seed, channel identity and frequency pair rather than request iteration order. The response SHALL declare the actual tested family; q values MAY change when this family changes.

#### Scenario: Other requested channels are reordered
- **WHEN** the same channel and frequency pair are evaluated with the same data and seed in a different channel order or subset
- **THEN** that cell's empirical p remains identical and its q reflects only the declared tested comparison family
