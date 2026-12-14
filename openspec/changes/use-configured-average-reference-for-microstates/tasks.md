## 1. Planning and contracts

- [x] 1.1 Define shared display/preprocessing/microstates montage semantics.
- [x] 1.2 Add selected-reference validation and provenance requirements.

## 2. Backend implementation

- [x] 2.1 Expose verified montage formulas and reference metadata in recording signal provenance.
- [x] 2.2 Bind microstates to the effective selected montage and projected preprocessing source.
- [x] 2.3 Keep algorithm CAR only for recordings without a selected montage; reject invalid or mixed selected references.
- [x] 2.4 Bind montage/reference/source identity into cache keys and result provenance.

## 3. Focused verification

- [x] 3.1 Add focused tests for selected REF, selected average reference, fallback CAR and invalid groups.
- [x] 3.2 Run only focused microstates checks, Python compilation and OpenSpec validation.
- [x] 3.3 Distinguish true mean-reference formulas from paired references that also declare reference labels.
