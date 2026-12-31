"""Validation and source-column binding for imported recording metadata."""

from __future__ import annotations

import json

from app.services.recordings.recording_import_errors import RecordingImportError


def _bind_channel_configuration(snapshot_json: str | None, labels: list[str], channel_types: list[str],
                                channel_units: list[str] | None = None, source_sha256: str | None = None):
    if snapshot_json is None:
        return None, None
    if len(snapshot_json) > 65536:
        raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "通道配置快照超过允许大小。")
    try:
        snapshot = json.loads(snapshot_json)
        if isinstance(snapshot, dict) and "ImportSignalRows" in snapshot:
            bound, mapping = _bind_import_rows(snapshot["ImportSignalRows"], labels, channel_types, channel_units,
                                               snapshot.get("DeclareSharedReference", False), source_sha256)
            conversion = snapshot.get("ConversionProvenance")
            if conversion is not None:
                if not isinstance(conversion, dict) or not source_sha256 or conversion.get("output_sha256") != source_sha256:
                    raise RecordingImportError("CONVERSION_PROVENANCE_INVALID", "转换信息与上传录音不匹配。")
                bound = merge_conversion_provenance(bound, json.dumps(conversion))
            return bound, mapping
        if isinstance(snapshot, dict) and "ImportReferenceDeclaration" in snapshot:
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "请通过导入通道设置提交共同参考声明。")
        configured = snapshot["Channels"] if isinstance(snapshot, dict) else None
    except (json.JSONDecodeError, KeyError, TypeError):
        raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "通道配置快照格式无效。") from None
    if not isinstance(configured, list) or not configured:
        raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "通道配置快照没有通道。")
    from app.scientific.electrode_geometry import geometry_from_channel_snapshot
    try:
        geometry = geometry_from_channel_snapshot(snapshot)
    except ValueError as exc:
        raise RecordingImportError("ELECTRODE_GEOMETRY_INVALID", str(exc)) from exc

    by_label: dict[str, dict] = {}
    native_indexes: set[int] = set()
    display_orders: set[int] = set()
    for channel in configured:
        if not isinstance(channel, dict):
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "通道配置快照格式无效。")
        label = str(channel.get("ElectrodeLabel", "")).strip()
        native_index = channel.get("NativeChannelIndex")
        expected_kind = channel.get("ExpectedKind")
        display_order = channel.get("DisplayOrder")
        if (not label or not isinstance(native_index, int) or isinstance(native_index, bool) or native_index < 0
                or native_index in native_indexes or expected_kind not in (1, 2) or isinstance(expected_kind, bool)
                or not isinstance(display_order, int) or isinstance(display_order, bool) or display_order < 0
                or display_order in display_orders or not isinstance(channel.get("IsSelectedForDisplay"), bool)):
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "通道配置快照包含无效 EEG 通道。")
        native_indexes.add(native_index)
        display_orders.add(display_order)
        key = " ".join(label.split()).casefold()
        by_label.setdefault(key, []).append(channel)

    mapping = []
    used_native_indexes: set[int] = set()
    for column, (label, channel_type) in enumerate(zip(labels, channel_types, strict=True)):
        if channel_type.casefold() != "eeg":
            continue
        key = " ".join(label.strip().split()).casefold()
        matches = by_label.get(key, [])
        if len(matches) != 1:
            if geometry is not None:
                raise RecordingImportError("ELECTRODE_GEOMETRY_INVALID", "坐标快照无法与文件原始通道绑定。")
            return None, None
        native_index = matches[0]["NativeChannelIndex"]
        if native_index in used_native_indexes:
            return None, None
        used_native_indexes.add(native_index)
        mapping.append({"source_column": column, "native_channel_index": native_index})
    if not mapping:
        if geometry is not None:
            raise RecordingImportError("ELECTRODE_GEOMETRY_INVALID", "坐标快照没有可绑定的原始 EEG 通道。")
        return None, None
    return snapshot_json, json.dumps(mapping, separators=(",", ":"))


def _bind_export_channel_identity(identity_json: str, source_sha256: str | None,
                                  labels: list[str], channel_types: list[str]):
    if len(identity_json) > 262144:
        raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出通道身份信息超过允许大小。")
    try:
        identity = json.loads(identity_json)
        snapshot_value = identity["channel_configuration_snapshot_json"]
        sidecar_hash = identity["exported_signal_sha256"]
        channels = identity["channels"]
        hardware = identity.get("hardware", {})
        if not isinstance(hardware, dict):
            raise TypeError("hardware snapshots must be an object")
        acquisition_snapshot = _normalize_snapshot(hardware, "acquisition_montage_snapshot_json", dict)
        montage_snapshot = _normalize_snapshot(hardware, "montage_configuration_snapshot_json", dict)
        montage_catalogue = _normalize_snapshot(hardware, "montage_catalogue_snapshot_json", list)
        snapshot = json.loads(snapshot_value) if isinstance(snapshot_value, str) else snapshot_value
        snapshot_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        configured = snapshot.get("Channels") if isinstance(snapshot, dict) else None
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出通道身份信息格式无效。") from None
    if (not isinstance(source_sha256, str) or len(source_sha256) != 64 or
            not isinstance(sidecar_hash, str) or sidecar_hash.casefold() != source_sha256.casefold() or
            not isinstance(configured, list) or not configured or len(snapshot_json) > 65536 or
            not isinstance(channels, list)):
        raise RecordingImportError("RECORDING_EXPORT_METADATA_MISMATCH", "导出身份信息与上传文件不匹配。")

    eeg_columns = [index for index, channel_type in enumerate(channel_types)
                   if channel_type.casefold() == "eeg"]
    eeg_channels = [entry for entry in channels if isinstance(entry, dict) and
                    str(entry.get("kind", "")).casefold() in {"1", "2", "reference", "bipolar"}]
    if len(channels) != len(labels) or len(eeg_channels) != len(eeg_columns):
        raise RecordingImportError("RECORDING_EXPORT_METADATA_MISMATCH", "导出身份信息中的 EEG 通道数量不匹配。")
    configured_by_index: dict[int, dict] = {}
    configured_display_orders: set[int] = set()
    configured_labels: set[str] = set()
    for entry in configured:
        if not isinstance(entry, dict):
            raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出通道配置快照无效。")
        native_index = entry.get("NativeChannelIndex")
        expected_kind = entry.get("ExpectedKind")
        label = entry.get("ElectrodeLabel")
        selected = entry.get("IsSelectedForDisplay")
        display_order = entry.get("DisplayOrder")
        if (not isinstance(native_index, int) or isinstance(native_index, bool) or native_index < 0 or
                native_index in configured_by_index or expected_kind not in (1, 2) or
                isinstance(expected_kind, bool) or not isinstance(label, str) or
                (not label.strip() and selected is True) or
                not isinstance(display_order, int) or isinstance(display_order, bool) or display_order < 0 or
                display_order in configured_display_orders or
                (bool(label.strip()) and " ".join(label.split()).casefold() in configured_labels) or
                not isinstance(selected, bool)):
            raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出通道配置索引重复或无效。")
        configured_display_orders.add(display_order)
        if label.strip():
            configured_labels.add(" ".join(label.split()).casefold())
        configured_by_index[native_index] = entry

    mapping = []
    used_native_indexes = set()
    for column, item in zip(eeg_columns, eeg_channels, strict=True):
        if not isinstance(item, dict):
            raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出通道映射无效。")
        native_index = item.get("native_channel_index")
        source_label = item.get("source_label")
        export_label = item.get("export_label")
        kind_value = item.get("kind")
        kind = str(kind_value).casefold()
        configured_entry = configured_by_index.get(native_index)
        expected_kind = configured_entry.get("ExpectedKind") if configured_entry else None
        configured_label = str(configured_entry.get("ElectrodeLabel", "")).strip() if configured_entry else ""
        kind_matches = kind in ({"1", "reference"} if expected_kind == 1 else
                               {"2", "bipolar"} if expected_kind == 2 else set())
        if (not isinstance(native_index, int) or isinstance(native_index, bool) or
                native_index in used_native_indexes or configured_entry is None or
                (configured_label and (not isinstance(source_label, str) or not source_label.strip())) or
                (not configured_label and source_label not in (None, "")) or
                not isinstance(export_label, str) or not export_label.strip() or
                export_label.strip().casefold() != labels[column].strip().casefold() or
                (configured_label and " ".join(source_label.split()).casefold() !=
                 " ".join(configured_label.split()).casefold()) or
                not kind_matches):
            raise RecordingImportError("RECORDING_EXPORT_METADATA_MISMATCH", "导出身份信息与文件通道或通道配置不匹配。")
        used_native_indexes.add(native_index)
        mapping.append({"source_column": column, "native_channel_index": native_index})
    if len(used_native_indexes) != len(eeg_channels):
        raise RecordingImportError("RECORDING_EXPORT_METADATA_MISMATCH", "导出身份信息包含重复 EEG 通道。")
    if montage_snapshot is not None:
        montage = json.loads(montage_snapshot)
        profile_id = montage.get("Id")
        rows = montage.get("DerivedChannels")
        if not isinstance(profile_id, str) or not profile_id.strip() or not isinstance(rows, list) or not rows:
            raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出导联配置快照无效。")
    if montage_catalogue is not None:
        profiles = json.loads(montage_catalogue)
        if any(not isinstance(item, dict) or not isinstance(item.get("Id"), str) for item in profiles):
            raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出导联目录快照无效。")
    from app.services.recordings.physiological_identity_sources import parse_export_channel_identities
    identities = parse_export_channel_identities(channels, labels)
    if identities:
        snapshot["PhysiologicalIdentities"] = identities
        snapshot_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    return (snapshot_json, json.dumps(mapping, separators=(",", ":")), acquisition_snapshot,
            montage_snapshot, montage_catalogue)


def _normalize_snapshot(hardware: dict, key: str, expected_type: type) -> str | None:
    value = hardware.get(key)
    if value is None:
        return None
    try:
        if isinstance(value, str):
            value = json.loads(value)
        if not isinstance(value, expected_type):
            raise TypeError
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (json.JSONDecodeError, TypeError, ValueError):
        raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", f"导出身份信息中的 {key} 格式无效。") from None
    if len(encoded) > 262144:
        raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", f"导出身份信息中的 {key} 超过允许大小。")
    return encoded

def merge_conversion_provenance(snapshot_json: str | None, conversion_provenance_json: str | None) -> str | None:
    """Attach validated MAT/external conversion provenance additively without a DB migration."""
    if not conversion_provenance_json:
        return snapshot_json
    try:
        conv = json.loads(conversion_provenance_json)
        if not isinstance(conv, dict) or not conv.get("converter_version") or not conv.get("source_sha256"):
            raise ValueError("missing converter_version or source_sha256")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise RecordingImportError("CONVERSION_PROVENANCE_INVALID", "转换溯源元数据格式无效。") from exc
    if snapshot_json:
        base = json.loads(snapshot_json)
        if not isinstance(base, dict):
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "通道配置快照格式无效。")
    else:
        base = {}
    if conv.get("source_format") == "wpf_raw":
        columns = conv.get("source_columns")
        structures = base.get("SignalStructures", [])
        if not isinstance(columns, list) or len(columns) != len(structures) or not columns:
            raise RecordingImportError("DEVICE_COLUMNS_INVALID", "设备源列数量不匹配。")
        eeg = {row["NativeChannelIndex"] for row in base.get("Channels", [])}
        last_stream = -1
        for i, (column, parsed) in enumerate(zip(columns, structures, strict=True)):
            if (not isinstance(column, dict) or column.get("raw") != parsed["raw_label"]
                    or type(column.get("stream")) is not int or column["stream"] <= last_stream
                    or not {"native", "kind", "label"} <= column.keys()):
                raise RecordingImportError("DEVICE_COLUMNS_INVALID", "设备源列顺序不匹配。")
            last_stream = column["stream"]
            if i not in eeg:
                continue
            kind = str(column["kind"]).casefold()
            expected = "bipolar" if kind in {"2", "bipolar"} else "unipolar" if kind in {"1", "reference"} else None
            if not expected or parsed["structure"] != expected:
                raise RecordingImportError("DEVICE_STRUCTURE_INVALID", f"第 {i + 1} 列映射和采集时的导联结构不一致。")
    base["ConversionProvenance"] = conv
    return json.dumps(base, ensure_ascii=False, separators=(",", ":"))


def _bind_import_rows(rows, labels, channel_types, channel_units, declare_shared=False, source_sha256=None):
    """Bind scientific identity, orthogonal structure, and independent review settings by source column."""
    from app.scientific.contracts.channel_identity import parse_physiological_identity
    from app.scientific.contracts.signal_input_identity import evaluate_reference_evidence, parse_signal_label
    from app.services.recordings.physiological_identity_sources import edf_import_channel_role

    if not isinstance(rows, list) or len(rows) != len(labels):
        raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "导入预览与文件通道数不匹配。")
    if type(declare_shared) is not bool or (declare_shared and not source_sha256):
        raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "共同参考声明缺少有效的录音来源。")
    channels, mapping, identities, review, structures, parsed_columns = [], [], [], [], [], []
    seen_scientific = set()
    for col, (row, raw) in enumerate(zip(rows, labels, strict=True)):
        if not isinstance(row, dict) or row.get("RawLabel") != raw:
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", f"第 {col + 1} 列标签与文件不符。")
        visible, role = row.get("ShowInReview"), row.get("Role")
        if type(visible) is not bool or role not in ("auto", "eeg", "ecg", "emg", "stim", "dedicated_eog", "unconfirmed"):
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", "无效的身份或显示选项。")
        raw_display, raw_label = row.get("DisplayName"), row.get("ScientificLabel")
        unit = channel_units[col]
        detected = edf_import_channel_role(raw, channel_types[col], unit)
        if role == "auto":
            role = detected
        elif (role == "stim") != (detected == "stim"):
            raise RecordingImportError("CHANNEL_IDENTITY_INVALID", f"第 {col + 1} 列事件信号不能与生理通道互换。")
        elif detected == "auxiliary" and role != "unconfirmed":
            raise RecordingImportError("CHANNEL_IDENTITY_INVALID", f"第 {col + 1} 列是辅助信号，不能设为电极信号。")
        if role == "dedicated_eog":
            role = "eog"
        if role not in ("eeg", "ecg", "emg", "eog", "stim"):
            role = "unconfirmed"
        label = str(raw_label).strip() if isinstance(raw_label, str) else ""
        display = str(raw_display).strip() if isinstance(raw_display, str) else ""
        if role == "eeg":
            if label in {"", "未指定"} or display in {"", "未指定"} or label.casefold() in seen_scientific:
                raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", f"第 {col + 1} 列名称为空或重复。")
            seen_scientific.add(label.casefold())
        else:
            if not label or label == "未指定":
                label = raw
            if not display or display == "未指定":
                display = label
        parsed = parse_signal_label(raw, edited_electrode=label if role == "eeg" else None, native_type=role, unit=unit)
        parsed_columns.append(parsed)
        try:
            identity = parse_physiological_identity({
                "primary_type": role, "site": row.get("Site"), "secondary_uses": row.get("SecondaryUses"),
            }, channel_name=raw)
        except ValueError as exc:
            raise RecordingImportError("CHANNEL_IDENTITY_INVALID", str(exc)) from exc
        identities.append({
            "SourceColumn": col,
            "Identity": identity.to_dict() if identity.site or identity.secondary_uses else role,
        })
        review.append({"DisplayName": display, "ShowInReview": visible})
        if role == "eeg" and "invalid_single_electrode_mapping" in parsed.notes:
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", f"第 {col + 1} 列请填写有效的单端电极。")
        if role == "eeg" and "original_bipolar_preserved" in parsed.notes and ("/" in label or "-" in label):
            raise RecordingImportError("CHANNEL_CONFIGURATION_INVALID", f"第 {col + 1} 列请填写两个不同的有效电极。")
        structures.append(parsed.source_structure(col))
        channel_types[col] = "misc" if role == "unconfirmed" else role
        if role == "eeg":
            channels.append({"NativeChannelIndex": col, "ExpectedKind": 2 if parsed.structure == "bipolar" else 1,
                             "ElectrodeLabel": label,
                             "DisplayOrder": col, "IsSelectedForDisplay": True})
            mapping.append({"source_column": col, "native_channel_index": col})
    snapshot = {
        "Channels": channels,
        "PhysiologicalIdentities": identities,
        "ImportReview": review,
        "SignalStructures": structures,
    }
    if declare_shared:
        columns = [row["NativeChannelIndex"] for row in channels]
        evidence = evaluate_reference_evidence(parsed_columns, eeg_column_indices=columns)
        if not evidence.can_confirm_shared_reference:
            raise RecordingImportError(
                "IMPORT_SHARED_REFERENCE_INVALID",
                "无法保存共同参考声明。请检查 EEG 是否为同参考的独立单端电极，且不存在重复电极或参考冲突。",
                details={"reason": evidence.unavailable_reason, "conflicts": list(evidence.conflicts)},
            )
        snapshot["ImportReferenceDeclaration"] = {
            "source_sha256": source_sha256,
            "eeg_columns": columns,
        }
    return json.dumps(snapshot), json.dumps(mapping)
