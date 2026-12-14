## 1. Scientific input eligibility and artifact scope

- [x] 1.1 Reuse authoritative channel roles and explicit auxiliary identity handling; return invalid channel quality consistently.
- [x] 1.2 Apply rejected channel-scoped intervals only to overlapping selected EEG channels, preserving annotate semantics.
- [x] 1.3 Add EDF/API regression cases for ambiguous auxiliary labels, excluded-channel intervals, flat channels, and provenance.

## 2. Peak and aperiodic quality

- [x] 2.1 Separate aperiodic fit quality from periodic peak-boundary flags in backend and desktop contracts.
- [x] 2.2 Validate candidate peak counts against multiple fixed-seed noise and injected-oscillation fixtures across supported windows.
- [x] 2.3 Update the current Specparam algorithm version and preserve requested/effective frequency provenance.

## 3. Topomap spatial validity

- [x] 3.1 Gate interpolation on unique positions and two-dimensional/scalp-region coverage, excluding invalid exponent fits.
- [x] 3.2 Add standard, frontal-only, unilateral, collinear, duplicate-position, and invalid-fit tests.

## 4. Integration verification

- [x] 4.1 Validate the OpenSpec change and run focused backend, desktop, and file-size checks.
- [x] 4.2 Record test results and complete all implementation tasks.
