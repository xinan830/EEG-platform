"""Comprehensive Phase 3 tests for SpikeNet2 backend scan, events, storage, HTTP API, and cache."""

from __future__ import annotations

from contextlib import nullcontext
import sqlite3
from threading import Event
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.api.domain_errors import spikenet2_domain_error_handler
from app.api.spikenet2_ied import router as spikenet2_ied_router
from app.persistence.migrations import MIGRATIONS, CURRENT_SCHEMA_VERSION, get_schema_version, migrate_database
from app.persistence.repositories.spikenet2_ied import SpikeNet2IedRepository
from app.scientific.contracts.spikenet2_ied import SPIKENET2_MONO_19_CHANNELS
from app.scientific.primitives.spikenet2_events import (
    SpikeNet2ScoredWindow,
    compute_valid_coverage_seconds,
    generate_spikenet2_candidates,
)
from app.scientific.primitives.spikenet2_input import plan_spikenet2_grid_windows, resolve_spikenet2_19_channels
from app.scientific.primitives.spikenet2_resampling import (
    extract_aligned_128hz_windows_from_clean_run,
    resolve_spikenet2_resample_ratio,
)
from app.services.analysis.spikenet2_ied_service import SpikeNet2DomainError, SpikeNet2IedService
from app.services.analysis.spikenet2_scan_runner import execute_spikenet2_scan
from app.services.analysis.spikenet2_score_cache import SpikeNet2ScoreCache
from app.services.recordings.sample_access_contract import SampleBlock


class _FakeSession:
    def __init__(self, data_ch_t: np.ndarray, sfreq: float, channel_names: tuple[str, ...], unavailable=()):
        self._data = data_ch_t
        self.sfreq = sfreq
        self.sample_count = int(data_ch_t.shape[1])
        self.channel_names = channel_names
        self._unavailable = unavailable

    def read_samples(self, start: int, stop: int, channels: tuple[str, ...]) -> SampleBlock:
        indices = [self.channel_names.index(name) for name in channels]
        return SampleBlock(None, start, stop, self.sfreq, channels, ("V",) * len(channels),
                           self._data[indices, start:stop].T, self._unavailable)


class _FakeRecordings:
    def __init__(self, rec_map: dict[str, tuple[SimpleNamespace, np.ndarray, tuple]]):
        self._map = rec_map

    def require_recording(self, recording_id: str):
        if recording_id not in self._map:
            raise KeyError(recording_id)
        return self._map[recording_id][0]

    def open_access_session(self, recording, **kwargs):
        _, data, unavail = self._map[recording.id]
        return nullcontext(_FakeSession(data, float(recording.sfreq), tuple(recording.channels), unavail))


class _DeterministicEngine:
    """Deterministic scoring engine based on RMS of normalized channel 0."""

    def __init__(self, bias: float = 0.0) -> None:
        self.calls = 0
        self._bias = bias

    def predict_batch(self, windows_f32: np.ndarray) -> np.ndarray:
        self.calls += 1
        vals = np.mean(np.abs(windows_f32[:, 0, :]), axis=-1)
        scores = np.clip(0.15 + 0.55 * vals + self._bias, 0.0, 1.0)
        return scores.astype(np.float64)


def _make_19ch_volts(sfreq: float, duration_s: float, *, spike_windows_s: tuple[float, ...] = ()) -> np.ndarray:
    n = int(round(sfreq * duration_s))
    t = np.arange(n, dtype=np.float64) / sfreq
    phases = np.linspace(0.0, 2.0 * np.pi, 19, endpoint=False)[:, None]
    uv = 45.0 * np.sin(2.0 * np.pi * 8.0 * t[None, :] + phases)
    for sw in spike_windows_s:
        mask = (t >= sw) & (t < sw + 0.5)
        uv[0, mask] += 220.0 * np.sin(2.0 * np.pi * 16.0 * t[mask])
    return uv / 1e6


def _wait_terminal(client: TestClient, rec_id: str, run_id: str, timeout_s: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/recordings/{rec_id}/ied/runs/{run_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in {"completed", "failed", "cancelled"}:
            return body
        time.sleep(0.02)
    raise AssertionError(f"Run {run_id} did not finish within {timeout_s}s")


def test_migration_029_to_030_is_additive_and_preserves_legacy_rows(tmp_path):
    db = tmp_path / "legacy.sqlite3"
    migrate_database(db, [m for m in MIGRATIONS if m.version <= 29])
    assert get_schema_version(db) == 29
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO event_markers (id, recording_id, time_s, label, duration_s, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("ev1", "rec1", 12.5, "manual", 0.0, "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    assert migrate_database(db) == CURRENT_SCHEMA_VERSION >= 30
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT id, label FROM event_markers WHERE id='ev1'").fetchone()
        assert row == ("ev1", "manual")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"spikenet2_runs", "spikenet2_candidate_versions", "spikenet2_candidates", "spikenet2_review_revisions"} <= tables


@pytest.mark.parametrize("sfreq", [128.0, 200.0, 250.0, 300.0, 500.0, 1000.0])
def test_aligned_resampling_full_vs_chunked_parity(sfreq):
    up, down = resolve_spikenet2_resample_ratio(sfreq)
    assert up >= 1 and down >= 1
    data_v = _make_19ch_volts(sfreq, 10.0, spike_windows_s=(4.0,))
    mapping, issues = resolve_spikenet2_19_channels(SPIKENET2_MONO_19_CHANNELS)
    assert mapping is not None and not issues
    windows = plan_spikenet2_grid_windows(0.0, 10.0, sfreq_hz=sfreq, total_samples=data_v.shape[1], step_samples=32)
    assert len(windows) > 10

    sess = _FakeSession(data_v, sfreq, SPIKENET2_MONO_19_CHANNELS)
    full_res = execute_spikenet2_scan(
        access_session=sess, mapping=mapping, windows=windows, sfreq_hz=sfreq,
        total_samples=data_v.shape[1], quality_rejection_intervals=(),
        engine=_DeterministicEngine(), chunk_duration_s=60.0, batch_size=64,
        cancel_event=Event(), is_epoch_valid=lambda: True, on_progress=lambda _: None,
    )
    chunk_res = execute_spikenet2_scan(
        access_session=sess, mapping=mapping, windows=windows, sfreq_hz=sfreq,
        total_samples=data_v.shape[1], quality_rejection_intervals=(),
        engine=_DeterministicEngine(), chunk_duration_s=2.0, batch_size=16,
        cancel_event=Event(), is_epoch_valid=lambda: True, on_progress=lambda _: None,
    )
    assert full_res is not None and chunk_res is not None
    full_w, _, _ = full_res
    assert any(w.score is not None for w in full_w)
    chunk_w, _, _ = chunk_res
    assert [w.window_index for w in full_w] == [w.window_index for w in chunk_w]
    for a, b in zip(full_w, chunk_w):
        assert a.raw_start_sample == b.raw_start_sample and a.raw_end_sample == b.raw_end_sample
        assert a.is_valid == b.is_valid
        if a.is_valid:
            assert a.score is not None and b.score is not None
            assert abs(a.score - b.score) <= 1e-5


def test_resampling_rejects_low_sfreq():
    for bad in (64.0, 100.0, 0.0, -128.0):
        with pytest.raises(ValueError, match="SPIKENET2_SFREQ_"):
            resolve_spikenet2_resample_ratio(bad)


def test_candidate_generation_merges_ties_and_blocks_across_gaps():
    assert compute_valid_coverage_seconds([(0.0, 1.0), (0.25, 1.25), (3.0, 4.0)]) == pytest.approx(2.25)

    # Zero valid windows => density MUST be None (never 0.0).
    empty_cands, cov_s, cov_m, dens = generate_spikenet2_candidates(
        [SpikeNet2ScoredWindow(0, 0.0, 1.0, 0, 128, None, False, "gap_or_unavailable")],
        generation_threshold=0.5, merge_gap_s=0.5,
    )
    assert empty_cands == () and cov_s == 0.0 and cov_m is None and dens is None

    # Valid windows with zero hits => density is 0.0.
    zero_cands, cov_s, cov_m, dens = generate_spikenet2_candidates(
        [SpikeNet2ScoredWindow(0, 0.0, 1.0, 0, 128, 0.2, True),
         SpikeNet2ScoredWindow(1, 0.25, 1.25, 32, 160, 0.3, True)],
        generation_threshold=0.5, merge_gap_s=0.5,
    )
    assert zero_cands == () and cov_s == pytest.approx(1.25) and dens == 0.0

    # Overlapping + equal-score tie-break to earliest + strict no-merge across invalid window 3.
    wins = [
        SpikeNet2ScoredWindow(0, 0.0, 1.0, 0, 128, 0.9, True),
        SpikeNet2ScoredWindow(1, 0.25, 1.25, 32, 160, 0.9, True),  # tie -> keep idx 0
        SpikeNet2ScoredWindow(2, 0.5, 1.5, 64, 192, 0.8, True),
        SpikeNet2ScoredWindow(3, 0.75, 1.75, 96, 224, None, False, "gap_or_unavailable"),
        SpikeNet2ScoredWindow(4, 1.0, 2.0, 128, 256, 0.85, True),
    ]
    cands, _, _, _ = generate_spikenet2_candidates(wins, generation_threshold=0.5, merge_gap_s=1.0)
    assert len(cands) == 2
    assert cands[0].representative_window_index == 0 and cands[0].representative_time_s == pytest.approx(0.5)
    assert cands[1].representative_window_index == 4 and cands[1].window_count == 1


def test_split_peaks_preserves_separated_peaks_and_plateau():
    wins = [SpikeNet2ScoredWindow(i, i/4, i/4+1, i*32, i*32+128, v, True)
            for i, v in enumerate([.9, .9, .6, .8, .1, .1, .85])]
    events, coverage, *_ = generate_spikenet2_candidates(
        wins, generation_threshold=.5, merge_gap_s=.5, split_peaks=True)
    assert [e.representative_window_index for e in events] == [0, 3, 6]
    assert sum(e.window_count for e in events) == 5 and coverage == 2.5


def test_http_api_lifecycle_review_versioning_export_and_cache(tmp_path):
    db = tmp_path / "app.sqlite3"
    migrate_database(db)
    data_v = _make_19ch_volts(250.0, 8.0, spike_windows_s=(2.0, 5.0))
    rec = SimpleNamespace(
        id="rec_a", sfreq=250.0, duration_s=8.0,
        channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="b" * 64, import_version="v1",
    )
    recs = _FakeRecordings({"rec_a": (rec, data_v, ())})
    from app.services.workspace.events import EventMarkerService
    markers = EventMarkerService(db)
    engine = _DeterministicEngine()
    svc = SpikeNet2IedService(
        recs, db, tmp_path, event_marker_service=markers,
        model_dir=tmp_path / "no-model", engine_factory=lambda: engine, chunk_duration_s=4.0,
    )
    app = FastAPI()
    app.state.spikenet2_ied_service = svc
    app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
    app.include_router(spikenet2_ied_router)

    try:
        client = TestClient(app)
        # Reject unknown override parameters (422)
        bad = client.post("/api/recordings/rec_a/ied/runs", json={"start_s": 0.0, "end_s": 5.0, "high_cut_hz": 40})
        assert bad.status_code == 422

        # Start run & wait for completion
        r1 = client.post("/api/recordings/rec_a/ied/runs", json={"start_s": 0.0, "end_s": 8.0})
        assert r1.status_code == 202
        run_id = r1.json()["run_id"]
        assert r1.json()["execution_snapshot"]["time_window"]["valid_coverage_ratio"] is None
        done = _wait_terminal(client, "rec_a", run_id)
        assert done["status"] == "completed" and done["valid_window_count"] > 0

        # Reusable inference key hit (no second inference call)
        calls_after_r1 = engine.calls
        r2 = client.post("/api/recordings/rec_a/ied/runs", json={"start_s": 0.0, "end_s": 8.0})
        assert r2.json()["run_id"] == run_id and engine.calls == calls_after_r1
        for row in (done, r2.json()):
            snapshot = row["execution_snapshot"]
            assert snapshot["data_input"]["original_sfreq_hz"] == 250
            assert snapshot["reproducibility"]["source_sha256"] == rec.source_sha256
            assert snapshot["reproducibility"]["generated_at"] == row["created_at"]

        # Cross-recording ownership rejected (404)
        assert client.get(f"/api/recordings/other/ied/runs/{run_id}").status_code == 404

        # Rebuild candidate version without re-inference
        ver_resp = client.post(
            f"/api/recordings/rec_a/ied/runs/{run_id}/candidates",
            json={"generation_threshold": 0.2, "merge_gap_s": 0.25},
        )
        assert ver_resp.status_code == 200 and engine.calls == calls_after_r1
        ver_id = ver_resp.json()["version_id"]

        page = client.get(f"/api/recordings/rec_a/ied/runs/{run_id}/candidates?version_id={ver_id}").json()
        assert page["total_candidates"] >= 1
        evt_id = page["items"][0]["event_id"]
        sleep = client.post(
            f"/api/recordings/rec_a/ied/runs/{run_id}/versions/{ver_id}/sleep",
            json={"recording_id": "rec_a", "staging_digest": "a" * 64,
                  "epochs": [{"start_s": 0, "end_s": 8, "stage": "N2"}]},
        )
        assert sleep.status_code == 200 and engine.calls == calls_after_r1
        n2 = next(row for row in sleep.json() if row["stage"] == "N2")
        assert n2["candidates"] == page["total_candidates"] and 0 < n2["coverage_s"] <= 8

        # Display filter does not alter total_candidates
        filt = client.get(
            f"/api/recordings/rec_a/ied/runs/{run_id}/candidates?version_id={ver_id}&display_min_score=0.999"
        ).json()
        assert filt["total_candidates"] == page["total_candidates"]
        assert filt["filtered_count"] <= filt["total_candidates"]

        # Review patch + optimistic lock conflict (409)
        rev = client.patch(
            f"/api/recordings/rec_a/ied/candidates/{evt_id}/review",
            json={"expected_revision": 0, "status": "confirmed", "note": "private note"},
        )
        assert rev.status_code == 200 and rev.json()["revision"] == 1
        conflict = client.patch(
            f"/api/recordings/rec_a/ied/candidates/{evt_id}/review",
            json={"expected_revision": 0, "status": "excluded"},
        )
        assert conflict.status_code == 409

        # Explicit marker write deduplicates
        m1 = client.post(f"/api/recordings/rec_a/ied/candidates/{evt_id}/marker").json()
        m2 = client.post(f"/api/recordings/rec_a/ied/candidates/{evt_id}/marker").json()
        assert m1["deduplicated"] is False and m2["deduplicated"] is True and m1["marker_id"] == m2["marker_id"]

        # De-identified export omits free notes by default
        exp_json = client.get(f"/api/recordings/rec_a/ied/runs/{run_id}/export?version_id={ver_id}").json()
        assert exp_json["metadata"]["include_free_notes"] is False
        assert exp_json["metadata"]["include_paths_or_identity"] is False
        assert all(it["note"] is None for it in exp_json["items"])
        exp_csv = client.get(f"/api/recordings/rec_a/ied/runs/{run_id}/export?version_id={ver_id}&format=csv")
        assert exp_csv.status_code == 200 and "private note" not in exp_csv.text

        split = client.post(f"/api/recordings/rec_a/ied/runs/{run_id}/candidates",
                            json={"generation_threshold": .5, "merge_gap_s": .5, "split_peaks": True})
        assert split.json()["rules_version"] == "spikenet2-peaks-v1"
        assert engine.calls == calls_after_r1
        filtered = client.post("/api/recordings/rec_a/ied/runs", json={"bandpass_notch": True}).json()
        assert filtered["inference_key"] != done["inference_key"]
        filtered_done = _wait_terminal(client, "rec_a", filtered["run_id"])
        assert filtered_done["status"] == "completed" and filtered_done["valid_window_count"] > 0
        assert "0.5–70 Hz" in str(filtered_done["execution_snapshot"])
        assert svc.cache_stats()[0] == 2
        svc.clear_caches()
        assert svc.cache_stats()[0] == 0
        still_there = client.get(f"/api/recordings/rec_a/ied/runs/{run_id}/candidates?version_id={ver_id}").json()
        assert still_there["items"][0]["review_status"] == "confirmed"

        # Cancel on completed run is idempotent
        assert client.post(f"/api/recordings/rec_a/ied/runs/{run_id}/cancel").json()["status"] == "completed"

        # Deleting recording cleans DB + cache
        svc.invalidate_recording("rec_a")
        assert client.get("/api/recordings/rec_a/ied/runs").json() == []
    finally:
        svc.shutdown(wait=True)


def test_model_missing_returns_503_and_crash_recovery_marks_interrupted(tmp_path):
    db = tmp_path / "app.sqlite3"
    migrate_database(db)
    repo = SpikeNet2IedRepository(db)
    repo.create_run(
        source_sha256=None, original_sfreq_hz=250.0,
        run_id="ied_stale", recording_id="rec_x", requested_start_s=0.0, requested_end_s=5.0,
        actual_start_s=0.0, actual_end_s=5.0, actual_start_sample=0, actual_end_sample=1250,
        inference_key="k1", contract_version="spikenet2-ied-input-v1",
        model_version="1.0.0", onnx_sha256="0" * 64, quality_mask_version="spikenet2-quality-v1",
    )
    repo.update_run_progress("ied_stale", status="running", progress=0.4)

    cache = SpikeNet2ScoreCache(tmp_path)
    stale_tmp = tmp_path / "cache" / "spikenet2_scores" / "rec_x" / "ied_stale.1234.tmp.npz"
    stale_tmp.parent.mkdir(parents=True, exist_ok=True)
    stale_tmp.write_bytes(b"partial")

    data_v = _make_19ch_volts(250.0, 4.0)
    rec = SimpleNamespace(
        id="rec_x", sfreq=250.0, duration_s=4.0,
        channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="c" * 64, import_version="v1",
    )
    svc = SpikeNet2IedService(_FakeRecordings({"rec_x": (rec, data_v, ())}), db, tmp_path, model_dir=tmp_path / "absent")
    try:
        recovered = svc.get_run("rec_x", "ied_stale")
        assert recovered.status == "failed" and recovered.error_code == "SPIKENET2_RUN_INTERRUPTED"
        assert not stale_tmp.exists()

        app = FastAPI()
        app.state.spikenet2_ied_service = svc
        app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
        app.include_router(spikenet2_ied_router)
        resp = TestClient(app).post("/api/recordings/rec_x/ied/runs", json={"start_s": 0.0, "end_s": 4.0})
        assert resp.status_code == 503 and resp.json()["code"] == "SPIKENET2_MODEL_MISSING"
    finally:
        svc.shutdown(wait=True)


def test_montage_and_preprocessing_changes_do_not_alter_inference_or_trigger_rescan(tmp_path):
    """Task 4.4: Switching viewer montage/filter/notch/preprocessing/ICA cannot affect SpikeNet2."""
    db = tmp_path / "invariance.sqlite3"
    migrate_database(db)
    data_v = _make_19ch_volts(250.0, 8.0, spike_windows_s=(2.0, 5.0))
    rec = SimpleNamespace(
        id="rec_inv", sfreq=250.0, duration_s=8.0,
        channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="d" * 64, import_version="v1",
    )
    recs = _FakeRecordings({"rec_inv": (rec, data_v, ())})
    engine = _DeterministicEngine()
    svc = SpikeNet2IedService(recs, db, tmp_path, engine_factory=lambda: engine, chunk_duration_s=4.0)
    app = FastAPI()
    app.state.spikenet2_ied_service = svc
    app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
    app.include_router(spikenet2_ied_router)

    try:
        client = TestClient(app)
        # First baseline run
        r1 = client.post("/api/recordings/rec_inv/ied/runs", json={"start_s": 0.0, "end_s": 8.0}).json()
        done1 = _wait_terminal(client, "rec_inv", r1["run_id"])
        scores1 = client.get(f"/api/recordings/rec_inv/ied/runs/{r1['run_id']}/scores").json()
        cands1 = client.get(f"/api/recordings/rec_inv/ied/runs/{r1['run_id']}/candidates").json()
        calls_after_first = engine.calls

        # Attempting to pass any viewer montage/filter/ICA parameter is rejected (422)
        for bad_payload in (
            {"start_s": 0.0, "end_s": 8.0, "montage_id": "avg"},
            {"start_s": 0.0, "end_s": 8.0, "montage_id": "bipolar"},
            {"start_s": 0.0, "end_s": 8.0, "notch_hz": 50.0},
            {"start_s": 0.0, "end_s": 8.0, "low_cut_hz": 1.0, "high_cut_hz": 40.0},
            {"start_s": 0.0, "end_s": 8.0, "preprocessing_enabled": True},
            {"start_s": 0.0, "end_s": 8.0, "ica_enabled": True},
        ):
            assert client.post("/api/recordings/rec_inv/ied/runs", json=bad_payload).status_code == 422

        # With cache intact: identical request reuses run with 0 new inference calls.
        r_cached = client.post("/api/recordings/rec_inv/ied/runs", json={"start_s": 0.0, "end_s": 8.0}).json()
        assert r_cached["run_id"] == r1["run_id"] and engine.calls == calls_after_first

        # Bypass cache (delete score file & run DB row) and re-run: exact 0.0 score invariance.
        svc.invalidate_recording("rec_inv")
        r2 = client.post("/api/recordings/rec_inv/ied/runs", json={"start_s": 0.0, "end_s": 8.0}).json()
        done2 = _wait_terminal(client, "rec_inv", r2["run_id"])
        scores2 = client.get(f"/api/recordings/rec_inv/ied/runs/{r2['run_id']}/scores").json()
        cands2 = client.get(f"/api/recordings/rec_inv/ied/runs/{r2['run_id']}/candidates").json()

        assert done1["inference_key"] == done2["inference_key"]
        assert done1["valid_window_count"] == done2["valid_window_count"]
        assert len(scores1) == len(scores2)
        for s1, s2 in zip(scores1, scores2):
            assert s1["is_valid"] == s2["is_valid"]
            assert s1["score"] == s2["score"]
        assert cands1["total_candidates"] == cands2["total_candidates"]
        assert [c["representative_time_s"] for c in cands1["items"]] == [c["representative_time_s"] for c in cands2["items"]]
    finally:
        svc.shutdown(wait=True)


def test_score_cache_masks_roundtrip_legacy_npz_and_window_scores_dto(tmp_path):
    from app.services.analysis.spikenet2_review_ops import build_window_scores_page

    cache = SpikeNet2ScoreCache(tmp_path)
    low_mask = 1 << 0   # Fp1-F7
    high_mask = (1 << 12) | (1 << 13)  # Fp2-F4, F4-C4
    win = SpikeNet2ScoredWindow(
        window_index=0, start_s=0.25, end_s=1.25,
        raw_start_sample=32, raw_end_sample=160,
        score=0.000084, is_valid=True, invalid_reason=None,
        suppressed_channel_count=3,
        suppressed_low_mask=low_mask,
        suppressed_high_mask=high_mask,
    )
    cache.write_atomic("rec_m", "run_new", [win])
    loaded = cache.read_scores("rec_m", "run_new")
    assert loaded is not None and len(loaded) == 1
    assert loaded[0].suppressed_low_mask == low_mask
    assert loaded[0].suppressed_high_mask == high_mask

    dtos = build_window_scores_page(cache, "rec_m", "run_new", error_cls=SpikeNet2DomainError)
    assert len(dtos) == 1
    ch_map = {item.channel: item.reason for item in dtos[0].suppressed_channels}
    assert ch_map == {
        "Fp1-F7": "below_min_uv",
        "Fp2-F4": "above_max_uv",
        "F4-C4": "above_max_uv",
    }

    # Legacy .npz without mask arrays stays readable with masks defaulting to 0.
    legacy_path = cache._safe_run_path("rec_m", "run_old")
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        legacy_path,
        window_index=np.array([0], dtype=np.int64),
        start_s=np.array([0.0], dtype=np.float64),
        end_s=np.array([1.0], dtype=np.float64),
        raw_start_sample=np.array([0], dtype=np.int64),
        raw_end_sample=np.array([128], dtype=np.int64),
        score=np.array([0.25], dtype=np.float64),
        is_valid=np.array([True], dtype=bool),
        suppressed_channel_count=np.array([2], dtype=np.int32),
        invalid_reason=np.array([""], dtype=str),
    )
    legacy_loaded = cache.read_scores("rec_m", "run_old")
    assert legacy_loaded is not None and len(legacy_loaded) == 1
    assert legacy_loaded[0].suppressed_channel_count == 2
    assert legacy_loaded[0].suppressed_low_mask == 0
    assert legacy_loaded[0].suppressed_high_mask == 0
    legacy_dtos = build_window_scores_page(cache, "rec_m", "run_old", error_cls=SpikeNet2DomainError)
    assert legacy_dtos[0].suppressed_channels == []


def test_raw_score_only_zero_hits_all_invalid_and_abnormal_outputs(tmp_path):
    class _FixedEngine:
        def __init__(self, fn):
            self._fn = fn
        def predict_batch(self, arr):
            return self._fn(arr)

    db = tmp_path / "integrity.sqlite3"
    migrate_database(db)
    data_v = _make_19ch_volts(250.0, 6.0)
    flat_v = np.zeros_like(data_v)
    rec_low = SimpleNamespace(id="rec_low", sfreq=250.0, duration_s=6.0, channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="1" * 64, import_version="v1")
    rec_flat = SimpleNamespace(id="rec_flat", sfreq=250.0, duration_s=6.0, channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="2" * 64, import_version="v1")
    recs = _FakeRecordings({"rec_low": (rec_low, data_v, ()), "rec_flat": (rec_flat, flat_v, ())})
    svc = SpikeNet2IedService(recs, db, tmp_path, engine_factory=lambda: _FixedEngine(lambda a: np.full(len(a), 0.12)))
    app = FastAPI()
    app.state.spikenet2_ied_service = svc
    app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
    app.include_router(spikenet2_ied_router)
    try:
        client = TestClient(app)
        # All-low scores => zero candidates, valid coverage > 0, density == 0.0
        r_low = client.post("/api/recordings/rec_low/ied/runs", json={}).json()
        d_low = _wait_terminal(client, "rec_low", r_low["run_id"])
        assert d_low["status"] == "completed" and d_low["valid_coverage_s"] > 0
        c_low = client.get(f"/api/recordings/rec_low/ied/runs/{r_low['run_id']}/candidates").json()
        assert c_low["total_candidates"] == 0 and c_low["version"]["candidate_density_per_min"] == 0.0
        # All-flat signal => zero valid windows, coverage_min/density MUST be None
        r_flat = client.post("/api/recordings/rec_flat/ied/runs", json={}).json()
        d_flat = _wait_terminal(client, "rec_flat", r_flat["run_id"])
        assert d_flat["status"] == "completed" and d_flat["valid_window_count"] == 0
        assert d_flat["valid_coverage_s"] == 0.0 and d_flat["excluded_reasons"].get("all_channels_suppressed", 0) > 0
        c_flat = client.get(f"/api/recordings/rec_flat/ied/runs/{r_flat['run_id']}/candidates").json()
        assert c_flat["version"]["valid_coverage_min"] is None and c_flat["version"]["candidate_density_per_min"] is None
        meta = client.get(f"/api/recordings/rec_flat/ied/runs/{r_flat['run_id']}/export").json()["metadata"]
        assert meta["valid_coverage_s"] == 0 and meta["valid_coverage_min"] is None
        # Abnormal model outputs MUST fail run without publishing cache
        for label, bad_fn in [
            ("nan", lambda a: np.full(len(a), np.nan)),
            ("inf", lambda a: np.full(len(a), np.inf)),
            ("high", lambda a: np.full(len(a), 1.2)),
            ("neg", lambda a: np.full(len(a), -0.1)),
            ("len", lambda a: np.full(max(0, len(a) - 1), 0.2)),
        ]:
            bad_db = tmp_path / f"bad_{label}.sqlite3"
            migrate_database(bad_db)
            bad_svc = SpikeNet2IedService(recs, bad_db, tmp_path / f"st_{label}", engine_factory=lambda fn=bad_fn: _FixedEngine(fn))
            try:
                bad_app = FastAPI()
                bad_app.state.spikenet2_ied_service = bad_svc
                bad_app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
                bad_app.include_router(spikenet2_ied_router)
                bc = TestClient(bad_app)
                br = bc.post("/api/recordings/rec_low/ied/runs", json={}).json()
                bd = _wait_terminal(bc, "rec_low", br["run_id"])
                assert bd["status"] == "failed", label
                assert bad_svc.cache_stats()[0] == 0, label
            finally:
                bad_svc.shutdown(wait=True)
    finally:
        svc.shutdown(wait=True)


def test_bandpass_notch_sfreq_gate_immutability_gap_isolation_and_chunk_parity(tmp_path, monkeypatch):
    db = tmp_path / "bp.sqlite3"
    migrate_database(db)
    recs_map = {}
    for name, sr in [("r128", 128.0), ("r140", 140.0), ("r250", 250.0), ("r500", 500.0)]:
        rec = SimpleNamespace(id=name, sfreq=sr, duration_s=10.0, channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="a" * 64, import_version="v1")
        recs_map[name] = (rec, _make_19ch_volts(sr, 10.0), ())
    svc = SpikeNet2IedService(_FakeRecordings(recs_map), db, tmp_path, engine_factory=_DeterministicEngine)
    app = FastAPI()
    app.state.spikenet2_ied_service = svc
    app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
    app.include_router(spikenet2_ied_router)
    try:
        client = TestClient(app)
        from app.scientific.primitives.spikenet2_input import acquisition_reference_issue
        inspect = svc._inspect_eligibility_internal

        def with_reference_issue(*args, **kwargs):
            result = inspect(*args, **kwargs)
            result[2].append(acquisition_reference_issue(labels))
            return result

        with monkeypatch.context() as patch:
            patch.setattr(svc, "_inspect_eligibility_internal", with_reference_issue)
            path = "/api/recordings/r250/ied/runs"
            labels = list(SPIKENET2_MONO_19_CHANNELS)
            assert client.post(path, json={}).json()["code"] == "SPIKENET2_CONFIRM_REFERENCE"
            assert client.post(path, json={"assume_shared_reference": True}).status_code == 202
            labels[0] += "-M1"
            blocked = client.post(path, json={"assume_shared_reference": True})
            assert blocked.status_code == 422 and blocked.json()["code"] == "SPIKENET2_REFERENCE_UNSUPPORTED"
        for low in ("r128", "r140"):
            resp = client.post(f"/api/recordings/{low}/ied/runs", json={"bandpass_notch": True})
            assert resp.status_code == 422 and resp.json()["code"] == "SPIKENET2_FILTER_SFREQ"
            ok = client.post(f"/api/recordings/{low}/ied/runs", json={"bandpass_notch": False})
            assert ok.status_code == 202
        for hi in ("r250", "r500"):
            resp = client.post(f"/api/recordings/{hi}/ied/runs", json={"bandpass_notch": True, "split_peaks": True})
            assert resp.status_code == 202
            done = _wait_terminal(client, hi, resp.json()["run_id"])
            assert done["status"] == "completed" and done["valid_window_count"] > 0
            # Cache hit preserves execution_snapshot
            hit = client.post(f"/api/recordings/{hi}/ied/runs", json={"bandpass_notch": True}).json()
            assert hit["run_id"] == done["run_id"] and hit["execution_snapshot"] is not None
            path = f"/api/recordings/{hi}/ied/runs"
            candidates = f"{path}/{done['run_id']}/candidates"
            assert client.get(candidates).json()["version"]["rules_version"] == "spikenet2-peaks-v1"
            merged = client.post(path, json={"bandpass_notch": True, "split_peaks": False}).json()
            assert merged["run_id"] == done["run_id"]
            assert client.get(candidates).json()["version"]["rules_version"] == "spikenet2-candidate-v1-uncalibrated"
    finally:
        svc.shutdown(wait=True)

    # Raw array immutability
    raw_uv = _make_19ch_volts(500.0, 10.0) * 1e6
    snapshot = raw_uv.copy()
    wins10 = plan_spikenet2_grid_windows(0.0, 10.0, sfreq_hz=500.0, total_samples=raw_uv.shape[1], step_samples=32)
    extract_aligned_128hz_windows_from_clean_run(
        raw_uv, run_raw_start=0, sfreq_hz=500.0, target_windows=wins10,
        touches_recording_start=True, touches_recording_end=True, bandpass_notch=True,
    )
    assert np.array_equal(raw_uv, snapshot)

    # Gap isolation + filter_edge_invalid + non-integer chunk parity
    dur_s, sr = 80.0, 500.0
    sig_a = _make_19ch_volts(sr, dur_s, spike_windows_s=(15.0, 60.0))
    sig_b = sig_a.copy()
    sig_b[:, int(40 * sr):] *= 50.0  # huge perturbation after gap [38, 40)
    wins80 = plan_spikenet2_grid_windows(0.0, dur_s, sfreq_hz=sr, total_samples=sig_a.shape[1], step_samples=32)
    ra = execute_spikenet2_scan(
        access_session=_FakeSession(sig_a, sr, SPIKENET2_MONO_19_CHANNELS),
        mapping=resolve_spikenet2_19_channels(SPIKENET2_MONO_19_CHANNELS)[0], windows=wins80,
        sfreq_hz=sr, total_samples=sig_a.shape[1], quality_rejection_intervals=((38.0, 40.0),),
        engine=_DeterministicEngine(), chunk_duration_s=60.0, batch_size=64,
        cancel_event=Event(), is_epoch_valid=lambda: True, on_progress=lambda _: None, bandpass_notch=True,
    )
    rb = execute_spikenet2_scan(
        access_session=_FakeSession(sig_b, sr, SPIKENET2_MONO_19_CHANNELS),
        mapping=resolve_spikenet2_19_channels(SPIKENET2_MONO_19_CHANNELS)[0], windows=wins80,
        sfreq_hz=sr, total_samples=sig_b.shape[1], quality_rejection_intervals=((38.0, 40.0),),
        engine=_DeterministicEngine(), chunk_duration_s=15.0, batch_size=32,
        cancel_event=Event(), is_epoch_valid=lambda: True, on_progress=lambda _: None, bandpass_notch=True,
    )
    assert ra is not None and rb is not None
    assert ra[1].get("filter_edge_invalid", 0) > 0
    for wa, wb in zip(ra[0], rb[0]):
        if wa.end_s <= 27.0 and wa.is_valid and wb.is_valid:
            assert wa.score is not None and wb.score is not None
            assert abs(wa.score - wb.score) <= 1e-5
    # Non-integer subrange parity
    sub_wins = plan_spikenet2_grid_windows(20.13, 55.87, sfreq_hz=sr, total_samples=sig_a.shape[1], step_samples=32)
    rsub = execute_spikenet2_scan(
        access_session=_FakeSession(sig_a, sr, SPIKENET2_MONO_19_CHANNELS),
        mapping=resolve_spikenet2_19_channels(SPIKENET2_MONO_19_CHANNELS)[0], windows=sub_wins,
        sfreq_hz=sr, total_samples=sig_a.shape[1], quality_rejection_intervals=((38.0, 40.0),),
        engine=_DeterministicEngine(), chunk_duration_s=15.0, batch_size=32,
        cancel_event=Event(), is_epoch_valid=lambda: True, on_progress=lambda _: None, bandpass_notch=True,
    )
    assert rsub is not None
    by_idx = {w.window_index: w for w in ra[0]}
    for ws in rsub[0]:
        wf = by_idx[ws.window_index]
        assert ws.is_valid == wf.is_valid
        if ws.is_valid:
            assert abs(ws.score - wf.score) <= 1e-5


def test_split_peaks_all_boundaries_and_missing_cache_409(tmp_path):
    def _w(indices_scores, invalid=()):
        inv = set(invalid)
        return [
            SpikeNet2ScoredWindow(i, i / 4.0, i / 4.0 + 1.0, i * 32, i * 32 + 128,
                                  None if i in inv else sc, i not in inv, "gap_or_unavailable" if i in inv else None)
            for i, sc in indices_scores
        ]

    # 1. Plateau -> earliest peak
    c, *_ = generate_spikenet2_candidates(_w([(0, 0.9), (1, 0.9), (2, 0.9)]), generation_threshold=0.5, merge_gap_s=0.5, split_peaks=True)
    assert [e.representative_window_index for e in c] == [0]

    # 2. Strong shoulder + weak peak (both directions): split at valley 0.60, never lose strong shoulder
    fwd = _w([(0, 0.95), (1, 0.90), (2, 0.60), (3, 0.70)])
    cf, *_ = generate_spikenet2_candidates(fwd, generation_threshold=0.5, merge_gap_s=0.5, split_peaks=True)
    assert [e.representative_window_index for e in cf] == [0, 3]
    assert cf[0].peak_score == pytest.approx(0.95) and cf[1].peak_score == pytest.approx(0.70)
    assert sum(e.window_count for e in cf) == 4
    rev = _w([(0, 0.70), (1, 0.60), (2, 0.90), (3, 0.95)])
    cr, *_ = generate_spikenet2_candidates(rev, generation_threshold=0.5, merge_gap_s=0.5, split_peaks=True)
    assert [e.representative_window_index for e in cr] == [0, 3]
    assert cr[0].peak_score == pytest.approx(0.70) and cr[1].peak_score == pytest.approx(0.95)

    # 3. Tie conflict within gap merges to earliest; beyond gap stays separate
    tie_near = _w([(0, 0.85), (1, 0.60), (2, 0.85)])  # center diff = 0.5 == gap
    ctn, *_ = generate_spikenet2_candidates(tie_near, generation_threshold=0.5, merge_gap_s=0.5, split_peaks=True)
    assert len(ctn) == 1 and ctn[0].representative_window_index == 0
    tie_far = _w([(0, 0.85), (1, 0.60), (2, 0.55), (3, 0.85)])  # center diff = 0.75 > gap
    ctf, *_ = generate_spikenet2_candidates(tie_far, generation_threshold=0.5, merge_gap_s=0.5, split_peaks=True)
    assert [e.representative_window_index for e in ctf] == [0, 3]

    # 4. Invalid window and missing window index both hard-break
    cinv, *_ = generate_spikenet2_candidates(_w([(0, 0.9), (1, 0.0), (2, 0.9)], invalid=(1,)), generation_threshold=0.5, merge_gap_s=1.0, split_peaks=True)
    assert [e.representative_window_index for e in cinv] == [0, 2]
    cmiss, *_ = generate_spikenet2_candidates(_w([(0, 0.9), (2, 0.9)]), generation_threshold=0.5, merge_gap_s=1.0, split_peaks=True)
    assert [e.representative_window_index for e in cmiss] == [0, 2]

    # 5. merge_gap_s == 0 splits every separated local peak
    cz, *_ = generate_spikenet2_candidates(_w([(0, 0.8), (1, 0.6), (2, 0.85)]), generation_threshold=0.5, merge_gap_s=0.0, split_peaks=True)
    assert [e.representative_window_index for e in cz] == [0, 2]

    # 6. Missing cache on candidate rebuild returns 409; review isolation on new version
    db = tmp_path / "ver.sqlite3"
    migrate_database(db)
    rec = SimpleNamespace(id="rec_v", sfreq=250.0, duration_s=8.0, channels=SPIKENET2_MONO_19_CHANNELS, source_sha256="e" * 64, import_version="v1")
    engine = _DeterministicEngine()
    signal = _make_19ch_volts(250.0, 8.0, spike_windows_s=(2.0, 5.0))
    signal[4, :1000] = signal[0, :1000]  # Suppress Fp1-F7 during the first four seconds.
    svc = SpikeNet2IedService(_FakeRecordings({"rec_v": (rec, signal, ())}), db, tmp_path, engine_factory=lambda: engine)
    app = FastAPI()
    app.state.spikenet2_ied_service = svc
    app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
    app.include_router(spikenet2_ied_router)
    try:
        client = TestClient(app)
        run = client.post("/api/recordings/rec_v/ied/runs", json={}).json()
        done = _wait_terminal(client, "rec_v", run["run_id"])
        assert done["status"] == "completed"
        scores = client.get(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/scores").json()
        by_idx = {s["window_index"]: s for s in scores}
        v_def = client.post(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/candidates",
                            json={"generation_threshold": 0.2, "merge_gap_s": 0.5, "split_peaks": False}).json()
        p_def = client.get(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/candidates?version_id={v_def['version_id']}").json()
        evt_id = p_def["items"][0]["event_id"]
        assert client.patch(f"/api/recordings/rec_v/ied/candidates/{evt_id}/review",
                            json={"expected_revision": 0, "status": "confirmed", "note": "keep"}).status_code == 200
        calls = engine.calls
        v_spk = client.post(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/candidates",
                            json={"generation_threshold": 0.2, "merge_gap_s": 0.5, "split_peaks": True}).json()
        assert engine.calls == calls
        p_spk = client.get(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/candidates?version_id={v_spk['version_id']}").json()
        assert all(it["review_status"] == "pending" for it in p_spk["items"])
        assert all(it["peak_score"] == pytest.approx(by_idx[it["representative_window_index"]]["score"]) for it in p_spk["items"])
        assert all(it["peak_score"] >= 0.2 for it in p_spk["items"])
        assert sum(it["window_count"] for it in p_spk["items"]) == sum(it["window_count"] for it in p_def["items"])
        assert v_spk["valid_coverage_min"] == pytest.approx(v_def["valid_coverage_min"])
        # Old version review remains intact
        old = client.get(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/candidates?version_id={v_def['version_id']}").json()
        assert old["items"][0]["review_status"] == "confirmed" and old["items"][0]["note"] == "keep"
        # Export contains max_suppressed_channels and rules_version
        exp = client.get(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/export?version_id={v_spk['version_id']}").json()
        assert exp["metadata"]["rules_version"] == "spikenet2-peaks-v1"
        assert exp["metadata"]["max_suppressed_channels"] == 36
        url = f"/api/recordings/rec_v/ied/runs/{run['run_id']}"
        strict = client.post(f"{url}/candidates", json={"generation_threshold": 0.2, "merge_gap_s": 0.5,
                            "split_peaks": True, "max_suppressed_channels": 0}).json()
        # Delete score cache -> rebuild returns 409
        svc.clear_caches()
        for version, seconds in [(v_def, 8.0), (v_spk, 8.0), (strict, 4.75)]:
            export = f"{url}/export?version_id={version['version_id']}"
            meta = client.get(export).json()["metadata"]
            assert meta["valid_coverage_s"] == seconds
            assert meta["valid_coverage_min"] == pytest.approx(seconds / 60)
            lines = client.get(export + "&format=csv").text.splitlines()
            assert f"# valid_coverage_s,{seconds}" in lines
            assert f"# valid_coverage_min,{seconds / 60}" in lines
        miss = client.post(f"/api/recordings/rec_v/ied/runs/{run['run_id']}/candidates",
                           json={"generation_threshold": 0.2, "merge_gap_s": 0.5, "split_peaks": True})
        assert miss.status_code == 409 and miss.json()["code"] == "SPIKENET2_SCORE_CACHE_MISSING"
    finally:
        svc.shutdown(wait=True)
