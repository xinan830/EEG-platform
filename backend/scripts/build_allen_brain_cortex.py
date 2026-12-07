"""Build the packaged Allen Brain (Visible Human Male) cortex, hindbrain & deep assets.

Extracts 104 outer cortical gyri, 30 cerebellum/brainstem structures, and 143
deep subcortical/limbic/ventricular structures from the HuBMAP/Allen Brain GLB,
simplifies them with vectorized QEM vertex clustering, fits them for GNM display,
computes sulcal depth, and packs native lobe/Allen labels. DK/Yeo-7 stay on fsaverage.
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from copy import deepcopy
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull, cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from allen_atlas_catalog import (  # noqa: E402
    CORTEX_LOBE_MAP,
    CORTEX_STRUCTURES,
    PROCRUSTES_LANDMARK_PAIRS,
    build_allen_atlas_regions,
    classify_deep_group,
    describe_deep_structure,
    describe_hindbrain_structure,
)
from app.services.analysis.results.topomap_3d_assets import load_topomap_3d_assets  # noqa: E402

DEFAULT_GLB_PATH = Path(r"C:\Users\xda\Downloads\3d-vh-m-allen-brain.glb")
ASSETS_DIR = Path(__file__).resolve().parents[1] / "app" / "assets" / "topomap_3d"
NPZ_PATH = ASSETS_DIR / "allen_vh_m_cortex_v1.npz"
JSON_PATH = ASSETS_DIR / "allen_vh_m_cortex_v1.json"
FSAVERAGE_NPZ_PATH = ASSETS_DIR / "fsaverage_ico5_cortex_v1.npz"
FSAVERAGE_JSON_PATH = ASSETS_DIR / "fsaverage_ico5_cortex_v1.json"
SKIN_NPZ_PATH = ASSETS_DIR / "gnm_skin_mesh.npz"
SKULL_CLEARANCE_FACTOR = 0.99
CROWN_UP_OFFSET_M = 0.0035

CORTEX_CELL_SIZE = 0.0020
HINDBRAIN_CELL_SIZE = 0.0018
DEEP_CELL_SIZE = 0.0018

EXCLUDE_KW = ("white_matter", "ventricle", "aqueduct", "central_canal", "deep_nuclei")
HINDBRAIN_KW = (
    "cerebellum",
    "cerebellar_vermis",
    "pons",
    "pontine",
    "medulla_oblongata",
    "midbrain_tegmentum",
    "cerebral_peduncle",
    "colliculus",
    "cerebellar_peduncle",
    "inferior_olive",
)

_GLTF_DT = {5120: "i1", 5121: "u1", 5122: "i2", 5123: "u2", 5125: "u4", 5126: "f4"}
_GLTF_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def classify_mesh(name: str) -> str:
    """Classify an Allen Brain GLB mesh into cortex, hindbrain, or exclude."""
    lo = name.lower()
    if any(k in lo for k in EXCLUDE_KW):
        return "exclude"
    if any(k in lo for k in HINDBRAIN_KW):
        return "hindbrain"
    base = name[:-2] if name.endswith(("_L", "_R")) else name
    if base in CORTEX_LOBE_MAP:
        return "cortex"
    return "exclude"


def read_glb_meshes(glb_path: Path) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """Parse glTF 2.0 binary GLB and return (name, verts_f64, tris_i32) list."""
    with glb_path.open("rb") as fh:
        magic, _ver, _total_len = struct.unpack("<4sII", fh.read(12))
        if magic != b"glTF":
            raise ValueError(f"Invalid GLB magic {magic!r} in {glb_path}")
        c0_len, _ = struct.unpack("<I4s", fh.read(8))
        gltf = json.loads(fh.read(c0_len).decode("utf-8"))
        c1_len, _ = struct.unpack("<I4s", fh.read(8))
        bin_data = fh.read(c1_len)

    accessors, bvs = gltf["accessors"], gltf["bufferViews"]

    def read_acc(idx: int) -> np.ndarray:
        acc = accessors[idx]
        bv = bvs[acc["bufferView"]]
        off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        dt = np.dtype("<" + _GLTF_DT[acc["componentType"]])
        nc = _GLTF_NC[acc["type"]]
        arr = np.frombuffer(bin_data, dtype=dt, count=acc["count"] * nc, offset=off)
        return arr.reshape(acc["count"], nc) if nc > 1 else arr

    return [
        (
            m["name"],
            read_acc(m["primitives"][0]["attributes"]["POSITION"]).astype(np.float64),
            read_acc(m["primitives"][0]["indices"]).reshape(-1, 3).astype(np.int32),
        )
        for m in gltf["meshes"]
    ]


def qem_cluster_mesh(verts: np.ndarray, tris: np.ndarray, cell_size: float) -> tuple[np.ndarray, np.ndarray]:
    """Simplify a triangle mesh via vectorized QEM vertex clustering."""
    q = np.floor(verts / cell_size).astype(np.int64)
    uniq_q, inv = np.unique(q, axis=0, return_inverse=True)
    m = len(uniq_q)

    nt = inv[tris]
    valid = (nt[:, 0] != nt[:, 1]) & (nt[:, 1] != nt[:, 2]) & (nt[:, 2] != nt[:, 0])
    nt = nt[valid]
    if len(nt) > 0:
        snt = np.sort(nt, axis=1)
        _, uidx = np.unique(snt, axis=0, return_index=True)
        nt = nt[np.sort(uidx)]

    counts = np.bincount(inv, minlength=m).astype(np.float64)
    mean_v = np.zeros((m, 3), dtype=np.float64)
    for d in range(3):
        mean_v[:, d] = np.bincount(inv, weights=verts[:, d], minlength=m) / np.maximum(counts, 1.0)

    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    area = np.linalg.norm(fn, axis=1, keepdims=True)
    nrm = fn / np.maximum(area, 1e-12)
    d_val = -np.sum(nrm * v0, axis=1, keepdims=True)

    w = area[:, 0]
    a_face = nrm[:, :, None] * nrm[:, None, :] * w[:, None, None]
    b_face = (-nrm * d_val) * w[:, None]

    a_mat = np.zeros((m, 3, 3), dtype=np.float64)
    b_vec = np.zeros((m, 3), dtype=np.float64)
    for corner in range(3):
        c_idx = inv[tris[:, corner]]
        np.add.at(a_mat, c_idx, a_face)
        np.add.at(b_vec, c_idx, b_face)

    reg = 1e-3 * np.maximum(np.trace(a_mat, axis1=1, axis2=2), 1e-9)
    a_reg = a_mat + reg[:, None, None] * np.eye(3)[None, :, :]
    b_reg = b_vec + reg[:, None] * mean_v
    sol = np.linalg.solve(a_reg, b_reg[:, :, None])[:, :, 0]

    delta = sol - mean_v
    dist = np.linalg.norm(delta, axis=1, keepdims=True)
    scale = np.minimum(1.0, (0.75 * cell_size) / np.maximum(dist, 1e-12))
    out_v = mean_v + delta * scale

    used = np.unique(nt)
    remap = np.full(m, -1, dtype=np.int32)
    remap[used] = np.arange(len(used), dtype=np.int32)
    return out_v[used].astype(np.float64), remap[nt].astype(np.int32)


def compute_vertex_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Compute area-weighted outward vertex unit normals."""
    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(verts, dtype=np.float64)
    for c in range(3):
        np.add.at(vn, tris[:, c], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-12)


def compute_sulc(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Compute anatomical sulcal depth from convex-hull inward distance and 1-ring concavity."""
    hull = ConvexHull(verts)
    a_eq, b_eq = hull.equations[:, :3], hull.equations[:, 3]
    hull_depth = np.maximum(0.0, -np.max(verts @ a_eq.T + b_eq[None, :], axis=1))
    p95 = max(float(np.percentile(hull_depth, 95)), 1e-6)
    hull_norm = np.clip(hull_depth / p95, 0.0, 1.35)

    vn = compute_vertex_normals(verts, tris)
    nbr_sum = np.zeros_like(verts, dtype=np.float64)
    nbr_cnt = np.zeros(len(verts), dtype=np.float64)
    for a, b in ((0, 1), (1, 2), (2, 0)):
        np.add.at(nbr_sum, tris[:, a], verts[tris[:, b]])
        np.add.at(nbr_sum, tris[:, b], verts[tris[:, a]])
        np.add.at(nbr_cnt, tris[:, a], 1.0)
        np.add.at(nbr_cnt, tris[:, b], 1.0)
    concavity = np.sum((nbr_sum / np.maximum(nbr_cnt[:, None], 1.0) - verts) * vn, axis=1)
    conc_std = max(float(np.std(concavity)), 1e-9)
    conc_norm = np.clip((concavity - float(np.mean(concavity))) / conc_std, -0.8, 0.9)

    return np.clip(hull_norm + 0.55 * conc_norm - 0.35, -1.2, 2.0).astype(np.float32)


def simplify_and_mirror(items: list[tuple[str, np.ndarray, np.ndarray, int]], cell_size: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Simplify, verify positive volume, mirror X, flip winding, and tag per-vertex IDs."""
    v_parts, t_parts, id_parts = [], [], []
    offset = 0
    for name, raw_v, raw_t, tag_id in items:
        vc = raw_v - raw_v.mean(axis=0)
        vol = float(np.sum(np.einsum("ij,ij->i", vc[raw_t[:, 0]], np.cross(vc[raw_t[:, 1]], vc[raw_t[:, 2]]))) / 6.0)
        if vol < 0:
            raise RuntimeError(f"Negative signed volume before mirror in {name}: {vol:.3e}")

        sv, st = qem_cluster_mesh(raw_v, raw_t, cell_size)
        sv[:, 0] = -sv[:, 0]
        st = st[:, [0, 2, 1]]

        v_parts.append(sv)
        t_parts.append(st + offset)
        id_parts.append(np.full(len(sv), tag_id, dtype=np.int16))
        offset += len(sv)

    return np.vstack(v_parts), np.vstack(t_parts).astype(np.int32), np.concatenate(id_parts)


def fit_allen_procrustes_to_gnm(
    by_name: dict[str, tuple[str, np.ndarray, np.ndarray]],
    cortex_v_mirrored: np.ndarray,
    fsaverage_meta: dict,
):
    """Register mirrored Allen brain to upright GNM head frame via 32-landmark Procrustes."""
    assets = load_topomap_3d_assets()
    origin, right_ax, fwd_ax, up_ax = assets.head_origin, assets.right_axis, assets.forward_axis, assets.up_axis
    m_g2h = np.vstack([-right_ax, up_ax, fwd_ax])

    fs_npz = np.load(FSAVERAGE_NPZ_PATH)
    fs_h = (fs_npz["vertices"].astype(np.float64) - origin) @ m_g2h.T
    fs_dk = fs_npz["atlas_dk"]
    dk_code_to_id = {r["code"]: r["id"] for r in fsaverage_meta["atlases"]["dk"]["regions"]}

    src_pts, dst_pts = [], []
    for al_base, dk_base in PROCRUSTES_LANDMARK_PAIRS:
        for sfx_al, sfx_dk in (("_L", "-lh"), ("_R", "-rh")):
            av = by_name[al_base + sfx_al][1].copy()
            av[:, 0] = -av[:, 0]
            fv = fs_h[fs_dk == dk_code_to_id[dk_base + sfx_dk]]
            src_pts.append(av.mean(axis=0))
            dst_pts.append(fv.mean(axis=0))
    src, dst = np.asarray(src_pts), np.asarray(dst_pts)

    mu_s, mu_d = src.mean(axis=0), dst.mean(axis=0)
    sc, dc = src - mu_s, dst - mu_d
    u_svd, s_svd, vt_svd = np.linalg.svd(dc.T @ sc)
    d_mat = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(u_svd @ vt_svd)))])
    r_opt = u_svd @ d_mat @ vt_svd
    scale_opt = float(np.sum(s_svd * np.diag(d_mat)) / np.sum(sc ** 2))
    rms_mm = float(np.sqrt(np.mean(np.sum((scale_opt * (src @ r_opt.T) + (mu_d - scale_opt * (mu_s @ r_opt.T)) - dst) ** 2, axis=1)))) * 1000.0

    s_use = scale_opt * SKULL_CLEARANCE_FACTOR
    t_use = mu_d - s_use * (mu_s @ r_opt.T)
    pc_h_tmp = s_use * (cortex_v_mirrored @ r_opt.T) + t_use
    t_use[0] -= 0.5 * (float(pc_h_tmp[:, 0].min()) + float(pc_h_tmp[:, 0].max()))
    t_use[1] += CROWN_UP_OFFSET_M

    lin_m2g = s_use * (r_opt.T @ m_g2h)
    off_m2g = t_use @ m_g2h + origin
    raw_lin = lin_m2g.copy()
    raw_lin[0, :] = -raw_lin[0, :]
    raw_4x3 = np.vstack([raw_lin, off_m2g[None, :]])

    def to_gnm(pts_mirrored: np.ndarray) -> np.ndarray:
        return (pts_mirrored @ lin_m2g + off_m2g).astype(np.float64)

    return to_gnm, raw_4x3, assets, rms_mm, s_use


def main() -> None:
    """Build the Allen Brain cortex, hindbrain, and deep structures NPZ/JSON bundle."""
    if not DEFAULT_GLB_PATH.exists():
        raise FileNotFoundError(f"Allen Brain GLB not found: {DEFAULT_GLB_PATH}")

    raw_meshes = read_glb_meshes(DEFAULT_GLB_PATH)
    by_name = {nm: (nm, v, t) for nm, v, t in raw_meshes}

    n_base = len(CORTEX_STRUCTURES)
    lh_items, rh_items = [], []
    for idx, spec in enumerate(CORTEX_STRUCTURES):
        base = str(spec["base"])
        l_nm, r_nm = f"{base}_L", f"{base}_R"
        if l_nm not in by_name or r_nm not in by_name:
            raise RuntimeError(f"Missing cortical pair {l_nm} / {r_nm}")
        lh_items.append((*by_name[l_nm], 1 + idx))
        rh_items.append((*by_name[r_nm], 1 + n_base + idx))

    lh_v, lh_t, lh_allen = simplify_and_mirror(lh_items, CORTEX_CELL_SIZE)
    rh_v, rh_t, rh_allen = simplify_and_mirror(rh_items, CORTEX_CELL_SIZE)
    lh_count, rh_count = len(lh_v), len(rh_v)
    lh_tri_count, rh_tri_count = len(lh_t), len(rh_t)

    cortex_v = np.vstack([lh_v, rh_v])
    cortex_t = np.vstack([lh_t, rh_t + lh_count]).astype(np.int32)
    atlas_allen = np.concatenate([lh_allen, rh_allen]).astype(np.int16)

    id_to_lobe = {1 + i: int(s["lobe_id"]) for i, s in enumerate(CORTEX_STRUCTURES)}
    id_to_lobe.update({1 + n_base + i: int(s["lobe_id"]) for i, s in enumerate(CORTEX_STRUCTURES)})
    atlas_lobes = np.array([id_to_lobe[int(aid)] for aid in atlas_allen], dtype=np.int16)

    # Hindbrain ordered _L then _R for O(1) setDrawRange hemisphere split
    hb_raw = [m for m in raw_meshes if classify_mesh(m[0]) == "hindbrain"]
    hb_regions = [describe_hindbrain_structure(m[0], idx) for idx, m in enumerate(hb_raw, 1)]
    hb_id_by_name = {str(r["code"]): int(r["id"]) for r in hb_regions}
    hb_l = [(*m, hb_id_by_name[m[0]]) for m in hb_raw if m[0].endswith("_L")]
    hb_r = [(*m, hb_id_by_name[m[0]]) for m in hb_raw if not m[0].endswith("_L")]
    hb_lv, hb_lt, hb_lids = simplify_and_mirror(hb_l, HINDBRAIN_CELL_SIZE)
    hb_rv, hb_rt, hb_rids = simplify_and_mirror(hb_r, HINDBRAIN_CELL_SIZE)
    hb_lh_tri_count = len(hb_lt)
    hb_v = np.vstack([hb_lv, hb_rv])
    hb_t = np.vstack([hb_lt, hb_rt + len(hb_lv)]).astype(np.int32)

    # 32-landmark Procrustes registration in upright GNM head frame
    fsaverage_meta = json.loads(FSAVERAGE_JSON_PATH.read_text(encoding="utf-8"))
    to_gnm, raw_to_gnm_4x3, assets, rms_mm, s_use = fit_allen_procrustes_to_gnm(
        by_name, cortex_v, fsaverage_meta
    )

    cortex_gnm = to_gnm(cortex_v)
    hb_gnm = to_gnm(hb_v)

    # Verify bilateral 10-20 electrode symmetry & realistic skull clearance
    cortex_tree = cKDTree(cortex_gnm)
    max_asym_mm = 0.0
    for ch_l, ch_r in (("Fp1", "Fp2"), ("F3", "F4"), ("F7", "F8"), ("C3", "C4"), ("T7", "T8"), ("P3", "P4"), ("O1", "O2")):
        dl = float(cortex_tree.query(assets.channel_locations[ch_l]["coordinate_gnm"])[0])
        dr = float(cortex_tree.query(assets.channel_locations[ch_r]["coordinate_gnm"])[0])
        max_asym_mm = max(max_asym_mm, abs(dl - dr) * 1000.0)
        if not (0.006 <= dl <= 0.020 and 0.006 <= dr <= 0.020):
            raise RuntimeError(f"Electrode clearance out of [6, 20] mm range: {ch_l}={dl*1000:.1f}mm, {ch_r}={dr*1000:.1f}mm")
        if abs(dl - dr) >= 0.002:
            raise RuntimeError(f"Bilateral asymmetry >= 2mm for {ch_l}/{ch_r}: {dl*1000:.2f} vs {dr*1000:.2f}mm")
    for ch_mid in ("Fz", "Cz", "Pz"):
        d_mid = float(cortex_tree.query(assets.channel_locations[ch_mid]["coordinate_gnm"])[0])
        if not (0.007 <= d_mid <= 0.015):
            raise RuntimeError(f"Crown clearance out of [7, 15] mm range: {ch_mid}={d_mid*1000:.1f}mm")

    skin_verts = np.load(SKIN_NPZ_PATH)["vertices"].astype(np.float64)
    skin_hull = ConvexHull(skin_verts[skin_verts[:, 1] > 0.22])
    sa, sb = skin_hull.equations[:, :3], skin_hull.equations[:, 3]
    c_sd = float(np.max(cortex_gnm @ sa.T + sb[None, :]))
    h_sd = float(np.max(hb_gnm @ sa.T + sb[None, :]))
    if c_sd >= 0.0 or h_sd >= 0.0:
        raise RuntimeError(f"Scalp containment failed: cortex={c_sd*1000:.2f}mm, hind={h_sd*1000:.2f}mm")

    c_nrm = compute_vertex_normals(cortex_gnm, cortex_t)
    if float(np.mean(np.sum((cortex_gnm - cortex_gnm.mean(0)) * c_nrm, axis=1))) <= 0.0:
        raise RuntimeError("Inverted outward normals detected on cortex")

    cortex_sulc = np.concatenate([
        compute_sulc(cortex_gnm[:lh_count], lh_t),
        compute_sulc(cortex_gnm[lh_count:], rh_t),
    ]).astype(np.float32)
    hb_sulc = compute_sulc(hb_gnm, hb_t)

    # Build 3 deep subcortical groups (_L, midline, _R)
    deep_regions: list[dict[str, object]] = []
    deep_groups_meta: dict[str, dict[str, object]] = {}
    deep_npz: dict[str, np.ndarray] = {}
    deep_scalp_margins: dict[str, float] = {}
    deep_group_labels = {"limbic": "边缘/情绪记忆系统", "thalamus_bg": "丘脑与基底节核团", "ventricles_cc": "胼胝体与脑室系统"}

    next_deep_id = 1
    for gid in ("limbic", "thalamus_bg", "ventricles_cc"):
        members = [m for m in raw_meshes if classify_mesh(m[0]) == "exclude" and classify_deep_group(m[0]) == gid]
        l_mem = [m for m in members if m[0].endswith("_L")]
        m_mem = [m for m in members if not m[0].endswith(("_L", "_R"))]
        r_mem = [m for m in members if m[0].endswith("_R")]

        tagged: list[tuple[str, np.ndarray, np.ndarray, int]] = []
        slice_tris: dict[str, int] = {}
        for hemi_key, subset in (("lh", l_mem), ("mid", m_mem), ("rh", r_mem)):
            sub_items = []
            for nm, v, t in subset:
                deep_regions.append(describe_deep_structure(nm, gid, next_deep_id))
                sub_items.append((nm, v, t, next_deep_id))
                next_deep_id += 1
            if sub_items:
                sv, st, sids = simplify_and_mirror(sub_items, DEEP_CELL_SIZE)
                tagged.append((hemi_key, sv, st, sids))
                slice_tris[hemi_key] = len(st)
            else:
                slice_tris[hemi_key] = 0

        g_verts = to_gnm(np.vstack([x[1] for x in tagged]))
        v_off, t_parts, id_parts = 0, [], []
        for _, sv, st, sids in tagged:
            t_parts.append(st + v_off)
            id_parts.append(sids)
            v_off += len(sv)
        g_tris = np.vstack(t_parts).astype(np.int32)
        g_ids = np.concatenate(id_parts).astype(np.int16)
        g_sulc = compute_sulc(g_verts, g_tris)

        d_sd = float(np.max(g_verts @ sa.T + sb[None, :]))
        if d_sd >= 0.0:
            raise RuntimeError(f"Deep group {gid} outside scalp hull: {d_sd*1000:.2f}mm")
        deep_scalp_margins[gid] = d_sd

        deep_npz[f"deep_{gid}_vertices"] = g_verts.astype(np.float32)
        deep_npz[f"deep_{gid}_triangles"] = g_tris
        deep_npz[f"deep_{gid}_sulc"] = g_sulc
        deep_npz[f"deep_{gid}_region_ids"] = g_ids
        deep_groups_meta[gid] = {
            "id": gid,
            "name": deep_group_labels[gid],
            "lh_triangle_count": slice_tris["lh"],
            "mid_triangle_count": slice_tris["mid"],
            "rh_triangle_count": slice_tris["rh"],
        }

    np.savez_compressed(
        NPZ_PATH,
        vertices=cortex_gnm.astype(np.float32),
        triangles=cortex_t.astype(np.int32),
        sulc=cortex_sulc,
        atlas_lobes=atlas_lobes,
        atlas_allen=atlas_allen,
        hindbrain_vertices=hb_gnm.astype(np.float32),
        hindbrain_triangles=hb_t.astype(np.int32),
        hindbrain_sulc=hb_sulc,
        hindbrain_region_ids=np.concatenate([hb_lids, hb_rids]),
        **deep_npz,
    )

    sha256 = hashlib.sha256(NPZ_PATH.read_bytes()).hexdigest()
    allen_meta = deepcopy(fsaverage_meta)
    allen_meta["model_id"] = "allen-vh-m-brain-gnm"
    allen_meta["model_version"] = "v7-individual-hindbrain-structures"
    allen_meta["source_subject"] = "vh-m-allen-brain"
    allen_meta["source_surface"] = "allen_cortex_hindbrain_and_deep"
    allen_meta["vertex_count"] = int(cortex_gnm.shape[0])
    allen_meta["triangle_count"] = int(cortex_t.shape[0])
    allen_meta["lh_vertex_count"] = int(lh_count)
    allen_meta["rh_vertex_count"] = int(rh_count)
    allen_meta["lh_triangle_count"] = int(lh_tri_count)
    allen_meta["rh_triangle_count"] = int(rh_tri_count)
    allen_meta["hindbrain_vertex_count"] = int(hb_gnm.shape[0])
    allen_meta["hindbrain_triangle_count"] = int(hb_t.shape[0])
    allen_meta["hindbrain_lh_triangle_count"] = int(hb_lh_tri_count)
    allen_meta["hindbrain_regions"] = hb_regions
    allen_meta["atlases"] = {
        "lobes": fsaverage_meta["atlases"]["lobes"],
        "allen": {
        "id": "allen",
        "name": "Allen 104 脑回解剖",
        "regions": build_allen_atlas_regions(),
        },
    }
    allen_meta["deep_structures"] = {"regions": deep_regions, "groups": deep_groups_meta}
    allen_meta["npz_sha256"] = sha256
    allen_meta["provenance"] = {
        "cortex_geometry": "NIH HuBMAP Human Reference Atlas Visible Human Male Allen Brain GLB, simplified by QEM vertex clustering",
        "allen": "Native Allen 104 outer cortical gyral meshes; IDs preserve source structure identity",
        "lobes": "Derived from native Allen gyral structure labels",
        "source_glb_sha256": hashlib.sha256(DEFAULT_GLB_PATH.read_bytes()).hexdigest(),
        "scalp_containment_check": {
            "method": "Maximum signed margin against the convex hull of GNM scalp vertices with y > 0.22",
            "unit": "GNM model units",
            "cortex_max_signed_margin": c_sd,
            "hindbrain_max_signed_margin": h_sd,
            "deep_structure_max_signed_margin": deep_scalp_margins,
            "limitation": "This is not distance to the scalp triangle surface or proof of anatomical registration",
        },
        "coordinate_transform": {
            "source": "Allen GLB coordinates",
            "target": "gnm_native",
            "operation": "x reflection followed by 32-landmark Procrustes rigid rotation, uniform scale (0.99 physiological skull clearance), midline centering, and +3.5mm superior offset in GNM upright head frame",
            "landmark_rms_mm": round(rms_mm, 2),
            "uniform_scale": round(s_use, 4),
            "superior_offset_mm": round(CROWN_UP_OFFSET_M * 1000.0, 2),
            "max_bilateral_electrode_asymmetry_mm": round(max_asym_mm, 2),
            "matrix_row_major_4x3": raw_to_gnm_4x3.tolist(),
        },
    }
    JSON_PATH.write_text(json.dumps(allen_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    deep_v_sum = sum(len(deep_npz[f"deep_{g}_vertices"]) for g in deep_groups_meta)
    print(
        f"Allen v7 built ({NPZ_PATH.stat().st_size / 1024:.1f} KB, sha={sha256[:12]}): "
        f"cortex={len(cortex_gnm)}v/{len(cortex_t)}t, hind={len(hb_gnm)}v, deep={deep_v_sum}v, "
        f"rms={rms_mm:.2f}mm, max_asym={max_asym_mm:.2f}mm, clearance=(cortex {-c_sd*1000:.1f}mm, hind {-h_sd*1000:.1f}mm)"
    )


if __name__ == "__main__":
    main()
