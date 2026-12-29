"""Versioned, pure scientific contracts for offline SpikeNet2 IED candidate review."""

from __future__ import annotations

from dataclasses import dataclass, field

SPIKENET2_CONTRACT_VERSION = "spikenet2-ied-input-v1"
SPIKENET2_FILTERED_CONTRACT = SPIKENET2_CONTRACT_VERSION + "-bp0.5-70-notch50-v1"
SPIKENET2_QUALITY_RULES_VERSION = "spikenet2-quality-v1"
SPIKENET2_CANDIDATE_RULES_VERSION = "spikenet2-candidate-v1-uncalibrated"
SPIKENET2_MODEL_SCHEMA_VERSION = "spikenet2-manifest-v1"

SPIKENET2_MODEL_SFREQ_HZ = 128
SPIKENET2_WINDOW_SAMPLES = 128
SPIKENET2_WINDOW_DURATION_S = 1.0
# Trial scan policy pending development-set freeze; distinct from official single-window eval.
SPIKENET2_TRIAL_STEP_SAMPLES = 32

SPIKENET2_MONO_19_CHANNELS: tuple[str, ...] = (
    "Fp1", "F3", "C3", "P3", "F7", "T3", "T5", "O1",
    "Fz", "Cz", "Pz",
    "Fp2", "F4", "C4", "P4", "F8", "T4", "T6", "O2",
)

SPIKENET2_ACCEPTED_ALIASES: dict[str, str] = {
    "T7": "T3",
    "T8": "T4",
    "P7": "T5",
    "P8": "T6",
}

SPIKENET2_BIPOLAR_18_PAIRS: tuple[tuple[str, str], ...] = (
    ("Fp1", "F7"), ("F7", "T3"), ("T3", "T5"), ("T5", "O1"),
    ("Fp2", "F8"), ("F8", "T4"), ("T4", "T6"), ("T6", "O2"),
    ("Fp1", "F3"), ("F3", "C3"), ("C3", "P3"), ("P3", "O1"),
    ("Fp2", "F4"), ("F4", "C4"), ("C4", "P4"), ("P4", "O2"),
    ("Fz", "Cz"), ("Cz", "Pz"),
)

SPIKENET2_BIPOLAR_18_NAMES: tuple[str, ...] = tuple(
    f"{pos}-{neg}" for pos, neg in SPIKENET2_BIPOLAR_18_PAIRS
)

SPIKENET2_AVG_19_NAMES: tuple[str, ...] = tuple(
    f"{ch}-avg" for ch in SPIKENET2_MONO_19_CHANNELS
)

SPIKENET2_COMBINED_37_CHANNELS: tuple[str, ...] = (
    SPIKENET2_BIPOLAR_18_NAMES + SPIKENET2_AVG_19_NAMES
)

SPIKENET2_AUXILIARY_CHANNEL_KEYS: frozenset[str] = frozenset({
    "ECG", "EKG", "EOG", "EOG1", "EOG2", "HEOG", "VEOG", "LOC", "ROC",
    "EMG", "EMG1", "EMG2", "CHIN", "M1", "M2", "A1", "A2", "REF", "GND",
    "STATUS", "STI", "TRIGGER", "TRIG", "MARKER", "EVENT", "RESP", "SPO2",
})

SPIKENET2_PP_MIN_UV = 20.0
SPIKENET2_PP_MAX_UV = 2000.0
SPIKENET2_NORM_QUANTILE = 0.95
SPIKENET2_NORM_EPS = 1e-8
SPIKENET2_EQUIVALENCE_MAX_ABS_TOL = 1e-5
SPIKENET2_VOLTS_TO_UV = 1e6


@dataclass(frozen=True)
class SpikeNet2GridWindow:
    """Global 128 Hz anchored window mapped to raw half-open sample indices [raw_start, raw_end)."""

    window_index: int
    grid_start_sample: int
    grid_end_sample: int
    raw_start_sample: int
    raw_end_sample: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class SpikeNet2EligibilityIssue:
    """Structured eligibility failure reason exposed to API/UI without guessing."""

    code: str
    message: str
    channels: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpikeNet2ChannelMapping:
    """Validated mapping from recording source channels to the fixed 19-channel order."""

    canonical_channels: tuple[str, ...]
    source_indices: tuple[int, ...]
    source_names: tuple[str, ...]
    alias_map: dict[str, str] = field(default_factory=dict)
    excluded_channels: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpikeNet2WindowPreprocessResult:
    """Result of preprocessing one 1-second 19-channel µV window into float32 [37, 128]."""

    tensor_f32: object
    suppressed_channel_indices: tuple[int, ...]
    suppressed_channel_names: tuple[str, ...]
    is_valid: bool
    invalid_reason: str | None = None
    suppressed_low_mask: int = 0
    suppressed_high_mask: int = 0


@dataclass(frozen=True)
class SpikeNet2ModelStatus:
    """External ONNX asset verification status returned by the production gate."""

    available: bool
    code: str
    message: str
    contract_version: str
    model_id: str | None
    model_version: str | None
    onnx_sha256: str | None
    source_ckpt_sha256: str | None
    manifest_sha256: str | None
    onnxruntime_version: str | None
    local_research_approved: bool
    redistribution_allowed: bool
    self_test_passed: bool
    model_dir: str
