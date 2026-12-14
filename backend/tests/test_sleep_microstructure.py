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
