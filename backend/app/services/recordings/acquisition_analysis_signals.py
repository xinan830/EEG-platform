"""Immutable acquisition-montage signal view; raw recordings remain unchanged."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.services.recordings.wpf_recording import WpfRecordingError
from app.services.recordings.electrode_locations import resolve_electrode_labels

_LOGGER = logging.getLogger("brain_platform.recording_access.montage")


def _field(item: dict, name: str, default=None):
    return next((value for key, value in item.items() if key.casefold() == name.casefold()), default)


def _kind(value) -> str:
    return {"0": "originalhardwarereference", "1": "channel", "2": "mean", "3": "specifiedpair"}.get(
        str(value), str(value).casefold())


def _channel_kind(value) -> str:
    return {"1": "reference", "2": "bipolar"}.get(str(value), str(value).casefold())


def _map_position_entry(channel: dict) -> dict[str, object]:
    location = _field(channel, "ElectrodeLocation") or {}
    manual = _field(channel, "ManualMapPosition") or {}
    manual_x, manual_y = _field(manual, "X"), _field(manual, "Y")
    location_x, location_y = _field(location, "MapX"), _field(location, "MapY")
    if all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in (manual_x, manual_y)):
        return {"x": float(manual_x), "y": float(manual_y), "status": "available", "enabled": bool(_field(channel, "IsSelectedForDisplay")), "source": "manual",
                "canonical_site": _field(location, "CanonicalSite"), "source_id": "manual", "source_version": "1"}
    if all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in (location_x, location_y)):
        return {"x": float(location_x), "y": float(location_y), "status": "available", "enabled": bool(_field(channel, "IsSelectedForDisplay")), "source": "template",
                "canonical_site": _field(location, "CanonicalSite"), "source_id": _field(location, "SourceId"),
                "source_version": _field(location, "SourceVersion")}
    return {"x": None, "y": None, "status": "unavailable", "enabled": bool(_field(channel, "IsSelectedForDisplay")), "source": None,
            "canonical_site": _field(location, "CanonicalSite"), "source_id": _field(location, "SourceId"),
            "source_version": _field(location, "SourceVersion")}


def _materialize_template_positions(map_positions: dict[str, dict[str, object]]) -> None:
    missing = [label for label, position in map_positions.items()
               if position.get("status") != "available" and label]
    if not missing:
        return
    for resolved in resolve_electrode_labels(missing):
        label = str(resolved.get("requested_label", "")).strip()
        position = map_positions.get(label)
        coordinates = resolved.get("map_coordinates")
        if position is None or resolved.get("status") != "available" or not isinstance(coordinates, list) or len(coordinates) != 2:
            continue
        if not all(isinstance(value, (int, float)) and math.isfinite(float(value)) for value in coordinates):
            continue
        position.update({"x": float(coordinates[0]), "y": float(coordinates[1]), "status": "available",
                         "source": "template", "canonical_site": resolved.get("canonical_site"),
                         "source_id": resolved.get("source_id"), "source_version": resolved.get("source_version")})


@dataclass(frozen=True)
class AcquisitionSignal:
    name: str
    positive: str
    negatives: tuple[str, ...]
    kind: str
    weights: tuple[float, ...] = ()


@dataclass(frozen=True)
class AcquisitionSignalView:
    signals: tuple[AcquisitionSignal, ...]
    provenance: dict


def historical_montage_catalogue(directory: str | Path, view: AcquisitionSignalView | None = None) -> tuple[dict[str, object], ...]:
    """Return the immutable analysis choices recorded by acquisition.

    The manifest is the source of truth.  This function only describes the
    captured projection; it never derives a new profile from current settings.
    """
    manifest = read_acquisition_manifest(directory)
    hardware = _field(manifest, "HardwareConfiguration", {})
    acquisition_default_id = _field(hardware, "montage_configuration_id")
    raw_catalogue = _field(hardware, "montage_catalogue_snapshot_json")
    if raw_catalogue:
        profiles = json.loads(raw_catalogue)
        resolved_views = [read_acquisition_signal_view(directory, str(_field(profile, "Id", ""))) for profile in profiles]
    else:
        resolved_views = [view if view is not None else read_acquisition_signal_view(directory)]
    if not acquisition_default_id and resolved_views:
        acquisition_default_id = resolved_views[0].provenance.get("montage_id")
    result = []
    projection_indexes: dict[str, int] = {}
    for resolved in resolved_views:
        entry = _catalogue_entry(resolved)
        entry["is_acquisition_default"] = entry["id"] == acquisition_default_id
        entry["label"] = resolved.provenance.get("montage_label") or entry["id"]
        entry["revision"] = str(resolved.provenance.get("montage_revision") or "acquisition-montage-v1")
        projection_key = _catalogue_projection_key(entry)
        existing_index = projection_indexes.get(projection_key)
        if existing_index is not None:
            if entry["is_acquisition_default"]:
                result[existing_index]["is_acquisition_default"] = True
            continue
        projection_indexes[projection_key] = len(result)
        result.append(entry)
    return tuple(result)


def _catalogue_entry(resolved: AcquisitionSignalView) -> dict[str, object]:
    provenance = resolved.provenance
    outputs = []
    for signal in resolved.signals:
        outputs.append({
            "id": signal.name,
            "label": signal.name,
            "role": signal.positive,
            "source_mapping": provenance.get("source_mapping", {}).get(signal.positive, {}),
            "formula": {
                "positive": signal.positive,
                "negative_kind": signal.kind,
                "negative_labels": list(signal.negatives),
            },
            "unit": "V",
            "available": True,
            "unavailable_reason": None,
        })
    fingerprint = str(provenance.get("snapshot_sha256", ""))
    profile_id = str(provenance.get("montage_id") or "acquisition-default")
    return {
        "id": profile_id,
        "revision": "acquisition-montage-v1",
        "fingerprint": fingerprint,
        "label": provenance.get("montage_label") or profile_id,
        "is_acquisition_default": False,
        "available": True,
        "unavailable_reason": None,
        "outputs": outputs,
        "source_mapping": provenance.get("source_mapping", {}),
        "formulas": provenance.get("formulas", []),
        "average_reference_labels": list(provenance.get("average_reference_labels", ())),
        "hardware_reference": provenance.get("hardware_reference"),
        "hardware_ground": provenance.get("hardware_ground"),
        "map_positions": provenance.get("map_positions", {}),
        "snapshot_source": provenance.get("snapshot_source", "acquisition"),
        "source_profile_id": provenance.get("source_profile_id", profile_id),
    }


def _catalogue_projection_key(entry: dict[str, object]) -> str:
    """Return an identity for the displayed signal projection.

    IDs and fingerprints identify a snapshot record, but old clients can write
    the same projection under different IDs. The selector needs the signal
    definition identity so those historical duplicates remain one option.
    """
    outputs = []
    for output in entry.get("outputs", []):
        if not isinstance(output, dict):
            continue
        outputs.append({key: value for key, value in output.items() if key not in {"id", "label"}})
    return json.dumps({
        "label": entry.get("label"),
        "revision": entry.get("revision"),
        "average_reference_labels": entry.get("average_reference_labels", []),
        "outputs": outputs,
    }, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@lru_cache(maxsize=64)
def _resolve_manifest_path(directory_text: str) -> Path:
    return (Path(directory_text) / "manifest.json").resolve()


def read_acquisition_signal_view(
    directory: str | Path, montage_id: str | None = None, *, profile_snapshot: dict | None = None,
) -> AcquisitionSignalView:
    try:
        path = _resolve_manifest_path(str(directory))
        signature = _manifest_file_signature(path)
        profile_json = json.dumps(profile_snapshot, sort_keys=True, ensure_ascii=False, separators=(",", ":")) if profile_snapshot is not None else None
        signals, provenance_json = _cached_acquisition_signal_view(str(path), signature, montage_id, profile_json)
        if signature != _manifest_file_signature(path):
            raise ValueError("manifest changed while resolving acquisition signal view")
        return AcquisitionSignalView(signals, json.loads(provenance_json))
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise WpfRecordingError("ACQUISITION_MONTAGE_UNVERIFIABLE", f"采集导联快照无法验证，不能用于分析：{exc}") from exc


def _manifest_file_signature(path: Path) -> tuple[int, int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=32)
def _cached_acquisition_signal_view(
    path_text: str, signature: tuple[int, int, int, int, int], montage_id: str | None, profile_json: str | None,
) -> tuple[tuple[AcquisitionSignal, ...], str]:
    path = Path(path_text)
    if _manifest_file_signature(path) != signature:
        raise ValueError("manifest changed before resolving acquisition signal view")
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    profile = json.loads(profile_json) if profile_json is not None else None
    view = _read_acquisition_signal_view(manifest, montage_id, profile_snapshot=profile)
    if _manifest_file_signature(path) != signature:
        raise ValueError("manifest changed while resolving acquisition signal view")
    return view.signals, json.dumps(view.provenance, ensure_ascii=False)


def read_acquisition_manifest(directory: str | Path) -> dict:
    """Read a signature-validated manifest through the bounded process cache."""
    path = _resolve_manifest_path(str(directory))
    signature = _manifest_file_signature(path)
    manifest_text = _cached_acquisition_manifest(str(path), signature)
    if signature != _manifest_file_signature(path):
        raise ValueError("manifest changed while reading acquisition metadata")
    return json.loads(manifest_text)


@lru_cache(maxsize=16)
def _cached_acquisition_manifest(path_text: str, signature: tuple[int, int, int, int, int]) -> str:
    path = Path(path_text)
    if _manifest_file_signature(path) != signature:
        raise ValueError("manifest changed before reading acquisition metadata")
    manifest_text = path.read_text(encoding="utf-8-sig")
    json.loads(manifest_text)
    if _manifest_file_signature(path) != signature:
        raise ValueError("manifest changed while reading acquisition metadata")
    return manifest_text


def _read_acquisition_signal_view(
    manifest: dict, montage_id: str | None = None, *, profile_snapshot: dict | None = None,
) -> AcquisitionSignalView:
    try:
        hardware = _field(manifest, "HardwareConfiguration", {})
        montage = json.loads(hardware["montage_configuration_snapshot_json"])
        raw_catalogue = hardware.get("montage_catalogue_snapshot_json")
        if profile_snapshot is not None:
            montage = profile_snapshot
        elif montage_id and raw_catalogue:
            profiles = json.loads(raw_catalogue)
            selected = next((profile for profile in profiles if str(_field(profile, "Id", "")) == montage_id), None)
            if selected is None and montage_id == str(_field(montage, "Id", "")):
                selected = montage
            if selected is None:
                raise ValueError("requested historical montage is not present")
            montage = selected
        elif montage_id and montage_id != str(_field(montage, "Id", "")):
            raise ValueError("requested historical montage is not present")
        recorded = json.loads(hardware["channel_configuration_snapshot_json"])
        bound = _field(montage, "ChannelConfigurationSnapshot")
        rows = _field(montage, "DerivedChannels")
        if not bound or not rows or not _field(recorded, "Channels"):
            raise ValueError("snapshot is empty")
        if profile_snapshot is not None and (
            not _field(montage, "Id") or not _field(recorded, "Id")
            or _field(bound, "Id") != _field(recorded, "Id")
        ):
            raise ValueError("channel configuration identity mismatch")
        if profile_snapshot is not None:
            # UI metadata may differ, but the complete native mapping must remain
            # the same, including channels not used by this particular formula.
            def mapping(snapshot):
                return sorted((int(_field(ch, "NativeChannelIndex")),
                               str(_field(ch, "ElectrodeLabel", "")).strip().casefold(),
                               _channel_kind(_field(ch, "ExpectedKind")))
                              for ch in _field(snapshot, "Channels", []))
            if mapping(bound) != mapping(recorded):
                raise ValueError("recorded channel mapping mismatch")
            recorded_fingerprint = _field(recorded, "Fingerprint")
            if recorded_fingerprint and _field(montage, "ChannelConfigurationFingerprint") != recorded_fingerprint:
                raise ValueError("channel configuration fingerprint mismatch")
        if (not _field(recorded, "DeviceSignature")
            or _field(montage, "DeviceSignature") != _field(recorded, "DeviceSignature")
            or _field(bound, "DeviceSignature") != _field(recorded, "DeviceSignature")):
            raise ValueError("device layout mismatch")
        from app.scientific.contracts.signal_input_identity import is_ground_label
        hw_ref_val = str(_field(recorded, "HardwareReferenceElectrodeLocation") or "").strip()
        hw_gnd_val = str(_field(recorded, "HardwareGroundElectrodeLocation") or "").strip()
        if is_ground_label(hw_ref_val) or (hw_ref_val and hw_gnd_val and hw_ref_val.casefold() == hw_gnd_val.casefold()):
            raise ValueError("ground electrode cannot be used as hardware reference")
        for key in ("HardwareReferenceElectrodeLocation", "HardwareGroundElectrodeLocation"):
            if not _field(recorded, key) or _field(bound, key) != _field(recorded, key):
                raise ValueError("hardware reference/ground mismatch")
        bound_channels = _field(bound, "Channels")
        manifest_channels = _field(manifest, "Channels")
        bound_by_label, actual_by_label, history_by_native = defaultdict(list), defaultdict(list), defaultdict(list)
        for channel in bound_channels:
            bound_by_label[str(_field(channel, "ElectrodeLabel", "")).strip().casefold()].append(channel)
        for channel in manifest_channels:
            actual_by_label[str(_field(channel, "Label", "")).strip().casefold()].append(channel)
        for channel in _field(recorded, "Channels"):
            history_by_native[int(_field(channel, "NativeChannelIndex"))].append(channel)
        average = tuple(str(label).strip() for label in _field(montage, "AverageReferenceLabels", []) or [])
        signals = []
        sources = {}
        validated_sources = {}
        names, orders = set(), set()
        for row in sorted(rows, key=lambda item: int(_field(item, "DisplayOrder"))):
            name = str(_field(row, "Name", "")).strip()
            positive = str(_field(row, "PositiveLabel", "")).strip()
            negatives = tuple(str(label).strip() for label in _field(row, "NegativeLabels", []))
            kind = _kind(_field(row, "NegativeKind"))
            order = int(_field(row, "DisplayOrder"))
            if not name or name.casefold() in names or order in orders:
                raise ValueError("duplicate output name/order")
            names.add(name.casefold())
            orders.add(order)
            required_count = {"originalhardwarereference": 0, "channel": 1, "specifiedpair": 2}
            if kind not in {*required_count, "mean"}:
                raise ValueError("unsupported reference kind")
            if kind == "mean":
                if len(negatives) < 2 or {x.casefold() for x in negatives} != {x.casefold() for x in average}:
                    raise ValueError("mean reference group mismatch")
            elif len(negatives) != required_count[kind]:
                raise ValueError("invalid reference dependency count")
            suffix = {"originalhardwarereference": "REF", "channel": negatives[0] if negatives else "", "mean": "AVG", "specifiedpair": "PAIR"}[kind]
            if not positive or name.casefold() != f"{positive}-{suffix}".casefold():
                raise ValueError("output name does not describe its source formula")
            if len({x.casefold() for x in negatives}) != len(negatives):
                raise ValueError("duplicate reference source")
            if any(is_ground_label(x) or (hw_gnd_val and x.casefold() == hw_gnd_val.casefold()) for x in negatives):
                raise ValueError("ground electrode cannot be used as a reference in derived formula")
            if kind == "channel" and positive.casefold() == negatives[0].casefold():
                raise ValueError("positive and negative sources are identical")
            for label in (positive, *negatives):
                folded = label.casefold()
                if folded in validated_sources:
                    sources[label] = validated_sources[folded]
                    continue
                candidates, actual = bound_by_label[folded], actual_by_label[folded]
                if len(candidates) != 1 or len(actual) != 1:
                    raise ValueError(f"source {label}: missing/ambiguous mapping")
                target, source = candidates[0], actual[0]
                native = int(_field(target, "NativeChannelIndex"))
                history = history_by_native[native]
                if len(history) != 1:
                    raise ValueError(f"source {label}: missing/ambiguous historical input")
                historical = history[0]
                expected_kind = _channel_kind(_field(target, "ExpectedKind"))
                if (expected_kind not in {"reference", "bipolar"}
                    or _channel_kind(_field(historical, "ExpectedKind")) != expected_kind
                    or str(_field(historical, "ElectrodeLabel")).strip().casefold() != label.casefold()
                    or int(_field(source, "NativeChannelIndex")) != native
                    or _channel_kind(_field(source, "Kind")) != expected_kind
                    or _field(source, "Unit") != "V"):
                    raise ValueError(f"source {label}: historical/native/type/unit mismatch")
                sources[label] = {"native_channel_index": native, "stream_index": int(_field(source, "StreamIndex")), "unit": "V", "kind": expected_kind}
                validated_sources[folded] = sources[label]
            signals.append(AcquisitionSignal(name, positive, negatives, kind))
        canonical = json.dumps({"montage": montage, "channel_snapshot": recorded}, sort_keys=True, ensure_ascii=False)
        map_positions = {
            str(_field(channel, "ElectrodeLabel", "")).strip(): _map_position_entry(channel)
            for channel in _field(bound, "Channels", [])
            if str(_field(channel, "ElectrodeLabel", "")).strip()
        }
        for label, key in ((_field(recorded, "HardwareReferenceElectrodeLocation"), "ReferenceMapPosition"),
                           (_field(recorded, "HardwareGroundElectrodeLocation"), "GroundMapPosition")):
            position = _field(recorded, key) or {}
            map_positions[str(label).strip()] = {
                "x": _field(position, "X"), "y": _field(position, "Y"),
                "status": "available" if _field(position, "X") is not None and _field(position, "Y") is not None else "unavailable",
                "source": "hardware_landmark", "canonical_site": None, "source_id": "channel_configuration",
                "source_version": str(_field(recorded, "Fingerprint") or "")
            }
        from app.scientific.electrode_geometry import geometry_from_channel_snapshot
        from app.services.recordings.electrode_locations import recording_map_coordinates
        geometry = geometry_from_channel_snapshot(recorded)
        if "ElectrodeGeometry" in bound and geometry_from_channel_snapshot(bound) != geometry:
            raise ValueError("ELECTRODE_GEOMETRY_INVALID: 导联坐标与录音坐标快照不一致")
        if geometry is None:
            _materialize_template_positions(map_positions)
        else:
            projected = recording_map_coordinates(geometry, list(map_positions))
            for label, position in map_positions.items():
                xy = projected.get(label.casefold())
                position.update(x=xy[0] if xy else None, y=xy[1] if xy else None,
                    status="available" if xy else "unavailable", source="recording_geometry",
                    canonical_site=None,
                    source_id=geometry["source_id"], source_version=geometry["source_sha256"])
        return AcquisitionSignalView(tuple(signals), {
            "signal_mode": "acquisition_montage", "projection_version": "acquisition-montage-v1",
            "analysis_reference": "acquisition_montage_snapshot",
            "snapshot_source": "acquisition",
            "snapshot_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
            "montage_id": _field(montage, "Id"),
            "montage_revision": _field(montage, "Revision"),
            "montage_fingerprint": _field(montage, "Fingerprint"),
            "montage_label": _field(montage, "Name"), "source_mapping": sources,
            "average_reference_labels": average,
            "hardware_reference": _field(recorded, "HardwareReferenceElectrodeLocation"),
            "hardware_ground": _field(recorded, "HardwareGroundElectrodeLocation"),
            "map_positions": map_positions,
            **({"electrode_geometry": geometry} if geometry is not None else {}),
            "formulas": [{"name": s.name, "positive": s.positive, "negative_kind": s.kind, "negative_labels": list(s.negatives)} for s in signals],
        })
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise


class AcquisitionMontageSampleReader:
    """Project bounded V blocks before scientific preprocessing; NaN gaps survive."""

    def __init__(self, raw, view: AcquisitionSignalView):
        self.raw, self.view = raw, view
        self.sfreq, self.sample_count = raw.sfreq, raw.sample_count
        self.names = tuple(signal.name for signal in view.signals)
        self._lookup = {name.casefold(): index for index, name in enumerate(raw.names)}

    def read(self, start: int, stop: int, channels: list[int] | None = None,
             check_cancelled=None) -> np.ndarray:
        selected = list(range(len(self.names))) if channels is None else channels
        signals = [self.view.signals[index] for index in selected]
        labels = list(dict.fromkeys(label.casefold() for signal in signals for label in (signal.positive, *signal.negatives)))
        raw_started = time.perf_counter()
        source = self.raw.read(start, stop, [self._lookup[label] for label in labels], check_cancelled)
        raw_read_ms = (time.perf_counter() - raw_started) * 1000
        projection_started = time.perf_counter()
        indexes = {label: index for index, label in enumerate(labels)}
        output = np.empty((stop - start, len(signals)), dtype=np.float64)
        for index, signal in enumerate(signals):
            if check_cancelled is not None:
                check_cancelled()
            positive = source[:, indexes[signal.positive.casefold()]]
            if signal.negatives:
                neg_values = source[:, [indexes[label.casefold()] for label in signal.negatives]]
                if signal.weights:
                    reference = neg_values @ np.asarray(signal.weights, dtype=np.float64)
                else:
                    reference = neg_values.mean(axis=1)
                output[:, index] = positive - reference
            else:
                output[:, index] = positive
        projection_ms = (time.perf_counter() - projection_started) * 1000
        _LOGGER.info(
            "analysis_montage_sample_read_perf samples=%s:%s source_channels=%s output_channels=%s "
            "raw_read_ms=%.1f projection_ms=%.1f",
            start, stop, len(labels), len(signals), raw_read_ms, projection_ms,
        )
        return output

    def source_gaps(self, start: int, stop: int) -> tuple[range, ...]:
        return self.raw.source_gaps(start, stop)

    def close(self) -> None:
        self.raw.close()
