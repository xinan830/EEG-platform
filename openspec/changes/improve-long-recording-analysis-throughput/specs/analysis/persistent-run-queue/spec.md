# Spec Delta

## ADDED Requirements

### Requirement: Bound parallel execution of independent analysis windows
The Run worker SHALL allow a configured bounded number of independent dynamic windows to compute concurrently only when the algorithm declares window independence. It SHALL preserve deterministic output ordering, cancellation checks, progress totals, and interactive-lane priority; stateful replay algorithms SHALL remain sequential.

#### Scenario: Execute independent windows on a multicore host
- **WHEN** a dynamic batch Run uses an algorithm declared window-independent and the configured parallel limit is greater than one
- **THEN** no more than that limit of windows compute at once and saved outputs remain ordered by their original window index

#### Scenario: Keep a stateful replay algorithm ordered
- **WHEN** a dynamic Run requires state carried from one window to the next
- **THEN** windows execute chronologically and each window receives the preceding state

#### Scenario: Cancel a parallel batch
- **WHEN** cancellation is requested while multiple independent windows are in flight
- **THEN** no new windows are admitted after cancellation is observed, in-flight work is drained or cancelled safely, and no incomplete Run is marked completed

#### Scenario: Prioritize interactive analysis
- **WHEN** an interactive request waits while a batch Run has parallel window work
- **THEN** the coordinator grants capacity to interactive work within its fairness policy without exceeding the global compute bound
