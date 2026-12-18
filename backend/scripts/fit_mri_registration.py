"""Generate a native MRI display link from manually reviewed landmark pairs."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.scientific.primitives.mri_registration import TEMPLATE_SHA256, fit_registration


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mri", type=Path)
    parser.add_argument("landmarks", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    landmarks = json.loads(args.landmarks.read_text(encoding="utf-8-sig"))
    with args.mri.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if (landmarks.get("reviewed") is not True or landmarks.get("mri_sha256") != digest.hexdigest()
            or landmarks.get("template_sha256") != TEMPLATE_SHA256
            or landmarks.get("direction") != "MNI152_to_scanner_RAS_mm"):
        parser.error("需已复核的 MNI152 → 本地 RAS mm 标志点及匹配的模板与本地 MRI 摘要。")
    affine, error = fit_registration(landmarks["fit"], landmarks["check"])
    result = dict(
        format="mri-landmark-affine-v1", direction=landmarks["direction"],
        template_sha256=TEMPLATE_SHA256, mri_sha256=digest.hexdigest(),
        affine=affine.tolist(), max_error_mm=error, reviewed=True,
        landmarks_sha256=hashlib.sha256(args.landmarks.read_bytes()).hexdigest(),
    )
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, allow_nan=False, indent=2)
    print(f"Maximum landmark residual: {error:.3f} mm")


if __name__ == "__main__":
    main()
