## MODIFIED Requirements

### Requirement: Catalog state matches executable scope
The catalog SHALL derive capabilities from installed current runtime modules. Offline availability SHALL NOT imply live support; a live stateful module SHALL be explicitly registered and validated with its own identity, generation and discontinuity contract.

#### Scenario: Read catalog after the cutover
- **WHEN** a client requests the official catalog
- **THEN** entries report module-owned scientific, implementation and execution capabilities
- **AND** offline-only modules do not claim live EMA support

### Requirement: Execute classic and individualized BrainBeat with distinct scientific contracts
Classic `brainbeat` SHALL retain absolute Fz 4–8Hz/Pz 8–12Hz, 4-second Welch and independent windows. Individualized SHALL use the shared locked IAPF, 4s/1s metric windows, 2s Hann/50% Welch and raw/flat log-EMA branches. Theta is `[max(4,IAPF-6),IAPF-2]`, alpha is `[IAPF-2,IAPF+2]`; each branch uses its own 1–30Hz relative-power denominators and inclusive-bin integration. Flat SHALL fit each channel's current spectrum over 3–30Hz and subtract the extrapolated fixed background before clipping nonnegative. Historical stored evidence SHALL remain immutable; old individualized executors SHALL NOT remain selectable.

#### Scenario: Resolve BrainBeat inputs
- **WHEN** a BrainBeat run is requested
- **THEN** both variants SHALL use explicit distinct Fz/Pz source mappings, their declared Welch settings and quality rules and the selected window's actual range.
- **AND** Historical stored Run payloads SHALL remain unchanged and SHALL NOT be recomputed or reinterpreted.

#### Scenario: Create a classic BrainBeat Run
- **WHEN** a valid classic Run is submitted
- **THEN** its existing identity, formula, quality and actual range remain unchanged
- **AND** IAPF is not required

#### Scenario: Create an individualized BrainBeat Run
- **WHEN** a valid individualized Run is submitted
- **THEN** it replays from its declared origin and returns independently warmed raw and flat branches
- **AND** missing lock, invalid power or failed current fit yields null with a structured reason for the affected branch

#### Scenario: Reject incomplete or aliased role mappings
- **WHEN** formula-verified Fz/Pz or posterior sources are missing or aliased
- **THEN** input validation fails rather than substituting a source

#### Scenario: Preserve previously stored BrainBeat evidence
- **WHEN** a historical Run is read
- **THEN** stored identities and scientific values are not rewritten or recomputed

### Requirement: Use the declared BrainBeat dynamic policy for Run and on-demand windows
Classic SHALL preserve 20s/1s defaults and 10/20/30s choices. Current individualized SHALL use a fixed 4s/1s canonical grid; full, static-last-frame and on-demand SHALL replay the same range-origin sequence. First valid individualized output requires three qualified 30s/5s IAPF candidates followed by the branch's three valid EMA frames. Checkpoints SHALL contain validated JSON state, never future state or pickle.

#### Scenario: Align Run and review calculations
- **WHEN** identity, reset origin, range, source snapshot and preprocessing match
- **THEN** full and cursor results match in value, quality, state and evidence

#### Scenario: Reject an unsupported BrainBeat window
- **WHEN** a requested window or step violates the selected module's policy
- **THEN** validation rejects it explicitly without clamping

### Requirement: Individualized consumers identify their current IAPF dependency
Individualized BrainBeat, meditation feedback and fatigue SHALL use a separate three-candidate lock driven by the frozen current posterior-ROI IAPF core, with dependency identity and lock evidence. Standalone IAPF and individualized Theta/Beta SHALL retain their current per-window semantics. Classic BrainBeat and standard Theta/Beta SHALL remain independent of IAPF.

#### Scenario: Propagate IAPF rejection to individualized consumers
- **WHEN** a lock candidate fails the current IAPF quality gates
- **THEN** it is skipped without clearing prior valid candidates
- **AND** scientific values stay null until lock; provisional 10Hz is diagnostic only

#### Scenario: Preserve consumer input semantics
- **WHEN** a new stateful consumer uses verified role signals
- **THEN** its metric formulas use the shared lock while the independent IAPF card continues estimating every window
- **AND** dependency identity does not imply equality across different input spectra or preprocessing scopes

#### Scenario: Keep historical results separate from upgraded caches
- **WHEN** current requests match settings of an old run
- **THEN** changed scientific, implementation, state-schema and dependency identities prevent old-state reuse
- **AND** historical stored identities remain unchanged
