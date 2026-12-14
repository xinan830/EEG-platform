# analysis/eeg-entropy-complexity-map Specification

## Purpose

交付 EEG 熵值与复杂度地图（`entropy-complexity-v2-channel-quality`），仅计算并展示归一化排列熵与归一化频谱熵，按通道保留质量边界，严禁生成混合复杂度总分或临床病理结论。

## Requirements

### Requirement: Normalized permutation entropy and spectral entropy use clean non-spliced windows
The backend SHALL compute normalized permutation entropy (`order=3`, `delay=1`, normalized by `log2(3!)`) and normalized spectral entropy (`1–40 Hz` Welch PSD Shannon entropy normalized by `log2(bin_count)`) over 10 s windows with 5 s steps, cutting windows at bad/non-finite samples without zero-filling or splicing, and requiring at least 3 valid windows per channel.

#### Scenario: Short, flat, low-Nyquist, or artifact-contaminated channels return structured unavailability
- **WHEN** a channel has fewer than 3 valid windows, flat signal, or Nyquist frequency at or below `spectral_high_hz`
- **THEN** the affected metric returns `available=false` with a structured `unavailable_reason` instead of fabricating a zero or composite score
- **AND** an unavailable topomap returns `null` for value statistics and spatial coverage, with no grid values

#### Scenario: A channel-specific artifact does not remove clean windows from other channels
- **WHEN** a bad interval is assigned only to Fp1 and C3 remains finite and clean over that interval
- **THEN** only Fp1 windows overlapping that interval are rejected, while C3 retains those windows
- **AND** global intervals affect every selected channel, auxiliary-only intervals affect none, and absolute recording sample indices are clipped and shifted to the requested segment without changing time or channel order

### Requirement: Cortical entropy maps exclude non-cortical channels and preserve full provenance
The system SHALL paint only confirmed cortical EEG channels with valid spatial coordinates onto the 2D entropy topomaps and SHALL record `recording_id`, time range, channel order, effective reference, preprocessing snapshot, algorithm version, `antropy` version, parameters, and quality summary in `provenance`.

#### Scenario: Non-cortical channels are excluded from cortical topomaps
- **WHEN** a recording contains `EOG`, `ECG`, `EMG`, reference, or unconfirmed channels alongside cortical EEG channels
- **THEN** non-cortical channels are excluded from cortical entropy topomaps and reported in `excluded_non_cortical_channels`
