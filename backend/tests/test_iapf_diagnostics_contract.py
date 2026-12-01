from __future__ import annotations

import numpy as np
import pytest
from pydantic import ValidationError

from app.algorithms.iapf.diagnostics import (
    IapfAlgorithmResult,
    IapfFitArtifact,
    IapfFitMetadata,
)
from app.services.analysis.runs.run_result_serialization import _serialize_algorithm_result


def _artifact() -> IapfFitArtifact:
    return IapfFitArtifact(
        metadata=IapfFitMetadata(
            channel="O1-REF", requested_range={"start_s": 10.0, "end_s": 30.0},
            actual_range={"start_s": 10.0, "end_s": 30.0}, model_identity="specparam-fixed-gaussian-v1",
            fit_status="available", observed_available=True, model_r2=0.95,
            model_mae_log10=0.03, adopted_value_hz=10.2, adopted_source="peak",
        ),
        axes={"observed_frequency_hz": np.array([1.0, 2.0]), "fit_frequency_hz": np.array([3.0, 4.0])},
        axis_units={"observed_frequency_hz": "Hz", "fit_frequency_hz": "Hz"},
        arrays={
            "psd_v2_per_hz": np.array([1e-12, 2e-12]),
            "observed_log10_psd": np.array([-12.0, -11.7]),
            "aperiodic_fit_log10": np.array([-11.0, -11.2]),
            "model_fit_log10": np.array([-11.0, -11.1]),
            "flattened_log10_psd": np.array([0.0, 0.1]),
        },
        array_units={
            "psd_v2_per_hz": "V^2/Hz", "observed_log10_psd": "log10(V^2/Hz)",
            "aperiodic_fit_log10": "log10(V^2/Hz)", "model_fit_log10": "log10(V^2/Hz)",
            "flattened_log10_psd": "log10(P/background)",
        },
    )


def test_iapf_diagnostic_contract_keeps_units_axes_and_finite_json_metadata() -> None:
    artifact = _artifact()

    metadata = artifact.metadata.model_dump(mode="json")
    assert metadata["schema_id"] == "iapf-fit-v1"
    assert metadata["observed_range_hz"] == [1.0, 30.0]
    assert metadata["fit_range_hz"] == [3.0, 30.0]
    assert artifact.array_units["flattened_log10_psd"] == "log10(P/background)"
    assert all(np.isfinite(values).all() for values in artifact.arrays.values())


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_iapf_diagnostic_metadata_rejects_nonfinite_json_numbers(value: float) -> None:
    with pytest.raises(ValidationError, match="NaN or infinity"):
        IapfFitMetadata(
            channel="O1", requested_range={"start_s": 0.0, "end_s": 20.0},
            model_identity="specparam", fit_status="failed", observed_available=False,
            model_r2=value,
        )


def test_iapf_diagnostic_rejects_misaligned_curves_and_keeps_legacy_scalar_projection() -> None:
    artifact = _artifact()
    with pytest.raises(ValidationError, match="match its frequency axis"):
        IapfFitArtifact(
            metadata=artifact.metadata, axes=artifact.axes, axis_units=artifact.axis_units,
            arrays={**artifact.arrays, "flattened_log10_psd": np.array([0.0])},
            array_units=artifact.array_units,
        )

    result = IapfAlgorithmResult(
        value=10.2, unit="Hz", channel="O1-REF",
        requested_range={"start_s": 10.0, "end_s": 30.0},
        actual_range={"start_s": 10.0, "end_s": 30.0}, quality="clean",
        evidence={"extensions": {"iapf_evidence": {"source": "peak", "peak_hz": 10.2}}},
        fit_diagnostics=artifact,
    )
    summary = _serialize_algorithm_result(result, "iapf", "个体阿尔法峰值")

    assert summary["output"]["value"] == 10.2
    assert summary["output"]["unit"] == "Hz"
    assert summary["official"]["iapf_evidence"]["source"] == "peak"
    assert "fit_diagnostics" not in summary
