"""Unit and boundary tests for unified execution-snapshot-v1."""

from __future__ import annotations

import json
import math

from app.scientific.contracts.execution_snapshot import (
    EXECUTION_SNAPSHOT_SCHEMA_VERSION,
    SnapshotParamItem,
    independent_fixed_scope,
    solver_rereferenced_scope,
    stft_scope,
)
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import (
    anonymize_recording_key,
    extract_signal_processing,
)
from app.services.analysis.spikenet2_snapshot import build_spikenet2_execution_snapshot
from app.services.analysis.sleep_staging_snapshot import build_sleep_staging_execution_snapshot


def test_signal_processing_reports_enabled_preprocessing_and_exact_steps() -> None:
    sp = extract_signal_processing(
        preprocessing={
            "bad_channels": {"policy": "interpolate", "channels": ["F7", "T3"]},
            "artifact_rejection": {"policy": "reject", "segment_count": 2},
            "artifact_removal": {
                "method": "ica_infomax",
                "applied": True,
                "excluded_components": [5, 2],
                "ica_fit_fingerprint": "abc123",
            },
        },
        filter_low_hz=1.0,
        filter_high_hz=40.0,
        notch_hz=50.0,
        filter_phase="zero_phase",
        artifact_rejected_duration_s=2.5,
    )
    assert sp.preprocessing_enabled is True
    assert sp.pipeline_mode == "scientific_preprocessing"
    assert sp.bad_channel_policy == "interpolate"
    assert sp.bad_channels == ("F7", "T3")
    assert sp.artifact_rejection_policy == "reject"
    assert sp.artifact_removal_method == "ica_infomax"
    assert sp.artifact_removal_applied is True
    assert sp.ica_excluded_components == (2, 5)
    assert sp.ica_confirmed is True
    joined = " | ".join(sp.applied_steps)
    assert "1–40 Hz" in joined
    assert "50 Hz 陷波" in joined
    assert "坏导插值 (F7, T3)" in joined
    assert "坏段剔除 2.5 s" in joined
    assert "IC02, IC05" in joined


def test_signal_processing_accepts_request_shaped_preprocessing_dict() -> None:
    sp = extract_signal_processing(
        preprocessing={
            "bad_channels": {"policy": "exclude", "channels": ["T4"]},
            "artifact_rejection": {"policy": "reject"},
            "artifact_removal": {
                "method": "ica_infomax",
                "ica_exclude_components": [4, 1],
                "ica_fit_fingerprint": "fp_req_1",
            },
        },
        filter_low_hz=1.0,
        filter_high_hz=40.0,
        notch_hz=50.0,
    )
    assert sp.preprocessing_enabled is True
    assert sp.artifact_removal_applied is True
    assert sp.ica_excluded_components == (1, 4)
    assert sp.ica_confirmed is True
    assert "IC01, IC04" in " | ".join(sp.applied_steps)


def test_signal_processing_reports_disabled_preprocessing() -> None:
    sp = extract_signal_processing(
        preprocessing=None,
        filter_low_hz=1.0,
        filter_high_hz=50.0,
        notch_hz=50.0,
        filter_phase="zero_phase",
    )
    assert sp.preprocessing_enabled is False
    assert sp.pipeline_mode == "raw_or_filter_only"
    assert "未开启离线科学预处理" in sp.applied_steps[0]


def test_snapshot_sanitizes_nan_and_omits_paths() -> None:
    snap = build_execution_snapshot(
        effective_evidence={
            "recording_id": "C:/private/patient_01/eeg.edf",
            "source_sha256": "a" * 64,
            "algorithm_id": "psd",
            "algorithm_version": "1.0.0",
            "requested_start_s": 10.0,
            "requested_end_s": 30.0,
            "effective_start_s": 10.0,
            "effective_end_s": 30.0,
            "effective_clean_duration_s": 18.0,
            "original_sfreq_hz": 1000.0,
            "effective_sfreq_hz": float("nan"),
            "effective_channels": ["Fp1-AVG", "Fp2-AVG"],
            "excluded_channels": ["M1", "M2"],
            "selected_reference": "AVG",
            "effective_reference": "AVG",
            "input_digest": "d" * 64,
        },
        algorithm_label="PSD 功率谱",
        signal_processing=extract_signal_processing(filter_low_hz=1.0, filter_high_hz=40.0, notch_hz=50.0),
        algorithm_params=[SnapshotParamItem("welch_window", "窗函数", "hann")],
    )
    assert snap["schema_version"] == EXECUTION_SNAPSHOT_SCHEMA_VERSION
    assert snap["data_input"]["effective_sfreq_hz"] is None
    assert snap["time_window"]["valid_coverage_ratio"] == 0.9
    assert snap["reproducibility"]["recording_key"] == "rec_" + "a" * 12
    serialized = json.dumps(snap, allow_nan=False)
    assert "C:/private" not in serialized
    assert math.isfinite(snap["time_window"]["valid_coverage_ratio"])


def test_dependency_scopes_for_stft_source_and_independent_pipelines() -> None:
    assert stft_scope().depends_on_artifact_removal is False
    assert stft_scope().depends_on_bad_channels is True
    assert solver_rereferenced_scope().depends_on_montage is True
    fixed = independent_fixed_scope("isolated")
    assert fixed.depends_on_montage is False
    assert fixed.depends_on_preprocessing is False
    assert fixed.depends_on_filter is False


def test_independent_pipeline_snapshot_builders() -> None:
    sn = build_spikenet2_execution_snapshot({
        "recording_id": "rec_1",
        "status": "completed",
        "valid_window_count": 10,
        "invalid_window_count": 2,
        "valid_coverage_s": 5.0,
        "excluded_reasons": {"amplitude_suppressed": 2},
        "model_version": "spikenet2-v1",
        "contract_version": "spikenet2-input-v1",
        "onnx_sha256": "b" * 64,
        "inference_key": "c" * 64,
    })
    assert sn["pipeline_kind"] == "independent_fixed_pipeline"
    assert sn["dependency_scope"]["depends_on_preprocessing"] is False
    assert sn["signal_processing"]["pipeline_mode"] == "fixed_model_preprocessing"
    assert sn["overall_status"] == "warning"

    sl = build_sleep_staging_execution_snapshot(
        recording_id="rec_2",
        source_sha256="f" * 64,
        algorithm_version="yasa-v1",
        sfreq_hz=250.0,
        epoch_count=100,
        epoch_duration_s=30.0,
        trailing_unscored_s=12.0,
        engine_name="YASA",
        engine_version="0.6.5",
        classifier_model_id="yasa_default",
        modality_mode="eeg_eog",
        eeg_channel="C4-M1",
        eog_channel="EOG1",
        emg_channel=None,
        effective_montage="ref",
        analysis_reference="REF",
        signal_view_sha256="e" * 64,
    )
    assert sl["pipeline_kind"] == "independent_fixed_pipeline"
    assert sl["dependency_scope"]["depends_on_montage"] is False
    assert sl["data_input"]["effective_sfreq_hz"] == 100.0
    assert anonymize_recording_key("rec_2", "f" * 64).startswith("rec_ffffff")


def test_dynamic_window_response_attaches_execution_snapshot_for_rbp_and_stft() -> None:
    from types import SimpleNamespace
    import json as _json
    from app.core.execution_snapshot_dynamic import build_dynamic_window_execution_snapshot

    for alg_id, expect_removal_dep in (("rbp", True), ("stft", False)):
        plan = SimpleNamespace(
            session_identity=SimpleNamespace(
                algorithm_id=alg_id,
                recording_id="rec_dyn_1",
                source_sha256="a" * 64,
                scientific_version="2.0.0",
                configuration_sha256="b" * 64,
            )
        )
        win = SimpleNamespace(
            start_s=10.0,
            end_s=20.0,
            start_sample=2500,
            end_sample=5000,
            quality="valid",
            state="ready",
            failure=None,
        )
        cfg = _json.dumps({
            "montage_id": "avg",
            "reference": "AVG",
            "channels": ["Fp1-AVG", "Fp2-AVG"],
            "filter": {"low_hz": 1.0, "high_hz": 40.0, "notch_hz": 50.0},
            "preprocessing": {
                "bad_channels": {"policy": "interpolate", "channels": ["F7"]},
                "artifact_rejection": {"policy": "reject"},
                "artifact_removal": {"method": "ica_infomax", "ica_exclude_components": [2]},
            },
        })
        res = {
            "quality": "valid",
            "evidence": {
                "sfreq_hz": 250.0,
                "welch_contract": {"welch_window": "hann", "welch_segment_s": 2.0, "welch_segment_overlap": 0.5},
                "frequencies_hz": [1.0, 40.0],
            },
            "provenance": {},
        }
        snap = build_dynamic_window_execution_snapshot(
            plan=plan, window=win, scientific_configuration_json=cfg, result=res
        )
        assert snap["schema_version"] == EXECUTION_SNAPSHOT_SCHEMA_VERSION
        assert snap["algorithm_id"] == alg_id
        assert snap["time_window"]["valid_coverage_ratio"] is None
        assert snap["dependency_scope"]["depends_on_artifact_removal"] is expect_removal_dep
        assert snap["data_input"]["effective_reference"] == "AVG"
        assert snap["data_input"]["effective_sfreq_hz"] == 250.0
        assert snap["signal_processing"]["preprocessing_enabled"] is True
        if alg_id == "stft":
            assert snap["signal_processing"]["artifact_removal_method"] == "none"
        else:
            assert snap["signal_processing"]["ica_excluded_components"] == [2]


def test_normalize_stringified_montage_snapshot_dict_in_reference() -> None:
    from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
    from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
    from app.scientific.contracts.execution_snapshot import standard_preprocessing_scope

    assert standard_preprocessing_scope().depends_on_filter is False
    raw_ref = repr({
        "mode": "acquisition_montage_snapshot",
        "analysis_montage": {
            "id": "system-ant-ref",
            "revision": "1",
            "source_mapping": {"Fp1": {"native_channel_index": 0}},
            "formulas": [{"name": "Fp1-REF", "negative_kind": "originalhardwarereference"}],
        },
    })
    snap = build_execution_snapshot(
        effective_evidence={
            "recording_id": "rec_1",
            "algorithm_id": "rbp",
            "algorithm_version": "official-rbp-v4",
            "requested_start_s": 0.0,
            "requested_end_s": 10.0,
            "effective_start_s": 0.0,
            "effective_end_s": 10.0,
            "effective_channels": ["Fp1-REF"],
            "selected_reference": raw_ref,
            "effective_reference": raw_ref,
        },
        algorithm_label="RBP 相对频段功率",
        signal_processing=extract_signal_processing(filter_low_hz=1.0, filter_high_hz=50.0, notch_hz=50.0),
    )
    assert snap["data_input"]["selected_reference"] == "原始硬件参考 (REF)"
    assert snap["data_input"]["effective_reference"] == "原始硬件参考 (REF)"
    assert snap["data_input"]["selected_montage_id"] == "system-ant-ref"
    ref_check = next(c for c in snap["quality_checks"] if c["code"] == "reference_ok")
    assert "{" not in ref_check["message"]
    assert "source_mapping" not in ref_check["message"]


def test_normalize_mean_and_channel_reference_formulas() -> None:
    from app.core.execution_snapshot_extractors import normalize_reference_label

    hash_id = "analysis-montage-" + "17af" * 16
    avg_ref = {
        "mode": "analysis_montage_snapshot",
        "analysis_montage": {
            "id": hash_id,
            "formulas": [{"name": "Fp1-AVG", "positive": "Fp1", "negative_kind": "mean", "negative_labels": ["Fp1", "Fp2"]}],
        },
    }
    label, mid = normalize_reference_label(avg_ref)
    assert label == "平均参考 (AVG)"
    assert mid == hash_id

    bare_label, bare_mid = normalize_reference_label(hash_id)
    assert bare_label == "自定义分析导联"
    assert bare_mid == hash_id

    cz_ref = {
        "id": "custom-cz",
        "formulas": [
            {"name": "Fp1-Cz", "negative_kind": "channel", "negative_labels": ["Cz"]},
            {"name": "Fp2-Cz", "negative_kind": "channel", "negative_labels": ["Cz"]},
        ],
    }
    assert normalize_reference_label(cz_ref) == ("单电极参考 (Cz)", "custom-cz")

    bipolar_ref = {
        "id": "custom-bp",
        "formulas": [
            {"name": "Fp1-F3", "negative_kind": "channel", "negative_labels": ["F3"]},
            {"name": "F3-C3", "negative_kind": "channel", "negative_labels": ["C3"]},
        ],
    }
    assert normalize_reference_label(bipolar_ref) == ("双极导联", "custom-bp")
