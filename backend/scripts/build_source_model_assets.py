"""Build and verify the offline fsaverage standard-template EEG source-model bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

import mne

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scientific.primitives.source_forward_inverse import SOURCE_LOCALIZATION_ALGORITHM_VERSION
from app.scientific.primitives.source_model_approval import (
    APPROVED_REQUIRED_VALIDATION_CHECKS,
    APPROVED_SOURCE_MODEL_LICENSE_REVIEWED,
    APPROVED_VALIDATION_PROFILE,
)
from app.scientific.primitives.source_geometry import validate_source_model_geometry

DEFAULT_SOURCE_DIR = Path(os.environ["MNE_DATA"]) / "MNE-fsaverage-data" / "fsaverage" / "bem" if os.environ.get("MNE_DATA") else None
DEFAULT_OUTPUT_DIR = BACKEND_ROOT / "app" / "assets" / "source_model"

SOURCE_FILE_MAP: tuple[tuple[str, str], ...] = (
    ("fsaverage-5120-5120-5120-bem-sol.fif", "fsaverage-bem-sol.fif"),
    ("fsaverage-ico-5-src.fif", "fsaverage-src.fif"),
    ("fsaverage-trans.fif", "fsaverage-trans.fif"),
)

MODEL_NOTICE_TEXT = """BRAINPLATFORM STANDARD-TEMPLATE SOURCE MODEL NOTICE
=============================================================
Model ID: fsaverage-ico5-bem3-sloreta-v1
Boundary Notice: 标准模板估计，非个体 MRI 定位；仅用于科研参考，不可用于临床诊断。

The complete project third-party license and attribution bundle follows this notice.
No statement here represents that third-party data redistribution rights have
been independently cleared for this derived model bundle.
"""

THIRD_PARTY_NOTICES = BACKEND_ROOT.parent / "THIRD_PARTY_NOTICES.txt"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_offline_source_bundle(source_dir: Path, output_dir: Path) -> dict[str, object]:
    """Copy local MNE fsaverage assets offline, verify geometry, and write manifest."""
    src_base = source_dir.resolve()
    out_base = output_dir.resolve()
    if not src_base.is_dir():
        raise FileNotFoundError(f"Offline fsaverage BEM directory not found: {src_base}")
    out_base.mkdir(parents=True, exist_ok=True)

    digests: dict[str, str] = {}
    sizes: dict[str, int] = {}
    for src_name, dst_name in SOURCE_FILE_MAP:
        src_path = src_base / src_name
        if not src_path.is_file():
            raise FileNotFoundError(f"Missing local fsaverage source file: {src_path}")
        dst_path = out_base / dst_name
        shutil.copy2(src_path, dst_path)
        digests[dst_name] = _sha256_file(dst_path)
        sizes[dst_name] = dst_path.stat().st_size

    license_path = out_base / "LICENSE_NOTICE.txt"
    license_text = THIRD_PARTY_NOTICES.read_text(encoding="utf-8")
    license_path.write_text(MODEL_NOTICE_TEXT + "\n" + license_text, encoding="utf-8")
    digests["LICENSE_NOTICE.txt"] = _sha256_file(license_path)
    sizes["LICENSE_NOTICE.txt"] = license_path.stat().st_size

    geometry_info = validate_source_model_geometry(out_base)

    manifest = {
        "schema_version": 2,
        "model_id": "fsaverage-ico5-bem3-sloreta-v1",
        "model_version": "v1",
        "algorithm_version": SOURCE_LOCALIZATION_ALGORITHM_VERSION,
        "mne_version": mne.__version__,
        "license_verified": APPROVED_SOURCE_MODEL_LICENSE_REVIEWED,
        "license_review_status": (
            "approved" if APPROVED_SOURCE_MODEL_LICENSE_REVIEWED
            else "pending_third_party_redistribution_review"
        ),
        "license_spdx_summary": "FreeSurfer-1.0-Part-B + BSD-3-Clause",
        "boundary_notice": "标准模板估计，非个体 MRI 定位；仅用于科研参考，不可用于临床诊断。",
        "geometry": geometry_info,
        "sizes_bytes": sizes,
        "sha256": digests,
    }
    report = {
        "validation_profile": APPROVED_VALIDATION_PROFILE,
        "algorithm_version": SOURCE_LOCALIZATION_ALGORITHM_VERSION,
        "model_id": manifest["model_id"],
        "mne_version": mne.__version__,
        "validation_complete": False,
        "approval_eligible": False,
        "numeric_checks_passed": False,
        "overall_passed": False,
        "required_checks": list(APPROVED_REQUIRED_VALIDATION_CHECKS),
        "checks": {name: False for name in APPROVED_REQUIRED_VALIDATION_CHECKS},
        "seeds": [],
        "seed_count": 0,
        "case_count": 0,
        "coverage_gaps": ["offline simulation validation has not been run"],
        "asset_sha256": {dst_name: digests[dst_name] for _, dst_name in SOURCE_FILE_MAP},
    }
    report_path = out_base / "validation_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest["scientific_validation"] = {
        "passed": False,
        "report_file": report_path.name,
        "report_sha256": _sha256_file(report_path),
    }
    sizes[report_path.name] = report_path.stat().st_size
    manifest["sizes_bytes"] = sizes
    manifest_path = out_base / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage offline fsaverage EEG source-model assets.")
    parser.add_argument(
        "--source-dir", type=Path, default=DEFAULT_SOURCE_DIR,
        help="Local fsaverage/bem folder (or set MNE_DATA); no network access is used.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    if args.source_dir is None:
        parser.error("Provide --source-dir or set MNE_DATA to the local MNE data root.")
    manifest = build_offline_source_bundle(args.source_dir, args.output_dir)
    total_mb = sum(int(v) for v in manifest["sizes_bytes"].values()) / (1024.0 * 1024.0)
    print(f"Staged {manifest['model_id']} ({total_mb:.2f} MiB) in {args.output_dir}")


if __name__ == "__main__":
    main()
