from hashlib import sha256
from io import BytesIO
import json

import numpy as np
import pytest

from app.services.analysis.results.topomap_3d import Topomap3DService
from app.services.analysis.results.topomap_3d_assets import load_topomap_3d_assets
import app.services.analysis.results.topomap_3d_assets as asset_loader


def _service():
    return Topomap3DService()


def test_packaged_assets_match_mne_and_publish_distinct_coordinate_contracts():
    from importlib.resources import files

    assets = load_topomap_3d_assets()
    model = _service().get_model()

    assert len(assets.channel_locations) == 94
    assert assets.mapping_sha256 == "a973409df056b801113461c0e40d4381751217921505c3b64201cfb682b0f5d8"
    assert assets.mesh_geometry_sha256 == assets.mapping["core_mapping"]["mesh_sha256"]
    assert assets.full_montage["mne_coordinate_frame"] == "head"
    assert assets.full_montage["mne_units"] == "m"
    assert assets.full_montage["gnm_units"] == "GNM model units"
    assert assets.channel_locations["T3"]["coordinate_gnm"] == assets.channel_locations["T7"]["coordinate_gnm"]
    assert model.mesh_geometry_sha256 == assets.mesh_geometry_sha256
    assert len(model.electrode_locations) == 94
    assert {"A1", "A2", "M1", "M2"}.issubset(
        site.channel for site in model.electrode_locations
    )
    assert all(not site.is_scalp_field_site for site in model.electrode_locations
        if site.channel in {"A1", "A2", "M1", "M2"})
    assert not {"REF", "GND"}.intersection(
        site.channel for site in model.electrode_locations
    )
    assert len(model.vertices_gnm) == len(assets.vertices)
    from pathlib import Path

    package = files("app")
    notices_text = package.joinpath("THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    normalized_notices = " ".join(notices_text.split())
    assert "Apache License" in notices_text
    assert "standard-template visualization" in normalized_notices
    assert 'The General Hospital Corporation "MGH"' in notices_text
    assert "FreeSurfer Software License Agreement Version 1.0" in notices_text
    assert "Copyright 2011-2025 MNE-Python authors" in notices_text
    assert "Copyright (c) 2016 Computational Brain Imaging Group (CBIG)" in notices_text
    assert "mne-icalabel" in notices_text
    repo_root_notices = Path(__file__).resolve().parents[2] / "THIRD_PARTY_NOTICES.txt"
    if repo_root_notices.is_file():
        assert notices_text == repo_root_notices.read_text(encoding="utf-8")


def test_registered_scalp_sites_remain_close_to_the_gnm_surface():
    assets = load_topomap_3d_assets()
    labels = list(assets.channel_locations)
    sites = np.asarray([assets.channel_locations[label]["coordinate_gnm"] for label in labels])
    nearest_distances = np.linalg.norm(sites[:, None, :] - assets.vertices[None, :, :], axis=2).min(axis=1)
    model_diagonal = np.linalg.norm(np.ptp(assets.vertices, axis=0))

    assert model_diagonal > 0
    assert nearest_distances.max() / model_diagonal < 0.01


def test_3d_location_resolver_separates_mapped_positions_from_scalp_field_eligibility():
    result = _service().resolve_locations(["Pz", "T3", "A1", "M1", "REF", "GND", "unsupported", ""])

    assert [item.channel for item in result.locations] == ["Pz", "T3", "A1", "M1", "REF", "GND", "unsupported", ""]
    assert result.locations[0].status == "available"
    assert result.locations[0].is_scalp_field_site
    assert result.locations[1].canonical_channel == "T7"
    assert result.locations[1].is_scalp_field_site
    assert result.locations[1].target_coordinate_gnm == tuple(
        load_topomap_3d_assets().channel_locations["T7"]["coordinate_gnm"]
    )
    for location in result.locations[2:4]:
        assert location.status == "available"
        assert location.target_coordinate_gnm is not None
        assert not location.is_scalp_field_site
    assert result.locations[4].reason == "hardware_landmark_has_no_standard_electrode_site"
    assert result.locations[5].reason == "hardware_landmark_has_no_standard_electrode_site"
    assert result.locations[6].reason == "electrode_location_unavailable"
    assert result.locations[7].reason == "blank_channel_label"


def test_3d_location_http_contract_returns_typed_mapping_provenance():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.topomap_3d import router

    app = FastAPI()
    app.state.topomap_3d_service = _service()
    app.include_router(router)

    with TestClient(app) as client:
        response = client.post("/api/topomap/3d/locations", json={"channels": ["Fp1", "A1"]})
        paths = set(client.get("/openapi.json").json()["paths"])

    assert response.status_code == 200
    assert paths == {
        "/api/topomap/3d/model",
        "/api/topomap/3d/locations",
        "/api/topomap/3d/cortex",
        "/api/topomap/3d/montages",
        "/api/topomap/3d/montages/{montage_name}",
    }
    body = response.json()
    assert body["source_coordinate_frame"] == "head"
    assert body["source_coordinate_unit"] == "m"
    assert body["target_coordinate_unit"] == "GNM model units"
    assert body["locations"][0]["status"] == "available"
    assert body["locations"][1]["status"] == "available"
    assert body["locations"][1]["target_coordinate_gnm"] is not None
    assert body["locations"][1]["is_scalp_field_site"] is False


def test_3d_cortex_http_contract_pairs_each_atlas_with_its_source_surface():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.topomap_3d import router

    app = FastAPI()
    app.state.topomap_3d_service = _service()
    app.include_router(router)

    with TestClient(app) as client:
        response = client.get("/api/topomap/3d/cortex")

    assert response.status_code == 200
    body = response.json()
    assert body["model_id"] == "allen-vh-m-brain-gnm"
    assert 60000 <= body["vertex_count"] <= 100000
    assert body["triangle_count"] >= 120000
    assert body["lh_vertex_count"] + body["rh_vertex_count"] == body["vertex_count"]
    assert body["lh_triangle_count"] + body["rh_triangle_count"] == body["triangle_count"]
    assert body["hindbrain"]["vertex_count"] > 5000
    assert body["hindbrain"]["triangle_count"] > 10000
    assert body["hindbrain"]["vertices_f32_b64"]
    assert body["hindbrain"]["triangles_i32_b64"]
    assert body["hindbrain"]["sulc_f32_b64"]
    assert set(body["deep_structures"]["groups"]) == {"limbic", "thalamus_bg", "ventricles_cc"}
    assert len(body["deep_structures"]["regions"]) > 50
    assert body["target_coordinate_frame"] == "gnm_native"
    assert set(body["atlases"]) == {"lobes", "allen"}
    assert body["atlases"]["lobes"]["name"] == "脑叶分区"
    assert body["atlases"]["allen"]["name"] == "Allen 104 脑回解剖"
    assert len(body["atlases"]["allen"]["regions"]) == 105
    assert "companion_models" not in body
    assert body["provenance"]["source_glb_sha256"]
    assert "convex hull" in body["provenance"]["scalp_containment_check"]["method"]
    assert body["vertices_f32_b64"]
    assert body["triangles_i32_b64"]
    assert body["sulc_f32_b64"]


def test_3d_cortex_http_endpoint_serves_fsaverage_dk68_on_demand():
    import base64
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.topomap_3d import router

    app = FastAPI()
    app.state.topomap_3d_service = _service()
    app.include_router(router)

    with TestClient(app) as client:
        fs_resp = client.get("/api/topomap/3d/cortex?model=fsaverage")
        missing_resp = client.get("/api/topomap/3d/cortex?model=unknown")

    assert fs_resp.status_code == 200
    body = fs_resp.json()
    assert body["model_id"] == "fsaverage-ico5-pial-gnm"
    assert body["vertex_count"] == 20484
    assert body["triangle_count"] == 40960
    dk_regions = [r for r in body["atlases"]["dk"]["regions"] if r["id"] > 0]
    assert len(dk_regions) == 68
    assert sum(1 for r in dk_regions if r["hemi"] == "lh") == 34
    assert sum(1 for r in dk_regions if r["hemi"] == "rh") == 34
    ids = np.frombuffer(base64.b64decode(body["atlases"]["dk"]["vertex_region_ids_i16_b64"]), dtype="<i2")
    assert {r["id"] for r in dk_regions}.issubset({int(x) for x in np.unique(ids)})
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "CORTEX_MODEL_NOT_FOUND"


def test_allen_deep_and_hindbrain_structure_ids_match_triangle_metadata():
    import base64
    from collections import Counter
    from app.services.analysis.results.topomap_3d_cortex import load_cortex_atlas_payload

    payload = load_cortex_atlas_payload()
    cortex_regions = [region for region in payload["atlases"]["allen"]["regions"] if region["id"] > 0]
    assert len(cortex_regions) == 104
    assert len({region["code"] for region in cortex_regions}) == 104
    deep = payload["deep_structures"]
    deep_regions = deep["regions"]
    assert len(deep_regions) == 143
    assert Counter(region["group"] for region in deep_regions) == {
        "limbic": 32, "thalamus_bg": 84, "ventricles_cc": 27,
    }
    assert len(deep_regions) == len({region["id"] for region in deep_regions})
    for group in deep["groups"].values():
        ids = np.frombuffer(base64.b64decode(group["region_ids_i16_b64"]), dtype="<i2")
        triangles = np.frombuffer(base64.b64decode(group["triangles_i32_b64"]), dtype="<i4").reshape(-1, 3)
        known_ids = {region["id"] for region in deep_regions if region["group"] == group["id"]}
        assert set(np.unique(ids)) == known_ids
        assert np.all(ids[triangles] == ids[triangles[:, :1]])

    hindbrain = payload["hindbrain"]
    regions = hindbrain["regions"]
    ids = np.frombuffer(base64.b64decode(hindbrain["region_ids_i16_b64"]), dtype="<i2")
    triangles = np.frombuffer(base64.b64decode(hindbrain["triangles_i32_b64"]), dtype="<i4").reshape(-1, 3)
    assert len(regions) == 30
    assert Counter(region["group"] for region in regions) == {
        "cerebellum": 12, "midbrain": 8, "brainstem": 10,
    }
    assert len({region["id"] for region in regions}) == 30
    assert set(np.unique(ids)) == {region["id"] for region in regions}
    assert np.all(ids[triangles] == ids[triangles[:, :1]])
    assert len(cortex_regions) + len(deep_regions) + len(regions) == 277
    all_regions = cortex_regions + deep_regions + regions
    assert len(all_regions) == len({region["name"] for region in all_regions}) == 277
    deep_by_code = {region["code"]: region["name"] for region in deep_regions}
    assert deep_by_code["Allen_amygdaloid_complex_L"] == "左杏仁核复合体"
    assert deep_by_code["Allen_head_of_hippocampus_L"] == "左海马头"
    assert deep_by_code["Allen_ventral_lateral_nucleus_of_thalamus_L"] == "左丘脑腹外侧核 (VL)"
    assert deep_by_code["Allen_hypothalamus_L"] == "左下丘脑主体"


def test_allen_cortex_is_symmetrically_aligned_under_bilateral_1020_electrodes():
    from importlib.resources import files
    from scipy.spatial import cKDTree

    assets = load_topomap_3d_assets()
    npz_bytes = files("app.assets.topomap_3d").joinpath("allen_vh_m_cortex_v1.npz").read_bytes()
    with np.load(BytesIO(npz_bytes), allow_pickle=False) as archive:
        verts = np.asarray(archive["vertices"], dtype=np.float64)

    m_g2h = np.vstack([-assets.right_axis, assets.up_axis, assets.forward_axis])
    verts_head = (verts - assets.head_origin) @ m_g2h.T
    assert abs(0.5 * (float(verts_head[:, 0].min()) + float(verts_head[:, 0].max()))) < 0.001

    tree = cKDTree(verts)
    for ch_l, ch_r in (("Fp1", "Fp2"), ("F3", "F4"), ("F7", "F8"), ("C3", "C4"), ("T7", "T8"), ("P3", "P4"), ("O1", "O2")):
        d_l = float(tree.query(assets.channel_locations[ch_l]["coordinate_gnm"])[0])
        d_r = float(tree.query(assets.channel_locations[ch_r]["coordinate_gnm"])[0])
        assert 0.006 <= d_l <= 0.020
        assert 0.006 <= d_r <= 0.020
        assert abs(d_l - d_r) < 0.002
    for ch_mid in ("Fz", "Cz", "Pz"):
        d_mid = float(tree.query(assets.channel_locations[ch_mid]["coordinate_gnm"])[0])
        assert 0.007 <= d_mid <= 0.015

@pytest.mark.parametrize("mutation", ["source_frame", "source_unit", "target_unit", "mesh_hash"])
def test_asset_loader_rejects_incompatible_coordinate_and_mesh_contracts(monkeypatch, mutation):
    package = asset_loader.files("app.assets.topomap_3d")
    mapping_bytes = package.joinpath(asset_loader.MAPPING_NAME).read_bytes()
    mesh_bytes = package.joinpath(asset_loader.MESH_NAME).read_bytes()
    document = json.loads(mapping_bytes.decode("utf-8-sig"))
    if mutation == "source_frame":
        document["full_montage"]["mne_coordinate_frame"] = "mri"
    elif mutation == "source_unit":
        document["full_montage"]["mne_units"] = "mm"
    elif mutation == "target_unit":
        document["full_montage"]["gnm_units"] = "mm"
    else:
        document["core_mapping"]["mesh_sha256"] = "0" * 64
    mapping_bytes = json.dumps(document).encode()

    class Resource:
        def __init__(self, content):
            self.content = content

        def read_bytes(self):
            return self.content

    class Package:
        @staticmethod
        def joinpath(name):
            return Resource(mapping_bytes if name.endswith(".json") else mesh_bytes)

    monkeypatch.setattr(asset_loader, "files", lambda _name: Package())
    monkeypatch.setattr(asset_loader, "MAPPING_SHA256", sha256(mapping_bytes).hexdigest())
    asset_loader.load_topomap_3d_assets.cache_clear()
    try:
        with pytest.raises(asset_loader.MappingAssetsInvalid):
            asset_loader.load_topomap_3d_assets()
    finally:
        asset_loader.load_topomap_3d_assets.cache_clear()


def test_core_montage_catalog_lists_15_eeg_montages_with_colin27_default():
    catalog = _service().list_montages()
    names = [item.name for item in catalog.montages]

    assert catalog.default_montage == "colin27_1020"
    assert len(catalog.montages) == 15
    assert catalog.montages[0].name == "colin27_1020"
    assert catalog.montages[0].is_default is True
    assert catalog.montages[0].channel_count == 94
    assert {"fsaverage_1020", "fsaverage_1010", "colin27_1005", "biosemi128", "GSN-HydroCel-128", "easycap-M1", "brainproducts-RNP-BA-128"}.issubset(names)
    assert all(not name.startswith("artinis-") for name in names)


def test_all_core_montages_project_finite_2d_and_surface_3d_gnm_sites():
    from app.scientific.topomap_3d_projection import EAR_EXEMPT_LANDMARKS, is_in_gnm_ear_zone, is_ten_twenty_montage

    service = _service()
    assets = load_topomap_3d_assets()
    basis = np.column_stack([assets.right_axis, assets.forward_axis, assets.up_axis])
    model_diagonal = np.linalg.norm(np.ptp(assets.vertices, axis=0))

    for item in service.list_montages().montages:
        preview = service.preview_montage(item.name)
        assert preview.channel_count == len(preview.sites) == item.channel_count
        if item.is_default:
            assert preview.projection_source == "gnm_mapped_colin27"
            for site in preview.sites:
                if site.channel in {"Fpz", "Cz", "Oz", "T7", "T8", "A1", "A2", "M1", "M2"}:
                    assert site.coordinate_gnm == tuple(assets.channel_locations[site.channel]["coordinate_gnm"])
        else:
            assert preview.projection_source == "dynamic_head_mesh_projection"

        coords_2d = np.asarray([[site.map_x, site.map_y] for site in preview.sites], dtype=float)
        assert np.all(np.isfinite(coords_2d))
        assert np.max(np.linalg.norm(coords_2d, axis=1)) <= 0.9201

        coords_3d = np.asarray([site.coordinate_gnm for site in preview.sites], dtype=float)
        assert np.all(np.isfinite(coords_3d))
        nearest = np.linalg.norm(coords_3d[:, None, :] - assets.vertices[None, :, :], axis=2).min(axis=1)
        assert nearest.max() / model_diagonal < 0.025

        ten_twenty = is_ten_twenty_montage([site.channel for site in preview.sites])
        rfu = (coords_3d - assets.head_origin) @ basis
        in_ear = is_in_gnm_ear_zone(rfu)
        if ten_twenty:
            for idx, site in enumerate(preview.sites):
                if site.channel.casefold() not in EAR_EXEMPT_LANDMARKS:
                    assert not in_ear[idx], f"{item.name}:{site.channel} landed inside ear zone"
        else:
            assert not np.any(in_ear), f"{item.name} had scalp electrodes inside ear zone"

    fs20 = {site.channel: np.asarray(site.coordinate_gnm) - assets.head_origin for site in service.preview_montage("fsaverage_1020").sites}
    assert fs20["T7"] @ assets.right_axis < 0 < fs20["T8"] @ assets.right_axis
    assert fs20["Fp1"] @ assets.forward_axis > fs20["O1"] @ assets.forward_axis
    assert fs20["Cz"] @ assets.up_axis > fs20["Fp1"] @ assets.up_axis

    bio128_preview = service.preview_montage("biosemi128")
    bio128_by_ch = {site.channel: site for site in bio128_preview.sites}
    assert bio128_by_ch["A1"].is_scalp_field_site is True
    assert bio128_by_ch["A2"].is_scalp_field_site is True
    bio128_u = {ch: float((np.asarray(site.coordinate_gnm) - assets.head_origin) @ assets.up_axis) for ch, site in bio128_by_ch.items()}
    assert bio128_u["A1"] > bio128_u["A19"]
    assert min(bio128_u.values()) > -0.04


def test_montage_preview_http_endpoints_and_missing_montage_404():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.topomap_3d import router

    app = FastAPI()
    app.state.topomap_3d_service = _service()
    app.include_router(router)

    with TestClient(app) as client:
        catalog_resp = client.get("/api/topomap/3d/montages")
        bio_resp = client.get("/api/topomap/3d/montages/biosemi128")
        missing_resp = client.get("/api/topomap/3d/montages/unknown-cap")

    assert catalog_resp.status_code == 200
    assert catalog_resp.json()["default_montage"] == "colin27_1020"
    assert bio_resp.status_code == 200
    assert bio_resp.json()["channel_count"] == 128
    assert len(bio_resp.json()["sites"]) == 128
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "MONTAGE_NOT_FOUND"


def test_fsaverage_ico6_display_mapping_preserves_ico5_solver_grid():
    import base64
    from app.services.analysis.results.topomap_3d_cortex import load_cortex_atlas_payload

    payload = load_cortex_atlas_payload("fsaverage")
    display = payload["display_mesh"]
    assert payload["model_id"] == "fsaverage-ico5-pial-gnm"
    assert payload["vertex_count"] == 20484
    assert display["model_id"] == "fsaverage-ico6-pial-gnm"
    assert display["source_model_id"] == payload["model_id"]
    assert display["vertex_count"] == 81924
    assert display["display_mapping_id"] == "fsaverage-ico5-to-ico6-pial-barycentric-v1"

    indices = np.frombuffer(base64.b64decode(display["ico5_vertex_indices_i32_b64"]), dtype="<i4").reshape(-1, 3)
    weights = np.frombuffer(base64.b64decode(display["ico5_barycentric_weights_f32_b64"]), dtype="<f4").reshape(-1, 3)
    source_to_display = np.frombuffer(base64.b64decode(display["ico5_to_ico6_vertex_indices_i32_b64"]), dtype="<i4")
    source_scores = np.linspace(0.0, 1.0, payload["vertex_count"], dtype=np.float32)
    display_scores = np.sum(source_scores[indices] * weights, axis=1)

    assert np.array_equal(source_to_display, np.r_[np.arange(10242), 40962 + np.arange(10242)])
    assert np.allclose(weights.sum(axis=1), 1.0, atol=1e-5)
    assert np.allclose(display_scores[source_to_display], source_scores, atol=1e-7)
    assert np.all(display_scores >= source_scores.min()) and np.all(display_scores <= source_scores.max())
