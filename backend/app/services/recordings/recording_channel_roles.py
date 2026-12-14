"""Source-bound physiological identities; reference selection never changes these roles."""
from dataclasses import replace
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from threading import RLock
from uuid import uuid4

from app.models.recording import RecordingSummary
from app.services.recordings.physiological_identity_sources import (
    resolve_edf_roles,
    validated_import_identities_v2,
)
from app.services.recordings.physiological_channel_identity import (
    DEFAULT_EEG_IDENTITY,
    UNCONFIRMED_IDENTITY,
    VOLTAGE_UNITS,
    PhysiologicalIdentity,
    ResolvedChannelRole,
    build_v2_sidecar_payload,
    compute_role_fingerprint,
    identity_from_stored_tuple,
    is_known_non_physiological_kind,
    is_physiological_analog_kind,
    parse_physiological_identity,
    read_identity_sidecar,
    validate_wpf_identity_snapshot,
)

_lock = RLock()


def validated_import_identities(snapshot, labels, units):
    """Validate identity metadata before publication or scientific use."""
    return validated_import_identities_v2(snapshot, labels, units)


def identity_path(storage_dir, recording):
    # Recording IDs are opaque; never accept them as filesystem components.
    key = hashlib.sha256(str(recording.id).encode()).hexdigest()
    return Path(storage_dir) / ".channel-identities" / (key + ".json")


def identity_signature(storage_dir, recording):
    if storage_dir is None or not hasattr(recording, "extension"):
        return None
    try:
        stat = identity_path(storage_dir, recording).stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    except FileNotFoundError:
        return None


def attach_recording_identities(storage_dir, recording):
    if storage_dir is None:
        return recording
    path = identity_path(storage_dir, recording)
    with _lock:
        if not path.is_file():
            return recording
        try:
            roles = read_identity_sidecar(path, recording.source_sha256)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("CHANNEL_IDENTITY_INVALID: 通道身份记录损坏或与录音源不符") from exc
    return replace(recording, channel_identities=roles)


def _override_map(recording) -> dict[str, tuple[int | None, PhysiologicalIdentity]]:
    overrides: dict[str, tuple[int | None, PhysiologicalIdentity]] = {}
    for entry in getattr(recording, "channel_identities", ()):
        col, name, identity = identity_from_stored_tuple(entry)
        overrides[name.casefold()] = (col, identity)
    return overrides


def resolve_recording_roles(storage_dir, recording) -> tuple[ResolvedChannelRole, ...]:
    """Resolve ordered physiological identities by priority: correction -> snapshot -> metadata -> unconfirmed."""
    recording = attach_recording_identities(storage_dir, recording)
    overrides = _override_map(recording)
    if recording.extension == ".wpf":
        from app.services.recordings.acquisition_analysis_signals import _resolve_manifest_path

        manifest_path = _resolve_manifest_path(recording.stored_name.split(":", 1)[1])
        stat = manifest_path.stat()
        signature = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        roles = _cached_wpf_resolved_roles(
            str(manifest_path), signature, tuple(getattr(recording, "channel_identities", ())),
        )
        current = manifest_path.stat()
        if signature != (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns, current.st_ctime_ns):
            raise ValueError("CHANNEL_IDENTITY_CHANGED: 采集记录清单已变化，请重新开始分析")
        return roles

    return resolve_edf_roles(recording, overrides)


@lru_cache(maxsize=32)
def _cached_wpf_resolved_roles(
    manifest_path: str, signature: tuple, identities: tuple,
) -> tuple[ResolvedChannelRole, ...]:
    from app.services.recordings.acquisition_analysis_signals import read_acquisition_manifest

    manifest = read_acquisition_manifest(Path(manifest_path).parent)
    snapshot_identities = validate_wpf_identity_snapshot(manifest)
    overrides: dict[str, tuple[int | None, PhysiologicalIdentity]] = {}
    for entry in identities:
        col, name, ident = identity_from_stored_tuple(entry)
        overrides[name.casefold()] = (col, ident)

    rows: list[tuple[int, str, str, PhysiologicalIdentity, str]] = []
    for row in sorted(manifest["Channels"], key=lambda item: item["StreamIndex"]):
        name = str(row.get("Label") or "").strip()
        kind = row.get("Kind")
        if row.get("Unit") != "V" or not name or is_known_non_physiological_kind(kind):
            continue
        native = row.get("NativeChannelIndex")
        source_col = int(native) if type(native) is int else int(row["StreamIndex"])
        source_key = f"native:{native}" if type(native) is int else f"stream:{row['StreamIndex']}"
        if snapshot_identities is not None:
            if type(native) is int and native in snapshot_identities:
                ident = snapshot_identities[native]
                src = "acquisition_snapshot"
            elif is_physiological_analog_kind(kind):
                raise ValueError("CHANNEL_IDENTITY_MISMATCH: 生理通道未在快照中找到匹配索引")
            else:
                raw_role = row.get("PhysiologicalIdentity")
                ident = (
                    parse_physiological_identity(raw_role, channel_name=name, allow_legacy_eog=True)
                    if raw_role is not None and str(raw_role).strip()
                    else UNCONFIRMED_IDENTITY
                )
                src = "unconfirmed" if ident.primary_type == "unconfirmed" else "recorded_metadata"
        else:
            raw_role = row.get("PhysiologicalIdentity")
            if raw_role is not None and str(raw_role).strip():
                ident = parse_physiological_identity(raw_role, channel_name=name, allow_legacy_eog=True)
            elif is_physiological_analog_kind(kind):
                ident = DEFAULT_EEG_IDENTITY
            else:
                ident = UNCONFIRMED_IDENTITY
            src = "unconfirmed" if ident.primary_type == "unconfirmed" else "recorded_metadata"
        rows.append((source_col, source_key, name, ident, src))

    if len({r[2].casefold() for r in rows}) != len(rows):
        raise ValueError("CHANNEL_IDENTITY_INVALID: 原始电压源通道名称重复")
    valid = {r[2].casefold(): r[0] for r in rows}
    for folded_name, (col, _) in overrides.items():
        if folded_name not in valid or (col is not None and col != valid[folded_name]):
            raise ValueError("CHANNEL_IDENTITY_INVALID: 已保存通道身份与源列不匹配")

    result: list[ResolvedChannelRole] = []
    for source_col, source_key, name, base_id, base_src in rows:
        override = overrides.get(name.casefold())
        if override is not None:
            result.append(ResolvedChannelRole(source_key, source_col, name, "V", override[1], "user_confirmed"))
        else:
            result.append(ResolvedChannelRole(source_key, source_col, name, "V", base_id, base_src))
    return tuple(result)


def source_channel_identities(storage_dir, recording) -> dict[str, tuple[str, str]]:
    """Return {name: (primary_type, identity_source)} without guessing roles from names."""
    return {r.name: (r.identity.primary_type, r.identity_source) for r in resolve_recording_roles(storage_dir, recording)}


def role_fingerprint(storage_dir, recording):
    resolved = resolve_recording_roles(storage_dir, recording)
    has_overrides = bool(getattr(recording, "channel_identities", ()))
    return compute_role_fingerprint(resolved, has_explicit_overrides=has_overrides)


def bind_session_roles(session, storage_dir, recording, expected_signature):
    with _lock:
        current = attach_recording_identities(storage_dir, recording)
        if (identity_signature(storage_dir, recording) != expected_signature or
                getattr(current, "channel_identities", ()) != getattr(recording, "channel_identities", ())):
            session.close()
            raise ValueError("CHANNEL_IDENTITY_CHANGED: 通道身份已变化，请重新开始分析")
        fingerprint = role_fingerprint(storage_dir, recording)
        path = identity_path(storage_dir, recording) if storage_dir is not None else None
        signature = path.read_bytes() if path is not None and path.exists() else None
    if fingerprint:
        combined = hashlib.sha256(json.dumps([session.identity.signal_view_sha256, fingerprint]).encode()).hexdigest()
        session.identity = replace(session.identity, signal_view_sha256=combined)
    if storage_dir is not None:
        validate = session._validate_source

        def validate_roles():
            validate()
            if (path.read_bytes() if path.exists() else None) != signature:
                raise ValueError("CHANNEL_IDENTITY_CHANGED: 通道身份已变化，请重新开始分析")

        session._validate_source = validate_roles
    return session


def _default_references(roles: tuple[ResolvedChannelRole, ...]) -> tuple[list[str], str | None, list[str]]:
    dedicated_eog = [r.name for r in roles if r.identity.primary_type == "dedicated_eog"]
    proxy_eog = [r.name for r in roles if r.identity.is_eog_proxy]
    if dedicated_eog:
        eog, eog_src = dedicated_eog, "dedicated_eog"
    elif proxy_eog:
        eog, eog_src = proxy_eog, "configured_eog_proxy"
    else:
        eog, eog_src = [], None
    ecg = [r.name for r in roles if r.identity.primary_type == "ecg"]
    return eog, eog_src, ecg


def discover_artifact_references(recordings, recording) -> dict:
    roles = resolve_recording_roles(recordings.storage_dir, recording)
    role_by_name = {r.name.casefold(): r for r in roles}
    fingerprint = compute_role_fingerprint(roles, has_explicit_overrides=bool(getattr(recording, "channel_identities", ())))
    default_eog, default_eog_src, default_ecg = _default_references(roles)
    with recordings.open_access_session(recording, raw_voltage_channels=True) as session:
        channels = []
        for idx, name in enumerate(session.channel_names):
            resolved = role_by_name.get(name.casefold())
            ident = resolved.identity if resolved is not None else UNCONFIRMED_IDENTITY
            channels.append({
                "name": name,
                "unit": "V",
                "source_key": resolved.source_key if resolved is not None else f"stream:{idx}",
                "source_column": resolved.source_column if resolved is not None else idx,
                "primary_type": ident.primary_type,
                "site": ident.site,
                "secondary_uses": list(ident.secondary_uses),
                "identity_source": resolved.identity_source if resolved is not None else "unconfirmed",
            })
        return {
            "recording_id": recording.id,
            "source_sha256": recording.source_sha256,
            "sampling_rate_hz": session.sampling_rate_hz,
            "sample_count": session.sample_count,
            "role_fingerprint": fingerprint,
            "default_eog_channels": default_eog,
            "default_eog_source": default_eog_src,
            "default_ecg_channels": default_ecg,
            "channels": channels,
        }


def save_recording_identities(recordings, recording, update):
    if update.source_sha256 != recording.source_sha256:
        raise ValueError("CHANNEL_IDENTITY_SOURCE_MISMATCH: 录音源已变化，请重新读取通道")
    resolved = resolve_recording_roles(recordings.storage_dir, recording)
    available = {r.name.casefold(): r for r in resolved}
    chosen: dict[str, tuple[int, str, PhysiologicalIdentity]] = {}
    for row in update.channels:
        key = row.name.strip().casefold()
        target = available.get(key)
        if target is None or key in chosen:
            raise ValueError("CHANNEL_IDENTITY_INVALID: 通道不存在、非生理电压源或重复")
        if row.source_column is not None and row.source_column != target.source_column:
            raise ValueError(f"CHANNEL_IDENTITY_INVALID: 通道 {target.name} 的源列索引不匹配")
        ident = parse_physiological_identity(
            {"primary_type": row.primary_type, "site": row.site, "secondary_uses": row.secondary_uses},
            channel_name=target.name,
            allow_legacy_eog=False,
        )
        chosen[key] = (target.source_column, target.name, ident)
    path = identity_path(recordings.storage_dir, recording)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix("." + uuid4().hex + ".tmp")
    with _lock:
        existing = {
            name.casefold(): identity_from_stored_tuple(entry)
            for entry in attach_recording_identities(recordings.storage_dir, recording).channel_identities
            for _, name, _ in (identity_from_stored_tuple(entry),)
        }
        for key, (col, name, ident) in chosen.items():
            existing[key] = (col, name, ident)
        stored_tuples = tuple(
            (col if col is not None else available[k].source_column, name, ident.primary_type, ident.site, ident.secondary_uses)
            for k, (col, name, ident) in sorted(existing.items())
            if k in available
        )
        payload = build_v2_sidecar_payload(recording.source_sha256, stored_tuples)
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    recordings.invalidate_recording(recording.id)
    return discover_artifact_references(recordings, replace(recording, channel_identities=stored_tuples))


def source_identity_lookup(storage_dir, recording) -> dict[str, str]:
    roles = resolve_recording_roles(storage_dir, recording)
    lookup = {r.name.casefold(): r.identity.primary_type for r in roles}
    if recording.extension != ".wpf" and recording.import_channel_column_mapping_json:
        from app.services.recordings.imported_analysis_signals import imported_source_channel_labels
        for raw, alias in zip(recording.raw_channel_labels, imported_source_channel_labels(recording), strict=True):
            if lookup.get(raw.casefold()) == "eeg":
                lookup[alias.casefold()] = "eeg"
    return lookup


def scientific_channel_names(recordings, recording):
    """Predict the EEG-primary role partition without changing raw recording metadata."""
    storage = getattr(recordings, "storage_dir", None)
    if not hasattr(recording, "extension"):
        return tuple(recording.channels)
    is_imported_edf = str(recording.extension).lower() in {".edf", ".bdf"} and not str(
        getattr(recording, "stored_name", "")
    ).startswith("wpf-montage:")
    if not is_imported_edf and not role_fingerprint(storage, recording):
        return tuple(recording.channels)
    roles = resolve_recording_roles(storage, recording)
    if recording.stored_name.startswith("wpf-montage:") or recording.selected_montage_id:
        if roles and all(r.identity.is_eeg_primary for r in roles):
            return tuple(recording.channels)
        from app.services.recordings.recording_reference_sources import exclude_reference_outputs
        return exclude_reference_outputs(
            recording.channels, recording.raw_channel_labels,
            [r.name for r in roles if not r.identity.is_eeg_primary],
            recordings.analysis_signal_provenance(recording),
        )
    labels = tuple(r.name for r in roles)
    if recording.extension != ".wpf" and recording.import_channel_column_mapping_json:
        from app.services.recordings.imported_analysis_signals import imported_source_channel_labels
        labels = imported_source_channel_labels(recording)
    return tuple(label for label, role in zip(labels, roles, strict=True) if role.identity.is_eeg_primary)


def dedicated_reference_sources(storage_dir, recording, selected=()):
    if not hasattr(recording, "extension"):
        return tuple(selected)
    roles = resolve_recording_roles(storage_dir, recording)
    lookup = source_identity_lookup(storage_dir, recording)
    for name in selected:
        entry = lookup.get(name.casefold())
        if entry is None:
            raise ValueError("ARTIFACT_REFERENCE_UNAVAILABLE: 选择的参考通道不存在")
        if entry == "unconfirmed":
            raise ValueError("CHANNEL_IDENTITY_CONFIRMATION_REQUIRED: 请先确认参考通道是 EEG、专用 EOG 还是专用 ECG")
    return tuple(r.name for r in roles if not r.identity.is_eeg_primary)


def resolve_removal_references(recordings, recording, spec):
    """Resolve declared auxiliary identities; EEG proxies remain in the EEG matrix."""
    roles = resolve_recording_roles(getattr(recordings, "storage_dir", None), recording)
    canonical = {r.name.casefold(): r.name for r in roles}
    if spec.eog_channels:
        eog = tuple(canonical.get(name.casefold(), name) for name in spec.eog_channels)
        eog_source = "explicit_channel"
    else:
        dedicated = tuple(r.name for r in roles if r.identity.primary_type == "dedicated_eog")
        proxies = tuple(r.name for r in roles if r.identity.is_eog_proxy)
        if dedicated:
            eog, eog_source = dedicated, "dedicated_eog"
        elif proxies and spec.method in {"ica_infomax", "ssp_eog"}:
            eog, eog_source = proxies, "configured_eog_proxy"
        else:
            eog, eog_source = (), None
    if recording.extension != ".wpf" and recording.import_channel_column_mapping_json:
        from app.services.recordings.imported_analysis_signals import imported_source_channel_labels
        mapped = imported_source_channel_labels(recording)
        role_by_name = {r.name.casefold(): r for r in roles}
        aliases = {
            name.casefold(): mapped[i] for i, name in enumerate(recording.raw_channel_labels)
            if role_by_name.get(name.casefold()) and role_by_name[name.casefold()].identity.is_eeg_primary
        }
        eog = tuple(aliases.get(name.casefold(), name) for name in eog)
    ecg = (tuple(canonical.get(name.casefold(), name) for name in spec.ecg_channels) or tuple(
        r.name for r in roles if r.identity.primary_type == "ecg")) if spec.method == "ica_infomax" else ()
    if not spec.ecg_channels and len(ecg) > 1:
        raise ValueError("ARTIFACT_REFERENCE_INVALID: 检测到多路专用 ECG，请在心电评分中指定一路")
    return replace(spec, eog_channels=eog, ecg_channels=ecg, eog_channel_source=eog_source).normalized()


def validate_imported_raw_analysis_channels(recording: RecordingSummary, requested_channels) -> None:
    """Reject disabled or non-EEG channels when running raw-mode analysis on an imported recording."""
    if getattr(recording, "selected_montage_id", None) is not None:
        return
    if not getattr(recording, "import_channel_configuration_snapshot_json", None):
        return
    identities = source_identity_lookup(None, recording)
    promoted = {name.casefold() for name, kind in zip(recording.channels, recording.channel_types, strict=True)
                if kind.casefold() != "eeg" and identities.get(name.casefold()) == "eeg"}
    allowed = {str(channel).casefold() for channel in getattr(recording, "analysis_channels", ())}
    existing = {str(channel).casefold() for channel in getattr(recording, "channels", ())}
    for channel in requested_channels:
        folded = str(channel).casefold()
        if folded in existing and folded not in allowed and not (folded in promoted and identities.get(folded) == "eeg"):
            raise ValueError(f"RECORDING_CHANNEL_UNAVAILABLE: 通道 {channel} 已禁用或非 EEG，不能用于离线分析")
