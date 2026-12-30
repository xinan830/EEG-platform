from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.recordings import router as recordings_router
from app.api.recording_input_selection import router as recording_input_selection_router
from app.api.preprocessing import router as preprocessing_router
from app.api.recording_signal_preview import router as signal_preview_router
from app.api.recording_signal_export import router as signal_export_router
from app.services.viewer.recording_signal_export import RecordingSignalExporter
from app.api.electrode_locations import router as electrode_locations_router
from app.api.playback import router as playback_router
from app.api.audit import router as audit_router
from app.api.events import router as events_router
from app.api.reports import router as reports_router
from app.api.runs import router as runs_router
from app.api.validations import router as validations_router
from app.services.workspace.audit import AuditService
from app.services.workspace.events import EventMarkerService
from app.services.workspace.reports import ReportSnapshotService
from app.services.recordings.recordings import RecordingService
from app.services.workspace.definitions import DefinitionService
from app.services.viewer.recording_waveform import RecordingWaveformService
from app.services.viewer.waveform_playback import WaveformPlaybackService
from app.services.analysis.runs.run_queue import PersistentRunQueue, RunWorker
from app.services.workspace.validations import ValidationService
from app.services.workspace.projects import ProjectService
from app.services.analysis.runs.batch_runs import BatchRunService
from app.api.projects import router as projects_router
from app.api.batch_runs import router as batch_runs_router
from app.api.results import router as results_router
from app.services.analysis.results.results import ResultService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.analysis.spectral_analysis import SpectralAnalysisService
from app.services.analysis.runs.independent_spectral_reference import IndependentSpectralReferenceService
from app.services.analysis.runs.completed_run_window_fallback import try_materialize_from_completed_run
from app.services.workspace.extension_governance import ExtensionGovernanceService
from app.api.extensions import router as extensions_router
from app.api.algorithms import router as algorithms_router
from app.api.algorithm_presets import router as algorithm_presets_router
from app.api.live_filters import router as live_filters_router
from app.api.live_recordings import router as live_recordings_router
from app.api.live_faa_periods import router as live_faa_periods_router
from app.services.live_analysis.faa_periods import FaaPeriodService
from app.api.analysis_windows import router as analysis_windows_router
from app.api.cache_maintenance import router as cache_maintenance_router
from app.api.topomap import router as topomap_router, dynamic_router as dynamic_topomap_router
from app.api.result_scalars import router as result_scalars_router
from app.api.custom_frequency_inspection import router as custom_frequency_inspection_router
from app.api.topomap_3d import router as topomap_3d_router
from app.api.connectivity import router as connectivity_router
from app.api.envelope_cap import router as envelope_cap_router
from app.api.gaussian_hmm import router as gaussian_hmm_router
from app.api.microstates import router as microstates_router
from app.api.sleep_staging import router as sleep_staging_router
from app.api.specparam import router as specparam_router
from app.api.entropy import router as entropy_router
from app.api.pac import router as pac_router
from app.api.comparisons import router as comparisons_router
from app.api.source_localization import router as source_localization_router
from app.services.viewer.live_filter import LiveFilterService
from app.services.live_analysis.live_recording_access import LiveRecordingAccessService
from app.bootstrap import build_builtin_registry
from app.services.live_analysis.live_analysis_contracts import LiveAnalysisAlgorithmRegistry
from app.services.live_analysis.live_analysis_coordinator import LiveAnalysisCoordinator
from app.services.live_analysis.live_rbp_algorithm import LiveRbpAlgorithm
from app.services.live_analysis.live_cortical_hai_algorithm import LiveCorticalHaiAlgorithm
from app.services.live_analysis.live_faa_algorithm import LiveFaaAlgorithm
from app.services.live_analysis.live_iapf_lock import LiveIapfLockOwner
from app.services.live_analysis.live_individualized_algorithms import LiveIndividualizedAlgorithm
from app.services.live_analysis.live_scalar_algorithms import LiveScalarAlgorithm
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from app.services.live_analysis.live_spectral_algorithms import LiveSpectrumAlgorithm
from app.services.live_analysis.live_topomap_algorithm import LiveTopomapAlgorithm
from app.services.analysis.windows.on_demand_dynamic import DynamicWindowService
from app.lifecycle import build_app_lifecycle
from app.research_workflow_wiring import (
    analysis_cache_services,
    bind_analysis_caches,
    inspect_analysis_caches,
    wire_research_workflow,
)
from app.services.analysis.windows.cache_maintenance import CacheMaintenanceService
from app.core.cache_maintenance_gate import CacheMaintenanceGate, CacheMaintenanceMiddleware
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.scientific.primitives.spectral import default_scientific_workers
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.services.analysis.results.topomap import TopomapService
from app.services.analysis.results.result_scalars import ResultScalarsService
from app.services.analysis.results.custom_frequency_inspection import CustomFrequencyInspectionService
from app.services.analysis.results.topomap_3d import Topomap3DService
from app.services.analysis.connectivity_service import ConnectivityService
from app.services.analysis.dynamic_connectivity_service import DynamicConnectivityService
from app.services.analysis.envelope_cap_service import EnvelopeCapService
from app.services.analysis.gaussian_hmm_service import GaussianHmmService
from app.services.analysis.microstates_service import MicrostatesService
from app.services.analysis.sleep_staging_service import SleepStagingService
from app.services.analysis.specparam_service import SpecparamService
from app.services.analysis.entropy_service import EntropyService
from app.services.analysis.pac_service import PacService
from app.services.analysis.source_localization_service import SourceLocalizationService
from app.services.analysis.comparison_service import ComparisonService
from app.services.analysis.sleep_microstructure_service import SleepMicrostructureService
from app.services.workspace.algorithm_presets import AlgorithmPresetService
from app.core.config import DATABASE_PATH, STORAGE_DIR, on_demand_algorithm_enabled
from app.core.api_contract import (
    RequestContextMiddleware,
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.core.logging_setup import configure_logging
from app.services.analysis.mri_registration_service import MriRegistrationService
from app.services.analysis.mri_registration_store import MriRegistrationStore
from app.services.analysis.comparison_errors import ComparisonDomainError
from app.services.analysis.results.current_algorithm_result import InvalidCurrentResultError
from app.algorithm_runtime.availability import RetiredAlgorithmUnavailableError
from app.api.domain_errors import (
    comparison_domain_error_handler,
    ica_review_exception_handler,
    invalid_current_result_handler,
    retired_algorithm_exception_handler,
    spikenet2_domain_error_handler,
)
from app.services.analysis.spikenet2_ied_service import SpikeNet2DomainError


configure_logging(STORAGE_DIR)


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.app_lifecycle.startup()
    try:
        yield
    finally:
        application.state.app_lifecycle.shutdown()


app = FastAPI(title="Brain Platform API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CacheMaintenanceMiddleware, gate=CacheMaintenanceGate())
app.add_middleware(RequestContextMiddleware)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(IcaReviewError, ica_review_exception_handler)
app.add_exception_handler(InvalidCurrentResultError, invalid_current_result_handler)
app.add_exception_handler(RetiredAlgorithmUnavailableError, retired_algorithm_exception_handler)
app.add_exception_handler(ComparisonDomainError, comparison_domain_error_handler)
app.add_exception_handler(SpikeNet2DomainError, spikenet2_domain_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.state.recording_service = RecordingService()
app.state.offline_scientific_preprocessing_service = OfflineScientificPreprocessingService.for_recordings(
    app.state.recording_service
)
app.state.spectral_analysis_service = SpectralAnalysisService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
)
app.state.recording_waveform_service = RecordingWaveformService(
    app.state.recording_service.open_access_session
)
app.state.recording_service.add_delete_listener(
    app.state.recording_waveform_service.invalidate_recording
)
app.state.recording_signal_exporter = RecordingSignalExporter(
    STORAGE_DIR / "signal-exports", recording_storage=app.state.recording_service.storage_dir)
app.state.waveform_playback_service = WaveformPlaybackService(app.state.recording_service)
app.state.audit_service = AuditService()
app.state.event_marker_service = EventMarkerService()
app.state.report_snapshot_service = ReportSnapshotService()
app.state.scientific_compute_coordinator = ScientificComputeCoordinator(
    max_active=min(4, default_scientific_workers())
)
app.state.algorithm_runtime_registry = build_builtin_registry()
app.state.run_service = PersistentRunQueue(
    app.state.recording_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
    algorithm_registry=app.state.algorithm_runtime_registry,
    spectral_analysis=app.state.spectral_analysis_service,
)
app.state.run_worker = RunWorker(app.state.run_service)
app.state.validation_service = ValidationService()
app.state.definition_service = DefinitionService()
app.state.project_service = ProjectService()
app.state.batch_run_service = BatchRunService(app.state.project_service, app.state.run_service)
app.state.result_service = ResultService(app.state.run_service, app.state.validation_service)
app.state.independent_spectral_reference_service = IndependentSpectralReferenceService(
    app.state.recording_service,
    app.state.validation_service,
    spectral_analysis=app.state.spectral_analysis_service,
)
app.state.extension_governance_service = ExtensionGovernanceService()
app.state.algorithm_preset_service = AlgorithmPresetService(
    app.state.algorithm_runtime_registry,
    DATABASE_PATH,
)
app.state.live_filter_service = LiveFilterService()
app.state.live_recording_access_service = LiveRecordingAccessService()
app.state.faa_period_service = FaaPeriodService()
app.state.live_scientific_preprocessing_service = LiveScientificPreprocessingService()
app.state.live_iapf_lock_owner = LiveIapfLockOwner(app.state.live_scientific_preprocessing_service)
app.state.live_analysis_coordinator = LiveAnalysisCoordinator(
    LiveAnalysisAlgorithmRegistry((
        LiveRbpAlgorithm(preprocessor=app.state.live_scientific_preprocessing_service),
        LiveCorticalHaiAlgorithm(preprocessor=app.state.live_scientific_preprocessing_service),
        LiveFaaAlgorithm(preprocessor=app.state.live_scientific_preprocessing_service),
        *[LiveIndividualizedAlgorithm(algorithm_id, app.state.live_scientific_preprocessing_service, app.state.live_iapf_lock_owner)
          for algorithm_id in ("meditation_feedback", "brainbeat_individualized", "fatigue_index")],
        LiveSpectrumAlgorithm("psd", preprocessor=app.state.live_scientific_preprocessing_service),
        LiveSpectrumAlgorithm("stft", preprocessor=app.state.live_scientific_preprocessing_service),
        LiveTopomapAlgorithm("rbp", preprocessor=app.state.live_scientific_preprocessing_service),
        LiveTopomapAlgorithm("psd", preprocessor=app.state.live_scientific_preprocessing_service),
        LiveScalarAlgorithm("iapf", preprocessor=app.state.live_scientific_preprocessing_service),
        LiveScalarAlgorithm("theta_beta", preprocessor=app.state.live_scientific_preprocessing_service),
        LiveScalarAlgorithm("brainbeat", preprocessor=app.state.live_scientific_preprocessing_service),
    )),
    preprocessor=app.state.live_scientific_preprocessing_service,
)
app.state.dynamic_window_service = DynamicWindowService(
    app.state.recording_service,
    app.state.algorithm_runtime_registry,
    enabled_algorithms={
        module.manifest.algorithm_id
        for module in app.state.algorithm_runtime_registry.list()
        if on_demand_algorithm_enabled(
            module.manifest.algorithm_id,
            default_enabled=getattr(module, "on_demand_default_enabled", False),
        )
    },
    compute_coordinator=app.state.scientific_compute_coordinator,
    spectral_analysis=app.state.spectral_analysis_service,
    completed_run_fallback=try_materialize_from_completed_run,
)
app.state.topomap_service = TopomapService(
    app.state.result_service, app.state.run_service, app.state.dynamic_window_service,
)
app.state.result_scalars_service = ResultScalarsService(app.state.dynamic_window_service)
app.state.custom_frequency_inspection_service = CustomFrequencyInspectionService(app.state.dynamic_window_service)
app.state.topomap_3d_service = Topomap3DService()
app.state.connectivity_service = ConnectivityService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
)
app.state.dynamic_connectivity_service = DynamicConnectivityService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.envelope_cap_service = EnvelopeCapService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.gaussian_hmm_service = GaussianHmmService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.microstates_service = MicrostatesService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
)
app.state.specparam_service = SpecparamService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
)
app.state.entropy_service = EntropyService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
)
app.state.pac_service = PacService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.source_localization_service = SourceLocalizationService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
mri_registration_store = MriRegistrationStore(STORAGE_DIR / "individual-source" / "registration")
app.state.mri_registration_service = MriRegistrationService(
    mri_registration_store,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.comparison_service = ComparisonService(
    app.state.recording_service,
    app.state.offline_scientific_preprocessing_service,
    app.state.specparam_service,
    app.state.connectivity_service,
    app.state.source_localization_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.sleep_staging_service = SleepStagingService(
    app.state.recording_service,
    compute_coordinator=app.state.scientific_compute_coordinator,
)
app.state.sleep_microstructure_service = SleepMicrostructureService(
    app.state.recording_service, app.state.sleep_staging_service,
)
app.state.cache_maintenance_service = CacheMaintenanceService(
    app.state.dynamic_window_service, app.state.run_service._offline_window_reuse.artifacts,
    bind_analysis_caches(app),
    inspect_memory_caches=lambda: inspect_analysis_caches(app),
    mri_registration_store=mri_registration_store,
    logs_dir=STORAGE_DIR / "logs",
    temp_exports_dir=app.state.recording_signal_exporter.output_root,
    export_gate=app.state.recording_signal_exporter.gate,
)
app.include_router(recordings_router)
app.include_router(recording_input_selection_router)
app.include_router(preprocessing_router)
app.include_router(signal_preview_router)
app.include_router(signal_export_router)
app.include_router(electrode_locations_router)
app.include_router(playback_router)
app.include_router(audit_router)
app.include_router(events_router)
app.include_router(reports_router)
app.include_router(runs_router)
app.include_router(validations_router)
app.include_router(projects_router)
app.include_router(batch_runs_router)
app.include_router(results_router)
app.include_router(extensions_router)
app.include_router(algorithms_router)
app.include_router(algorithm_presets_router)
app.include_router(live_filters_router)
app.include_router(live_recordings_router)
app.include_router(live_faa_periods_router)
app.include_router(analysis_windows_router)
app.include_router(cache_maintenance_router)
app.include_router(topomap_router)
app.include_router(dynamic_topomap_router)
app.include_router(result_scalars_router)
app.include_router(custom_frequency_inspection_router)
app.include_router(topomap_3d_router)
app.include_router(connectivity_router)
app.include_router(envelope_cap_router)
app.include_router(gaussian_hmm_router)
app.include_router(microstates_router)
app.include_router(sleep_staging_router)
app.include_router(specparam_router)
app.include_router(entropy_router)
app.include_router(pac_router)
app.include_router(source_localization_router)
app.include_router(comparisons_router)
wire_research_workflow(app)
app.state.app_lifecycle = build_app_lifecycle(
    app,
    delete_listeners=(
        (app.state.recording_service, app.state.recording_waveform_service.invalidate_recording),
        (app.state.recording_service, app.state.spikenet2_ied_service.invalidate_recording),
        *((app.state.recording_service, service.invalidate_recording) for service in analysis_cache_services(app)),
    ),
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "brain-platform-backend"}
