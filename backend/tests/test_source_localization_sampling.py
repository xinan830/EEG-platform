"""Unit tests for exact absolute-time slicing, clean-run resampling, and zero-leakage gap isolation."""

from __future__ import annotations

import numpy as np
import pytest

from app.scientific.primitives import SourceLocalizationUnavailableError
from app.services.analysis.source_localization_sampling import (
    compute_resampling_ratio,
    resample_clean_runs_and_sample_slots,
    validate_and_slice_window,
)


@pytest.mark.parametrize("sfreq", [1000, 512, 500, 250])
@pytest.mark.parametrize("with_gap", [False, True])
def test_index_tracks_actual_grid_across_clean_runs(sfreq, with_gap):
    start = 2 * sfreq + 3 if with_gap else 0
    n = 20 * sfreq
    mask = np.ones(n, dtype=bool)
    if with_gap:
        mask[4 * sfreq:6 * sfreq + 3] = False
    up, down, _, resampled = compute_resampling_ratio(sfreq, 250.0, 40.0)
    window = resample_clean_runs_and_sample_slots(
        np.ones((n, 1)), mask, start_sample=start, end_sample=start + n,
        orig_sfreq=sfreq, actual_start_s=start / sfreq, actual_end_s=(start + n) / sfreq,
        max_time_points=12, up=up, down=down, resampling_applied=resampled,
        padded_valid_mask=mask, pad_start=start, total_samples=start + n,
    )
    assert len(window.slots) == 12
    if sfreq == 1000 and not with_gap:
        assert window.slots[1].actual_time_s == 1.668
        assert window.slots[1].sample_index == 1668
    for i, slot in enumerate(window.slots):
        if with_gap and i == 3:
            assert not slot.available and slot.actual_time_s is None
            assert slot.sample_index == start + 5 * sfreq
            continue
        assert slot.available
        origin = start + (6 * sfreq + 3 if with_gap and i > 3 else 0)
        output_idx = round((slot.time_s * sfreq - origin) * up / down)
        expected = origin + output_idx * down / up
        assert slot.actual_time_s == pytest.approx(expected / sfreq, abs=1e-10)
        assert slot.sample_index == round(expected)
        assert mask[slot.sample_index - start]


def test_unresampled_exact_index_eliminates_off_by_one():
    sfreq = 250.0
    n_samples = 1000  # 4.0 s -> 4 frames: 0.0, 1.0, 2.0, 3.0 -> indices 0, 250, 500, 750
    sub_data = np.arange(n_samples, dtype=np.float64)[:, None] * np.ones((1, 2))
    valid_mask = np.ones(n_samples, dtype=bool)

    s_idx, e_idx, a_start, a_end = validate_and_slice_window(n_samples, sfreq, 0.0, 4.0)
    assert (s_idx, e_idx, a_start, a_end) == (0, 1000, 0.0, 4.0)
    up, down, eff_sfreq, resampled = compute_resampling_ratio(sfreq, 250.0, 40.0)
    assert (up, down, eff_sfreq, resampled) == (1, 1, 250.0, False)

    window = resample_clean_runs_and_sample_slots(
        sub_data,
        valid_mask,
        start_sample=s_idx,
        end_sample=e_idx,
        orig_sfreq=sfreq,
        actual_start_s=a_start,
        actual_end_s=a_end,
        max_time_points=4,
        up=up,
        down=down,
        resampling_applied=resampled,
    )
    slots, vecs = window.slots, window.frame_vectors
    assert [s.sample_index for s in slots] == [0, 250, 500, 750]
    assert [s.actual_time_s for s in slots] == [0.0, 1.0, 2.0, 3.0]
    assert [float(v[0]) for v in vecs] == [0.0, 250.0, 500.0, 750.0]


def test_nonzero_start_and_gap_never_snaps_to_clean_neighbor():
    sfreq = 250.0
    total = 3500  # 14.0 s
    s_idx, e_idx, a_start, a_end = validate_and_slice_window(total, sfreq, 2.0, 14.0)
    assert (s_idx, e_idx) == (500, 3500)

    n = e_idx - s_idx
    sub_data = np.arange(s_idx, e_idx, dtype=np.float64)[:, None]
    valid_mask = np.ones(n, dtype=bool)
    # Gap at [2500, 3050) -> 10.0s .. 12.2s (12.0s = abs_idx 3000 is inside gap)
    valid_mask[2500 - s_idx : 3050 - s_idx] = False

    window = resample_clean_runs_and_sample_slots(
        sub_data,
        valid_mask,
        start_sample=s_idx,
        end_sample=e_idx,
        orig_sfreq=sfreq,
        actual_start_s=a_start,
        actual_end_s=a_end,
        max_time_points=6,
        up=1,
        down=1,
        resampling_applied=False,
    )
    slots, vecs = window.slots, window.frame_vectors
    # 6 frames over [2, 14) -> 2, 4, 6, 8, 10, 12 -> abs 500, 1000, 1500, 2000, 2500(gap), 3000(gap)
    assert [s.sample_index for s in slots] == [500, 1000, 1500, 2000, 2500, 3000]
    assert [s.available for s in slots] == [True, True, True, True, False, False]
    assert [float(v[0]) for v in vecs] == [500.0, 1000.0, 1500.0, 2000.0]


def test_resampling_500_and_300_to_250_short_run_and_passband_checks():
    with pytest.raises(ValueError, match="不足以覆盖声明通带上限"):
        compute_resampling_ratio(500.0, 64.0, 40.0)

    with pytest.raises(ValueError, match="超出录音总时长"):
        validate_and_slice_window(2500, 250.0, 0.0, 12.0)

    # 300 Hz -> 250 Hz (up=5, down=6, min_run_samples=12)
    up, down, eff_sfreq, resampled = compute_resampling_ratio(300.0, 250.0, 40.0)
    assert (up, down, eff_sfreq, resampled) == (5, 6, 250.0, True)

    sub_data = np.ones((600, 2), dtype=np.float64)
    valid_mask = np.zeros(600, dtype=bool)
    valid_mask[0:300] = True
    # Isolated 6-sample clean island around abs_idx=450 (< min_run_samples=12)
    valid_mask[448:454] = True

    window = resample_clean_runs_and_sample_slots(
        sub_data,
        valid_mask,
        start_sample=0,
        end_sample=600,
        orig_sfreq=300.0,
        actual_start_s=0.0,
        actual_end_s=2.0,
        max_time_points=4,
        up=up,
        down=down,
        resampling_applied=True,
    )
    slots = window.slots
    # 0.0, 0.5 (in clean run), 1.0 (gap), 1.5 (abs_idx=450 in too-short clean island)
    assert [s.available for s in slots] == [True, True, False, False]
    assert slots[2].reason == "REJECTED_OR_NON_FINITE_GAP"
    assert slots[3].reason == "CLEAN_RUN_TOO_SHORT_FOR_RESAMPLING"


def test_single_frame_and_short_window_no_duplicate_indices():
    sfreq = 250.0
    sub_data = np.arange(3, dtype=np.float64)[:, None]
    valid_mask = np.ones(3, dtype=bool)
    window = resample_clean_runs_and_sample_slots(
        sub_data,
        valid_mask,
        start_sample=0,
        end_sample=3,
        orig_sfreq=sfreq,
        actual_start_s=0.0,
        actual_end_s=3.0 / sfreq,
        max_time_points=12,
        up=1,
        down=1,
        resampling_applied=False,
    )
    slots, vecs = window.slots, window.frame_vectors
    assert len(slots) <= 3
    assert len({s.sample_index for s in slots}) == len(slots)
    assert len(vecs) == len(slots)

    assert validate_and_slice_window(10, 250.0, 0.0, 0.0001) == (0, 1, 0.0, 0.0001)
    with pytest.raises(SourceLocalizationUnavailableError):
        validate_and_slice_window(10, 250.0, 0.0001, 0.0002)


def test_half_open_window_and_unique_downsampled_frames():
    assert validate_and_slice_window(1000, 250.0, 0.0, 1.001) == (0, 251, 0.0, 1.001)
    window = resample_clean_runs_and_sample_slots(
        np.arange(20.0)[:, None], np.ones(20, dtype=bool),
        start_sample=0, end_sample=20, orig_sfreq=1000.0,
        actual_start_s=0.0, actual_end_s=0.02,
        max_time_points=12, up=1, down=4, resampling_applied=True,
    )
    slots, vectors = window.slots, window.frame_vectors
    assert [slot.actual_time_s for slot in slots] == [0.0, 0.004, 0.008, 0.012, 0.016]
    assert len(vectors) == 5


def test_fractional_time_inside_gap_cannot_snap_across_its_end():
    window = resample_clean_runs_and_sample_slots(
        np.arange(6.0)[:, None], np.array([True, True, False, True, True, True]),
        start_sample=0, end_sample=6, orig_sfreq=1000.0,
        actual_start_s=0.0, actual_end_s=0.0055,
        max_time_points=2, up=1, down=1, resampling_applied=False,
    )
    slots = window.slots
    assert slots[1].time_s == 0.00275
    assert not slots[1].available


def test_full_window_mean_weights_short_final_batches_and_excludes_gaps():
    from types import SimpleNamespace
    from app.services.analysis.source_localization_solver_execution import solve_source_window

    samples = np.arange(800, dtype=np.float64)[:, None]
    samples[520:620] = np.nan
    window = resample_clean_runs_and_sample_slots(
        samples, np.isfinite(samples[:, 0]), start_sample=0, end_sample=800,
        orig_sfreq=1000.0, actual_start_s=0, actual_end_s=0.8,
        max_time_points=8, up=1, down=4, resampling_applied=True,
    )
    assert [len(run) for run in window.clean_runs] == [130, 45]
    assert not window.slots[6].available
    from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
    gate = ScientificComputeCoordinator()
    batches = []

    def solve(chunk, *_args, **_kwargs):
        assert gate.snapshot()["active"] == 1
        assert gate.snapshot()["metrics"]["completed"]["batch"] == len(batches)
        batches.append(len(chunk))
        return SimpleNamespace(scores=chunk.T ** 2)

    frames, summary = solve_source_window(
        solve, window, 250.0, ["Fp1"], asset_dir=None, snr=3, check_cancelled=lambda: None,
        chunk_lease=lambda: gate.acquire("batch"),
    )
    assert gate.snapshot()["active"] == 0
    expected = np.r_[0:520:4, 620:800:4]
    np.testing.assert_allclose(summary.mean_scores, [np.mean(expected ** 2)])
    np.testing.assert_allclose(summary.rms_scores, [np.sqrt(np.mean((expected ** 2) ** 2))])
    assert summary.sample_count == len(expected)
    np.testing.assert_allclose(frames.scores[0], np.array([0, 100, 200, 300, 400, 500, 700]) ** 2, atol=1e-10)
    assert batches == [128, 2, 45, 7]
