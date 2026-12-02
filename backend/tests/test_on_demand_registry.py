import pytest

from app.algorithm_runtime.errors import UnsupportedDynamicWindowCapabilityError
from app.algorithm_runtime.on_demand_registry import DynamicWindowCapabilityRegistry
from app.bootstrap import build_builtin_registry


def test_registry_only_exposes_declared_validated_capabilities():
    registry = DynamicWindowCapabilityRegistry.from_algorithm_registry(build_builtin_registry())
    assert [(item.manifest.algorithm_id, item.manifest.scientific_version) for item in registry.list()] == [
        ("band_ratio", "official-band-ratio-v2"),
        ("brainbeat", "official-brainbeat-v6-classic-absolute"),
        ("brainbeat_individualized", "official-brainbeat-individualized-v3-raw-and-flat-ema"),
        ("cortical_hai", "official-cortical-hai-v1"),
        ("faa", "official-faa-v3"),
        ("fatigue_index", "official-fatigue-index-v1"),
        ("iapf", "official-iapf-v7-specparam"),
        ("meditation_feedback", "official-meditation-feedback-v1"),
        ("peak_frequency", "official-peak-frequency-v2"),
        ("psd", "offline-spectral-v6-shared-1-50-notch"),
        ("rbp", "official-rbp-v4"),
        ("stft", "spectrogram-v4-bounded-notch"),
        ("theta_beta", "official-theta-beta-v6-specparam"),
    ]
    assert registry.get("psd", "offline-spectral-v6-shared-1-50-notch").window_policy_version == "psd-dynamic-window-v1"
    assert registry.get("brainbeat", "official-brainbeat-v6-classic-absolute").window_policy_version == "brainbeat-dynamic-window-v2"


def test_unregistered_algorithm_does_not_fall_back_to_full_run():
    registry = DynamicWindowCapabilityRegistry()
    with pytest.raises(UnsupportedDynamicWindowCapabilityError) as error:
        registry.get("unknown_algorithm", "unknown-version")
    assert error.value.code == "ON_DEMAND_CAPABILITY_UNSUPPORTED"
