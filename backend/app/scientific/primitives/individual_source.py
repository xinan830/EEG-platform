"""Research-only subject sLORETA. No fallback to template anatomy or montage."""

from __future__ import annotations

from dataclasses import dataclass
import gzip
import hashlib
import json
import struct
import zlib
from pathlib import Path
from typing import Callable, Sequence

import mne
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.distance import pdist

from .source_forward_inverse import SourceLocalizationUnavailableError, resolve_template_channels
from .source_model_approval import APPROVED_ASSET_SHA256

FILES = ("T1.mgz", "subject-src.fif", "subject-bem-sol.fif", "subject-trans.fif", "electrodes.json")


def model_directory(root: Path, mri_sha: str, recording_id: str) -> Path:
    """Separate digitization and head transforms for each recording of the same subject."""
    subject = root / mri_sha
    base = subject / hashlib.sha256(recording_id.encode("utf-8")).hexdigest()
    require(subject.resolve().parent == root.resolve() and base.resolve().parent == subject.resolve()
            and not subject.is_symlink() and not base.is_symlink(), "个体模型路径无效。")
    return base


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SourceLocalizationUnavailableError("INDIVIDUAL_MODEL_INVALID", message)


def verify_bundle(base: Path, recording_id: str, mri_sha: str, check: Callable[[], None]) -> str:
    """Verify fixed filenames, explicit review and subject/recording binding before reading FIF."""
    manifest = base / "manifest.json"
    if not manifest.is_file():
        raise SourceLocalizationUnavailableError(
            "INDIVIDUAL_MODEL_MISSING", "未找到该 MRI 的个体模型包，需 T1、源空间、三层 BEM、实测电极及配准。"
        )
    require(not manifest.is_symlink(), "个体复核文件无效。")
    try:
        raw = manifest.read_bytes()
        doc = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise SourceLocalizationUnavailableError("INDIVIDUAL_MODEL_INVALID", "无法读取个体复核文件。") from exc
    require(isinstance(doc, dict) and doc.get("format") == "individual-mne-v1"
            and doc.get("recording_id") == recording_id and doc.get("reviewed") is True
            and doc.get("electrodes_measured") is True and doc.get("geometry_reviewed") is True,
            "个体模型未复核或与当前录音不匹配。")
    hashes = doc.get("sha256")
    require(isinstance(hashes, dict) and hashes.get("T1.mgz") == mri_sha, "个体 MRI 摘要不匹配。")
    for name in FILES:
        path = base / name
        require(path.is_file() and not path.is_symlink() and path.resolve().parent == base.resolve(),
                f"缺少或无效的个体文件：{name}")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                check()
                digest.update(chunk)
        actual = digest.hexdigest()
        require(actual == hashes.get(name) and actual not in APPROVED_ASSET_SHA256.values(),
                f"个体文件摘要不匹配或使用了标准模板：{name}")
    return hashlib.sha256(raw).hexdigest()


def scanner_transform(path: Path) -> np.ndarray:
    """FreeSurfer surface RAS mm -> scanner RAS mm via Norig @ inv(Torig)."""
    with gzip.open(path, "rb") as stream:
        header = stream.read(90)
    require(len(header) == 90 and header[:4] == bytes([0, 0, 0, 1]) and header[28:30] == bytes([0, 1]),
            "T1.mgz 缺少有效 RAS 几何。")
    dims = np.frombuffer(header, ">i4", count=4, offset=4)
    values = np.frombuffer(header, ">f4", count=15, offset=30).astype(float)
    spacing = values[:3]
    axes = values[3:12].reshape(3, 3).T
    require(np.isfinite(values).all() and np.all(dims > 0) and dims[3] == 1 and np.all(spacing > 0)
            and np.allclose(axes.T @ axes, np.eye(3), atol=1e-4), "T1 几何不合法。")
    transform = np.eye(4)
    transform[:3, :3] = axes @ np.array([[-1, 0, 0], [0, 0, -1], [0, 1, 0]])
    transform[:3, 3] = values[12:]
    return transform


@dataclass
class IndividualOperator:
    manifest_sha: str
    info: mne.Info
    inverse: object
    positions_mm: np.ndarray
    vertices: np.ndarray
    left_count: int

    def score(self, data_v: np.ndarray) -> np.ndarray:
        evoked = mne.EvokedArray(data_v.T.copy(), self.info, verbose="ERROR")
        evoked.apply_proj(verbose="ERROR")
        stc = mne.minimum_norm.apply_inverse(
            evoked, self.inverse, lambda2=1/9, method="sLORETA", prepared=True, verbose="ERROR"
        )
        require(np.array_equal(stc.vertices[0], self.vertices[:self.left_count])
                and np.array_equal(stc.vertices[1], self.vertices[self.left_count:]),
                "个体求解顶点顺序不一致。")
        scores = np.abs(stc.data)
        require(np.isfinite(scores).all(), "个体求解出现非有限值。")
        return scores


def make_operator(info, src, bem, trans, scanner, digest, check) -> IndividualOperator:
    """Construct the inverse and index original MRI coordinates by retained forward vertices."""
    check()
    fwd = mne.make_forward_solution(
        info, trans=trans, src=src, bem=bem, eeg=True, meg=False, mindist=5., n_jobs=1, verbose="ERROR"
    )
    check()
    fwd = mne.convert_forward_solution(fwd, surf_ori=True, force_fixed=False, use_cps=True, verbose="ERROR")
    vertices = [s["vertno"] for s in fwd["src"]]
    require(all(len(v) > 0 for v in vertices), "个体正向模型缺少有效半球。")
    points = np.vstack([s["rr"][v] for s, v in zip(src, vertices, strict=True)]) * 1000
    ras = mne.transforms.apply_trans(scanner, points)
    require(np.isfinite(ras).all(), "个体坐标无效。")
    dummy = mne.EvokedArray(np.zeros((len(info.ch_names), 2)), info, verbose="ERROR")
    dummy.set_eeg_reference("average", projection=True, verbose="ERROR")
    info = dummy.info
    cov = mne.make_ad_hoc_cov(info, verbose="ERROR")
    inv = mne.minimum_norm.make_inverse_operator(info, fwd, cov, loose=0.2, depth=0.8, verbose="ERROR")
    inv = mne.minimum_norm.prepare_inverse_operator(inv, 1, 1/9, "sLORETA", copy=False, verbose="ERROR")
    return IndividualOperator(digest, info, inv, ras, np.concatenate(vertices), len(vertices[0]))


def build_individual_operator(base: Path, recording_id: str, mri_sha: str, names: Sequence[str],
                              sfreq: float, check: Callable[[], None]) -> IndividualOperator:
    """Build from a local, reviewed FreeSurfer/MNE reconstruction and measured head coordinates."""
    try:
        digest = verify_bundle(base, recording_id, mri_sha, check)
        _, labels, excluded = resolve_template_channels(names)
        require(len(labels) == 19 and not excluded, "需要与当前分析顺序匹配的 19 个实测电极。")
        sensors = json.loads((base / "electrodes.json").read_bytes())
        require(sensors["frame"] == "mne_head_mm", "电极坐标必须是 MNE head 毫米。")
        xyz = np.array([sensors["positions"][name] for name in labels], dtype=float) / 1000
        require(xyz.shape == (19, 3) and np.isfinite(xyz).all() and pdist(xyz).min() > .005
                and xyz[labels.index("O1"), 0] < 0 < xyz[labels.index("O2"), 0],
                "实测电极位置、单位或左右方向异常。")
        src = mne.read_source_spaces(base / FILES[1], verbose="ERROR")
        bem = mne.read_bem_solution(base / FILES[2], verbose="ERROR")
        trans = mne.read_trans(base / FILES[3], verbose="ERROR")
        check()
        # FIFF: head=4, MRI=5, hemispheres 101/102, brain/skull/head=1/3/4.
        require(len(src) == 2 and [s["id"] for s in src] == [101, 102]
                and all(s["type"] == "surf" and s["coord_frame"] == 5 and 0 < s["nuse"] <= 20484
                        and not str(s.get("subject_his_id")).lower().startswith("fsaverage") for s in src),
                "需要个体 MRI 空间的双侧皮层源网格。")
        surfaces = bem["surfs"]
        require(len(surfaces) == 3 and {s["id"] for s in surfaces} == {1, 3, 4}
                and all(s["coord_frame"] == 5 and s["sigma"] > 0 for s in surfaces), "需要个体三层 BEM。")
        matrix = trans["trans"]
        rotation = matrix[:3, :3]
        require(trans["from"] == 4 and trans["to"] == 5 and np.isfinite(matrix).all()
                and np.allclose(matrix[3], [0, 0, 0, 1]) and np.linalg.det(rotation) > 0
                and np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-5), "需要 head → MRI 刚体配准。")
        scalp = next(s["rr"] for s in surfaces if s["id"] == 4)
        dist = cKDTree(scalp).query(mne.transforms.apply_trans(matrix, xyz))[0]
        require(np.median(dist) <= .010 and max(dist) <= .020, "电极与个体头皮偏差过大，请复核配准。")
        info = mne.create_info(labels, sfreq, "eeg")
        montage = mne.channels.make_dig_montage(ch_pos=dict(zip(labels, xyz)), coord_frame="head")
        info.set_montage(montage)
        scanner = scanner_transform(base / FILES[0])
        return make_operator(info, src, bem, trans, scanner, digest, check)
    except SourceLocalizationUnavailableError:
        raise
    except (OSError, ValueError, TypeError, KeyError, IndexError, EOFError, RuntimeError,
            AssertionError, struct.error, zlib.error, AttributeError, OverflowError) as exc:
        raise SourceLocalizationUnavailableError("INDIVIDUAL_MODEL_INVALID", "请核对个体模型文件及电极坐标。") from exc
