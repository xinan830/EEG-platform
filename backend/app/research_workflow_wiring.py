"""Register research workflows and manage analysis cache lifetimes."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI

from app.api.comparisons_multi import router as comparisons_multi_router
from app.api.research_batch import router as research_batch_router
from app.api.signal_quality import router as signal_quality_router
from app.api.spikenet2_ied import router as spikenet2_ied_router
from app.core.config import DATABASE_PATH, STORAGE_DIR
from app.services.analysis.comparison_multi_service import MultiWindowComparisonService
from app.services.analysis.research_batch_service import ResearchBatchService
from app.services.analysis.signal_quality_service import SignalQualityService
from app.services.analysis.spikenet2_ied_service import SpikeNet2IedService


def wire_research_workflow(app: FastAPI) -> None:
    """Attach Phase 2–5 research workflow services and routers."""
    app.state.signal_quality_service = SignalQualityService(
        app.state.recording_service,
        app.state.offline_scientific_preprocessing_service,
    )
    app.state.multi_comparison_service = MultiWindowComparisonService(
        app.state.comparison_service,
        app.state.recording_service,
        allow_cross_recording=False,  # Production gate stays OFF until G3 paired-subject check passes.
    )
    app.state.research_batch_service = ResearchBatchService(
        app.state.recording_service,
        app.state.offline_scientific_preprocessing_service,
        app.state.signal_quality_service,
        compute_coordinator=app.state.scientific_compute_coordinator,
    )
    app.include_router(signal_quality_router)
    app.include_router(comparisons_multi_router)
    app.include_router(research_batch_router)
    app.state.spikenet2_ied_service = SpikeNet2IedService(
        app.state.recording_service,
        DATABASE_PATH,
        STORAGE_DIR,
        event_marker_service=app.state.event_marker_service,
    )
    app.state.recording_service.add_delete_listener(app.state.spikenet2_ied_service.invalidate_recording)
    app.include_router(spikenet2_ied_router)


def analysis_cache_services(app: FastAPI) -> tuple[object, ...]:
    """Return the single authoritative tuple of analysis cache owners."""
    return (
        app.state.sleep_staging_service,
        app.state.microstates_service,
        app.state.specparam_service,
        app.state.entropy_service,
        app.state.pac_service,
        app.state.dynamic_connectivity_service,
        app.state.envelope_cap_service,
        app.state.gaussian_hmm_service,
        app.state.source_localization_service,
    )


def _estimate_entry_bytes(item: object) -> int:
    data = getattr(item, "data", None)
    if hasattr(data, "nbytes"):
        return int(data.nbytes)
    signals = getattr(item, "signals", None)
    if hasattr(signals, "nbytes"):
        return int(signals.nbytes)
    if hasattr(item, "nbytes"):
        return int(item.nbytes)
    return 0


def inspect_analysis_caches(app: FastAPI) -> tuple[int, int]:
    """Read-only (entry_count, estimated_bytes) across rebuildable memory caches."""
    entry_count = 0
    total_bytes = 0
    offline = app.state.offline_scientific_preprocessing_service
    prepared = getattr(offline, "prepared_cache", None)
    if prepared is not None:
        lock = getattr(prepared, "_lock", None)
        entries = getattr(prepared, "_entries", None)
        if isinstance(entries, dict):
            if lock is not None:
                with lock:
                    values = list(entries.values())
            else:
                values = list(entries.values())
            entry_count += len(values)
            total_bytes += sum(_estimate_entry_bytes(v) for v in values)
    window_cache = getattr(offline, "_window_cache", None)
    if window_cache is not None:
        lock = getattr(window_cache, "_lock", None)
        entries = getattr(window_cache, "_entries", None)
        if isinstance(entries, dict):
            if lock is not None:
                with lock:
                    values = list(entries.values())
            else:
                values = list(entries.values())
            entry_count += len(values)
            total_bytes += sum(_estimate_entry_bytes(v) for v in values)
    seen_ids: set[int] = set()
    for service in analysis_cache_services(app):
        for attr in vars(service).values():
            if id(attr) in seen_ids:
                continue
            est = getattr(attr, "estimated_bytes", None)
            if isinstance(est, int) and hasattr(attr, "__len__"):
                seen_ids.add(id(attr))
                entry_count += len(attr)
                total_bytes += max(0, est)
    waveform = getattr(app.state, "recording_waveform_service", None)
    if waveform is not None and callable(getattr(waveform, "cache_stats", None)):
        wc, wb = waveform.cache_stats()
        entry_count += wc
        total_bytes += wb
    recordings = getattr(app.state, "recording_service", None)
    if recordings is not None and callable(getattr(recordings, "runtime_cache_stats", None)):
        rc, rb = recordings.runtime_cache_stats()
        entry_count += rc
        total_bytes += rb
    windows = getattr(app.state, "dynamic_window_service", None)
    w_store = getattr(windows, "_artifact_store", None)
    if w_store is not None and callable(getattr(w_store, "cache_stats", None)):
        sc, sb = w_store.cache_stats()
        entry_count += sc
        total_bytes += sb
    run_svc = getattr(app.state, "run_service", None)
    reuse = getattr(getattr(run_svc, "_offline_window_reuse", None), "artifacts", None)
    if reuse is not None and reuse is not w_store and callable(getattr(reuse, "cache_stats", None)):
        uc, ub = reuse.cache_stats()
        entry_count += uc
        total_bytes += ub
    spikenet2 = getattr(app.state, "spikenet2_ied_service", None)
    if spikenet2 is not None and callable(getattr(spikenet2, "cache_stats", None)):
        sc, sb = spikenet2.cache_stats()
        entry_count += sc
        total_bytes += sb
    return (entry_count, total_bytes)


def bind_analysis_caches(app: FastAPI) -> Callable[[], None]:
    """Use the same service instances for recording deletion and maintenance."""
    services = analysis_cache_services(app)
    for service in services:
        app.state.recording_service.add_delete_listener(service.invalidate_recording)

    def clear_all() -> None:
        # Offline preprocessing already registers its own recording listener.
        app.state.offline_scientific_preprocessing_service.clear_caches()
        for service in services:
            service.clear_caches()
        waveform = getattr(app.state, "recording_waveform_service", None)
        if waveform is not None and callable(getattr(waveform, "clear_caches", None)):
            waveform.clear_caches()
        recordings = getattr(app.state, "recording_service", None)
        if recordings is not None and callable(getattr(recordings, "clear_runtime_caches", None)):
            recordings.clear_runtime_caches()
        spikenet2 = getattr(app.state, "spikenet2_ied_service", None)
        if spikenet2 is not None and callable(getattr(spikenet2, "clear_caches", None)):
            spikenet2.clear_caches()
        result_svc = getattr(app.state, "result_service", None)
        run_cache = getattr(result_svc, "_completed_run_cache", None)
        if isinstance(run_cache, dict):
            lock = getattr(result_svc, "_run_cache_lock", None)
            if lock is not None:
                with lock:
                    run_cache.clear()
            else:
                run_cache.clear()

    return clear_all
