import base64
import logging

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import mri_registration as api
from app.models.mri_registration import Registration
from app.scientific.primitives import MRI_TEMPLATE_SHA256, fit_display
from app.services.analysis.mri_registration_service import MriRegistrationService
from app.services.analysis.mri_registration_store import MriRegistrationStore


def _sample_body():
    x, y, z = np.indices((64,) * 3) - 32
    mask = x * x + y * y + z * z < 25**2
    data = ((120 + 35 * np.sin(x / 3) + 25 * np.cos(y / 3) + 22 * np.sin(z / 4)) * mask).astype("uint8")
    a = np.diag([3.0, 3.0, 3.0, 1.0])
    a[:3, 3] = -96
    grid = dict(shape=data.shape, data=base64.b64encode(data.tobytes(order="F")).decode(), affine=a.tolist())
    a[:3, 3] += [9, -3, 6]
    return dict(template=grid, native=dict(grid, affine=a.tolist()), digest="a" * 64,
                template_sha256=MRI_TEMPLATE_SHA256), data.size


def test_local_t1_mapping_cache_and_invalid_scan(tmp_path):
    calls = 0

    def tracked_fit(template, native):
        nonlocal calls
        calls += 1
        return fit_display(template, native)

    store = MriRegistrationStore(tmp_path / "registration")
    app = FastAPI()
    app.state.mri_registration_service = MriRegistrationService(store, fit_fn=tracked_fit)
    app.include_router(api.router)
    client = TestClient(app)
    url = "/api/source-localization/register-mri"

    body, data_size = _sample_body()
    # Template mismatch -> 409
    bad_tpl = {**body, "template_sha256": "deadbeef"}
    assert client.post(url, json=bad_tpl).status_code == 409

    # Valid registration -> 200 & persisted
    res = client.post(url, json=body)
    assert res.status_code == 200, res.text
    np.testing.assert_allclose(np.array(res.json()["affine"])[:3, 3], [9, -3, 6], atol=0.4)
    assert calls == 1

    # Invalid scan -> 409 rejected (invokes fit_fn once on miss, never caches)
    raw = body["native"]["data"]
    body["native"]["data"] = base64.b64encode(bytes(data_size)).decode()
    assert client.post(url, json=body).status_code == 409
    assert calls == 2
    body["native"]["data"] = raw

    # Cache hit -> fit_fn NOT called again
    assert client.post(url, json=body).json() == res.json()
    assert calls == 2

    # Corrupt cache file -> ignored and recomputed cleanly
    for cached_file in (tmp_path / "registration").glob("*.json"):
        cached_file.write_text("{corrupt", encoding="utf-8")
    recomputed = client.post(url, json=body)
    assert recomputed.status_code == 200 and recomputed.json() == res.json()
    assert calls == 3


def test_unwritable_cache_still_returns_valid_result_and_logs(tmp_path, caplog):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")
    store = MriRegistrationStore(blocker)
    service = MriRegistrationService(store)
    body, _ = _sample_body()
    with caplog.at_level(logging.WARNING, logger="brain_platform.mri_registration.store"):
        result = service.register(Registration.model_validate(body))
    assert result.version == service.VERSION
    assert any("mri_registration_cache_write_failed" in rec.message for rec in caplog.records)


def test_registration_store_rejects_malformed_transforms(tmp_path):
    import json

    store = MriRegistrationStore(tmp_path)
    digest = "a" * 64
    original = np.eye(4).tolist()
    for affine in ([[1]], original[:-1], [row[:3] for row in original],
                   np.diag([-1, 1, 1, 1]).tolist(), np.diag([1, 1, 1, 2]).tolist(),
                   np.diag([0, 1, 1, 1]).tolist(), np.diag([1, 1, np.inf, 1]).tolist()):
        (tmp_path / "entry.json").write_text(json.dumps(
            dict(affine=affine, digest=digest, version="v", score=.95, coverage=1)), encoding="utf8")
        assert store.read("entry", expected_digest=digest, expected_version="v") is None


def test_shared_mri_cancellation_is_per_consumer(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import pytest
    from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl

    body, _ = _sample_body()
    payload = Registration.model_validate(body)
    for cancel_owner, cancel_peer in [(True, False), (False, True), (True, True)]:
        folder = tmp_path / f"{cancel_owner}-{cancel_peer}"
        entered, release, joined = threading.Event(), threading.Event(), threading.Event()
        calls = []

        class Peer(ResearchAnalysisExecutionControl):
            checks = 0

            def check_cancelled(self):
                self.checks += 1
                if self.checks > 1:
                    joined.set()
                super().check_cancelled()

        def fit(template, native):
            calls.append(1)
            entered.set()
            assert release.wait(5)
            return np.eye(4).tolist(), .9, .99

        service = MriRegistrationService(MriRegistrationStore(folder), fit_fn=fit)
        owner, peer = ResearchAnalysisExecutionControl(), Peer()
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(service.register, payload, control=owner)
            assert entered.wait(3)
            b = pool.submit(service.register, payload, control=peer)
            assert joined.wait(3)
            if cancel_owner:
                owner.cancel()
            if cancel_peer:
                peer.cancel()
                with pytest.raises(ResearchAnalysisCancelled):
                    b.result(2)
            release.set()
            if cancel_owner:
                with pytest.raises(ResearchAnalysisCancelled):
                    a.result(2)
            else:
                assert a.result(2).digest == payload.digest
            if not cancel_peer:
                assert b.result(2).digest == payload.digest
        assert calls == [1] and not service._inflight
        assert bool(list(folder.glob("*.json"))) == (not (cancel_owner and cancel_peer))
