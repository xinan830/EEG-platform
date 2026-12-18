"""Stage an externally reconstructed, manually reviewed local subject bundle."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import STORAGE_DIR
from app.scientific.primitives import STANDARD_19_EEG_CHANNELS, SourceLocalizationUnavailableError
from app.scientific.primitives.individual_source import FILES, build_individual_operator, model_directory


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("recording_id")
    parser.add_argument("--draft", action="store_true", help="只生成未确认的 review.json，不覆盖已有记录")
    args = parser.parse_args()
    if not args.recording_id.strip():
        parser.error("录音 ID 不能为空。")
    try:
        stage(args, parser)
    except (OSError, ValueError, SourceLocalizationUnavailableError) as exc:
        parser.error(str(exc))


def stage(args, parser) -> None:
    path = args.directory / "review.json"
    hashes = {name: digest(args.directory / name) for name in FILES}
    if args.draft:
        draft = dict(format="individual-mne-v1", recording_id=args.recording_id, sha256=hashes,
                     reviewed=False, electrodes_measured=False, geometry_reviewed=False)
        with path.open("x", encoding="utf-8") as stream:
            json.dump(draft, stream, indent=2, ensure_ascii=False)
        print("已生成未确认草稿：", path)
        return
    review = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(review, dict) or review.get("recording_id") != args.recording_id:
        parser.error("复核记录与录音 ID 不一致。")
    if hashes != review.get("sha256"):
        parser.error("复核摘要不匹配。当前本地摘要：" + json.dumps(hashes))
    root = STORAGE_DIR / "individual-source"
    target = model_directory(root, hashes["T1.mgz"], args.recording_id)
    root.mkdir(parents=True, exist_ok=True)
    if target.exists():
        parser.error("该影像与录音组合已有模型，未覆盖。")
    with TemporaryDirectory(dir=root) as temp:
        base = Path(temp) / "staging"
        base.mkdir()
        for name in FILES:
            shutil.copyfile(args.directory / name, base / name)
        (base / "manifest.json").write_text(json.dumps(review), encoding="utf-8")
        # Validate FIF geometry and construct the operator before publishing the bundle.
        build_individual_operator(base, args.recording_id, hashes["T1.mgz"], STANDARD_19_EEG_CHANNELS,
                                  250.0, lambda: None)
        target.parent.mkdir(parents=True, exist_ok=True)
        base.rename(target)
    print("Staged reviewed model:", hashes["T1.mgz"])


if __name__ == "__main__":
    main()
