"""Independent raw-signal expectations; never import production science/runtime."""

from types import SimpleNamespace

import numpy as np

from scripts import recording_audit_reference as ref


BANDS = dict(delta=(1, 4), theta=(4, 8), alpha=(8, 13), beta=(13, 30), gamma=(30, 50))


def schedule(algorithm, mode):
    if mode == "static":
        return [(0, 30)]
    width, first = (20, 20) if algorithm in {"faa", "iapf", "theta_beta", "brainbeat", "brainbeat_individualized"} else (5, 4)
    return [(max(0, end - width), end) for end in range(first, 31)]


def faa_reference(values, fs):
    size = round(2 * fs)
    epochs = [values[i:i + size] for i in range(0, len(values) - size + 1, round(fs))]
    centered = [epoch - epoch.mean(axis=0) for epoch in epochs]
    valid = [epoch for epoch in centered if np.isfinite(epoch).all() and np.max(np.abs(epoch)) <= 150e-6]
    if len(valid) < 10:
        return None, None, None, len(valid), len(epochs)
    density = np.mean([ref.periodogram(epoch, fs) for epoch in valid], axis=0)
    freq = np.fft.rfftfreq(size, 1 / fs)
    left, right = [ref.integrate(freq, row, 8, 13) for row in density]
    return float(np.log(right) - np.log(left)), left, right, len(valid), len(epochs)


def posterior_signals(values, labels):
    pz = values[:, labels.index("Pz"):labels.index("Pz") + 1]
    if "Oz" in labels:
        return np.column_stack((pz, values[:, labels.index("Oz")]))
    if "O1" in labels and "O2" in labels:
        virtual = (values[:, labels.index("O1")] + values[:, labels.index("O2")]) / 2
        return np.column_stack((pz, virtual))
    return pz


def check_quality(path, evidence, clean, total, checks):
    # Structured RBP evidence names Welch epochs explicitly; scalar algorithms
    # retain the common segment names. Validate either contract, not a fallback.
    clean_key, total_key = (("clean_epochs", "total_epochs") if "clean_epochs" in evidence
                            else ("clean_segments", "total_segments"))
    checks.exact(path + ".clean_segments", evidence[clean_key], clean)
    checks.exact(path + ".total_segments", evidence[total_key], total)
    if "clean_ratio" in evidence:
        checks.numeric(path + ".clean_ratio", evidence["clean_ratio"], clean / total)
    else:
        checks.numeric(path + ".signal_quality", evidence["signal_quality"], clean / total)


def check_spectrum(path, evidence, freq, density, checks, *, rbp=False):
    checks.numeric(path + ".frequencies_hz", evidence["frequencies_hz"], freq, rtol=0, atol=0)
    checks.numeric(path + ".psd_uv2_per_hz", evidence["psd_uV2_per_hz"],
                   density[0] * 1e12, atol=1e-10)
    bands = {key: value for key, value in BANDS.items() if key != "gamma"}
    powers = {name: ref.integrate(freq, density[0], *edges) * 1e12
              for name, edges in bands.items()}
    checks.tree(path + ".band_power", evidence["band_power"], powers)
    total = sum(powers.values())
    checks.tree(path + ".relative_band_power", evidence["relative_band_power"],
                {name: value / total for name, value in powers.items()})


def iapf_fit_input(path, values, fs, freq, density, checks):
    """Verify the NumPy FFT independently before a roundoff-sensitive nonlinear fit."""
    from scipy.signal import periodogram

    size, step = round(4 * fs), round(2 * fs)
    epochs = [values[i:i + size] for i in range(0, len(values) - size + 1, step)]
    clean = np.stack([epoch.T for epoch in epochs if ref.clean(epoch)])
    grid, spectra = periodogram(np.ascontiguousarray(clean), fs, window="hann", axis=-1)
    band = (grid >= 1) & (grid <= 30)
    expected = np.maximum(spectra[:, :, band].mean(axis=0), 1e-20)
    checks.numeric(path + ".fft_grid", grid[band], freq, atol=0, rtol=0)
    checks.numeric(path + ".fft_density", expected, density, atol=1e-22)
    return expected


def check_virtual_posterior(path, evidence, kind, fs, checks):
    """Pz + virtual Oz has a time-domain derivation, not a single-electrode request."""
    pz, left, right = [f"{site}-{kind}" for site in ("Pz", "O1", "O2")]
    channels = [pz, f"virtual_Oz({left}+{right})"]
    checks.exact(path + ".sfreq_hz", evidence["sfreq_hz"], fs)
    checks.exact(path + ".channels", evidence["channels"], channels)
    checks.exact(path + ".source_channels", evidence["source_channels"], [pz, left, right])
    checks.exact(path + ".psd_unit", evidence["units"]["psd"], "V^2/Hz")
    checks.exact(path + ".policy", evidence["quality"]["policy"], "strict")
    checks.tree(path + ".filter_contract", evidence["filter_contract"], dict(
        bandpass_hz=[1, 50], notch_hz=50, preprocessing_phase="zero_phase",
        preprocessing_scope="configured_continuous_before_slice"))
    checks.tree(path + ".welch_contract", evidence["welch_contract"], dict(
        welch_segment_s=4, welch_step_s=2, welch_segment_overlap=.5,
        welch_window="hann", welch_scaling="density"))
    roi = evidence["posterior_roi"]
    for key, expected in dict(roi_mode="posterior_roi_pz_virtual_oz", roi_channels=channels,
                              source_channels=[pz, left, right], virtual_oz_sources=[left, right],
                              virtual_oz_method="time_domain_mean_0.5*(O1+O2)",
                              psd_aggregation="linear_psd_mean").items():
        checks.exact(path + ".posterior_roi." + key, roi[key], expected)


def check_extensions(path, point, algorithm, freq, density, checks, *, iapf_spectrum=None):
    official = point["official"]
    if algorithm == "iapf":
        expected = ref.iapf_specparam_details(freq, density)
        for name, value in expected.items():
            if name != "value":
                checks.tree(path + ".iapf." + name, official["iapf_evidence"][name], value)
    elif algorithm == "band_ratio":
        evidence = official["band_ratio_evidence"]
        for name, edges in (("numerator", (4, 8)), ("denominator", (13, 30))):
            checks.exact(path + f".{name}_band_hz", evidence[f"{name}_band_hz"], list(edges))
            checks.numeric(path + f".{name}_power_v2", evidence[f"{name}_power_v2"],
                           ref.integrate(freq, density[0], *edges), atol=1e-22)
    elif algorithm in {"theta_beta", "brainbeat", "brainbeat_individualized"}:
        peak = ref.iapf_specparam(*iapf_spectrum) if algorithm == "brainbeat_individualized" else None
        evidence = official[("brainbeat" if algorithm.startswith("brainbeat") else algorithm) + "_evidence"]
        checks.tree(path + ".iapf_hz", evidence["iapf_hz"], peak)
        if algorithm == "theta_beta":
            checks.exact(path + ".frequency_mode", evidence["frequency_mode"], "standard")
            theta, beta = [4, 8], [13, 30]
            checks.exact(path + ".theta_range_hz", evidence["theta_range_hz"], theta)
            checks.exact(path + ".beta_range_hz", evidence["beta_range_hz"], beta)
            for name, edges in (("theta", theta), ("beta", beta)):
                checks.numeric(path + f".{name}_power_uv2", evidence[f"{name}_power_uv2"],
                               ref.integrate(freq, density[0], *edges) * 1e12)


def stft_reference(values, fs, low, high):
    size = round(4 * fs)
    full = np.fft.rfftfreq(size, 1 / fs)
    mask = (full >= low) & (full <= high)
    epochs = [values[i:i + size] for i in range(0, len(values) - size + 1, round(fs))]
    valid = [ref.clean(epoch) for epoch in epochs]
    rows = [ref.periodogram(epoch, fs)[0, mask] if good else np.full(mask.sum(), np.nan)
            for epoch, good in zip(epochs, valid)]
    linear = np.asarray(rows)
    db = 10 * np.log10(np.maximum(linear * 1e12, np.finfo(float).tiny))
    return full[mask], 2 + np.arange(len(rows), dtype=float), linear, db, valid


def check_stft(path, point, evidence, arrays, values, fs, start, dynamic, gate, checks):
    frequency, times, linear, db, valid = stft_reference(values, fs, 1, 50)
    quality = "clean" if all(valid) else "partial" if any(valid) else "gate_failed"
    if dynamic:
        padded = np.full((2, len(frequency)), np.nan)
        padded_db = padded.copy()
        if gate:
            padded[:len(linear)], padded_db[:len(db)] = linear, db
        linear, db = padded, padded_db
        quality = "clean" if gate and all(valid) else "gate_failed"
    checks.exact(path + ".quality", point["quality"] if dynamic else point["quality"]["status"], quality)
    checks.numeric(path + ".power_linear", arrays["power_linear"], linear, atol=1e-22)
    checks.numeric(path + ".power_db", arrays["power_db"], db, atol=1e-8)
    if not dynamic:
        checks.numeric(path + ".time_centers", arrays["axis_time_center_s"], times + start, rtol=0, atol=0)
    if gate:
        quality_rows = evidence["source_quality"]
        checks.exact(path + ".clean_windows", quality_rows["clean_windows"], sum(valid))
        checks.exact(path + ".bad_windows", quality_rows["bad_windows"], len(valid) - sum(valid))
        checks.exact(path + ".inner_total", quality_rows["total_windows"], len(valid))
        checks.exact(path + ".quality_rows", len(quality_rows["windows"]), len(valid))
        for index, (row, good) in enumerate(zip(quality_rows["windows"], valid)):
            checks.exact(path + f".row-{index}.status", row["status"], "clean" if good else "bad")
            checks.exact(path + f".row-{index}.start", row["start_s"], start + index)
            checks.exact(path + f".row-{index}.end", row["end_s"], start + index + 4)
    # Static STFT retains clean rows with partial quality and no failure.
    return gate and (all(valid) if dynamic else any(valid))


def check_frame(path, point, start, end, fs, structured, checks):
    if structured:
        checks.exact(path + ".start_s", point["start_s"], start)
        checks.exact(path + ".end_s", point["end_s"], end)
        checks.exact(path + ".start_sample", point["start_sample"], round(start * fs))
        checks.exact(path + ".end_sample", point["end_sample"], round(end * fs))
    else:
        checks.exact(path + ".start_s", point["window_start_s"], start)
        checks.exact(path + ".end_s", point["window_end_s"], end)
        checks.exact(path + ".time_s", point["time_s"], end)


def validate_scenario(key, snapshot, arrays, source, labels, fs, checks, cache):
    kind, algorithm, mode = key.split("/")
    dynamic, structured = mode == "dynamic", algorithm in {"psd", "stft", "rbp"}
    bounds = schedule(algorithm, mode)
    high, notch = 50, 50
    output_high = 30 if algorithm in {"iapf", "brainbeat", "brainbeat_individualized"} else 50
    roles = ["F3", "F4"] if algorithm == "faa" else ["Fz", "Pz"] if algorithm in {"brainbeat", "brainbeat_individualized"} else ["Fz"]
    selected = [f"{role}-{kind}" for role in roles]
    checks.exact(key + ".channel_order", snapshot["channels"]["channels"], selected)
    checks.exact(key + ".role_mapping", snapshot["channels"]["analysis_montage"]["outputs"],
                 [dict(role=role, output=channel, unit="V") for role, channel in zip(roles, selected)])
    cache_key = (kind, high)
    if cache_key not in cache:
        cache[cache_key] = ref.filtered(source, fs, 1, high, notch)
    prepared = cache[cache_key][:, [labels.index(role) for role in roles]]
    posterior = posterior_signals(cache[cache_key], labels) if algorithm in {"iapf", "brainbeat_individualized"} else None
    virtual_roi = algorithm == "iapf" and "Oz" not in labels and {"O1", "O2"}.issubset(labels)
    if algorithm == "iapf":
        prepared = posterior
    result = snapshot["result"]["structured" if structured else "metric"]
    points = result["windows" if structured else "series"] if dynamic else [result]
    checks.exact(key + ".point_count", len(points), len(bounds))
    checks.exact(key + ".requested", snapshot["requested_range"], dict(start_s=0, end_s=30))
    checks.exact(key + ".actual", snapshot["actual_range"], dict(start_s=0, end_s=30))
    if algorithm == "faa":
        checks.exact(key + ".filters", snapshot["filters"]["software_bandpass"], [1, 50])
    else:
        checks.exact(key + ".filters", snapshot["filters"]["bandpass_hz"], [1, high])
    checks.exact(key + ".notch", snapshot["filters"]["notch_hz"], notch)
    if dynamic and not structured:
        checks.numeric(key + ".metric_time_s", arrays["metric_time_s"], [end for _, end in bounds], rtol=0, atol=0)
    if algorithm in {"psd", "stft"}:
        frequency = np.fft.rfftfreq(round(4 * fs), 1 / fs)
        frequency = frequency[(frequency >= 1) & (frequency <= high)]
        checks.numeric(key + ".frequency_axis", arrays["axis_frequency_hz"], frequency, rtol=0, atol=0)
        if dynamic and algorithm == "stft":
            checks.numeric(key + ".inner_time_axis", arrays["axis_time_center_s"], [2, 3], rtol=0, atol=0)
    for index, (point, (start, end)) in enumerate(zip(points, bounds)):
        path = f"{key}/window-{index:03d}"
        if dynamic:
            check_frame(path, point, start, end, fs, structured, checks)
        else:
            checks.exact(path + ".actual", point["actual_range"], dict(start_s=start, end_s=end))
        if algorithm == "stft":
            target_start, target_end = round(start * fs), round(end * fs)
            context = int(np.ceil(max(2.0, 3.0) * fs))
            read_start, read_end = max(0, target_start - context), min(len(source), target_end + context)
            bounded = ref.filtered(
                source[read_start:read_end], fs, 1, high, notch,
            )[:, [labels.index(role) for role in roles]]
            values = bounded[target_start - read_start:target_end - read_start]
        else:
            values = prepared[round(start * fs):round(end * fs)]
        evidence = snapshot["result"]["window_evidence"][index] if dynamic and structured else point
        scalar_value = None
        if algorithm == "faa":
            scalar_value, left, right, clean, total = faa_reference(values, fs)
            gate = scalar_value is not None
            check_quality(path, point["source_quality"], clean, total, checks)
            detail = point["official"]["faa_evidence"]
            for name, expected in (("p_f3", left), ("p_f4", right)):
                if expected is None:
                    checks.exact(path + "." + name, detail[name], None)
                else:
                    checks.numeric(path + "." + name, detail[name], expected, atol=1e-22)
            checks.exact(path + ".preprocessing_scope", detail["preprocessing_scope"], "whole_recording_before_window_slice")
            checks.exact(path + ".preprocessing_range", detail["preprocessing_range_s"],
                         dict(start_s=0, end_s=len(source) / fs))
        else:
            annotated = algorithm in {"psd", "rbp"}
            freq, density, clean, total = ref.welch(
                values, fs, 1, output_high, annotate_artifacts=annotated,
            )
            gate = freq is not None
            quality = evidence["source_quality"]
            if not quality and not gate:
                quality = point["failure"]["detail"]
            if algorithm != "stft" or not gate:
                check_quality(path, quality, clean, total, checks)
            if gate and algorithm == "iapf":
                # The persisted fit carries the ROI mean in V²/Hz, not the first sensor's µV²/Hz.
                checks.numeric(path + ".observed_hz", arrays["axis_iapf_fit_observed_frequency_hz"],
                               freq, rtol=0, atol=0)
                observed = arrays["iapf_fit_psd_v2_per_hz"]
                checks.numeric(path + ".roi_psd", observed[index] if dynamic else observed,
                               np.maximum(density.mean(axis=0), 1e-20), atol=1e-22)
                density = iapf_fit_input(path, values, fs, freq, density, checks)
                if virtual_roi:
                    check_virtual_posterior(path, evidence["spectral_evidence"], kind, fs, checks)
                    checks.tree(path + ".official_roi", point["official"]["iapf_evidence"]["posterior_roi"],
                                evidence["spectral_evidence"]["posterior_roi"])
            if gate and algorithm != "stft" and not virtual_roi:
                check_spectrum(path, evidence["spectral_evidence"], freq, density, checks, rbp=algorithm == "rbp")
            if algorithm == "psd":
                expected = density[0] if gate else np.full(len(frequency), np.nan)
                shares = ref.shares(freq, density) if gate else np.full(5, np.nan)
                for name, expected_array in (("psd", expected), ("band_share", shares)):
                    actual = arrays[name][index] if dynamic else arrays[name]
                    expected_array = np.asarray(expected_array)[None, :]
                    checks.numeric(path + "." + name, actual,
                                   expected_array, atol=1e-22 if name == "psd" else 1e-12)
            elif algorithm == "stft":
                window_arrays = {name: array[index] if dynamic and name in {"power_linear", "power_db"} else array
                                 for name, array in arrays.items()}
                gate = check_stft(path, point, evidence, window_arrays, values, fs, start, dynamic, gate, checks)
            elif algorithm == "rbp":
                shares = ref.shares(freq, density) if gate else [None] * 5
                expected = dict(zip(BANDS, shares))
                for name, value in expected.items():
                    actual = arrays[name][index] if dynamic else arrays[name]
                    checks.numeric(path + "." + name, actual, [value] if value is not None else [np.nan])
                powers = {name: ref.integrate(freq, density[0], *edges) * 1e12
                          for name, edges in BANDS.items()} if gate else {}
                for name, value in powers.items():
                    actual = arrays[f"{name}_absolute_power"][index] if dynamic else arrays[f"{name}_absolute_power"]
                    checks.numeric(path + "." + name + "_absolute_power", actual, [value])
            elif gate:
                config = SimpleNamespace(low_hz=8, high_hz=13, numerator_low_hz=4, numerator_high_hz=8,
                                         denominator_low_hz=13, denominator_high_hz=30, frequency_mode="standard")
                roi_spectrum = ref.welch(posterior[round(start * fs):round(end * fs)], fs, 1, 30)[:2] if posterior is not None else None
                if algorithm == "iapf":
                    roi_spectrum = freq, density
                scalar_value = ref.scalar(algorithm, freq, density, config, iapf_spectrum=roi_spectrum)
                gate = scalar_value is not None
                if gate:
                    check_extensions(path, point, algorithm, freq, density, checks, iapf_spectrum=roi_spectrum)
        if not structured:
            actual = point["output"]["value"]
            if scalar_value is None:
                checks.exact(path + ".value", actual, None)
            else:
                checks.numeric(path + ".value", actual, scalar_value)
            checks.numeric(path + ".artifact_value", arrays["metric_values" if dynamic else "metric_value"][index],
                           np.nan if scalar_value is None else scalar_value)
        expected_quality = ("partial" if clean < total and algorithm in {"psd", "rbp"} else "clean") if gate else (
            "unavailable" if algorithm in {"iapf", "brainbeat_individualized"} and freq is not None else "gate_failed")
        if algorithm != "stft":
            checks.exact(path + ".quality", point["quality"] if dynamic and structured else point["quality"]["status"], expected_quality)
        checks.exact(path + ".has_failure", point["failure"] is not None, not gate)
        if dynamic:
            state = "Rejected" if not gate else "Partial" if end - start < 5 and algorithm != "faa" else "Complete"
            if algorithm in {"iapf", "brainbeat_individualized"} and not gate and freq is not None:
                state = "Unavailable"
            checks.exact(path + ".state", point["state" if structured else "analysis_state"], state)
        coordinate = evidence.get("extensions", {}).get("sample_coordinate") if dynamic and structured else point["official"].get("sample_coordinate")
        checks.exact(path + ".coordinate", coordinate, dict(coordinate_system="recording_relative_sample",
                     sfreq_hz=fs, sample_range=dict(start_sample=round(start * fs), end_sample=round(end * fs), half_open=True)))
        if gate and algorithm != "faa" and not virtual_roi:
            typed = (evidence["calculation_trace"] if algorithm == "stft" else evidence["spectral_evidence"]).get("typed_source_request", {})
            expected = dict(roles=roles if algorithm.startswith("brainbeat") else selected, channel_order=selected,
                            start_sample=round(start * fs), end_sample=round(end * fs), sfreq_hz=fs,
                            filter_low_hz=1., filter_high_hz=float(high), output_low_hz=1., output_high_hz=float(output_high),
                            notch_hz=notch, preprocessing_scope=(
                                "bounded_window_with_finite_context" if algorithm == "stft"
                                else "configured_continuous_before_slice"
                            ),
                            quality_policy="per_channel_annotation" if algorithm in {"psd", "rbp"} else "strict",
                            signal_input_unit="V", algorithm_density_unit="V^2/Hz", service_density_unit="uV^2/Hz",
                            representation="spectrogram" if algorithm == "stft" else "spectrum")
            if algorithm == "iapf":
                roi_channels = point["official"]["iapf_evidence"]["posterior_roi"]["source_channels"]
                expected.update(roles=roi_channels, channel_order=roi_channels)
            source_identity = snapshot["channels"]["signal_source"]
            expected.update(montage_id=source_identity["montage_id"],
                            montage_fingerprint=source_identity.get("montage_fingerprint") or source_identity["snapshot_sha256"])
            checks.tree(path + ".typed_source_request", typed, expected)
