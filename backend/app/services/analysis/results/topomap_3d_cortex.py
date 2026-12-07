"""Load and serve the packaged Allen Brain cortex, hindbrain, and cortical atlas assets."""

from __future__ import annotations

import base64
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from io import BytesIO
import json

import numpy as np

from app.services.analysis.results.topomap_3d_assets import MappingAssetsInvalid

CORTEX_NPZ_NAME = "allen_vh_m_cortex_v1.npz"
CORTEX_META_NAME = "allen_vh_m_cortex_v1.json"
FSAVERAGE_NPZ_NAME = "fsaverage_ico5_cortex_v1.npz"
FSAVERAGE_META_NAME = "fsaverage_ico5_cortex_v1.json"


def _b64(array: np.ndarray, dtype: str) -> str:
    return base64.b64encode(np.ascontiguousarray(array, dtype=dtype).tobytes()).decode("ascii")


@lru_cache(maxsize=2)
def _load_cortex_payload(npz_name: str, meta_name: str) -> dict[str, object]:
    package = files("app.assets.topomap_3d")
    meta_resource = package.joinpath(meta_name)
    npz_resource = package.joinpath(npz_name)
    if not meta_resource.is_file() or not npz_resource.is_file():
        raise MappingAssetsInvalid("三维大脑皮层与脑区图谱资产缺失。")

    meta = json.loads(meta_resource.read_bytes().decode("utf-8-sig"))
    npz_bytes = npz_resource.read_bytes()
    actual_sha = sha256(npz_bytes).hexdigest()
    expected_sha = meta.get("npz_sha256")
    if not expected_sha or actual_sha != expected_sha:
        raise MappingAssetsInvalid("三维大脑皮层资产哈希校验失败。")

    hindbrain_payload: dict[str, object] | None = None
    with np.load(BytesIO(npz_bytes), allow_pickle=False) as archive:
        vertices = np.asarray(archive["vertices"], dtype="<f4")
        triangles = np.asarray(archive["triangles"], dtype="<i4")
        sulc = np.asarray(archive["sulc"], dtype="<f4")
        atlas_arrays = {"lobes": np.asarray(archive["atlas_lobes"], dtype="<i2")}
        for atlas_id, array_name in (("dk", "atlas_dk"), ("yeo7", "atlas_yeo7"), ("allen", "atlas_allen")):
            if array_name in archive.files:
                atlas_arrays[atlas_id] = np.asarray(archive[array_name], dtype="<i2")
        if "hindbrain_vertices" in archive.files:
            hb_verts = np.asarray(archive["hindbrain_vertices"], dtype="<f4")
            hb_tris = np.asarray(archive["hindbrain_triangles"], dtype="<i4")
            hb_sulc = np.asarray(archive["hindbrain_sulc"], dtype="<f4")
            hb_region_ids = np.asarray(archive["hindbrain_region_ids"], dtype="<i2")
            if hb_region_ids.shape != (hb_verts.shape[0],):
                raise MappingAssetsInvalid("小脑与脑干结构标签数量与网格顶点数量不一致。")
            hindbrain_payload = {
                "vertex_count": int(hb_verts.shape[0]),
                "triangle_count": int(hb_tris.shape[0]),
                "lh_triangle_count": int(meta.get("hindbrain_lh_triangle_count", 0)),
                "vertices_f32_b64": _b64(hb_verts, "<f4"),
                "triangles_i32_b64": _b64(hb_tris, "<i4"),
                "sulc_f32_b64": _b64(hb_sulc, "<f4"),
                "region_ids_i16_b64": _b64(hb_region_ids, "<i2"),
                "regions": meta["hindbrain_regions"],
            }
        deep_payload: dict[str, object] | None = None
        if "deep_structures" in meta:
            deep_groups: dict[str, object] = {}
            for gid, gmeta in meta["deep_structures"]["groups"].items():
                if f"deep_{gid}_vertices" not in archive.files:
                    continue
                gv = np.asarray(archive[f"deep_{gid}_vertices"], dtype="<f4")
                gt = np.asarray(archive[f"deep_{gid}_triangles"], dtype="<i4")
                gs = np.asarray(archive[f"deep_{gid}_sulc"], dtype="<f4")
                gr = np.asarray(archive[f"deep_{gid}_region_ids"], dtype="<i2")
                deep_groups[gid] = {
                    "id": gid,
                    "name": gmeta["name"],
                    "vertex_count": int(gv.shape[0]),
                    "triangle_count": int(gt.shape[0]),
                    "lh_triangle_count": int(gmeta["lh_triangle_count"]),
                    "mid_triangle_count": int(gmeta["mid_triangle_count"]),
                    "rh_triangle_count": int(gmeta["rh_triangle_count"]),
                    "vertices_f32_b64": _b64(gv, "<f4"),
                    "triangles_i32_b64": _b64(gt, "<i4"),
                    "sulc_f32_b64": _b64(gs, "<f4"),
                    "region_ids_i16_b64": _b64(gr, "<i2"),
                }
            if deep_groups:
                deep_payload = {"regions": meta["deep_structures"]["regions"], "groups": deep_groups}

    atlases_payload: dict[str, object] = {}
    for atlas_id, atlas_meta in meta["atlases"].items():
        ids_array = atlas_arrays.get(atlas_id)
        if ids_array is None:
            continue
        if ids_array.shape != (vertices.shape[0],):
            raise MappingAssetsInvalid(f"三维皮层图谱 {atlas_id} 的标签数量与顶点数量不一致。")
        atlases_payload[atlas_id] = {
            "id": atlas_meta["id"],
            "name": atlas_meta["name"],
            "regions": atlas_meta["regions"],
            "vertex_region_ids_i16_b64": _b64(ids_array, "<i2"),
        }

    payload: dict[str, object] = {
        "model_id": meta["model_id"],
        "model_version": meta["model_version"],
        "source_subject": meta["source_subject"],
        "source_surface": meta["source_surface"],
        "target_coordinate_frame": meta["target_coordinate_frame"],
        "vertex_count": int(vertices.shape[0]),
        "triangle_count": int(triangles.shape[0]),
        "lh_vertex_count": int(meta["lh_vertex_count"]),
        "rh_vertex_count": int(meta["rh_vertex_count"]),
        "lh_triangle_count": int(meta.get("lh_triangle_count", 0)),
        "rh_triangle_count": int(meta.get("rh_triangle_count", 0)),
        "npz_sha256": actual_sha,
        "provenance": meta.get("provenance", {}),
        "vertices_f32_b64": _b64(vertices, "<f4"),
        "triangles_i32_b64": _b64(triangles, "<i4"),
        "sulc_f32_b64": _b64(sulc, "<f4"),
        "atlases": atlases_payload,
    }
    if hindbrain_payload is not None:
        payload["hindbrain"] = hindbrain_payload
    if deep_payload is not None:
        payload["deep_structures"] = deep_payload
    return payload


@lru_cache(maxsize=2)
def load_cortex_atlas_payload(model: str = "allen") -> dict[str, object]:
    if model == "allen":
        allen_payload = _load_cortex_payload(CORTEX_NPZ_NAME, CORTEX_META_NAME)
        if allen_payload["model_id"] != "allen-vh-m-brain-gnm":
            raise MappingAssetsInvalid("Allen 皮层资产模型标识不正确。")
        if set(allen_payload["atlases"]) != {"lobes", "allen"}:
            raise MappingAssetsInvalid("Allen 皮层资产必须只包含原生脑叶与 Allen 图谱。")
        return allen_payload
    if model == "fsaverage":
        fs_payload = _load_cortex_payload(FSAVERAGE_NPZ_NAME, FSAVERAGE_META_NAME)
        if fs_payload["model_id"] != "fsaverage-ico5-pial-gnm":
            raise MappingAssetsInvalid("fsaverage 皮层资产模型标识不正确。")
        if "dk" not in fs_payload["atlases"]:
            raise MappingAssetsInvalid("fsaverage 皮层资产缺少 DK-68 图谱。")
        return fs_payload
    raise KeyError(model)
