# Spec Delta: analysis/official-algorithm-catalog

## MODIFIED Requirements

### Requirement: Expose classic and individualized BrainBeat as distinct official algorithms
The official catalog SHALL expose classic `brainbeat` and `brainbeat_individualized` as separate IDs. Classic `brainbeat` retains its fixed-band contract; `brainbeat_individualized` owns the reference-aligned raw and `brainbeat_flat` output series. Each ID SHALL publish its own scientific version and implementation identity, and historical Runs SHALL remain immutable.

#### Scenario: Identify BrainBeat variants
- **WHEN** the catalog exposes the two BrainBeat entries
- **THEN** both entries SHALL expose explicit Fz/Pz roles, distinct scientific and implementation identities, output units, quality contracts, and independent window defaults.

#### Scenario: Read both BrainBeat catalog entries

- **WHEN** a client requests `/api/algorithms`
- **THEN** the response contains distinct runnable entries for `brainbeat` and `brainbeat_individualized`
- **AND** the entries do not share a synthesized identity or silently replace one variant with the other
- **AND** classic `brainbeat` retains fixed 4–8 Hz Fz Theta and 8–12 Hz Pz Alpha absolute-power ratio semantics without an IAPF dependency
- **AND** `brainbeat_individualized` declares its IAPF-relative formula, output series, units, quality contract, and current scientific identity

#### Scenario: Select a current BrainBeat identity

- **WHEN** a new Run or dynamic review request selects one BrainBeat variant
- **THEN** only that variant's declared current scientific identity and configuration are used
- **AND** the formulas cannot be selected through an ambiguous shared label or implicit fallback

## MODIFIED Requirements

### Requirement: Backend exposes an authoritative official-algorithm catalog

The official catalog SHALL derive runnable official metadata from the installed
runtime module manifest, including Definition identity, scientific version,
implementation identity, output schema, parameters, modes, strategy
capabilities and availability. A non-runnable capability MAY use an explicit
static descriptor only when that descriptor is declared by the authoritative
catalog source. A missing runtime module for an executable manifest or any
catalog/runtime identity mismatch SHALL fail the official catalog response;
the API SHALL NOT synthesize parameters, policy, availability, or capability
values. The active scientific version SHALL be explicitly declared for each
official algorithm ID; catalog clients SHALL NOT select retired versions.
The catalog SHALL NOT expose `tnk_biofeedback`, any `tnk_*` child module, or
retired TFLite/Zenlite/Crimson meditation models; instead, it SHALL expose
standalone runnable entries for `iapf`, `cortical_hai`, `faa`,
`meditation_feedback`, `brainbeat`, `brainbeat_individualized`, `fatigue_index`,
`rbp`, `psd`, `stft`, `band_ratio`, `peak_frequency`, and `theta_beta`.

#### Scenario: Verify catalog consistency
- **WHEN** the backend builds the official catalog
- **THEN** A missing runtime module for an executable manifest or any catalog/runtime identity mismatch SHALL fail the official catalog response; the API SHALL NOT synthesize parameters, policy, availability, or capability values.
- **AND** The active scientific version SHALL be explicitly declared for each official algorithm ID; catalog clients SHALL NOT select retired versions.

#### Scenario: Read the catalog

- **WHEN** a client requests `/api/algorithms`
- **THEN** it can distinguish official from user algorithms and render each
  selected algorithm's inputs without inspecting internal DAG or adapter data
- **AND** each official algorithm ID exposes only its explicitly active version
- **AND** no `tnk_biofeedback` or `tnk_*` entry appears in the catalog

#### Scenario: All installed official algorithms are listed

- **WHEN** a client requests `GET /api/algorithms`
- **THEN** the response lists every installed platform official algorithm including `cortical_hai`, `faa`, `meditation_feedback`, `brainbeat_individualized`, and `fatigue_index`
- **AND** executable items report their runtime-owned runnable state without
  an installed Definition prerequisite
- **AND** an explicit descriptor for a capability without an installed executor is not represented as runnable

#### Scenario: Installed evidence is unavailable

- **WHEN** an executable manifest cannot resolve to its current runtime module,
  or catalog and runtime identity/contracts disagree
- **THEN** the response returns `OFFICIAL_ALGORITHM_CATALOG_UNAVAILABLE`
- **AND** no synthetic partial official item is returned with empty parameters
  or a hard-coded dynamic policy

#### Scenario: Read catalog after RBP and FAA enablement

- **WHEN** a client requests `/api/algorithms` with validated RBP, FAA and standalone `eeg-process-main` modules installed
- **THEN** those entries are available and runnable with readable Chinese labels and declared input fields

#### Scenario: Read a runnable official catalog item

- **WHEN** a client reads `/api/algorithms`
- **THEN** each runnable official item exposes the same identity and version that will be persisted and executed for a Run
- **AND** the client does not infer identity from the algorithm name or a duplicated catalog mapping

#### Scenario: Retired version is not selectable

- **WHEN** a client requests the catalog after an official algorithm advances to a new current version
- **THEN** the catalog exposes the declared current version only
- **AND** it does not advertise or select a retired calculator version or retired `tnk_biofeedback` run target for new Runs

### Requirement: Official algorithm refactoring preserves frozen contracts

The system SHALL keep each official algorithm's scientific calculation in its
own module and SHALL preserve that current module's numerical, unit,
channel-order, quality, null, and timing semantics during management-layer
changes. It SHALL NOT add compatibility adapters for retired scientific
versions or retired TNK modules as part of algorithm management.

#### Scenario: Missing required channel role

- **WHEN** an official algorithm requires `Fz`/`Pz`/`Oz` or `F3`/`F4` roles and the caller or montage lacks a required role
- **THEN** for algorithms declaring Scheme A virtual `Oz`, the backend synthesizes `Oz = (O1 + O2) / 2` ONLY when verified `O1` and `O2` referential signals are both present and records `is_virtual_oz = true`
- **AND** when no declared virtual derivation exists (such as missing `Fz`, `Pz`, `F3`, `F4`, or missing `O1`/`O2`), the algorithm is unavailable with a structured reason
- **AND THEN** the system does not infer `Oz` from `O2` alone or from positional channel order.

#### Scenario: Consolidate management metadata

- **WHEN** common catalog or registration metadata is consolidated
- **THEN** each algorithm's formula and algorithm-specific scientific policy remain owned by its module
- **AND** numerical, unit, channel-order, quality, unavailable-value, and timing behavior remains unchanged
