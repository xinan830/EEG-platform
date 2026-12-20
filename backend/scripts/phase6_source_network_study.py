"""Offline-only G6 v2 study. Prints anonymous JSON; does not enable product features."""
from pathlib import Path
import json
import sys

import mne
import numpy as np
from scipy.signal import hilbert
from scipy.stats import spearmanr
from threadpoolctl import threadpool_limits

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.scientific.primitives import source_network_connectivity as net
from app.scientific.primitives import source_network_timeseries as src

FS = 64
N = FS * 32
ASSETS = Path(__file__).resolve().parents[1] / "app/assets/source_model"


def projectors(bundle):
    # Exact linear operator from sensor basis, avoiding a new vertex × time SVD per trial.
    n = len(bundle["channel_names"])
    raw = mne.io.RawArray(np.eye(n), bundle["info_proj"], verbose="ERROR")
    raw.apply_proj(verbose="ERROR")
    stc = mne.minimum_norm.apply_inverse_raw(
        raw, bundle["inv_prep"], lambda2=bundle["lambda2"], method="sLORETA",
        pick_ori="normal", prepared=True, verbose="ERROR")
    for idx in bundle["roi_indices"]:
        w = stc.data[idx]
        yield w.T @ w, w.mean(axis=0)


def aggregate(x, operators):
    centered = x - x.mean(axis=1, keepdims=True)
    r, q = np.linalg.qr(centered.T, mode="reduced")[::-1]
    for gram, mean in operators:
        pc = q @ np.linalg.eigh(r @ gram @ r.T)[1][:, -1]
        anchor = mean @ centered
        if pc @ anchor < 0:
            pc *= -1
        yield pc * (anchor.std() / pc.std())


def simulate(gain, scenario, seed):
    rng = np.random.default_rng(seed)
    pair = (4, 3) if scenario == "mirror" else (0, 7)
    signal = net.bandpass_alpha(rng.normal(size=(2, N)), FS)[0]
    a, b = gain[:, pair].T
    if scenario == "mismatch":
        factors = rng.normal(1, .1, len(a))
        a, b = a * factors, b * factors
    x = np.outer(a, signal)
    if scenario != "single":
        x += np.outer(b, signal if scenario == "zero" else hilbert(signal).imag)
    x -= x.mean(axis=0)
    noise = rng.normal(size=x.shape)
    noise -= noise.mean(axis=0)
    snr = 0 if scenario == "low" else 3
    clean = x / x.std() * 10 ** (snr / 20) if scenario != "noise" else 0
    return (clean + noise / noise.std()) * 1e-6, pair


def study(names, montage):
    bundle = src.build_research_forward_and_inverse(names, FS, ASSETS, montage_name=montage)
    operators = list(projectors(bundle))
    gain = bundle["gain_fixed"][:, [i[len(i)//2] for i in bundle["roi_indices"]]]
    iu = np.triu_indices(8, 1)
    for scenario in ("noise", "single", "zero", "lag", "mirror", "low", "mismatch"):
        stats = {method: [] for method in net.LEAKAGE_METHODS}
        for seed in range(400, 420):
            x, pair = simulate(gain, scenario, seed)
            roi = np.stack(list(aggregate(x, operators)))
            if seed == 400 and scenario == "noise":
                reference = src.extract_signed_normal_roi_timeseries(x[:, :128], np.ones(128, bool), bundle)
                np.testing.assert_allclose(np.stack(list(aggregate(x[:, :128], operators))),
                                           reference.roi_data, rtol=1e-6, atol=1e-10)
            for method, results in stats.items():
                _, _, sig = net.circular_shift_fdr_test(roi, FS, leakage=method, seed=seed+10000)
                halves = [net.compute_roi_wpli(part, FS, leakage=method)[iu] for part in np.hsplit(roi, 2)]
                hit = float(sig[pair])
                control = scenario in ("noise", "single", "zero")
                rate = sig[iu].mean() if control else (sig[iu].sum()-hit)/27
                results.append((hit, rate, float(spearmanr(*halves).statistic)))
        for method, results in stats.items():
            print(json.dumps(dict(protocol=net.PROTOCOL_VERSION, channels=len(names), scenario=scenario,
                method=method, mean=np.mean(results, axis=0).tolist(),
                se=(np.std(results, axis=0, ddof=1)/np.sqrt(len(results))).tolist(),
                atlas=bundle["atlas_sha256"]), allow_nan=False), flush=True)


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        study(src.default_19ch_names(), "colin27_1020")
        study(src.STANDARD_64_EEG_CHANNELS, "colin27_1005")
