"""Schema, 28-scenario matrix definition, and strict bundle validation for band source verification."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
from typing import Any

VALID_STATUSES: frozenset[str] = frozenset({"PASS", "FAIL", "BLOCKED"})
VALID_VERDICTS: frozenset[str] = frozenset({"PASS", "FAIL", "BLOCKED"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ScenarioSpec:
    """Single deterministic matrix cell for standard-template band source verification."""

    scenario_id: str
    band_id: str
    low_hz: float
    high_hz: float
    reference: str
    preprocessing_enabled: bool


_BAND_ROWS: tuple[tuple[str, str, float, float], ...] = (
    ("B", "broadband", 1.0, 40.0),
    ("D", "delta", 1.0, 4.0),
    ("T", "theta", 4.0, 8.0),
    ("A", "alpha", 8.0, 13.0),
    ("E", "beta", 13.0, 30.0),
    ("G", "low_gamma", 30.0, 40.0),
    ("C", "custom", 9.0, 12.0),
)

_MODES: tuple[tuple[int, str, bool], ...] = (
    (1, "REF", False),
    (2, "REF", True),
    (3, "AVG", False),
    (4, "AVG", True),
)

MATRIX_SCENARIOS: tuple[ScenarioSpec, ...] = tuple(
    ScenarioSpec(
        scenario_id=f"{prefix}{idx:02d}",
        band_id=band_id,
        low_hz=low_hz,
        high_hz=high_hz,
        reference=ref,
        preprocessing_enabled=prep_on,
    )
    for prefix, band_id, low_hz, high_hz in _BAND_ROWS
    for idx, ref, prep_on in _MODES
)

EXPECTED_SCENARIO_IDS: tuple[str, ...] = tuple(s.scenario_id for s in MATRIX_SCENARIOS)


def _find_non_finite(obj: Any, path: str = "root") -> list[str]:
    issues: list[str] = []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            issues.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            issues.extend(_find_non_finite(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            issues.extend(_find_non_finite(v, f"{path}[{i}]"))
    return issues


def compute_bundle_verdict(
    rows: list[dict[str, Any]],
    *,
    checks_passed: bool | None,
    desktop_visual_verified: bool,
    edf_hash_intact: bool,
) -> str:
    """Derive strict overall verdict without allowing false PASS."""
    if edf_hash_intact is not True or checks_passed is False:
        return "FAIL"
    statuses = [str(r.get("status", "")) for r in rows]
    if any(st == "FAIL" or st not in VALID_STATUSES for st in statuses):
        return "FAIL"
    if len(rows) != len(MATRIX_SCENARIOS) or {str(r.get("scenario_id")) for r in rows} != set(EXPECTED_SCENARIO_IDS):
        return "FAIL"
    if any(st == "BLOCKED" for st in statuses) or desktop_visual_verified is not True or checks_passed is not True:
        return "BLOCKED"
    return "PASS"


def validate_verification_bundle(bundle: dict[str, Any]) -> list[str]:
    """Validate completeness, uniqueness, hash integrity, finiteness, and verdict honesty."""
    errors: list[str] = []
    errors.extend(_find_non_finite(bundle))

    sha_before = str(bundle.get("edf_sha256_before", "")).lower()
    sha_after = str(bundle.get("edf_sha256_after", "")).lower()
    if not _SHA256_RE.match(sha_before) or not _SHA256_RE.match(sha_after):
        errors.append("EDF SHA-256 before/after must be valid 64-hex digests.")
    elif sha_before != sha_after:
        errors.append(f"Source EDF hash mutated: {sha_before} != {sha_after}")

    rows = bundle.get("rows")
    if not isinstance(rows, list):
        return errors + ["Missing 'rows' list in verification bundle."]

    seen: list[str] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f"Row {idx} is not a dict.")
            continue
        sid = str(row.get("scenario_id", ""))
        seen.append(sid)
        expected = next((spec for spec in MATRIX_SCENARIOS if spec.scenario_id == sid), None)
        if expected and any(row.get(key) != val for key, val in vars(expected).items()):
            errors.append(f"{sid} does not match scenario parameters")
        if row.get("status") == "PASS" and expected:
            for key in ("effective_clean_duration_s", "effective_sample_ratio", "clean_sample_ratio",
                        "max_abs_err_rms", "max_abs_err_mean", "summary_sample_count",
                        "first_solve_ms", "cache_hit_ms", "rms_peak_value", "mean_peak_value"):
                if type(row.get(key)) not in (int, float) or row[key] < 0:
                    errors.append(f"{sid} missing or invalid {key}")
            if not _SHA256_RE.fullmatch(str(row.get("effective_mask_sha256", ""))):
                errors.append(f"{sid} missing effective mask digest")
            if expected.preprocessing_enabled and (row.get("ica_applied") is not True or
                    not _SHA256_RE.fullmatch(str(row.get("ica_decision_digest", ""))) or
                    not re.fullmatch("[0-9a-f]{24}", str(row.get("ica_fit_fingerprint", "")))):
                errors.append(f"{sid} lacks ICA evidence")
        st = str(row.get("status", ""))
        if st not in VALID_STATUSES:
            errors.append(f"Scenario {sid or idx} has invalid status: {st!r}")
        if st in {"FAIL", "BLOCKED"} and not str(row.get("reason", "")).strip():
            errors.append(f"Scenario {sid or idx} with status {st} must provide a non-empty reason.")

    dups = sorted({s for s in seen if seen.count(s) > 1})
    if dups:
        errors.append(f"Duplicate scenario_id(s): {dups}")
    missing = [s for s in EXPECTED_SCENARIO_IDS if s not in set(seen)]
    extra = sorted(set(seen) - set(EXPECTED_SCENARIO_IDS))
    if missing:
        errors.append(f"Missing scenario_id(s): {missing}")
    if extra:
        errors.append(f"Unexpected scenario_id(s): {extra}")

    verdict = str(bundle.get("verdict", ""))
    if verdict not in VALID_VERDICTS:
        errors.append(f"Invalid verdict: {verdict!r}")
    else:
        expected_verdict = compute_bundle_verdict(
            [r for r in rows if isinstance(r, dict)],
            checks_passed=bundle.get("checks_passed"),
            desktop_visual_verified=bundle.get("desktop_visual_verified") is True,
            edf_hash_intact=bool(_SHA256_RE.match(sha_before) and sha_before == sha_after),
        )
        if verdict == "PASS" and expected_verdict != "PASS":
            errors.append(f"False PASS verdict forbidden when expected verdict is {expected_verdict}.")
        elif verdict != expected_verdict:
            errors.append(f"Verdict mismatch: got {verdict}, expected {expected_verdict}.")
    return errors


def write_bundle_artifacts(output_dir: Path, bundle: dict[str, Any], manifest: dict[str, Any]) -> None:
    """Persist machine-readable JSON details, CSV index, and environment manifest."""
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "matrix_results.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "environment_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    csv_fields = (
        "scenario_id", "band_id", "low_hz", "high_hz", "reference", "preprocessing_enabled",
        "status", "reason", "clean_sample_ratio", "effective_sample_ratio",
        "effective_clean_duration_s", "summary_sample_count", "rms_peak_hemi",
        "rms_peak_vertex_index", "rms_peak_value", "mean_peak_value",
        "max_abs_err_rms", "max_abs_err_mean", "first_solve_ms", "cache_hit_ms",
    )
    with (output_dir / "matrix_index.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=csv_fields)
        writer.writeheader()
        for row in bundle.get("rows", []):
            writer.writerow({k: row.get(k, "") for k in csv_fields})
