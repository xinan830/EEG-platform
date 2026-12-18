import base64

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import mri_registration as api


def test_local_t1_mapping_cache_and_invalid_scan(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "STORAGE_DIR", tmp_path)
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    url = "/api/source-localization/register-mri"
    x, y, z = np.indices((64,)*3) - 32
    mask = x*x + y*y + z*z < 25**2
    data = ((120+35*np.sin(x/3)+25*np.cos(y/3)+22*np.sin(z/4))*mask).astype("uint8")
    a = np.diag([3., 3., 3., 1.])
    a[:3,3] = -96
    grid = dict(shape=data.shape, data=base64.b64encode(data.tobytes(order="F")).decode(), affine=a.tolist())
    a[:3,3] += [9, -3, 6]
    body = dict(template=grid, native=dict(grid, affine=a.tolist()), digest="a"*64,
                template_sha256=api.TEMPLATE_SHA256)
    res = client.post(url, json=body)
    assert res.status_code == 200, res.text
    np.testing.assert_allclose(np.array(res.json()["affine"])[:3,3], [9,-3,6], atol=.4)
    raw = body["native"]["data"]
    body["native"]["data"] = base64.b64encode(bytes(data.size)).decode()
    assert client.post(url, json=body).status_code == 409
    body["native"]["data"] = raw
    monkeypatch.setattr(api, "fit_display", lambda *_: 1/0)
    assert client.post(url, json=body).json() == res.json()
