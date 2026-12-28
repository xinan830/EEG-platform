import pytest

from app.bootstrap import build_builtin_registry
from app.models.run import AnalysisRun, RunStatus, StructuredRunError
from app.services.analysis.results.analysis_provenance import build_analysis_provenance, serialize_analysis_run


def _run(*, dynamic: bool = False, failed: bool = False) -> AnalysisRun:
    evidence = {
        "sfreq_hz": 500.0,
        "analysis_reference": "original_recording_no_software_rereference",
        "algorithm_version": "offline-spectral-v3",
        "filter_contract": {"bandpass_hz": [1.0, 30.0], "preprocessing_phase": "zero_phase"},
        "welch_contract": {
            "welch_segment_s": 4.0,
            "welch_segment_overlap": 0.5,
            "welch_step_s": 2.0,
            "welch_window": "hann",
        },
        "frequencies_hz": [1.0, 1.25, 30.0],
        "band_power": {"delta": 1.0, "theta": 2.0, "alpha": 3.0, "beta": 4.0},
        "relative_band_power": {"delta": 0.1, "theta": 0.2, "alpha": 0.3, "beta": 0.4},
        "quality": {"clean_segments": 4, "total_segments": 4, "clean_ratio": 1.0, "gate_failed": False},
    }
    metric = {
        "channel": "F3",
        "actual_range": {"start_s": 0.0, "end_s": 10.0},
        "inputs": {"theta": {"feature": "theta_power", "value": 2.0, "unit": "uV^2", "channel": "F3"}},
        "output": {"id": "output", "label": "Theta/Beta 比值", "value": 0.5, "unit": "dimensionless"},
        "spectral_evidence": evidence,
    }
    if dynamic:
        metric = {
            "mode": "dynamic",
            "channel": "F3",
            "actual_range": {"start_s": 0.0, "end_s": 30.0},
            "output": {"id": "output", "label": "Theta/Beta 比值", "unit": "dimensionless"},
            "series": [{
                "time_s": 15.0,
                "window_start_s": 5.0,
                "window_end_s": 15.0,
                "output": {"value": 0.5, "unit": "dimensionless"},
                "quality": {"status": "clean"},
                "inputs": {"theta": {"feature": "theta_power", "value": 2.0, "unit": "uV^2", "channel": "F3"}},
                "source_quality": evidence["quality"],
                "spectral_evidence": evidence,
            }],
        }
    return AnalysisRun(
        run_id="run-1", recording_id="recording-1", analysis_type="definition_metric",
        status=RunStatus.FAILED if failed else RunStatus.COMPLETED,
        definition_id="definition-1", definition_version="1.0.0",
        scientific_version="definition-engine-v1", implementation_version="build-1",
        config={"channel": "F3", "mode": "dynamic" if dynamic else "static"},
        config_sha256="config-sha", cache_key="cache-key",
        requested_range={"start_s": 0.0, "end_s": 30.0 if dynamic else 10.0},
        actual_range=None if failed else {"start_s": 0.0, "end_s": 30.0 if dynamic else 10.0},
        channel_mapping={"channels": ["F3"]}, reference={"mode": "original"}, filters={}, window={}, quality_rules={},
        environment={"python": "3.13"}, result_summary=None if failed else {"metric": metric},
        error=StructuredRunError(code="QUALITY_GATE_FAILED", message="quality failed", stage="quality") if failed else None,
        created_at="2026-09-15T00:00:00Z", updated_at="2026-09-15T00:00:01Z",
    )


def test_static_metric_run_has_backend_authored_provenance():
    provenance = build_analysis_provenance(_run())

    assert provenance["contract_version"] == "analysis-provenance-v1"
    assert provenance["actual_range"] == {"start_s": 0.0, "end_s": 10.0}
    assert provenance["welch"] == {"segment_s": 4.0, "window": "hann", "overlap_fraction": 0.5, "step_s": 2.0}
    assert provenance["extensions"][0]["kind"] == "spectral_band_power"
    assert provenance["extensions"][1]["kind"] == "metric_inputs_output"
    assert serialize_analysis_run(_run())["analysis_provenance"] == provenance


def test_dynamic_metric_run_uses_latest_completed_point_evidence():
    provenance = build_analysis_provenance(_run(dynamic=True))

    assert provenance["mode"] == "dynamic"
    assert provenance["actual_range"] == {"start_s": 5.0, "end_s": 15.0}
    assert provenance["quality"] == {"clean_segments": 4, "total_segments": 4, "clean_ratio": 1.0, "gate_failed": False}
    assert provenance["extensions"][1]["data"]["output"]["value"] == 0.5


def test_failed_run_provenance_keeps_missing_evidence_null():
    provenance = build_analysis_provenance(_run(failed=True))

    assert provenance["status"] == "failed"
    assert provenance["quality"] is None
    assert provenance["welch"] is None
    assert provenance["extensions"] == []


def test_faa_provenance_keeps_paired_quality_evidence():
    run = _run()
    run.channel_mapping = {"channels": ["F3", "F4"]}
    run.analysis_type = "official_algorithm"
    run.config["algorithm_id"] = "faa"
    run.result_summary = {
        "result_contract_version": "official-algorithm-result-v1",
        "metric": {
            "channel": "F3/F4",
            "actual_range": {"start_s": 0.0, "end_s": 30.0},
            "output": {"id": "faa", "label": "额叶 Alpha 不对称性", "value": 0.2, "unit": "dimensionless"},
            "source_quality": {"clean_segments": 12, "total_segments": 14, "clean_ratio": 12 / 14},
            "official": {"faa_evidence": {"channels": ["F3", "F4"], "source_channels": {"left": "F3", "right": "F4"}, "clean_epochs": 12, "total_epochs": 14, "clean_ratio": 12 / 14, "band": [8.0, 13.0], "reason": "", "sfreq_hz": 500.0, "faa_contract": {"epoch_s": 2.0, "overlap_fraction": 0.5, "step_s": 1.0, "frequency_resolution_hz": 0.5, "alpha_band_hz": [8.0, 13.0]}}},
        },
    }

    provenance = build_analysis_provenance(run, algorithm_registry=build_builtin_registry())

    assert provenance["channel"] == "F3/F4"
    assert provenance["effective_evidence"]["effective_channels"] == ["F3", "F4"]
    assert provenance["sfreq_hz"] == 500.0
    assert provenance["method"] == {"kind": "faa_paired_epoch_fft", "label_zh": "成对 Epoch FFT 密度谱", "detail_zh": "2 s Hann，50% Epoch overlap（1 s 步进）"}
    assert provenance["preprocessing"] == {"kind": "per_epoch_demean", "label_zh": "每个成对 Epoch 独立去均值；未做软件带通"}
    assert provenance["frequency"] == {"label_zh": "Alpha 积分频段", "low_hz": 8.0, "high_hz": 13.0, "point_count": 11, "resolution_hz": 0.5}
    assert provenance["quality_label_zh"] == "成对 Epoch 质量门"
    assert provenance["definition_version"] == "1.0.0"
    assert provenance["extensions"][-1]["kind"] == "faa_paired_quality"

    with pytest.raises(ValueError, match="algorithm_registry is required"):
        build_analysis_provenance(run)


def test_structured_provenance_uses_ordered_sources_and_original_sample_clock():
    run = _run()
    order = ["Fz", "Pz", "O1", "O2"]
    run.config["channel"] = "Fz"
    run.result_summary = {
        "structured": {
            "channel_order": order,
            "official": {"sample_coordinate": {"sfreq_hz": 1000.}},
        }
    }
    p = build_analysis_provenance(run)
    assert p["sfreq_hz"] == 1000.
    assert p["effective_evidence"]["effective_channels"] == order
    assert p["effective_evidence"]["original_sfreq_hz"] == 1000.
    assert p["effective_evidence"]["effective_sfreq_hz"] == 1000.
    run.result_summary["structured"]["spectral_evidence"] = {"sfreq_hz": 250.}
    q = build_analysis_provenance(run)["effective_evidence"]
    assert q["original_sfreq_hz"] == 1000.
    assert q["effective_sfreq_hz"] == 250.
    assert q["input_digest"] != p["effective_evidence"]["input_digest"]
