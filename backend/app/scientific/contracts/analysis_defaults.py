"""Shared transport and computation defaults. No primitive imports."""

PAC_N_PHASE_BINS = 18
DEFAULT_PHASE_FREQS_HZ: tuple[float, ...] = (4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0)
DEFAULT_AMP_FREQS_HZ: tuple[float, ...] = (14.0, 18.0, 22.0, 26.0, 30.0, 35.0, 40.0, 45.0)

SIGNAL_QUALITY_ALGORITHM_VERSION = "signal-quality-v3"
THRESHOLD_VERSION = "sq-thresholds-v1-uncalibrated-engineering"
