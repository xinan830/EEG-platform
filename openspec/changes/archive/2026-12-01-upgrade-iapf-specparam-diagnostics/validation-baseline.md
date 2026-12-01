# Pre-change validation baseline

Captured on 2026-12-01 before changing the IAPF estimator.

Command:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests/test_iapf_estimator.py backend/tests/test_iapf_algorithm_module.py backend/tests/test_official_algorithm_independent_references.py backend/tests/test_official_algorithm_numeric_reference_audit.py backend/tests/test_tnk_independent_references.py -q
```

Result: **45 passed, 1 skipped** in 10.20 s. The skipped case is existing test-suite behavior; this is an engineering baseline, not clinical validation.

The independent suite covers the current IAPF estimator and its use by individualized Theta/Beta and BrainBeat. `test_tnk_independent_references.py` remains part of the unchanged-reference guard. New-model expected values must be kept separate from these pre-change expectations; do not rewrite frozen TNK expectations to make the IAPF change pass.

Environment recorded during this baseline: `specparam 2.0.0rc7`, `numpy 2.5.4`, `scipy 1.18.1`.
