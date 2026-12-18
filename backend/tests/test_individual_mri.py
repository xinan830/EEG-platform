import numpy as np
import pytest
import mne
from pathlib import Path
import gzip
import struct
import json
import sys

from app.scientific.primitives.individual_source import scanner_transform, make_operator
from app.scientific.primitives import STANDARD_19_EEG_CHANNELS

from app.scientific.primitives.mri_registration import fit_registration


def test_affine_recovers_native_coordinates_and_rejects_bad_landmarks():
    points = np.array([[50,0,0],[-50,0,0],[0,50,0],[0,-50,0],[0,0,50],[0,0,-50],
                       [20,20,20],[-20,-20,20],[20,-20,-20]], float)
    pairs = np.column_stack((points, points + [3, 8, 2]))
    affine, error = fit_registration(pairs[:6].tolist(), pairs[6:].tolist())
    np.testing.assert_allclose(affine[:3, 3], [3, 8, 2])
    assert error < 1e-8
    for mutation in ("mirror", "reused", "outlier", "coplanar"):
        bad = pairs.copy()
        if mutation == "mirror":
            bad[:, 3] *= -1
        if mutation == "reused":
            bad[-1] = bad[0]
        if mutation == "outlier":
            bad[-1, 4] += 8
        if mutation == "coplanar":
            bad[:6, 2] = 0
        with pytest.raises(ValueError):
            fit_registration(bad[:6].tolist(), bad[6:].tolist())


def test_scanner_frame_from_mgz(tmp_path):
    path = tmp_path / "T1.mgz"
    with gzip.open(path, "wb") as f:
        f.write(struct.pack(">7ih15f", 1, 256, 256, 256, 1, 0, 0, 1,
                            1, 1, 1, -1, 0, 0, 0, 0, -1, 0, 1, 0, 9, 7, 3))
    expected = np.eye(4)
    expected[:3, 3] = [9, 7, 3]
    np.testing.assert_allclose(scanner_transform(path), expected)


def test_oblique_mgz_agrees_with_mne_voxel_geometry(tmp_path):
    from mne._freesurfer import _get_mgz_header

    path = tmp_path / "oblique.mgz"
    with gzip.open(path, "wb") as f:
        f.write(struct.pack(">7ih15f", 1, 192, 212, 160, 1, 0, 0, 1,
                            .8, .9, 1.4, -.8, -.6, 0, 0, 0, -1, -.6, .8, 0, 13, -22, 4))
    header = _get_mgz_header(path)
    expected = header["vox2ras"] @ np.linalg.inv(header["vox2ras_tkr"])
    np.testing.assert_allclose(scanner_transform(path), expected, atol=1e-5)


def test_model_preparation_requires_manual_review_and_separates_recordings(tmp_path, monkeypatch):
    from scripts import prepare_individual_source as prep

    for name in prep.FILES:
        (tmp_path / name).write_bytes(name.encode())
    root = tmp_path / "storage"
    monkeypatch.setattr(prep, "STORAGE_DIR", root)
    argv = ["prepare_individual_source", str(tmp_path), "recording-a"]
    monkeypatch.setattr(sys, "argv", [*argv, "--draft"])
    prep.main()
    path = tmp_path / "review.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert not any(doc[k] for k in ("reviewed", "geometry_reviewed", "electrodes_measured"))
    with pytest.raises(SystemExit):
        prep.main()
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit):
        prep.main()
    assert not list(root.rglob("manifest.json"))
    digest = doc["sha256"]["T1.mgz"]
    a = prep.model_directory(root, digest, "recording-a")
    b = prep.model_directory(root, digest, "recording-b")
    assert a != b and a.parent == b.parent


def test_research_operator_matches_direct_mne_on_reduced_reference_geometry():
    # Numeric fixture only: never install it as a reviewed individual model.
    base = Path(__file__).resolve().parents[1] / "app/assets/source_model"
    src = mne.read_source_spaces(base / "fsaverage-src.fif", verbose="ERROR")
    for s in src:
        s["vertno"] = s["vertno"][::120].copy()
        s["nuse"] = len(s["vertno"])
        s["inuse"][:] = 0
        s["inuse"][s["vertno"]] = 1
        s["patch_inds"] = s["pinfo"] = None
    bem = mne.read_bem_solution(base / "fsaverage-bem-sol.fif", verbose="ERROR")
    trans = mne.read_trans(base / "fsaverage-trans.fif", verbose="ERROR")
    info = mne.create_info(list(STANDARD_19_EEG_CHANNELS), 250, "eeg")
    info.set_montage("colin27_1020")
    op = make_operator(info, src, bem, trans, np.eye(4), "fixture", lambda: None)
    data = np.random.default_rng(44).normal(size=(24, 19)) * 1e-6
    direct = mne.minimum_norm.apply_inverse(
        mne.EvokedArray(data.T, op.info).apply_proj(), op.inverse, 1/9, "sLORETA",
        prepared=True, pick_ori="vector", verbose="ERROR")
    np.testing.assert_allclose(op.score(data), np.linalg.norm(direct.data, axis=1), rtol=1e-9)
    expected = np.vstack([s["rr"][v] for s, v in zip(src, direct.vertices, strict=True)])
    np.testing.assert_allclose(op.positions_mm, expected * 1000)


def test_individual_endpoint_cannot_replay_cached_template_or_stale_snapshot(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from test_source_localization_api import _authorize_staged_assets, _build_test_app, _import_sample_recording
    from app.services.analysis import individual_source_service as individual

    _authorize_staged_assets(monkeypatch)
    monkeypatch.setattr(individual, "STORAGE_DIR", tmp_path)
    app, recordings, _, _ = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings)
    client = TestClient(app)
    url = f"/api/recordings/{rec.id}/source-localization/"
    analysis = dict(start_s=2, end_s=14, montage_id="m-ref", selected_reference="REF",
                    channel_names=[f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS])
    template = client.post(url+"analyze", json=analysis)
    assert template.status_code == 200, template.text[:300]
    prov = template.json()["provenance"]
    from app.services.analysis import source_localization_service as svc
    monkeypatch.setattr(svc, "inspect_offline_source_model_assets",
                        lambda *_a, **_kw: dict(available=False, code="CLOSED", message="closed"))
    assert client.post(url+"analyze", json=analysis).status_code == 409
    payload = dict(analysis=analysis, mri_sha256="b"*64, preprocessing_identity=prov["preprocessing_identity"],
                   montage_snapshot_sha256=prov["montage_snapshot_sha256"])
    missing = client.post(url+"individual", json=payload)
    assert missing.status_code == 409 and "INDIVIDUAL_MODEL_MISSING" in missing.text, missing.text[:500]
    stale = client.post(url+"individual", json={**payload, "preprocessing_identity":"changed"})
    assert stale.status_code == 409 and "INDIVIDUAL_INPUT_CHANGED" in stale.text
    assert client.post(url+"individual", json={**payload, "mri_sha256":"../file"}).status_code == 422

    class Fixture:
        vertices = np.array([61, 39])
        left_count = 1
        positions_mm = np.array([[-9, 42, 13], [12, 34, 5]])
        manifest_sha = "c"*64

        def score(self, x):
            return np.vstack((np.abs(x[:, 0]), 2*np.abs(x[:, 0])))

    monkeypatch.setattr(individual, "build_individual_operator", lambda *args: Fixture())
    monkeypatch.setattr(individual, "verify_individual_bundle", lambda *args: Fixture.manifest_sha)
    result = client.post(url+"individual", json=payload)
    assert result.status_code == 200, result.text[:500]
    body = result.json()
    assert body["rms"]["position_mm"] == [12, 34, 5]
    assert body["mean"]["hemi"] == "rh" and body["mean"]["vertex"] == 39
    assert [p["time_s"] for p in body["frames"]] == [f["actual_time_s"] for f in template.json()["frames"]]
