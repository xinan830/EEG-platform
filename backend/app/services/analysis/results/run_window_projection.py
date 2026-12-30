"""Project a saved window with its original analysis source and sample bounds."""

from app.algorithm_runtime.offline_execution import scientific_cache_configuration_sha256, scientific_cache_key
from app.algorithms.rbp.frame import load_rbp_spectrum
from app.models.official_algorithm_run import OfficialAlgorithmRunConfig
from app.models.run import RunCreateRequest
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.analysis.shared_spectrum import PreparedSpectra
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinatorClosed

from .psd_summary import normalize_window_axes
from .result_scalar_inputs import ResultProjectionUnavailable


class RunWindowProjection:
    def __init__(self, run_queue):
        self.runs = run_queue
        self.spectra = PreparedSpectra()

    def payload(self, run, preview, recording, *, needs_rbp_spectrum: bool):
        result = {
            "arrays": preview.get("arrays") or {},
            "array_units": preview.get("array_metadata") or {},
            "evidence": preview.get("evidence"),
            "provenance": preview.get("provenance"),
            "axes": normalize_window_axes(preview),
            "axis_units": {name: metadata.get("unit") for name, metadata in
                           (preview.get("axis_metadata") or {}).items() if isinstance(metadata, dict)},
            "quality": preview.get("quality"),
        }
        channels = list(((run.result_summary or {}).get("structured") or {}).get("channel_order") or [])
        if needs_rbp_spectrum:
            spectrum = self._rbp_spectrum(run, recording, preview["window"], channels)
            result["axes"]["frequency_hz"] = spectrum.freqs
            result["axis_units"]["frequency_hz"] = "Hz"
            result["arrays"] = {**result["arrays"], "spectral_psd": spectrum.psd}
            result["array_units"] = {**result["array_units"], "spectral_psd": "V^2/Hz"}
            result["provenance"] = {**(result["provenance"] or {}),
                                    "custom_frequency_projection_source": "verified_run_window_welch"}
        return {"result": result, "channel_order": channels,
                "identity": {"scientific_version": preview.get("scientific_version"),
                             "implementation_identity": preview.get("implementation_version")}}

    def _rbp_spectrum(self, run, recording, window, channels):
        request = RunCreateRequest(
            recording_id=run.recording_id, analysis_type=run.analysis_type, config=run.config,
            definition_id=run.definition_id, definition_version=run.definition_version,
        )
        base = self.runs.base
        try:
            recording = base._recording_for_request(request, recording)
            resolved = base._resolve_request(request, recording)
            cache_key = scientific_cache_key(
                source_sha256=recording.source_sha256, definition_sha256=resolved["definition_sha256"],
                config_sha256=scientific_cache_configuration_sha256(resolved["config"], resolved["scientific_context"]),
                implementation_build=run.implementation_version, actual_range=resolved["actual_range"],
            )
            if cache_key != run.cache_key or resolved["channel_mapping"] != run.channel_mapping:
                raise ValueError("源记录、导联或分析配置与全段结果不一致。")
        except (KeyError, OSError, ValueError) as exc:
            raise ResultProjectionUnavailable(
                "TOPOMAP_SOURCE_CONTEXT_INVALID", "无法核实原 RBP 结果的计算来源。请重新计算。",
            ) from exc

        config = OfficialAlgorithmRunConfig.model_validate(resolved["config"])
        start_sample, end_sample = window["start_sample"], window["end_sample"]

        def compute():
            with self.runs.compute_coordinator.acquire("interactive"):
                context = _RecordingAlgorithmContext(
                    self.runs.recordings, recording, preprocessing=config.preprocessing,
                    spectral_analysis=self.runs.spectral_analysis,
                )
                try:
                    spectrum = load_rbp_spectrum(context, start_sample / context.sfreq_hz,
                                                 end_sample / context.sfreq_hz, channels, notch_hz=config.notch_hz)
                    context.validate_source_identity()
                    if spectrum.gate_failed or spectrum.evidence.get("channels") != channels:
                        raise ValueError("当前频谱未通过质量或导联顺序校验。")
                    return spectrum
                finally:
                    context.close()

        try:
            return self.spectra.estimate((run.recording_id, cache_key, start_sample, end_sample), compute, None)
        except (KeyError, OSError, ValueError, ScientificComputeCoordinatorClosed) as exc:
            raise ResultProjectionUnavailable(
                "RBP_WINDOW_SPECTRUM_UNAVAILABLE", "无法取得原 RBP 时间窗的频谱。", {"reason": str(exc)},
            ) from exc
