"""Exercise the actual ensure/poll HTTP path, including persistent window identity."""

import json
import sqlite3
import time

import numpy as np
import pytest

from on_demand_fixtures import configure_api


@pytest.fixture
def api(tmp_path):
    client, recording, windows, _, _ = configure_api(tmp_path, duration_s=120, labels=["F3", "F4"])
    try:
        yield client, recording, windows
    finally:
        windows.close(wait=True)
        client.close()


def request(recording, algorithm, start=50, end=90):
    config = {"algorithm_id": algorithm, "mode": "exact", "time": {"start_s": start, "end_s": end},
              "notch_hz": 50}
    if algorithm != "psd":
        config["channel"] = "F4-REF"
    if algorithm != "stft":
        config["channels"] = ["F4-REF", "F3-REF"]
    return {"recording_id": recording.id, "algorithm_id": algorithm, "config": config,
            "cursor_sample": round(end * recording.sfreq)}


def ensure(client, payload):
    response = client.post("/api/analysis-windows/ensure", json=payload)
    assert response.status_code in (200, 202), response.text
    value = response.json()
    deadline = time.monotonic() + 10
    while value["state"] in ("queued", "preparing_source", "computing_window"):
        assert time.monotonic() < deadline, value["state"]
        time.sleep(.02)
        value = client.get("/api/analysis-windows/" + value["window_id"]).json()
    assert value["state"] == "ready", value.get("failure")
    return value


@pytest.mark.parametrize("algorithm", ["rbp", "psd", "stft"])
def test_exact_link_and_dynamic_compatibility(api, algorithm):
    client, recording, windows = api
    for start, end in [(50, 90), (1.125, 16.125), (50.005, 90.375), (0, 120), (116, 120), (.015, 4.015)]:
        payload = request(recording, algorithm, start, end)
        value = ensure(client, payload)
        bounds = value["range"]
        assert (bounds["start_sample"], bounds["end_sample"]) == (round(start * 200), round(end * 200))
        assert (bounds["start_s"], bounds["end_s"]) == pytest.approx((start, end))
        config = json.loads(value["scientific_configuration_json"])["config"]
        assert config["mode"] == "exact"
        assert value["result"]["arrays"]
        if (start, end) == (50, 90):
            session = windows.repository.get_session(value["session_id"])
            recovered = ensure(client, {**payload, "config": session.configuration})
            assert recovered["window_id"] == value["window_id"]
            if algorithm == "stft":
                assert len(value["result"]["arrays"]["power_linear"]) == 37

    # Identical inputs and 20 s coverage must give the same science via either planner.
    payload = request(recording, algorithm, 50, 70)
    exact = ensure(client, payload)
    payload["config"].update(mode="dynamic", dynamic_window_s=20, refresh_step_s=1)
    dynamic = ensure(client, payload)
    assert exact["window_id"] != dynamic["window_id"]
    for name, values in exact["result"]["arrays"].items():
        np.testing.assert_allclose(values, dynamic["result"]["arrays"][name], rtol=1e-10)


def test_invalid_intervals_never_enqueue(api):
    client, recording, windows = api
    cases = [
        ("rbp", 50, 90, {}, 17999),
        ("psd", 0, 3.995, {}, 799),
        ("stft", 50, 121, {}, 24200),
        ("rbp", 50, 90, {"dynamic_window_s": 20}, 18000),
        ("rbp", 50, 90, {"mode": "dynamic", "dynamic_window_s": 40}, 18000),
        ("faa", 50, 90, {"f4_channel": "F3-REF"}, 18000),
    ]
    for algorithm, start, end, overrides, cursor in cases:
        payload = request(recording, algorithm, start, end)
        payload["config"].update(overrides)
        payload["cursor_sample"] = cursor
        response = client.post("/api/analysis-windows/ensure", json=payload)
        assert response.status_code == 422, response.text
        error = response.json()
        assert error["code"] in {"WINDOW_REQUEST_INVALID", "WINDOW_CURSOR_INVALID"}
        assert error["message"] and error["request_id"]
    with sqlite3.connect(windows.repository.database_path) as db:
        assert db.execute("SELECT COUNT(*) FROM dynamic_analysis_sessions").fetchone()[0] == 0
