from types import SimpleNamespace

import numpy as np
import pandas as pd

from app.scientific.primitives import build_sleep_event_mask
from app.scientific.primitives import sleep_microstructure


def test_event_mask_uses_scored_stages_and_excludes_bad_samples():
    mask = build_sleep_event_mask(
        6000, 100.0, [(0.0, 30.0, "N2"), (30.0, 60.0, "W")], [(1200, 1300)]
    )
    assert np.all(mask[:1200] == 2)
    assert np.all(mask[1200:1300] == -1)
    assert np.all(mask[1300:3000] == 2)
    assert np.all(mask[3000:] == -1)


def test_yasa_receives_microvolts_and_cross_stage_events_are_filtered(monkeypatch):
    calls = {}

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def summary(self):
            return pd.DataFrame(self.rows)

    def spindle(data, **kwargs):
        calls["data"] = data.copy()
        calls["kwargs"] = kwargs
        return Result([{
            "Start": 29.0, "Peak": 29.5, "End": 30.5,
            "Duration": 1.5, "Amplitude": 20.0, "Frequency": 13.0,
        }])

    monkeypatch.setitem(
        __import__("sys").modules, "yasa",
        SimpleNamespace(
            __version__="0.7.0",
            others=SimpleNamespace(trimbothstd=lambda data, cut: 20.0),
            spindles_detect=spindle,
            sw_detect=lambda data, **kwargs: None,
        ),
    )
    hypno = build_sleep_event_mask(6000, 100.0, [(0, 30, "N2"), (30, 60, "N3")], [])
    version, events = sleep_microstructure.run_yasa_sleep_events(
        np.full(6000, 20e-6), 100.0, "C4", hypno
    )
    assert version == "0.7.0"
    assert calls["data"][0] == 20.0
    assert calls["kwargs"]["include"] == (2, 3)
    assert events == []


def test_rejected_signal_cannot_change_neighbors_or_exposure():
    rate = 200
    t = np.arange(60000) / rate
    signal = np.random.default_rng(11).normal(0, 5, len(t)) + 12 * np.sin(2 * np.pi * 1.3 * t)
    for point in (10, 50, 80, 99, 101.8, 155):
        signal += 45 * np.sin(2 * np.pi * 13 * t) * np.exp(-((t - point) / .3) ** 2)
    bad = [(20000, 20200)]
    mask = build_sleep_event_mask(len(t), rate, [(0, 300, "N2")], bad)

    def run(gain):
        copy = signal.copy()
        copy[20000:20200] += gain
        _, events, exposure = sleep_microstructure.detect_valid_runs(copy * 1e-6, rate, "C4", mask, bad)
        assert (exposure == 2).sum() == 289 * rate
        assert all(e.end_s < 95 or e.start_s >= 106 for e in events)
        assert any(e.peak_s > 150 for e in events)
        return events

    assert run(0) == run(5000)
