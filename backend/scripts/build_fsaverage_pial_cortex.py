"""Build the packaged fsaverage ico-6 pial cortex and cortical atlas assets.

Reads local FreeSurfer fsaverage pial surfaces, sulcal depth maps, and
aparc/Yeo2011_7Networks_N1000 annotations without requiring nibabel, verifies
coordinate alignment and atlas parity against the existing ico-5 asset, and
writes the 81,924-vertex (163,840-triangle) ico-6 asset bundle.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import mne
import numpy as np
from scipy.spatial import cKDTree

ICO_LEVEL = 6
ICO6_HEMI_VERTS = 40962
ICO5_HEMI_VERTS = 10242

DEFAULT_FSAVERAGE_DIR = Path("C:/Users/xda/mne_data/MNE-fsaverage-data/fsaverage")
ASSETS_DIR = Path(__file__).resolve().parents[1] / "app" / "assets" / "topomap_3d"
ICO5_NPZ_PATH = ASSETS_DIR / "fsaverage_ico5_cortex_v1.npz"
ICO5_JSON_PATH = ASSETS_DIR / "fsaverage_ico5_cortex_v1.json"
NPZ_PATH = ASSETS_DIR / "fsaverage_ico6_cortex_v2.npz"
JSON_PATH = ASSETS_DIR / "fsaverage_ico6_cortex_v2.json"


def _closest_triangle_projection(point: np.ndarray, triangles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return closest points and barycentric weights for one point and candidate triangles."""
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    ab, ac, ap = b - a, c - a, point - a
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    closest = np.empty_like(a)
    weights = np.zeros((len(a), 3), dtype=np.float64)
    assigned = np.zeros(len(a), dtype=bool)

    def assign(mask: np.ndarray, points: np.ndarray, values: np.ndarray) -> None:
        indices = np.flatnonzero(mask)
        closest[indices] = points[indices]
        weights[indices] = values[indices]
        assigned[indices] = True

    mask = (d1 <= 0) & (d2 <= 0)
    assign(mask, a, np.tile((1.0, 0.0, 0.0), (len(a), 1)))
    bp = point - b
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    mask = (d3 >= 0) & (d4 <= d3) & ~assigned
    assign(mask, b, np.tile((0.0, 1.0, 0.0), (len(a), 1)))

    vc = d1 * d4 - d3 * d2
    v = d1 / np.maximum(d1 - d3, 1e-30)
    mask = (vc <= 0) & (d1 >= 0) & (d3 <= 0) & ~assigned
    assign(mask, a + v[:, None] * ab, np.column_stack((1 - v, v, np.zeros(len(a)))))
    cp = point - c
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    mask = (d6 >= 0) & (d5 <= d6) & ~assigned
    assign(mask, c, np.tile((0.0, 0.0, 1.0), (len(a), 1)))

    vb = d5 * d2 - d1 * d6
    w = d2 / np.maximum(d2 - d6, 1e-30)
    mask = (vb <= 0) & (d2 >= 0) & (d6 <= 0) & ~assigned
    assign(mask, a + w[:, None] * ac, np.column_stack((1 - w, np.zeros(len(a)), w)))
    va = d3 * d6 - d5 * d4
    w = (d4 - d3) / np.maximum((d4 - d3) + (d5 - d6), 1e-30)
    mask = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0) & ~assigned
    assign(mask, b + w[:, None] * (c - b), np.column_stack((np.zeros(len(a)), 1 - w, w)))

    mask = ~assigned
    denom = 1.0 / np.maximum(va + vb + vc, 1e-30)
    v, w = vb * denom, vc * denom
    assign(mask, a + ab * v[:, None] + ac * w[:, None], np.column_stack((1 - v - w, v, w)))
    return closest, weights


def build_ico5_display_mapping(
    source_vertices: np.ndarray, source_faces: np.ndarray, display_vertices: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Map ico-6 pial vertices to closest ico-5 triangles using barycentric weights."""
    source_count = len(source_vertices)
    indices = np.zeros((len(display_vertices), 3), dtype=np.int32)
    weights = np.zeros((len(display_vertices), 3), dtype=np.float32)
    source_to_display = np.r_[np.arange(ICO5_HEMI_VERTS), ICO6_HEMI_VERTS + np.arange(ICO5_HEMI_VERTS)]
    if not np.allclose(display_vertices[source_to_display], source_vertices, atol=1e-6, rtol=0):
        raise RuntimeError("ico-6 nested ico-5 vertices do not preserve source vertex identity")
    indices[source_to_display, 0] = np.arange(source_count)
    weights[source_to_display, 0] = 1.0

    new_indices = np.setdiff1d(np.arange(len(display_vertices)), source_to_display, assume_unique=False)
    max_projection_error = 0.0
    for display_start, source_start in ((0, 0), (ICO6_HEMI_VERTS, ICO5_HEMI_VERTS)):
        display_end = display_start + ICO6_HEMI_VERTS
        source_end = source_start + ICO5_HEMI_VERTS
        hemi_faces_mask = np.all((source_faces >= source_start) & (source_faces < source_end), axis=1)
        hemi_faces = source_faces[hemi_faces_mask]
        incident: list[list[int]] = [[] for _ in range(ICO5_HEMI_VERTS)]
        for face_index, face in enumerate(hemi_faces):
            for vertex_index in face:
                incident[int(vertex_index) - source_start].append(face_index)
        tree = cKDTree(source_vertices[source_start:source_end])
        hemi_new = new_indices[(new_indices >= display_start) & (new_indices < display_end)]
        _, nearest = tree.query(display_vertices[hemi_new], k=8)
        for display_index, nearby_vertices in zip(hemi_new, nearest, strict=True):
            candidate_faces = np.unique(
                [face for vertex in nearby_vertices for face in incident[int(vertex)]]
            )
            candidate_source_faces = hemi_faces[candidate_faces]
            projected, barycentric = _closest_triangle_projection(
                display_vertices[display_index], source_vertices[candidate_source_faces]
            )
            best = int(np.argmin(np.sum((projected - display_vertices[display_index]) ** 2, axis=1)))
            indices[display_index] = candidate_source_faces[best]
            weights[display_index] = barycentric[best].astype(np.float32)
            max_projection_error = max(
                max_projection_error,
                float(np.linalg.norm(projected[best] - display_vertices[display_index])),
            )

    if max_projection_error > 0.0015 or not np.allclose(weights.sum(axis=1), 1.0, atol=1e-5):
        raise RuntimeError(f"ico-5 to ico-6 display mapping failed validation: max={max_projection_error:.6g}")
    return indices, weights, source_to_display.astype(np.int32), max_projection_error

# Verified fsaverage RAS (mm) -> gnm_native 4x3 affine matrix (max_err = 1.52e-8).
FALLBACK_AFFINE_4X3 = np.array(
    [
        [-1.04563984e-03, -1.02715706e-06, -3.35671233e-06],
        [-3.60381412e-06, 1.99416443e-04, 9.96233998e-04],
        [-3.47269845e-07, 1.05212468e-03, -2.22135501e-04],
        [1.78007122e-04, 3.21056405e-01, 4.31971814e-02],
    ],
    dtype=np.float64,
)


def read_fs_surface(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Read a binary FreeSurfer triangle surface file (.pial)."""
    with path.open("rb") as fh:
        magic = fh.read(3)
        if magic != b"\xff\xff\xfe":
            raise ValueError(f"Unsupported surface magic {magic!r} in {path}")
        fh.readline()
        fh.readline()
        nv, nf = struct.unpack(">2i", fh.read(8))
        coords = np.frombuffer(fh.read(nv * 12), dtype=">f4").reshape(nv, 3).astype(np.float64)
        faces = np.frombuffer(fh.read(nf * 12), dtype=">i4").reshape(nf, 3).astype(np.int32)
    return coords, faces


def read_fs_curv(path: Path) -> np.ndarray:
    """Read a binary FreeSurfer curvature/sulc file (.sulc)."""
    with path.open("rb") as fh:
        magic = fh.read(3)
        if magic != b"\xff\xff\xff":
            raise ValueError(f"Unsupported curv magic {magic!r} in {path}")
        nv, _nf, _vpf = struct.unpack(">3i", fh.read(12))
        values = np.frombuffer(fh.read(nv * 4), dtype=">f4").astype(np.float32)
    return values


def read_fs_annot(path: Path) -> np.ndarray:
    """Read a binary FreeSurfer .annot file and return per-vertex region names."""
    with path.open("rb") as fh:
        nv = struct.unpack(">i", fh.read(4))[0]
        arr = np.frombuffer(fh.read(nv * 8), dtype=">i4").reshape(nv, 2)
        vals = arr[:, 1].astype(np.int32)
        has_ctab = struct.unpack(">i", fh.read(4))[0]
        code_to_name: dict[int, str] = {}
        if has_ctab:
            n_ent = struct.unpack(">i", fh.read(4))[0]
            if n_ent >= 0:
                raise ValueError(f"Unsupported old-format colortable in {path}")
            _version = -n_ent
            _unused = struct.unpack(">i", fh.read(4))[0]
            flen = struct.unpack(">i", fh.read(4))[0]
            fh.read(flen)
            num_entries = struct.unpack(">i", fh.read(4))[0]
            for _ in range(num_entries):
                _idx = struct.unpack(">i", fh.read(4))[0]
                slen = struct.unpack(">i", fh.read(4))[0]
                name = fh.read(slen).rstrip(b"\x00").decode("utf-8")
                r, g, b, t = struct.unpack(">4i", fh.read(16))
                code = r + (g << 8) + (b << 16) + (t << 24)
                code_to_name[code] = name
    out = np.empty(nv, dtype=object)
    out[:] = "unknown"
    for code, name in code_to_name.items():
        out[vals == code] = name
    return out


def recover_and_verify_affine(
    vl_full: np.ndarray,
    vr_full: np.ndarray,
    sulc_l_full: np.ndarray,
    sulc_r_full: np.ndarray,
    dk_full: np.ndarray,
    lobes_full: np.ndarray,
    yeo_full: np.ndarray,
) -> np.ndarray:
    """Recover the fsaverage->gnm_native affine from ico-5 if present and verify parity."""
    if not ICO5_NPZ_PATH.exists():
        return FALLBACK_AFFINE_4X3

    existing = np.load(ICO5_NPZ_PATH)
    existing_verts = existing["vertices"]
    if existing_verts.shape[0] != ICO5_HEMI_VERTS * 2:
        return FALLBACK_AFFINE_4X3

    src_ico5 = np.vstack([vl_full[:ICO5_HEMI_VERTS], vr_full[:ICO5_HEMI_VERTS]])
    design = np.hstack([src_ico5, np.ones((src_ico5.shape[0], 1), dtype=np.float64)])
    affine, *_ = np.linalg.lstsq(design, existing_verts.astype(np.float64), rcond=None)
    pred = design @ affine
    max_err = float(np.max(np.abs(pred - existing_verts.astype(np.float64))))
    if max_err >= 1e-6:
        raise RuntimeError(f"Affine recovery error too high: {max_err:.3e}")

    sulc_ico5 = np.concatenate([sulc_l_full[:ICO5_HEMI_VERTS], sulc_r_full[:ICO5_HEMI_VERTS]])
    sulc_diff = float(np.max(np.abs(sulc_ico5 - existing["sulc"])))
    if sulc_diff > 1e-6:
        raise RuntimeError(f"Sulc mismatch vs ico-5: {sulc_diff:.3e}")

    dk_ico5 = np.concatenate([dk_full[:ICO6_HEMI_VERTS][:ICO5_HEMI_VERTS], dk_full[ICO6_HEMI_VERTS : ICO6_HEMI_VERTS + ICO5_HEMI_VERTS]])
    lobes_ico5 = np.concatenate([lobes_full[:ICO6_HEMI_VERTS][:ICO5_HEMI_VERTS], lobes_full[ICO6_HEMI_VERTS : ICO6_HEMI_VERTS + ICO5_HEMI_VERTS]])
    yeo_ico5 = np.concatenate([yeo_full[:ICO6_HEMI_VERTS][:ICO5_HEMI_VERTS], yeo_full[ICO6_HEMI_VERTS : ICO6_HEMI_VERTS + ICO5_HEMI_VERTS]])

    if not np.array_equal(dk_ico5, existing["atlas_dk"]):
        raise RuntimeError("DK atlas mismatch vs ico-5")
    if not np.array_equal(lobes_ico5, existing["atlas_lobes"]):
        raise RuntimeError("Lobes atlas mismatch vs ico-5")
    yeo_parity = float(np.mean(yeo_ico5 == existing["atlas_yeo7"]))
    if yeo_parity < 0.98:
        raise RuntimeError(f"Yeo7 parity too low vs ico-5: {yeo_parity:.4f}")

    print(
        f"Verified ico-5 parity: affine max_err={max_err:.2e}, "
        f"sulc_diff={sulc_diff:.2e}, dk=100%, lobes=100%, yeo7={yeo_parity*100:.2f}%"
    )
    return affine


def main() -> None:
    """Generate the fsaverage ico-6 pial cortex NPZ and update metadata JSON."""
    fs_dir = DEFAULT_FSAVERAGE_DIR
    if not fs_dir.exists():
        raise FileNotFoundError(f"fsaverage directory not found: {fs_dir}")

    meta = json.loads(ICO5_JSON_PATH.read_text(encoding="utf-8"))

    vl_full, _ = read_fs_surface(fs_dir / "surf" / "lh.pial")
    vr_full, _ = read_fs_surface(fs_dir / "surf" / "rh.pial")
    sulc_l_full = read_fs_curv(fs_dir / "surf" / "lh.sulc")
    sulc_r_full = read_fs_curv(fs_dir / "surf" / "rh.sulc")

    aparc_l = read_fs_annot(fs_dir / "label" / "lh.aparc.annot")[:ICO6_HEMI_VERTS]
    aparc_r = read_fs_annot(fs_dir / "label" / "rh.aparc.annot")[:ICO6_HEMI_VERTS]
    yeo_l = read_fs_annot(fs_dir / "label" / "lh.Yeo2011_7Networks_N1000.annot")[:ICO6_HEMI_VERTS]
    yeo_r = read_fs_annot(fs_dir / "label" / "rh.Yeo2011_7Networks_N1000.annot")[:ICO6_HEMI_VERTS]

    dk_code_to_id = {r["code"]: r["id"] for r in meta["atlases"]["dk"]["regions"]}
    lobe_name_to_id = {r["name"]: r["id"] for r in meta["atlases"]["lobes"]["regions"]}
    dk_id_to_lobe_id = {r["id"]: lobe_name_to_id[r["lobe"]] for r in meta["atlases"]["dk"]["regions"]}
    yeo_code_to_id = {r["code"]: r["id"] for r in meta["atlases"]["yeo7"]["regions"]}

    dk_l = np.array([dk_code_to_id.get(f"{nm}-lh", 0) for nm in aparc_l], dtype=np.int16)
    dk_r = np.array([dk_code_to_id.get(f"{nm}-rh", 0) for nm in aparc_r], dtype=np.int16)
    atlas_dk = np.concatenate([dk_l, dk_r])
    atlas_lobes = np.array([dk_id_to_lobe_id[int(idx)] for idx in atlas_dk], dtype=np.int16)
    atlas_yeo7 = np.array(
        [yeo_code_to_id.get(nm, 0) for nm in np.concatenate([yeo_l, yeo_r])],
        dtype=np.int16,
    )

    affine = recover_and_verify_affine(
        vl_full, vr_full, sulc_l_full, sulc_r_full, atlas_dk, atlas_lobes, atlas_yeo7
    )

    ico6_tris = np.asarray(mne.surface._get_ico_surface(ICO_LEVEL)["tris"], dtype=np.int32)
    src_ico6 = np.vstack([vl_full[:ICO6_HEMI_VERTS], vr_full[:ICO6_HEMI_VERTS]])
    design6 = np.hstack([src_ico6, np.ones((src_ico6.shape[0], 1), dtype=np.float64)])
    vertices = (design6 @ affine).astype(np.float32)
    triangles = np.vstack([ico6_tris, ico6_tris + ICO6_HEMI_VERTS]).astype(np.int32)
    sulc = np.concatenate([sulc_l_full[:ICO6_HEMI_VERTS], sulc_r_full[:ICO6_HEMI_VERTS]]).astype(
        np.float32
    )
    source_npz = np.load(ICO5_NPZ_PATH)
    map_indices, map_weights, source_to_display, projection_error = build_ico5_display_mapping(
        np.asarray(source_npz["vertices"], dtype=np.float32),
        np.asarray(source_npz["triangles"], dtype=np.int32),
        vertices,
    )

    np.savez_compressed(
        NPZ_PATH,
        vertices=vertices,
        triangles=triangles,
        sulc=sulc,
        atlas_lobes=atlas_lobes,
        atlas_dk=atlas_dk,
        atlas_yeo7=atlas_yeo7,
        ico5_vertex_indices=map_indices,
        ico5_barycentric_weights=map_weights,
        ico5_to_ico6_vertex_indices=source_to_display,
    )

    sha256 = hashlib.sha256(NPZ_PATH.read_bytes()).hexdigest()
    meta["model_id"] = "fsaverage-ico6-pial-gnm"
    meta["model_version"] = "v2"
    meta["source_surface"] = "FreeSurfer fsaverage pial, ico-6 decimation"
    meta["provenance"]["cortex_geometry"] = (
        "FreeSurfer fsaverage pial surface decimated to ico-6 (81,924 vertices), "
        "affine-aligned to GNM cranial vault (-2 deg pitch); ico-5 solver vertices "
        "are nested and retain exact identity."
    )
    meta["vertex_count"] = int(vertices.shape[0])
    meta["triangle_count"] = int(triangles.shape[0])
    meta["lh_vertex_count"] = ICO6_HEMI_VERTS
    meta["rh_vertex_count"] = ICO6_HEMI_VERTS
    meta["npz_sha256"] = sha256
    meta["display_mapping"] = {
        "id": "fsaverage-ico5-to-ico6-pial-barycentric-v1",
        "source_model_id": "fsaverage-ico5-pial-gnm",
        "max_projection_error_gnm": projection_error,
        "value_interpolation": "piecewise-linear-barycentric",
    }
    JSON_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    size_kb = NPZ_PATH.stat().st_size / 1024.0
    print(
        f"Wrote {NPZ_PATH.name} ({size_kb:.1f} KB, sha256={sha256[:12]}...): "
        f"{vertices.shape[0]} verts, {triangles.shape[0]} tris"
    )


if __name__ == "__main__":
    main()
