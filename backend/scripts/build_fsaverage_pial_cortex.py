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

ICO_LEVEL = 6
ICO6_HEMI_VERTS = 40962
ICO5_HEMI_VERTS = 10242

DEFAULT_FSAVERAGE_DIR = Path("C:/Users/xda/mne_data/MNE-fsaverage-data/fsaverage")
ASSETS_DIR = Path(__file__).resolve().parents[1] / "app" / "assets" / "topomap_3d"
ICO5_NPZ_PATH = ASSETS_DIR / "fsaverage_ico5_cortex_v1.npz"
ICO5_JSON_PATH = ASSETS_DIR / "fsaverage_ico5_cortex_v1.json"
NPZ_PATH = ASSETS_DIR / "fsaverage_ico6_cortex_v2.npz"
JSON_PATH = ASSETS_DIR / "fsaverage_ico6_cortex_v2.json"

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

    np.savez_compressed(
        NPZ_PATH,
        vertices=vertices,
        triangles=triangles,
        sulc=sulc,
        atlas_lobes=atlas_lobes,
        atlas_dk=atlas_dk,
        atlas_yeo7=atlas_yeo7,
    )

    sha256 = hashlib.sha256(NPZ_PATH.read_bytes()).hexdigest()
    meta["model_id"] = "fsaverage-ico6-pial-gnm"
    meta["model_version"] = "v2"
    meta["vertex_count"] = int(vertices.shape[0])
    meta["triangle_count"] = int(triangles.shape[0])
    meta["lh_vertex_count"] = ICO6_HEMI_VERTS
    meta["rh_vertex_count"] = ICO6_HEMI_VERTS
    meta["npz_sha256"] = sha256
    JSON_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    size_kb = NPZ_PATH.stat().st_size / 1024.0
    print(
        f"Wrote {NPZ_PATH.name} ({size_kb:.1f} KB, sha256={sha256[:12]}...): "
        f"{vertices.shape[0]} verts, {triangles.shape[0]} tris"
    )


if __name__ == "__main__":
    main()
