# Real-recording backend validation

Date: 2026-12-14\
Environment: Windows x64, Python 3.12.0, NumPy 2.5.4, SciPy 1.18.1,
YASA 0.7.0, LightGBM 4.7.0.

## Long continuous EDF

Input: `D:\AI\Data\数据\睡眠数据\睡眠数据_EDF\2\2.edf`\
Size: 150,018,060 bytes; duration 28,230.0 s; sampling rate 200 Hz; 13 channels.

The options response was eligible and reported 941 complete 30-second epochs with
no trailing remainder. Role resolution selected `C4-A1` as EEG and `LOC-A2` as a
dedicated EOG channel. No chin EMG was available, so the effective modality was
`eeg_eog` and the packaged classifier was
`clf_eeg+eog_lgb_0.5.0.joblib`.

The real API response returned HTTP 200 and 941 epochs. Stage counts were
W=276, N1=42, N2=462, N3=15, R=146. Every epoch contained exactly the five
probability keys `W/N1/N2/N3/R`; the first epoch probabilities summed to 1.0,
and confidence matched the probability of its reported stage. The response
source hash matched the imported recording hash.

Cold execution took 14.24 s. A second equivalent request was served from the
service cache in 0.012 s. Process RSS was 231.33 MiB before inference and
1,101.32 MiB at the observed peak (delta 869.99 MiB). This is the measured
200-Hz whole-recording operating point; high-rate recordings still require a
separate memory envelope measurement.

## Short-recording rejection

The existing WPF recording
`D:\AI\Data\实验\recordings\20261001-165105_8e0c630a60d14913ae9f5c60d7b23edf`
is 149.982 s. Its options response was ineligible with
`SLEEP_STAGING_RECORDING_TOO_SHORT`, and a direct POST returned HTTP 409 with
the same stable error code.

## Scope

This validates the backend real-recording path, channel selection, classifier
selection, output contract, cache reuse, rejection semantics, and one measured
long-recording memory/timing point. The WPF Review UI and alternative auxiliary
channel selections remain part of task 6.2 and are not marked complete here.
