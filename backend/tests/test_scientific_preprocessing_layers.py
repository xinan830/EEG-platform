"""Tests for shared scientific preprocessing contracts and live/offline preprocessing layers."""

from __future__ import annotations

from threading import Barrier, Event, Thread
from types import SimpleNamespace
import numpy as np
import pytest

from app.scientific.contracts.preprocessing import ScientificFilterSpec, live_spectral_filter_spec
from app.scientific.primitives import DEFAULT_SPECTRAL_GATEWAY
from app.services.live_analysis.live_analysis_contracts import LiveAnalysisAlgorithmRegistry
from app.services.live_analysis.live_analysis_coordinator import LiveAnalysisCoordinator
from app.services.live_analysis.live_rbp_algorithm import LiveRbpAlgorithm, LiveRbpConfig
from app.services.live_analysis.live_recording_access import LiveRecordingAccessSession, LiveSourceIdentity
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from app.services.live_analysis.live_spectral_algorithms import LiveSpectrumAlgorithm
from app.services.live_analysis.live_topomap_algorithm import LiveTopomapAlgorithm
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recording_access import RecordingSourceIdentity
from app.services.recordings.sample_access_contract import SampleBlock


class _CountingGateway:
    def __init__(self, entered: Event | None = None, release: Event | None = None):
        self.calls = 0
        self._entered = entered
        self._release = release

    def preprocess(self, data, sfreq_hz, *, low_hz=None, high_hz=None, notch_hz=None, notch_q=30.0):
        self.calls += 1
        if self._entered is not None:
            self._entered.set()
        if self._release is not None:
            self._release.wait(timeout=5.0)
        return DEFAULT_SPECTRAL_GATEWAY.preprocess(
            data, sfreq_hz, low_hz=low_hz, high_hz=high_hz, notch_hz=notch_hz, notch_q=notch_q,
        )


def _synthetic_block(
    session_id: str = "live-1",
    start: int = 0,
    n: int = 2500,
    sfreq: float = 250.0,
    seed: int = 7,
    montage_revision: int = 0,
):
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / sfreq
    ch0 = 15e-6 * np.sin(2 * np.pi * 10.0 * t) + 2e-6 * rng.standard_normal(n)
    ch1 = 12e-6 * np.sin(2 * np.pi * 20.0 * t) + 2e-6 * rng.standard_normal(n)
    values = np.column_stack([ch0, ch1]).astype(np.float64)
    return SampleBlock(
        source_identity=LiveSourceIdentity(session_id, "stream-v1", "schema-v1", montage_revision=montage_revision),
        start_sample=start,
        end_sample=start + n,
        sampling_rate_hz=sfreq,
        channel_names=("Fp1", "O1"),
        channel_units=("V", "V"),
        values_v=values,
        unavailable_intervals=(),
    )


def test_scientific_filter_spec_validation_and_deterministic_fingerprint():
    spec_a = live_spectral_filter_spec(50.0)
    spec_b = live_spectral_filter_spec(50.0)
    spec_60 = live_spectral_filter_spec(60.0)

    spec_a.validate(250.0)
    assert spec_a.fingerprint() == spec_b.fingerprint()
    assert spec_a.fingerprint() != spec_60.fingerprint()

    with pytest.raises(ValueError):
        spec_a.validate(80.0)
    with pytest.raises(ValueError):
        ScientificFilterSpec(low_hz=50.0, high_hz=10.0).validate(250.0)


def test_live_scientific_preprocessing_reuses_same_window_and_tracks_montage_revision():
    gateway = _CountingGateway()
    preprocessor = LiveScientificPreprocessingService(gateway=gateway, max_entries=8)
    block_rev0 = _synthetic_block(montage_revision=0)
    config = LiveRbpConfig(channels=["Fp1", "O1"], window_s=10.0, step_s=1.0, notch_hz=50.0)

    rbp = LiveRbpAlgorithm(preprocessor=preprocessor)
    psd = LiveSpectrumAlgorithm("psd", preprocessor=preprocessor)
    rbp_map = LiveTopomapAlgorithm("rbp", preprocessor=preprocessor)

    r1 = rbp.calculate("live-1", block_rev0, config, 0)
    r2 = psd.calculate("live-1", block_rev0, config, 0)
    assert r1.state == "ready"
    assert r2.state == "ready"
    assert gateway.calls == 1
    assert preprocessor.stats()["hits"] == 1
    assert rbp_map.spectrum._preprocessor is preprocessor

    # Even if channel names and sample values match, a new montage_revision MUST miss cache!
    block_rev1_same_values = SampleBlock(
        source_identity=LiveSourceIdentity("live-1", "stream-v1", "schema-v1", montage_revision=1),
        start_sample=block_rev0.start_sample,
        end_sample=block_rev0.end_sample,
        sampling_rate_hz=block_rev0.sampling_rate_hz,
        channel_names=block_rev0.channel_names,
        channel_units=block_rev0.channel_units,
        values_v=block_rev0.values_v.copy(),
        unavailable_intervals=(),
    )
    prepared_rev1 = preprocessor.prepare_window("live-1", block_rev1_same_values, live_spectral_filter_spec(50.0))
    assert gateway.calls == 2
    assert prepared_rev1.evidence["montage_revision"] == 1
    assert not prepared_rev1.values_v.flags.writeable
    with pytest.raises(ValueError):
        prepared_rev1.values_v[0, 0] = 0.0

    # End-to-end check: LiveRecordingAccessSession.read_samples embeds updated montage_revision
    session = LiveRecordingAccessSession(
        LiveSourceIdentity("live-m", "s1", "v1"),
        sampling_rate_hz=250.0,
        channel_names=("Fp1", "O1"),
        channel_units=("V", "V"),
        capacity_samples=5000,
    )
    session.append(0, block_rev0.values_v, 2500)
    b0 = session.read_samples(0, 2500, ("Fp1", "O1"))
    assert b0.source_identity.montage_revision == 0
    session.set_montage(
        {
            "derivedChannels": [
                {"displayOrder": 0, "name": "Fp1", "positiveLabel": "Fp1", "negativeLabels": ["O1"]},
                {"displayOrder": 1, "name": "O1", "positiveLabel": "O1", "negativeLabels": []},
            ]
        },
        revision=1,
        effective_from_sample_counter=2500,
    )
    b1 = session.read_samples(0, 2500, ("Fp1", "O1"))
    assert b1.source_identity.montage_revision == 1
    preprocessor.prepare_window("live-m", b0, live_spectral_filter_spec(50.0))
    preprocessor.prepare_window("live-m", b1, live_spectral_filter_spec(50.0))
    assert gateway.calls == 4


def test_live_invalidation_while_inflight_prevents_stale_cache_writeback():
    entered = Event()
    release = Event()
    gateway = _CountingGateway(entered=entered, release=release)
    preprocessor = LiveScientificPreprocessingService(gateway=gateway)
    coordinator = LiveAnalysisCoordinator(
        LiveAnalysisAlgorithmRegistry((LiveRbpAlgorithm(preprocessor=preprocessor),)),
        preprocessor=preprocessor,
    )
    block = _synthetic_block("sess-race")
    spec = live_spectral_filter_spec(50.0)
    holder = []

    def inflight_worker():
        holder.append(preprocessor.prepare_window("sess-race", block, spec))

    try:
        thread = Thread(target=inflight_worker)
        thread.start()
        assert entered.wait(timeout=3.0)

        # Invalidate session while preprocessing is mid-flight!
        coordinator.close_session("sess-race")
        release.set()
        thread.join(timeout=5.0)

        assert len(holder) == 1
        # Stale in-flight result MUST NOT repopulate cache after close_session!
        assert preprocessor.stats()["entries"] == 0

        # A reused session_id must recompute cleanly rather than hitting stale cache
        preprocessor.prepare_window("sess-race", block, spec)
        assert gateway.calls == 2
        assert preprocessor.stats()["entries"] == 1
    finally:
        release.set()
        coordinator.shutdown()


def test_offline_bounded_window_cache_tracks_real_recording_identity_and_coalesces_concurrent_reads():
    rng = np.random.default_rng(42)
    sfreq = 250.0
    total_samples = 5000
    raw = rng.standard_normal((total_samples, 2)).astype(np.float64) * 15e-6
    read_calls = 0
    read_entered = Event()
    read_release = Event()

    class _FakeSession:
        def __init__(self, identity, *, block_first_read: bool = False):
            self.identity = identity
            self.channel_names = ("Fp1", "O1")
            self.sampling_rate_hz = sfreq
            self.sample_count = total_samples
            self._block_first_read = block_first_read

        def read_samples(self, start, end, channels, check_cancelled=None):
            nonlocal read_calls
            read_calls += 1
            if self._block_first_read:
                read_entered.set()
                read_release.wait(timeout=5.0)
            return SampleBlock(
                source_identity=self.identity,
                start_sample=start,
                end_sample=end,
                sampling_rate_hz=sfreq,
                channel_names=tuple(channels),
                channel_units=("V", "V"),
                values_v=raw[start:end].copy(),
                unavailable_intervals=(),
            )

    service = OfflineScientificPreprocessingService(continuous=SimpleNamespace(invalidate_recording=lambda _: None), max_window_entries=8)
    id_v1 = RecordingSourceIdentity("rec-1", source_sha256="sha-aaa", import_version="v1", signal_view_sha256="view-1")

    # 1. Concurrent identical requests coalesce into ONE disk read + ONE filter call
    sess_concurrent = _FakeSession(id_v1, block_first_read=True)
    out = []
    start_barrier = Barrier(2)

    def run_window():
        start_barrier.wait(timeout=3.0)
        out.append(
            service.prepare_bounded_window(
                sess_concurrent, start_sample=1000, end_sample=3500, channels=["Fp1", "O1"],
                low_hz=1.0, high_hz=50.0, notch_hz=50.0, context_s=2.0, algorithm_version="stft-v1",
            )
        )

    t1 = Thread(target=run_window)
    t2 = Thread(target=run_window)
    t1.start()
    t2.start()
    assert read_entered.wait(timeout=3.0)
    read_release.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)
    assert len(out) == 2
    assert out[0] is out[1]
    assert read_calls == 1
    assert service.window_cache_stats()["coalesced"] == 1

    # 2. Real signal identity changes MUST miss cache (source_sha256 / import_version / signal_view_sha256)
    for mutated in (
        RecordingSourceIdentity("rec-1", source_sha256="sha-bbb", import_version="v1", signal_view_sha256="view-1"),
        RecordingSourceIdentity("rec-1", source_sha256="sha-aaa", import_version="v2", signal_view_sha256="view-1"),
        RecordingSourceIdentity("rec-1", source_sha256="sha-aaa", import_version="v1", signal_view_sha256="view-2"),
    ):
        before = read_calls
        service.prepare_bounded_window(
            _FakeSession(mutated), start_sample=1000, end_sample=3500, channels=["Fp1", "O1"],
            low_hz=1.0, high_hz=50.0, notch_hz=50.0, context_s=2.0, algorithm_version="stft-v1",
        )
        assert read_calls == before + 1

    # 3. In-flight invalidation prevents stale offline cache writeback
    read_entered.clear()
    read_release.clear()
    id_race = RecordingSourceIdentity("rec-race", source_sha256="sha-r", import_version="v1", signal_view_sha256="view-r")
    race_session = _FakeSession(id_race, block_first_read=True)
    race_thread = Thread(
        target=lambda: service.prepare_bounded_window(
            race_session, start_sample=1000, end_sample=3500, channels=["Fp1", "O1"],
            low_hz=1.0, high_hz=50.0, notch_hz=50.0, context_s=2.0, algorithm_version="stft-v1",
        )
    )
    race_thread.start()
    assert read_entered.wait(timeout=3.0)
    service.invalidate_recording("rec-race")
    read_release.set()
    race_thread.join(timeout=5.0)
    assert all(key[0] != "rec-race" for key in service._window_entries)


def test_bounded_window_qc_off_skips_continuous_and_waiter_cancel_keeps_leader():
    from threading import Event
    from app.services.preprocessing.bounded_window_cache import BoundedWindowCache
    from app.services.preprocessing.bounded_window_preprocessing import PreparedWindow
    from app.scientific.contracts.preprocessing import ArtifactRejectionSpec

    cont_calls = 0

    class _CountingContinuous:
        def invalidate_recording(self, _):
            pass

        def load(self, *args, **kwargs):
            nonlocal cont_calls
            cont_calls += 1
            raise AssertionError("prepare_continuous must not be called when QC is inactive")

    class _SimpleSession:
        def __init__(self):
            self.identity = RecordingSourceIdentity("rec-no-qc", "sha-1", "v1", "view-1")
            self.sampling_rate_hz = 200.0
            self.sample_count = 4000
            self.channel_names = ("F3", "F4")

        def read_samples(self, start, end, channels=None, check_cancelled=None):
            t = np.arange(end - start) / 200.0
            vals = np.column_stack([np.sin(2 * np.pi * 10 * t), np.cos(2 * np.pi * 10 * t)]) * 20e-6
            return SimpleNamespace(values_v=vals, unavailable_intervals=())

    svc = OfflineScientificPreprocessingService(_CountingContinuous(), max_window_entries=2)
    win = svc.prepare_bounded_window(
        _SimpleSession(), start_sample=400, end_sample=1400, channels=["F3", "F4"],
        low_hz=1.0, high_hz=40.0, notch_hz=50.0, context_s=1.0, algorithm_version="stft-v1",
        artifact_rejection_spec=ArtifactRejectionSpec(policy="none"),
    )
    assert cont_calls == 0 and win.data.shape == (1000, 2)

    # Coalesced waiter cancellation returns promptly without cancelling leader
    cache = BoundedWindowCache(max_entries=2, max_bytes=1024 * 1024)
    entered, release = Event(), Event()
    cancel_waiter = Event()
    results = {}

    def leader_fn():
        entered.set()
        release.wait(timeout=3.0)
        return PreparedWindow(np.zeros((10, 1)), 200.0, ("F3",), {})

    class _WaiterCtx:
        def check_cancelled(self):
            if cancel_waiter.is_set():
                raise InterruptedError("waiter cancelled")

    t_leader = Thread(target=lambda: results.setdefault("leader", cache.get_or_create(("r", "k"), leader_fn)))
    t_leader.start()
    assert entered.wait(timeout=3.0)

    def waiter_run():
        try:
            cache.get_or_create(("r", "k"), leader_fn, execution_context=_WaiterCtx())
        except InterruptedError:
            results["waiter"] = "cancelled"

    t_waiter = Thread(target=waiter_run)
    t_waiter.start()
    cancel_waiter.set()
    t_waiter.join(timeout=2.0)
    assert results.get("waiter") == "cancelled"
    release.set()
    t_leader.join(timeout=3.0)
    assert isinstance(results.get("leader"), PreparedWindow)


def test_overlapping_rejected_intervals_count_union_once():
    from app.scientific.primitives.signal_quality import evaluate_channel_quality

    rate = 100.0
    raw = np.ones(1000, dtype=np.float64) * 1e-5
    proc = np.ones(1000, dtype=np.float64) * 1e-5
    # Reject [1, 4) and [3, 5) s -> union [1, 5) s = 4 s rejected -> 6.0 s effective.
    summary, _ = evaluate_channel_quality(
        raw, proc, rate, start_sample=0,
        rejected_intervals_rel=[(100, 400), (300, 500)],
        processed_lowpass_hz=40.0, window_s=2.0, step_s=2.0,
    )
    assert summary["rejected_duration_s"] == 4.0
    assert summary["effective_duration_s"] == 6.0
    # Annotate (empty rejected intervals) drops 0 samples.
    ann_summary, _ = evaluate_channel_quality(
        raw, proc, rate, start_sample=0,
        rejected_intervals_rel=[],
        processed_lowpass_hz=40.0, window_s=2.0, step_s=2.0,
    )
    assert ann_summary["rejected_duration_s"] == 0.0
    assert ann_summary["effective_duration_s"] == 10.0
