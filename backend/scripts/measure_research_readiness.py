"""Targeted spectral and ICA checks on the authorized WPF REF fixture, in disposable storage."""
import argparse
import gc
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import numpy as np
import psutil

from app.scientific import artifact_removal as removal
from app.scientific.artifact_segments import ArtifactRejectionSpec, detect_artifact_segments
from scripts.regression_recording import replay, source_setup


def measure(directory):
    with TemporaryDirectory() as temp:
        try:
            _, arrays, comparisons = replay(directory, Path(temp), algorithms=("psd", "rbp"))
        finally:
            gc.collect()
    assert comparisons["passed"], comparisons["failed"]
    spectral = {}
    for reference in ("REF", "AVG"):
        prefix = f"{reference}/psd/static/"
        density = arrays[prefix + "psd"].reshape(-1)
        frequencies = arrays[prefix + "axis_frequency_hz"]
        check, = [row for row in comparisons["checks"]
                  if row["path"] == prefix + "window-000.psd_uv2_per_hz"]
        denominator = sum(arrays[f"{reference}/rbp/static/{band}_absolute_power"].item()
                          for band in ("delta", "theta", "alpha", "beta", "gamma"))
        spectral[reference] = dict(peak_hz=float(frequencies[np.argmax(density)]),
                                   denominator_uv2=denominator, max_abs=check["max_abs"], max_rel=check["max_rel"])
    timings = {}

    def timed(key, fn, *args, **kwargs):
        start = perf_counter()
        value = fn(*args, **kwargs)
        timings[key] = perf_counter() - start
        return value

    _, labels, rate, sources = timed("read_and_verify", source_setup, directory)
    names = tuple(n + "-AVG" for n in labels)
    values = sources["AVG"][:round(30 * rate)].copy()
    original = values.copy()
    rejection = ArtifactRejectionSpec(policy="annotate")
    segments = timed("bad_segments", detect_artifact_segments, values, rate, names, rejection)
    assert segments == detect_artifact_segments(values, rate, names, rejection)
    spec = removal.ArtifactRemovalSpec(method="ica_infomax", ica_n_components=5)
    fit, classify = removal.fit_extended_infomax, removal.classify_ica_components
    with patch.object(removal, "fit_extended_infomax", side_effect=lambda *a, **kw: timed("fit", fit, *a, **kw)), \
         patch.object(removal, "classify_ica_components", side_effect=lambda *a, **kw: timed("classify", classify, *a, **kw)):
        model = removal.fit_ica_model(values, rate, names, spec, signal_provenance={"analysis_reference": "average"})
    assert model.classifier_status == "ready", model.classifier_unavailable_reason
    decision = replace(spec, ica_exclude_components=(0,))
    result = timed("apply", removal.apply_offline_artifact_removal, values, rate, names, decision, prefitted_ica=model)
    assert result.applied and np.isfinite(result.data_v).all()
    repeated = removal.apply_offline_artifact_removal(values, rate, names, decision, prefitted_ica=model)
    np.testing.assert_array_equal(repeated.data_v, result.data_v)
    np.testing.assert_array_equal(values, original)
    return dict(spectral=spectral, bad_segments=[(s.start_sample, s.end_sample) for s in segments.segments],
                process_peak_working_set_bytes=getattr(psutil.Process().memory_info(), "peak_wset", None),
                classifier=model.classifier_status,
                seconds=timings, scientific_comparison_failures=comparisons["failed"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    print(json.dumps(measure(parser.parse_args().recording), indent=2))
