"""Core scientific and contract tests for standard-template EEG source localization."""

from __future__ import annotations

import numpy as np
from pydantic import ValidationError
import pytest

from app.models.source_localization import SourceLocalizationRequest
from app.scientific.primitives import (
    SOURCE_LOCALIZATION_METHOD,
    STANDARD_19_EEG_CHANNELS,
    build_template_forward_operator,
    inspect_offline_source_model_assets,
    resolve_template_channels,
    solve_template_sloreta,
)


def test_source_localization_request_contract_rejects_invalid_inputs():
    valid = SourceLocalizationRequest(
        start_s=10.0,
        end_s=20.0,
        montage_id="montage-19",
        selected_reference="REF",
        channel_names=list(STANDARD_19_EEG_CHANNELS),
    )
    assert valid.method == SOURCE_LOCALIZATION_METHOD

    with pytest.raises(ValidationError):
        SourceLocalizationRequest(
            start_s=20.0,
            end_s=10.0,
            montage_id="montage-19",
            selected_reference="REF",
            channel_names=list(STANDARD_19_EEG_CHANNELS),
        )

    with pytest.raises(ValidationError):
        SourceLocalizationRequest(
            start_s=float("nan"),
            end_s=10.0,
            montage_id="montage-19",
            selected_reference="REF",
            channel_names=list(STANDARD_19_EEG_CHANNELS),
        )

    with pytest.raises(ValidationError):
        SourceLocalizationRequest(
            start_s=0.0,
            end_s=10.0,
            montage_id="",
            selected_reference="REF",
            channel_names=list(STANDARD_19_EEG_CHANNELS),
        )

    with pytest.raises(ValidationError):
        SourceLocalizationRequest(
            start_s=0.0,
            end_s=10.0,
            montage_id="montage-19",
            selected_reference="REF",
            channel_names=list(STANDARD_19_EEG_CHANNELS[:10]),
        )


def test_resolve_template_channels_maps_10_10_aliases_and_excludes_non_cortical():
    raw = ["Fp1-REF", "T7-REF", "T8-AVG", "P7", "P8", "M1-REF", "EOG1", "ECG1", "Cz-REF"]
    kept, canonical, excluded = resolve_template_channels(raw)
    assert kept == [0, 1, 2, 3, 4, 8]
    assert canonical == ["Fp1", "T3", "T4", "T5", "T6", "Cz"]
    assert excluded == ["M1-REF", "EOG1", "ECG1"]


def test_approved_local_research_assets_are_available_but_not_release_cleared():
    status = inspect_offline_source_model_assets()
    assert status["available"] is True
    assert status["scientific_validation_passed"] is True
    assert status["license_verified"] is False


def test_public_solver_does_not_expose_validation_gate_bypass():
    with pytest.raises(TypeError, match="_validation_only"):
        solve_template_sloreta(
            [[0.0] * len(STANDARD_19_EEG_CHANNELS)],
            250.0,
            STANDARD_19_EEG_CHANNELS,
            _validation_only=True,
        )
    with pytest.raises(TypeError, match="_validation_only"):
        build_template_forward_operator(
            STANDARD_19_EEG_CHANNELS,
            _validation_only=True,
        )


def test_public_solver_does_not_accept_caller_constructed_forward_bundle():
    with pytest.raises(TypeError, match="fwd_bundle"):
        solve_template_sloreta(
            [[0.0] * len(STANDARD_19_EEG_CHANNELS)],
            250.0,
            STANDARD_19_EEG_CHANNELS,
            fwd_bundle={"caller_supplied": True},
        )


def test_sensor_permutation_reuses_forward_basis_and_preserves_requested_order():
    from app.scientific.primitives.source_forward_inverse import (
        _build_template_forward_operator_unchecked,
        _default_asset_dir,
        _solve_template_sloreta_unchecked,
    )

    asset_dir = _default_asset_dir()
    if not (asset_dir / "fsaverage-bem-sol.fif").is_file():
        pytest.skip("offline source-localization assets are required")
    names = tuple(STANDARD_19_EEG_CHANNELS)
    permutation = np.random.default_rng(17).permutation(len(names))
    reordered = tuple(names[i] for i in permutation)
    data_v = np.random.default_rng(29).normal(0, 10e-6, size=(12, len(names)))
    covariance = np.diag(np.linspace(1e-12, 2e-12, len(names)))
    standard_bundle = _build_template_forward_operator_unchecked(names, asset_dir)
    permuted_bundle = _build_template_forward_operator_unchecked(reordered, asset_dir)
    assert standard_bundle is permuted_bundle
    standard = _solve_template_sloreta_unchecked(
        data_v, 250.0, names, fwd_bundle=standard_bundle, noise_cov=covariance,
    )
    permuted = _solve_template_sloreta_unchecked(
        data_v[:, permutation], 250.0, reordered, fwd_bundle=permuted_bundle,
        noise_cov=covariance[np.ix_(permutation, permutation)],
    )
    np.testing.assert_allclose(standard.scores, permuted.scores, rtol=0, atol=1e-10)
    assert permuted.canonical_channels == reordered
