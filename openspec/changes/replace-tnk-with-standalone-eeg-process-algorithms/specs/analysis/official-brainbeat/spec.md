## MODIFIED Requirements

### Requirement: Brainbeat is a runnable official AnalysisRun algorithm
The backend SHALL expose classic `brainbeat` and `brainbeat_individualized` as distinct current modules. Classic SHALL preserve its fixed-band absolute-power contract. Individualized SHALL use 4-second windows, 1-second steps, 2-second Hann/50% Welch, verified Fz/Pz signals and a shared posterior-ROI IAPF lock. It SHALL produce raw and current-window aperiodic-residual branches with independent log-EMA (alpha .15, three valid log values for initialization).

#### Scenario: Static Brainbeat execution
- **WHEN** a static individualized Run covers a valid analysis range
- **THEN** it replays the canonical sequence from that range origin and returns the final frame of both branches
- **AND** fewer than three qualified IAPF candidates yields null individualized scientific values

#### Scenario: Dynamic Brainbeat execution
- **WHEN** a dynamic individualized Run is executed or a cursor window is requested
- **THEN** frames advance in canonical ascending sample order with the same reset origin
- **AND** both branches match full-run replay independently of seek order
- **AND** classic windows remain independent and unchanged

### Requirement: Brainbeat source channels are explicit and distinct
Classic SHALL retain its explicit Fz/Pz pair contract. Individualized SHALL require an explicit ordered snapshot covering formula-verified Fz/Pz and posterior Oz, permitting time-domain virtual Oz from verified O1/O2. The backend SHALL reject bipolar, swapped, mismatched-reference and missing sources; verified custom labels SHALL be accepted.

#### Scenario: Missing or identical channel pair
- **WHEN** required roles are missing or aliased to one source
- **THEN** input resolution fails with a structured validation error
- **AND** no scientific value is fabricated

#### Scenario: Average-reference Brainbeat execution
- **WHEN** the selected snapshot contains same-reference formula-verified Fz/Pz/Oz or virtual Oz
- **THEN** individualized execution accepts the sources and records the immutable formulas and reference identity

#### Scenario: Reject a bipolar or swapped role
- **WHEN** a source's formula conflicts with its requested role
- **THEN** backend role validation rejects it before metric calculation

### Requirement: Brainbeat preserves unavailable semantics and quality evidence
Individualized values SHALL remain null before IAPF lock and branch warmup. A bad current Fz/Pz frame SHALL emit null without updating either EMA. A current-window residual fit failure SHALL invalidate only flat. Invalid frames SHALL retain valid history without publishing stale values; source gaps SHALL explicitly reset state. Classic quality semantics SHALL remain unchanged.

#### Scenario: Rejected dynamic window
- **WHEN** one current individualized frame is rejected
- **THEN** the affected branch emits null with its reason and no EMA update
- **AND** later valid frames resume the retained history unless a source discontinuity requires reset
