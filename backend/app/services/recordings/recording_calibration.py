"""EDF/BDF physical-range validation and user-confirmed calibration."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import numpy as np


MIN_RANGE_V = 1e-9
MAX_RANGE_V = 10.0


class CalibrationValidationError(ValueError):
    def __init__(self, reason: str, channels: list[dict[str, object]], flagged: list[dict[str, object]]):
        super().__init__(reason)
        self.channels = channels
        self.flagged = flagged


def inspect_physical_ranges(raw: Any) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    extras = raw._raw_extras[0]
    lows, highs, factors = (np.asarray(extras[key], dtype=float) for key in ("physical_min", "physical_max", "units"))
    original_units = getattr(raw, "_orig_units", {}) or {}
    channels, flagged = [], []
    for index, name in enumerate(raw.ch_names):
        low, high, factor = float(lows[index]), float(highs[index]), float(factors[index])
        unit = str(original_units.get(name, "unknown"))
        unit_key = unit.replace("µ", "u").replace("μ", "u").casefold()
        if unit_key not in {"v", "mv", "uv", "nv"}:
            channels.append({"channel": str(name), "unit": unit, "physical_min": low, "physical_max": high})
            continue
        span_v = (high - low) * factor
        valid = (math.isfinite(low) and math.isfinite(high) and math.isfinite(factor) and factor > 0
                 and low < high and MIN_RANGE_V <= span_v <= MAX_RANGE_V)
        item = {"channel": str(name), "unit": unit, "physical_min": low, "physical_max": high}
        channels.append(item)
        if not valid:
            flagged.append(item)
    return channels, flagged


def inspect_edf_bdf_ranges(path: Any, overrides_json: str | None):
    import mne

    reader = mne.io.read_raw_bdf if str(path).lower().endswith(".bdf") else mne.io.read_raw_edf
    raw = reader(path, preload=False, verbose=False)
    try:
        channels, flagged = inspect_physical_ranges(raw)
        try:
            calibration = validate_overrides(raw, overrides_json, flagged)
        except ValueError as exc:
            raise CalibrationValidationError(str(exc), channels, flagged) from exc
        return channels, flagged, calibration
    finally:
        raw.close()


def validate_overrides(raw: Any, value: str | None, flagged: list[dict[str, object]]) -> str | None:
    if value is None:
        if flagged:
            raise ValueError("override_required")
        return None
    try:
        overrides = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("override_invalid") from exc
    if not isinstance(overrides, dict):
        raise ValueError("override_invalid")
    names = set(raw.ch_names)
    flagged_names = {str(item["channel"]) for item in flagged}
    if flagged_names - overrides.keys() or overrides.keys() - names:
        raise ValueError("override_incomplete")
    extras = raw._raw_extras[0]
    factor_by_name = dict(zip(raw.ch_names, np.asarray(extras["units"], dtype=float), strict=True))
    unit_by_name = getattr(raw, "_orig_units", {}) or {}
    indexes = {name: index for index, name in enumerate(raw.ch_names)}
    normalized: dict[str, list[float]] = {}
    for name, bounds in overrides.items():
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            raise ValueError("override_invalid")
        try:
            low, high = float(bounds[0]), float(bounds[1])
            factor = factor_by_name[name]
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError("override_invalid") from exc
        unit_key = str(unit_by_name.get(name, "unknown")).replace("µ", "u").replace("μ", "u").casefold()
        if (unit_key not in {"v", "mv", "uv", "nv"} or not math.isfinite(low) or not math.isfinite(high) or low >= high
                or not MIN_RANGE_V <= (high - low) * factor <= MAX_RANGE_V):
            raise ValueError("override_invalid")
        source_low, source_high = float(extras["physical_min"][indexes[name]]), float(extras["physical_max"][indexes[name]])
        if low == source_low and high == source_high:
            if name in flagged_names:
                raise ValueError("override_invalid")
            continue
        normalized[name] = [low, high]
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"))


def calibration_coefficients(raw: Any, overrides_json: str | None) -> tuple[dict[int, float], dict[int, float]]:
    if not overrides_json:
        return {}, {}
    overrides = json.loads(overrides_json)
    extras = raw._raw_extras[0]
    lows = np.asarray(extras["physical_min"], dtype=float)
    highs = np.asarray(extras["physical_max"], dtype=float)
    factors = np.asarray(extras["units"], dtype=float)
    indexes = {name: index for index, name in enumerate(raw.ch_names)}
    slopes, offsets = {}, {}
    for name, (target_low, target_high) in overrides.items():
        index = indexes[name]
        source_low, source_high, factor = lows[index], highs[index], factors[index]
        slope = ((target_high - target_low) / (source_high - source_low))
        slopes[index] = float(slope)
        offsets[index] = float((target_low - source_low * slope) * factor)
    return slopes, offsets


def calibration_identity(overrides_json: str | None) -> str | None:
    if not overrides_json:
        return None
    return hashlib.sha256(overrides_json.encode("utf-8")).hexdigest()
