"""Verify the self-contained file inventory, geometry metadata, sizes, and hashes of a staged bundle."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scientific.primitives.source_localization_gate import inspect_offline_source_model_assets
from app.scientific.primitives.source_model_bundle_check import verify_bundle_structure_and_assets


def verify_bundle(bundle_dir: Path, *, require_release_approval: bool = True) -> list[str]:
    """Check fixed asset identity, sizes, geometry metadata, and optional release approval."""
    errors, _ = verify_bundle_structure_and_assets(
        bundle_dir,
        require_release_approval=require_release_approval,
        verify_geometry=True,
    )
    if not errors and require_release_approval:
        status = inspect_offline_source_model_assets(bundle_dir)
        if not status["available"]:
            errors.append(f"{status['code']}: {status['message']}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a staged offline source-model bundle.")
    parser.add_argument("bundle_dir", type=Path)
    parser.add_argument(
        "--integrity-only",
        action="store_true",
        help="Check local bytes, sizes, geometry metadata, and manifest consistency without claiming release authorization.",
    )
    args = parser.parse_args()
    errors = verify_bundle(args.bundle_dir, require_release_approval=not args.integrity_only)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"Verified source-model bundle: {args.bundle_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
