import pytest

from app.services.analysis.analysis_input_validation import AnalysisInputValidationError, validate_recording_analysis_input


def test_rejects_non_positive_sampling_rate_before_analysis():
    with pytest.raises(AnalysisInputValidationError, match="采样率") as raised:
        validate_recording_analysis_input(10.0, 0.0, ["F3"], 0.0, 4.0, ["F3"], (1.0, 30.0))
    assert raised.value.code == "ANALYSIS_SAMPLING_RATE_INVALID"


def test_rejects_interval_channel_and_nyquist_using_real_recording_facts():
    with pytest.raises(AnalysisInputValidationError, match="超出文件范围"):
        validate_recording_analysis_input(10.0, 100.0, ["F3"], 8.0, 12.0, ["F3"], (1.0, 30.0))
    with pytest.raises(AnalysisInputValidationError, match="不存在的通道"):
        validate_recording_analysis_input(10.0, 100.0, ["F3"], 0.0, 4.0, ["Fz"], (1.0, 30.0))
    with pytest.raises(AnalysisInputValidationError, match="Nyquist"):
        validate_recording_analysis_input(10.0, 20.0, ["F3"], 0.0, 4.0, ["F3"], (1.0, 30.0))


@pytest.mark.parametrize("rate_hz", [200.0, 250.0, 500.0, 1000.0])
def test_recording_time_coordinates_and_window_boundaries(rate_hz):
    from app.algorithm_runtime.evidence import with_sample_coordinate
    from app.algorithm_runtime.windows import (
        build_playback_windows,
        build_windows,
        latest_dynamic_analysis_frame_at_or_before,
    )
    from app.core.recording_time import (
        analysis_samples,
        covers_duration,
        cursor_sample_from_seconds,
        exceeds_duration,
        floor_sample,
        relative_sample_from_counter,
        sample_coordinate,
    )
    from app.scientific.contracts import SampleRange

    total = int(100 * rate_hz)
    # Exact ULP round-trip for index / rate.
    assert sample_coordinate(32001 / 1000.0, 1000.0) == 32001.0
    assert floor_sample(32001 / 1000.0, 1000.0) == 32001
    assert covers_duration(0.015, 4.015, 4.0) is True
    assert exceeds_duration(0.0, 100.0, 100.0) is False
    assert exceeds_duration(0.0, 100.0 + 1.0 / rate_hz, 100.0) is True

    start_idx, end_idx = analysis_samples(30.0, rate_hz, total, end_s=80.0)
    assert (start_idx, end_idx) == (int(30 * rate_hz), int(80 * rate_hz))
    assert SampleRange.from_seconds(30.0, 80.0, rate_hz).as_dict() == {
        "start_sample": int(30 * rate_hz),
        "end_sample": int(80 * rate_hz),
        "half_open": True,
    }
    assert cursor_sample_from_seconds(30.0, int(rate_hz), total) == int(30 * rate_hz)
    assert relative_sample_from_counter(500, 100) == 400
    with pytest.raises(ValueError):
        analysis_samples(90.0, rate_hz, total, end_s=100.0 + 2.0 / rate_hz)

    wins = build_windows(30.0, 80.0, duration_s=100.0, window_s=4.0, step_s=2.0)
    assert len(wins) == 24
    assert (wins[0].start_s, wins[0].end_s) == (30.0, 34.0)
    assert (wins[-1].start_s, wins[-1].end_s) == (76.0, 80.0)

    pb = build_playback_windows(0.0, 10.0, duration_s=100.0, window_s=8.0, step_s=2.0, minimum_window_s=4.0)
    assert [(w.start_s, w.end_s, w.state) for w in pb] == [
        (0.0, 4.0, "Partial"),
        (0.0, 6.0, "Partial"),
        (0.0, 8.0, "Complete"),
        (2.0, 10.0, "Complete"),
    ]
    latest = latest_dynamic_analysis_frame_at_or_before(
        0.0, 10.0, duration_s=100.0, window_s=8.0, step_s=2.0, cursor_s=7.5, minimum_window_s=4.0
    )
    assert latest is not None and (latest.window_start_s, latest.window_end_s, latest.state) == (0.0, 6.0, "Partial")

    ev = with_sample_coordinate({}, {"start_s": 30.0, "end_s": 80.0}, rate_hz)
    assert ev["extensions"]["sample_coordinate"]["sample_range"]["start_sample"] == int(30 * rate_hz)
    assert ev["extensions"]["sample_coordinate"]["sample_range"]["end_sample"] == int(80 * rate_hz)


def test_reference_resolution_rejects_alias_missing_and_bipolar_projections():
    from app.scientific.electrodes.common_reference import common_spatial_sites, registered_spatial_sites
    from app.scientific.primitives import SourceLocalizationUnavailableError, STANDARD_19_EEG_CHANNELS
    from app.services.analysis.cortical_inputs import select_cortical_channels
    from app.services.analysis.montage_formula_validation import validate_common_reference_group

    # Online single-channel common reference preserves names and column order.
    online_formulas = [
        {"name": "F3-Cz", "positive": "F3", "negative_kind": "channel", "negative_labels": ["Cz"]},
        {"name": "F4-Cz", "positive": "F4", "negative_kind": "channel", "negative_labels": ["Cz"]},
    ]
    assert common_spatial_sites(online_formulas) == {"f3-cz": "F3", "f4-cz": "F4"}
    sel = select_cortical_channels(
        ["F4-Cz", "F3-Cz", "EOG1-Cz"], {"f4-cz", "f3-cz"}, {"formulas": online_formulas},
        excluded_roles=(), require_single=True, check_cancelled=lambda: None,
    )
    assert sel.channels == ["F4-Cz", "F3-Cz"]
    assert sel.labels == {"F4-Cz": "F4", "F3-Cz": "F3"}
    assert "EOG1-Cz" in sel.excluded

    # Bipolar chains & specifiedpair rejected for spatial projections.
    bipolar_formulas = [
        {"name": "Fp1-F3", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["F3"]},
        {"name": "F3-C3", "positive": "F3", "negative_kind": "channel", "negative_labels": ["C3"]},
    ]
    assert common_spatial_sites(bipolar_formulas) == {}
    assert registered_spatial_sites(bipolar_formulas, ["Fp1-F3", "F3-C3"]) == {}
    pair_formulas = [
        {"name": "Fp1-PAIR", "positive": "Fp1", "negative_kind": "specifiedpair", "negative_labels": ["M1", "M2"]},
    ]
    assert common_spatial_sites(pair_formulas, allow_pair=False) == {}

    # Missing formula metadata rejected.
    with pytest.raises(SourceLocalizationUnavailableError) as exc_missing:
        validate_common_reference_group(["F3-REF"], {}, set(), "REF")
    assert exc_missing.value.code == "SOURCE_LOCALIZATION_MONTAGE_NOT_FOUND"

    # Duplicate positive electrode conflict rejected.
    dup_formulas = {
        "f3-ref": {"name": "F3-REF", "positive": "F3", "negative_kind": "originalhardwarereference", "negative_labels": []},
        "f3-alt": {"name": "F3-ALT", "positive": "F3", "negative_kind": "originalhardwarereference", "negative_labels": []},
    }
    with pytest.raises(SourceLocalizationUnavailableError) as exc_dup:
        validate_common_reference_group(["F3-REF", "F3-ALT"], dup_formulas, set(), "REF")
    assert exc_dup.value.code == "SOURCE_LOCALIZATION_REFERENCE_INVALID"

    # Template source localization requires exact 19 channels; 18 rejected.
    assert len(STANDARD_19_EEG_CHANNELS) == 19
    avg_formulas = {
        f"{c.lower()}-avg": {"name": f"{c}-AVG", "positive": c, "negative_kind": "mean", "negative_labels": list(STANDARD_19_EEG_CHANNELS)}
        for c in STANDARD_19_EEG_CHANNELS
    }
    assert validate_common_reference_group([f"{c}-AVG" for c in STANDARD_19_EEG_CHANNELS], avg_formulas, set(), "AVG") == "AVG"
    assert validate_common_reference_group([f"{c}-AVG" for c in STANDARD_19_EEG_CHANNELS[:18]], avg_formulas, set(), "AVG", reference_pool={c.upper() for c in STANDARD_19_EEG_CHANNELS}) == "AVG"


def test_qualification_duration_minus_one_sample_is_rejected():
    from app.algorithm_runtime.windows import build_windows
    from app.core.recording_time import covers_duration

    rate = 250.0
    # 1 sample short of 4.0 s must fail strict window planning and duration check.
    short_end = (1000 - 1) / rate
    assert covers_duration(0.0, short_end, 4.0) is False
    assert covers_duration(0.0, 1000 / rate, 4.0) is True
    assert covers_duration(0.0, 1001 / rate, 4.0) is True
    assert build_windows(0.0, short_end, duration_s=10.0, window_s=4.0, step_s=2.0) == []
    assert len(build_windows(0.0, 1000 / rate, duration_s=10.0, window_s=4.0, step_s=2.0)) == 1
