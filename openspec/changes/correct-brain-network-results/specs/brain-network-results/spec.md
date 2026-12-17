## ADDED Requirements

### Requirement: Consistent network estimates
The backend MUST align microstate metrics with reordered labels, weight jump entropy by outgoing counts, preserve annotation-only samples, isolate rejected intervals, validate connectivity passbands, report epoch support and clipped wPLI semantics, and exclude the winning HMM fit from stability comparisons. Candidate K values MUST use equal restart budgets.

#### Scenario: Single converged restart
- **WHEN** only one HMM restart converges
- **THEN** mean and minimum ARI are null

#### Scenario: Reordered microstates
- **WHEN** state maps are reordered
- **THEN** per-state coverage matches the corresponding labeled runs

### Requirement: Explicit input and fit validation
Bad channels MUST uniquely identify physical inputs before rereferencing. HMM MUST default to 500 iterations per restart and honor explicit smaller budgets without weakening the convergence gate.

#### Scenario: Unknown derived label
- **WHEN** an exclusion or interpolation target only names a derived output
- **THEN** preparation fails explicitly before applying any subset

#### Scenario: Slow EM fit
- **WHEN** the likelihood is still rising at the requested limit
- **THEN** that restart remains ineligible
