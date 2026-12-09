import json
from types import SimpleNamespace

import numpy as np
import pytest

from app.services.analysis.window_evidence import (
    decode_window_evidence, encode_window_evidence, encode_window_evidence_arrays,
)


def test_window_evidence_is_stored_per_window_and_reads_legacy_artifacts():
    evidence = [{"index": index, "detail": "x" * 8192} for index in range(1024)]

    encoded = encode_window_evidence([SimpleNamespace(evidence=item) for item in evidence])

    assert encoded.shape == (len(evidence),)
    assert sum(len(item) for item in encoded) > 2**20
    assert decode_window_evidence(encoded) == evidence
    assert decode_window_evidence(np.asarray(json.dumps(evidence))) == evidence


def test_rbp_evidence_deduplicates_identical_quality_projection_and_restores_public_shape():
    channels = {"C3-A2": {"status": "clean", "clean_segments": 5}}
    evidence = {
        "spectral_evidence": {
            "channel_quality": channels,
            "quality": {"by_channel": channels, "clean_segments": 5},
        },
        "extensions": {"channel_quality": {"by_channel": channels}},
    }

    encoded = encode_window_evidence(
        [SimpleNamespace(evidence=evidence)], algorithm_id="rbp",
    )
    decoded = decode_window_evidence(encoded)[0]

    assert decoded == evidence
    assert evidence["spectral_evidence"]["quality"]["by_channel"] is channels


def test_rbp_psd_is_stored_as_numeric_matrix_and_restores_non_finite_values_as_none():
    channels = {"C3-A2": {"status": "clean"}}
    evidence = {
        "spectral_evidence": {
            "psd_uV2_per_hz": [1.25, None, float("inf")],
            "channel_quality": channels,
            "quality": {"by_channel": channels},
        },
        "extensions": {"channel_quality": {"by_channel": channels}},
    }

    encoded = encode_window_evidence_arrays(
        [SimpleNamespace(evidence=evidence)], algorithm_id="rbp",
    )

    assert encoded["__window_evidence_psd"].shape == (1, 3)
    assert decode_window_evidence(
        encoded["window_evidence_json"], encoded["__window_evidence_psd"],
    ) == [{
        **evidence,
        "spectral_evidence": {
            **evidence["spectral_evidence"],
            "psd_uV2_per_hz": [1.25, None, None],
        },
    }]


def test_compact_rbp_evidence_requires_its_psd_matrix():
    channels = {}
    encoded = encode_window_evidence_arrays([SimpleNamespace(evidence={
        "spectral_evidence": {
            "psd_uV2_per_hz": [1.0],
            "channel_quality": channels,
            "quality": {"by_channel": channels},
        },
    })], algorithm_id="rbp")

    with pytest.raises(ValueError, match="missing its PSD row"):
        decode_window_evidence(encoded["window_evidence_json"])


def test_rbp_psd_compaction_does_not_depend_on_quality_projection_shape():
    evidence = {"spectral_evidence": {"psd_uV2_per_hz": [3.0, 4.0]}}
    encoded = encode_window_evidence_arrays(
        [SimpleNamespace(evidence=evidence)], algorithm_id="rbp",
    )

    assert b"psd_uV2_per_hz" not in encoded["window_evidence_json"][0]
    assert decode_window_evidence(
        encoded["window_evidence_json"], encoded["__window_evidence_psd"],
    )[0] == evidence
