"""Efficient EOG component scoring using public MNE and SciPy APIs."""

from __future__ import annotations

import warnings
from typing import Any, Sequence

import mne
import numpy as np
from scipy import stats


def score_eog_references(
    ica: Any, raw: mne.io.BaseRaw, channel_names: Sequence[str], threshold: float,
) -> tuple[np.ndarray, set[int]]:
    """Reuse one MNE source transform and FIR pass across all EOG references."""
    sources = ica.get_sources(raw).get_data()
    targets = raw.get_data(picks=list(channel_names))
    filter_args = dict(
        sfreq=float(raw.info["sfreq"]), l_freq=1.0, h_freq=10.0, phase="zero-double", filter_length="10s",
        fir_window="hann", l_trans_bandwidth=0.5, h_trans_bandwidth=0.5,
        fir_design="firwin2", verbose=False,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        filtered_sources = mne.filter.filter_data(sources, **filter_args)
        filtered_targets = mne.filter.filter_data(targets, **filter_args)
    scores = np.asarray([
        [stats.pearsonr(source, target).statistic for target in filtered_targets]
        for source in filtered_sources
    ], dtype=np.float64)
    combined = np.zeros(scores.shape[0], dtype=np.float64)
    auto_eog: set[int] = set()
    for column in range(scores.shape[1]):
        combined = np.where(np.abs(scores[:, column]) > np.abs(combined), scores[:, column], combined)
        auto_eog.update(np.flatnonzero(np.abs(scores[:, column]) > threshold).tolist())
    return combined, auto_eog
