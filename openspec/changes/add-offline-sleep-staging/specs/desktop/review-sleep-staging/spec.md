# Spec Delta

## Purpose

Defines the offline Review dockable sleep staging panel, channel role pickers, interactive 30-second Hypnogram visualization with bidirectional playback cursor synchronization, per-epoch confidence display, sleep macro statistics, and provenance warnings.

## ADDED Requirements

### Requirement: Dockable Sleep Staging Review Panel and Toolbar Entry
The Review workspace SHALL register a dockable sleep staging panel accessible from the customizable session toolbar and `Ctrl+K` command search.

#### Scenario: User opens sleep staging from toolbar or Ctrl+K search
- **WHEN** the user triggers the sleep staging tool in the Review session toolbar or searches `"睡眠分期"` / `"sleep"` via `Ctrl+K`
- **THEN** the Review workspace opens and docks the sleep staging panel using the shared panel layout rules

### Requirement: Role-Aware Channel Selection and Explicit Modality Provenance Display
The sleep staging panel SHALL populate EEG, EOG, and Chin-EMG selectors from backend channel role options, display the active modality mode badge, and show explicit warnings whenever Chin EMG is absent or an EEG proxy is used for EOG.

#### Scenario: Panel displays modality mode and missing-EMG notice
- **WHEN** a recording with `EEG + eog_proxy` and no `chin` EMG is loaded into the sleep staging panel
- **THEN** the panel displays the `EEG + EOG代理（无下颌 EMG）` modality state and shows a visible notice explaining that REM/N1 discrimination may have lower confidence without Chin EMG

#### Scenario: Panel displays the backend low-amplitude advisory
- **WHEN** a staging result includes a low-amplitude advisory in provenance
- **THEN** the panel displays the advisory alongside the computed results using its existing provenance warning banner

#### Scenario: Switching selected EEG, EOG, or Chin-EMG channel refreshes staging
- **WHEN** the user selects a different confirmed EEG channel or switches EOG/Chin-EMG between automatic, a specific channel, or disabled
- **THEN** the panel cancels any in-flight stale request, clears the previous result immediately, and refreshes sleep staging results for the updated selection

#### Scenario: ICA references do not determine sleep staging eligibility
- **WHEN** an ICA reference is invalid or missing and the recording's channel identities are saved
- **THEN** the panel can run sleep staging using its own channel selection and eligibility checks

#### Scenario: Panel displays chin EMG when no EOG is available
- **WHEN** the active inputs are EEG and chin EMG with EOG disabled or unavailable
- **THEN** the panel shows both active inputs and an explicit notice for the omitted EOG input

### Requirement: Interactive 30-Second Hypnogram with Bidirectional Cursor Sync
The sleep staging panel SHALL render a 30-second step-line Hypnogram (`W / R / N1 / N2 / N3`), highlight the epoch containing the current playback cursor, display per-epoch 5-stage probabilities, and seek playback when the user clicks an epoch.

#### Scenario: Playback cursor updates active epoch and probability bars
- **WHEN** the Review playback cursor moves to an absolute timestamp `position_s` inside epoch `k` (`[start_s, end_s)`)
- **THEN** the Hypnogram highlights the cursor at `position_s` and updates the current-epoch stage label and 5-stage probability bars for epoch `k`

#### Scenario: Clicking a Hypnogram epoch seeks the Review waveform
- **WHEN** the user clicks on epoch `k` in the Hypnogram chart
- **THEN** the Review playback cursor jumps to `epoch[k].start_s`

#### Scenario: Cursor reaches the trailing unscored interval
- **WHEN** the cursor enters the recording interval after the last complete epoch
- **THEN** the panel clears the current stage and probabilities and identifies the interval as unscored

### Requirement: Sleep Macro Statistics and Structured Error Presentation
The sleep staging panel SHALL display standard sleep macro statistics (`TIB`, `SPT`, `TST`, `WASO`, `SE`, `SME`, `SOL`, and stage durations/percentages) and MUST display structured unavailability messages instead of zeroed statistics when gating fails.

#### Scenario: Undefined statistics have an unavailable state
- **WHEN** a successful staging result contains null statistics
- **THEN** the panel shows those statistics as unavailable and renders the defined statistics with their units

#### Scenario: Short or gapped recording shows explicit unavailability message
- **WHEN** the backend returns `SLEEP_STAGING_RECORDING_TOO_SHORT`, `SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED`, or `PHYSIOLOGICAL_ROLE_UNAVAILABLE`
- **THEN** the panel clears stale Hypnogram data and displays the structured error reason without rendering fabricated zero statistics
