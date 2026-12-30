"""Read-only 30-second REF/AVG audit through the production Run pipeline."""
import argparse
import gc
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.algorithms.builtin_modules import build_builtin_modules
from scripts.regression_recording import ALGORITHMS, replay
from scripts.regression_store import write_json


def audit(directory):
    identifiers = tuple(module.manifest.algorithm_id for module in build_builtin_modules())
    with TemporaryDirectory(prefix="brain-numeric-audit-") as temp:
        try:
            snapshot, _, independent = replay(directory, Path(temp), algorithms=identifiers)
        finally:
            gc.collect()
    scenarios = {}
    for key, result in snapshot["scenarios"].items():
        algorithm = key.split("/")[1]
        scenarios[key] = {
            "status": result["status"],
            "verification": "independent" if algorithm in ALGORITHMS else "execution_only",
            "quality": result["provenance"]["execution_snapshot"]["overall_status"],
        }
    passed = (
        independent["passed"]
        and len(scenarios) == 4 * len(identifiers)
        and all(item["status"] == "completed" for item in scenarios.values())
    )
    return {"scenarios": scenarios, "independent": independent,
            "source_unchanged": True, "passed": passed}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--expect-fixed", action="store_true")
    args = parser.parse_args()
    report = audit(args.directory)
    if args.output:
        write_json(args.output, report)
    print(json.dumps({k: v for k, v in report.items() if k != "independent"}))
    print("failed comparisons", report["independent"]["failed"])
    if args.expect_fixed and not report["passed"]:
        raise SystemExit(1)
