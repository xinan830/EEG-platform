"""Simulation helpers for multi-seed, multi-orientation, and multi-conductivity source validation."""

from __future__ import annotations

import copy

import mne
from mne.io.constants import FIFF
import numpy as np

from app.scientific.primitives.source_forward_inverse import (
    DEFAULT_DEPTH,
    DEFAULT_SNR,
    _solve_template_sloreta_unchecked,
)
from app.scientific.primitives.source_geometry import STANDARD_19_EEG_CHANNELS


def select_distributed_dipoles(
    src_rr_head: np.ndarray,
    lh_nuse: int,
    active_mask: np.ndarray,
) -> list[dict[str, object]]:
    """Select 30 distributed cortical dipoles (3 per region x 5 regions x 2 hemispheres)."""
    specs = [
        ("frontal", "lh", lambda p: p[0] < -0.02 and p[1] > 0.02 and p[2] > 0.02),
        ("frontal", "rh", lambda p: p[0] > 0.02 and p[1] > 0.02 and p[2] > 0.02),
        ("central", "lh", lambda p: p[0] < -0.02 and -0.02 < p[1] < 0.025 and p[2] > 0.04),
        ("central", "rh", lambda p: p[0] > 0.02 and -0.02 < p[1] < 0.025 and p[2] > 0.04),
        ("temporal", "lh", lambda p: p[0] < -0.045 and -0.03 < p[1] < 0.02),
        ("temporal", "rh", lambda p: p[0] > 0.045 and -0.03 < p[1] < 0.02),
        ("parietal", "lh", lambda p: p[0] < -0.02 and -0.06 < p[1] < -0.02 and p[2] > 0.03),
        ("parietal", "rh", lambda p: p[0] > 0.02 and -0.06 < p[1] < -0.02 and p[2] > 0.03),
        ("occipital", "lh", lambda p: p[0] < -0.015 and p[1] < -0.050),
        ("occipital", "rh", lambda p: p[0] > 0.015 and p[1] < -0.050),
    ]
    selected: list[dict[str, object]] = []
    used: set[int] = set()
    for region, hemi, pred in specs:
        start, end = (0, lh_nuse) if hemi == "lh" else (lh_nuse, len(src_rr_head))
        cands = [i for i in range(start, end) if active_mask[i] and pred(src_rr_head[i]) and i not in used]
        if len(cands) < 3:
            raise RuntimeError(f"Insufficient active dipole candidates for {hemi}_{region}: {len(cands)}")
        radii = np.array([np.linalg.norm(src_rr_head[i]) for i in cands])
        order = np.argsort(radii)
        picks = [
            (int(cands[order[-1]]), True),
            (int(cands[order[max(0, len(order) - 1 - max(1, len(order) // 8))]]), True),
            (int(cands[order[len(order) // 3]]), False),
        ]
        for idx, (vertex, superficial) in enumerate(picks):
            used.add(vertex)
            selected.append({
                "name": f"{hemi}_{region}_{idx}",
                "hemi": hemi,
                "vertex": vertex,
                "superficial": superficial,
            })
    return selected


def simulate_sensor_eeg(
    gain_surf: np.ndarray,
    vertex_idx: int,
    snr: float,
    rng: np.random.Generator,
    *,
    orientation: str = "normal",
    sfreq_hz: float = 250.0,
    n_times: int = 125,
) -> tuple[np.ndarray, float]:
    """Simulate (n_times, n_channels) EEG in Volts at sfreq_hz for normal, oblique_45, or tangential dipole."""
    t = np.arange(n_times, dtype=np.float64) / float(sfreq_hz)
    wave = np.sin(2.0 * np.pi * 10.0 * t) * 5e-6
    col_t1 = gain_surf[:, 3 * vertex_idx]
    col_n = gain_surf[:, 3 * vertex_idx + 2]
    if orientation == "normal":
        lead = col_n
    elif orientation == "oblique_45":
        lead = 0.7071067811865476 * col_n + 0.7071067811865476 * col_t1
    elif orientation == "tangential":
        lead = col_t1
    else:
        raise ValueError(f"Unsupported dipole orientation: {orientation}")

    clean = np.outer(wave, lead)
    sig_rms = float(np.sqrt(np.mean(clean * clean)))
    noise_std = sig_rms / max(float(snr), 1e-6)
    noise = rng.normal(0.0, noise_std, size=clean.shape)
    return clean + noise, noise_std


def build_jittered_montage_info(rng: np.random.Generator) -> mne.Info:
    """Create EEG Info with 5 mm tangential scalp jitter preserving fiducials and frame."""
    info_orig = mne.create_info(list(STANDARD_19_EEG_CHANNELS), 250.0, "eeg")
    montage = mne.channels.make_standard_montage("colin27_1020")
    info_orig.set_montage(montage)

    pos_dict = montage.get_positions()
    ch_pos = {k: pos_dict["ch_pos"][k].copy() for k in STANDARD_19_EEG_CHANNELS}
    center = np.mean(list(ch_pos.values()), axis=0)
    for k in ch_pos:
        r_hat = ch_pos[k] - center
        r_hat /= max(float(np.linalg.norm(r_hat)), 1e-12)
        delta = rng.normal(0.0, 1.0, size=3)
        delta -= float(np.dot(delta, r_hat)) * r_hat
        delta /= max(float(np.linalg.norm(delta)), 1e-12)
        ch_pos[k] = ch_pos[k] + delta * 0.005

    perturbed = mne.channels.make_dig_montage(
        ch_pos=ch_pos,
        nasion=pos_dict["nasion"],
        lpa=pos_dict["lpa"],
        rpa=pos_dict["rpa"],
        coord_frame=pos_dict["coord_frame"],
    )
    info_j = mne.create_info(list(STANDARD_19_EEG_CHANNELS), 250.0, "eeg")
    info_j.set_montage(perturbed)
    max_shift_m = max(
        float(np.linalg.norm(info_orig["chs"][i]["loc"][:3] - info_j["chs"][i]["loc"][:3]))
        for i in range(len(STANDARD_19_EEG_CHANNELS))
    )
    if not (0.004 <= max_shift_m <= 0.006):
        raise RuntimeError(f"Expected ~5mm jitter, got {max_shift_m * 1000:.2f} mm")
    return info_j


def build_bem_skull_conductivity_gain(src, bem, trans, skull_sigma: float) -> np.ndarray:
    """Build realistic 3-layer BEM forward with perturbed skull conductivity."""
    info = mne.create_info(list(STANDARD_19_EEG_CHANNELS), 250.0, "eeg")
    info.set_montage("colin27_1020")
    surfs = copy.deepcopy(bem["surfs"])
    for surf in surfs:
        if int(surf["id"]) == int(FIFF.FIFFV_BEM_SURF_ID_SKULL):
            surf["sigma"] = float(skull_sigma)
    bem_perturbed = mne.make_bem_solution(surfs, verbose="ERROR")
    fwd = mne.make_forward_solution(
        info, trans=trans, src=src, bem=bem_perturbed, eeg=True, meg=False, mindist=5.0, n_jobs=1, verbose="ERROR"
    )
    fwd_surf = mne.convert_forward_solution(fwd, surf_ori=True, force_fixed=False, use_cps=True, copy=True, verbose="ERROR")
    return np.asarray(fwd_surf["sol"]["data"], dtype=np.float64)


def build_jittered_gain(src, bem, trans, rng: np.random.Generator) -> np.ndarray:
    """Build BEM surface-oriented forward with 5 mm tangential scalp electrode jitter."""
    info_j = build_jittered_montage_info(rng)
    fwd = mne.make_forward_solution(
        info_j, trans=trans, src=src, bem=bem, eeg=True, meg=False, mindist=5.0, n_jobs=1, verbose="ERROR"
    )
    fwd_surf = mne.convert_forward_solution(fwd, surf_ori=True, force_fixed=False, use_cps=True, copy=True, verbose="ERROR")
    return np.asarray(fwd_surf["sol"]["data"], dtype=np.float64)


def build_sphere_forward(
    src,
    trans,
    skull_sigma: float,
    *,
    jitter_rng: np.random.Generator | None = None,
) -> tuple[np.ndarray, dict[int, int], np.ndarray]:
    """Build an independent four-layer analytical sphere forward model."""
    if jitter_rng is None:
        info = mne.create_info(list(STANDARD_19_EEG_CHANNELS), 250.0, "eeg")
        info.set_montage("colin27_1020")
    else:
        info = build_jittered_montage_info(jitter_rng)
    sphere = mne.make_sphere_model(
        r0=(0.0, -0.015, 0.02), head_radius=0.11, info=info,
        relative_radii=(0.90, 0.92, 0.97, 1.0),
        sigmas=(0.33, 1.0, skull_sigma, 0.33),
        verbose="ERROR",
    )
    fwd = mne.make_forward_solution(
        info, trans=trans, src=src, bem=sphere, eeg=True, meg=False, mindist=5.0, n_jobs=1, verbose="ERROR"
    )
    fwd_surf = mne.convert_forward_solution(fwd, surf_ori=True, force_fixed=False, use_cps=True, copy=True, verbose="ERROR")
    lh_sv = np.asarray(fwd_surf["src"][0]["vertno"], dtype=np.int32)
    rh_sv = np.asarray(fwd_surf["src"][1]["vertno"], dtype=np.int32)
    lh_orig = int(src[0]["nuse"])
    g_s = np.asarray(fwd_surf["sol"]["data"], dtype=np.float64)
    vmap: dict[int, int] = {int(v): i for i, v in enumerate(lh_sv)}
    offset = len(lh_sv)
    for i, v in enumerate(rh_sv):
        vmap[lh_orig + int(v)] = offset + i

    active = np.zeros(lh_orig + int(src[1]["nuse"]), dtype=bool)
    for v_inv, vs in vmap.items():
        if float(np.linalg.norm(g_s[:, 3 * vs + 2])) > 1e-6:
            active[v_inv] = True
    return g_s, vmap, active


def evaluate_condition(
    *,
    dipoles: list[dict[str, object]],
    fwd_gains_by_seed: np.ndarray | list[np.ndarray],
    sim_vertex_map: dict[int, int] | None,
    bundle: dict[str, object],
    snr: float,
    loose: float,
    method: str,
    seeds: list[int],
    orientation: str = "normal",
    noise_cov_mode: str = "ad_hoc_diagonal",
) -> dict[str, object]:
    """Run multi-seed dipole matrix and compute DLE, SD, hemisphere accuracy, and failures."""
    src_rr_head = np.asarray(bundle["src_rr_head"], dtype=np.float64)
    lh_nuse = int(bundle["lh_nuse"])
    dle_list: list[float] = []
    sd_list: list[float] = []
    hemi_hits = 0
    failures = 0
    total = len(seeds) * len(dipoles)
    trials: list[dict[str, object]] = []

    for seed_idx, seed in enumerate(seeds):
        rng = np.random.default_rng(seed)
        fwd_gain = fwd_gains_by_seed[seed_idx] if isinstance(fwd_gains_by_seed, list) else fwd_gains_by_seed
        for dip in dipoles:
            v_inv = int(dip["vertex"])
            v_sim = v_inv if sim_vertex_map is None else sim_vertex_map[v_inv]
            data_v, noise_std = simulate_sensor_eeg(fwd_gain, v_sim, snr, rng, orientation=orientation)
            noise_cov = None
            if noise_cov_mode == "empirical_shrunk":
                noise_base = rng.normal(0.0, noise_std, size=(240, data_v.shape[1]))
                emp = np.cov(noise_base.T)
                noise_cov = 0.85 * emp + 0.15 * np.diag(np.diag(emp))
            try:
                res = _solve_template_sloreta_unchecked(
                    data_v, 250.0, STANDARD_19_EEG_CHANNELS,
                    loose=loose, depth=DEFAULT_DEPTH, snr=DEFAULT_SNR,
                    noise_cov=noise_cov, noise_cov_source=noise_cov_mode,
                    method=method, fwd_bundle=bundle,
                )
                mean_act = np.mean(res.scores, axis=1)
                peak_idx = int(np.argmax(mean_act))
                hemi_match = ("lh" if peak_idx < lh_nuse else "rh") == dip["hemi"]
                hemi_hits += int(hemi_match)
                dle_list.append(float(np.linalg.norm(src_rr_head[peak_idx] - src_rr_head[v_inv]) * 1000.0))
                dists_mm = np.linalg.norm(src_rr_head - src_rr_head[v_inv], axis=1) * 1000.0
                w = mean_act * mean_act
                sd_list.append(float(np.sqrt(np.sum(w * (dists_mm ** 2)) / max(float(np.sum(w)), 1e-30))))
                trials.append({"seed": seed, "vertex": v_inv, "peak_vertex": peak_idx,
                               "dle_mm": dle_list[-1], "sd_mm": sd_list[-1], "hemi_match": hemi_match})
            except Exception:
                failures += 1
                trials.append({"seed": seed, "vertex": v_inv, "failed": True})

    return {
        "n_trials": total,
        "trials": trials,
        "n_dipoles": len(dipoles),
        "failures": failures,
        "failure_rate": failures / total,
        "hemisphere_accuracy": hemi_hits / total,
        "dle_median_mm": float(np.median(dle_list)) if dle_list else float("inf"),
        "dle_p90_mm": float(np.percentile(dle_list, 90)) if dle_list else float("inf"),
        "sd_median_mm": float(np.median(sd_list)) if sd_list else float("inf"),
    }
