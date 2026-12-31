"""Project a saved window with its original analysis source and sample bounds."""

from app.services.analysis.runs.run_window_spectrum import RunWindowSpectrum, RunSpectrumError

from .psd_summary import normalize_window_axes
from .result_scalar_inputs import ResultProjectionUnavailable


class RunWindowProjection:
    def __init__(self, run_queue):
        self.spectra = RunWindowSpectrum(run_queue)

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
            try:
                spectrum = self.spectra.load_rbp(run, recording, preview["window"], channels)
            except RunSpectrumError as exc:
                raise ResultProjectionUnavailable(exc.code, str(exc)) from exc
            result["axes"]["frequency_hz"] = spectrum.freqs
            result["axis_units"]["frequency_hz"] = "Hz"
            result["arrays"] = {**result["arrays"], "spectral_psd": spectrum.psd}
            result["array_units"] = {**result["array_units"], "spectral_psd": "V^2/Hz"}
            result["provenance"] = {**(result["provenance"] or {}),
                                    "custom_frequency_projection_source": "verified_run_window_welch"}
        return {"result": result, "channel_order": channels,
                "identity": {"scientific_version": preview.get("scientific_version"),
                             "implementation_identity": preview.get("implementation_version")}}
