"""Offline geometry, coordinate-frame, BEM nesting, and display-surface parity checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import mne
from mne.io.constants import FIFF
import numpy as np

STANDARD_19_EEG_CHANNELS: tuple[str, ...] = (
    "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8",
    "T3", "C3", "Cz", "C4", "T4",
    "T5", "P3", "Pz", "P4", "T6",
    "O1", "O2",
)
EXPECTED_HEMI_VERTICES = 10242
EXPECTED_TOTAL_VERTICES = EXPECTED_HEMI_VERTICES * 2
DISPLAY_FSAVERAGE_MODEL_ID = "fsaverage-ico5-pial-gnm"
DISPLAY_VERTEX_MAPPING_ID = "fsaverage-ico5-lh-rh-vertno-v1"


def validate_display_surface_compatibility(
    model_id: str,
    vertex_count: int,
    lh_vertex_count: int,
    rh_vertex_count: int,
    coordinate_frame: str,
    vertex_mapping_id: str | None = None,
) -> tuple[bool, str]:
    """Ensure cortical estimates only map onto the matching fsaverage ico-5 surface."""
    normalized_id = (model_id or "").strip().lower()
    if "allen" in normalized_id:
        return False, "禁止将 fsaverage 源定位结果映射到 Allen 解剖表面。"
    if normalized_id != DISPLAY_FSAVERAGE_MODEL_ID:
        return False, f"显示表面模型不兼容：{model_id}（要求 {DISPLAY_FSAVERAGE_MODEL_ID}）。"
    if (
        int(vertex_count) != EXPECTED_TOTAL_VERTICES
        or int(lh_vertex_count) != EXPECTED_HEMI_VERTICES
        or int(rh_vertex_count) != EXPECTED_HEMI_VERTICES
    ):
        return (
            False,
            f"显示表面顶点数不匹配：({vertex_count}, {lh_vertex_count}, {rh_vertex_count})，"
            f"要求 ({EXPECTED_TOTAL_VERTICES}, {EXPECTED_HEMI_VERTICES}, {EXPECTED_HEMI_VERTICES})。",
        )
    if (coordinate_frame or "").strip() not in {"gnm_native", "fsaverage_mri"}:
        return False, f"显示表面坐标系不受支持：{coordinate_frame}。"
    if vertex_mapping_id != DISPLAY_VERTEX_MAPPING_ID:
        return False, f"源空间顶点映射身份不匹配：{vertex_mapping_id!r}。"
    return True, "ok"


def validate_source_model_geometry(
    asset_dir: Path | str,
    display_cortex_npz: Path | str | None = None,
) -> dict[str, object]:
    """Validate offline fsaverage trans, 3-layer BEM, ico-5 source space, and 19-ch montage."""
    base = Path(asset_dir).resolve()
    trans = mne.read_trans(str(base / "fsaverage-trans.fif"), verbose="ERROR")
    if int(trans["from"]) != int(FIFF.FIFFV_COORD_HEAD) or int(trans["to"]) != int(FIFF.FIFFV_COORD_MRI):
        raise ValueError(f"Unexpected trans frames: {trans['from']} -> {trans['to']}")
    trans_mat = np.asarray(trans["trans"], dtype=np.float64)
    if trans_mat.shape != (4, 4) or not np.all(np.isfinite(trans_mat)):
        raise ValueError("Invalid head-to-MRI transform matrix.")

    bem = mne.read_bem_solution(str(base / "fsaverage-bem-sol.fif"), verbose="ERROR")
    if bool(bem.get("is_sphere", False)):
        raise ValueError("Expected realistic 3-layer BEM, got sphere model.")
    surfs = bem.get("surfs", [])
    if len(surfs) != 3:
        raise ValueError(f"Expected 3 BEM layers, got {len(surfs)}.")
    radii_by_id: dict[int, float] = {}
    head_center = np.zeros(3, dtype=np.float64)
    sigmas: list[float] = []
    for surf in surfs:
        if int(surf["coord_frame"]) != int(FIFF.FIFFV_COORD_MRI):
            raise ValueError(f"BEM surface coord_frame must be MRI (5), got {surf['coord_frame']}.")
        rr = np.asarray(surf["rr"], dtype=np.float64)
        tris = np.asarray(surf["tris"], dtype=np.int32)
        sigma = float(surf["sigma"])
        if rr.ndim != 2 or rr.shape[1] != 3 or not np.all(np.isfinite(rr)) or tris.size == 0 or sigma <= 0.0:
            raise ValueError("Malformed BEM surface geometry or conductivity.")
        center = np.mean(rr, axis=0)
        if int(surf["id"]) == int(FIFF.FIFFV_BEM_SURF_ID_HEAD):
            head_center = center
        radii_by_id[int(surf["id"])] = float(np.median(np.linalg.norm(rr - center, axis=1)))
        sigmas.append(sigma)

    expected_ids = {
        int(FIFF.FIFFV_BEM_SURF_ID_BRAIN),
        int(FIFF.FIFFV_BEM_SURF_ID_SKULL),
        int(FIFF.FIFFV_BEM_SURF_ID_HEAD),
    }
    if set(radii_by_id.keys()) != expected_ids:
        raise ValueError(f"Unexpected BEM surface IDs: {sorted(radii_by_id.keys())}")
    r_brain = radii_by_id[int(FIFF.FIFFV_BEM_SURF_ID_BRAIN)]
    r_skull = radii_by_id[int(FIFF.FIFFV_BEM_SURF_ID_SKULL)]
    r_head = radii_by_id[int(FIFF.FIFFV_BEM_SURF_ID_HEAD)]
    if not (0.04 < r_brain < r_skull < r_head < 0.14):
        raise ValueError(f"BEM layer nesting invalid (m): brain={r_brain:.4f}, skull={r_skull:.4f}, head={r_head:.4f}")
    sol = np.asarray(bem["solution"], dtype=np.float64)
    if sol.ndim != 2 or sol.shape[0] != sol.shape[1] or not np.all(np.isfinite(sol)):
        raise ValueError("BEM solution matrix is invalid or non-finite.")

    src = mne.read_source_spaces(str(base / "fsaverage-src.fif"), verbose="ERROR")
    if len(src) != 2:
        raise ValueError(f"Expected 2 cortical hemispheres, got {len(src)}.")
    expected_vertno = np.arange(EXPECTED_HEMI_VERTICES, dtype=np.int32)
    for idx, hemi_id in enumerate((101, 102)):
        hemi = src[idx]
        if int(hemi["id"]) != hemi_id or int(hemi["coord_frame"]) != int(FIFF.FIFFV_COORD_MRI):
            raise ValueError(f"Invalid hemisphere metadata at index {idx}.")
        if int(hemi["nuse"]) != EXPECTED_HEMI_VERTICES or not np.array_equal(hemi["vertno"], expected_vertno):
            raise ValueError(f"Source space hemisphere {idx} does not match contiguous ico-5 vertices.")
        rr = np.asarray(hemi["rr"], dtype=np.float64)[hemi["vertno"]]
        if not np.all(np.isfinite(rr)) or float(np.max(np.linalg.norm(rr, axis=1))) > 0.12:
            raise ValueError(f"Source space coordinates out of meter bounds in hemisphere {idx}.")

    info = mne.create_info(list(STANDARD_19_EEG_CHANNELS), 250.0, "eeg")
    info.set_montage("colin27_1020")
    pos_head = np.array([ch["loc"][:3] for ch in info["chs"]], dtype=np.float64)
    if pos_head.shape != (len(STANDARD_19_EEG_CHANNELS), 3) or not np.all(np.isfinite(pos_head)):
        raise ValueError("Non-finite electrode coordinates in colin27_1020.")
    pos_mri = (np.hstack([pos_head, np.ones((len(pos_head), 1))]) @ trans_mat.T)[:, :3]
    sensor_radii = np.linalg.norm(pos_mri - head_center, axis=1)
    if float(np.min(sensor_radii)) < 0.05 or float(np.max(sensor_radii)) > 0.15:
        raise ValueError("Transformed 19-ch sensor radii out of expected head range (m).")

    display_npz = (
        Path(display_cortex_npz)
        if display_cortex_npz is not None
        else Path(__file__).resolve().parents[2] / "assets" / "topomap_3d" / "fsaverage_ico5_cortex_v1.npz"
    )
    display_meta_path = display_npz.with_suffix(".json")
    if not display_npz.is_file():
        raise ValueError(f"Missing display surface asset: {display_npz}")
    if not display_meta_path.is_file():
        raise ValueError(f"Missing display surface metadata: {display_meta_path}")
    display_meta = json.loads(display_meta_path.read_text(encoding="utf-8"))
    if (
        display_meta.get("model_id") != DISPLAY_FSAVERAGE_MODEL_ID
        or display_meta.get("source_subject") != "fsaverage"
        or display_meta.get("target_coordinate_frame") != "gnm_native"
        or int(display_meta.get("vertex_count", -1)) != EXPECTED_TOTAL_VERTICES
        or int(display_meta.get("lh_vertex_count", -1)) != EXPECTED_HEMI_VERTICES
        or int(display_meta.get("rh_vertex_count", -1)) != EXPECTED_HEMI_VERTICES
    ):
        raise ValueError("Display surface metadata does not identify the expected fsaverage ico-5 mesh.")
    actual_display_sha256 = hashlib.sha256(display_npz.read_bytes()).hexdigest().lower()
    if actual_display_sha256 != str(display_meta.get("npz_sha256", "")).lower():
        raise ValueError("Display surface NPZ does not match its metadata SHA-256.")
    with np.load(display_npz, allow_pickle=False) as archive:
        disp_verts = np.asarray(archive["vertices"], dtype=np.float32)
        disp_tris = np.asarray(archive["triangles"], dtype=np.int32)
    if disp_verts.shape != (EXPECTED_TOTAL_VERTICES, 3) or not np.all(np.isfinite(disp_verts)):
        raise ValueError(f"Display surface vertex shape mismatch: {disp_verts.shape}")
    if disp_tris.shape != (40960, 3) or int(disp_tris.min()) < 0 or int(disp_tris.max()) >= EXPECTED_TOTAL_VERTICES:
        raise ValueError(f"Display surface topology shape or index is invalid: {disp_tris.shape}")

    # The source space uses local ico-5 vertex ids in ascending order per hemisphere.
    # Compare its exact face index sets with the display mesh; count-only checks could
    # otherwise accept a same-sized mesh whose values land on unrelated vertices.
    for hemi_index, hemi in enumerate(src):
        offset = hemi_index * EXPECTED_HEMI_VERTICES
        actual_faces = disp_tris[
            hemi_index * 20480 : (hemi_index + 1) * 20480
        ] - offset
        source_faces = np.asarray(hemi["use_tris"], dtype=np.int32)
        actual_sorted = np.sort(actual_faces, axis=1)
        source_sorted = np.sort(source_faces, axis=1)
        actual_order = np.lexsort((actual_sorted[:, 2], actual_sorted[:, 1], actual_sorted[:, 0]))
        source_order = np.lexsort((source_sorted[:, 2], source_sorted[:, 1], source_sorted[:, 0]))
        if not np.array_equal(actual_sorted[actual_order], source_sorted[source_order]):
            raise ValueError(f"Display surface face topology is not source-space aligned for hemisphere {hemi_index}.")

    return {
        "geometry_verified": True,
        "coord_frame": "MRI (FIFFV_COORD_MRI=5)",
        "bem_sigmas": sigmas,
        "bem_radii_m": {"brain": r_brain, "skull": r_skull, "head": r_head},
        "lh_vertices": EXPECTED_HEMI_VERTICES,
        "rh_vertices": EXPECTED_HEMI_VERTICES,
        "total_vertices": EXPECTED_TOTAL_VERTICES,
        "montage": "colin27_1020",
        "sensor_count": len(STANDARD_19_EEG_CHANNELS),
        "display_surface_id": DISPLAY_FSAVERAGE_MODEL_ID,
        "display_surface_sha256": actual_display_sha256,
        "vertex_mapping_id": DISPLAY_VERTEX_MAPPING_ID,
    }
