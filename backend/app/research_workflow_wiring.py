"""Register research workflows and manage analysis cache lifetimes."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI

from app.api.comparisons_multi import router as comparisons_multi_router
from app.api.research_batch import router as research_batch_router
from app.api.signal_quality import router as signal_quality_router
from app.services.analysis.comparison_multi_service import MultiWindowComparisonService
from app.services.analysis.research_batch_service import ResearchBatchService
from app.services.analysis.signal_quality_service import SignalQualityService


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

    return clear_all
