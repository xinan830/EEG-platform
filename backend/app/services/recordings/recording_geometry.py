"""Read immutable recording geometry and attach its scientific source identity."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from app.models.recording import RecordingSummary

from app.scientific.electrode_geometry import geometry_from_channel_snapshot, geometry_fingerprint

if TYPE_CHECKING:
    from app.services.recordings.recording_access import RecordingAccessSession


def recording_electrode_geometry(recording: RecordingSummary, *, storage_dir=None) -> dict[str, object] | None:
    """Read the recording snapshot without deriving geometry from labels or diagrams."""
    if getattr(recording, "extension", None) == ".wpf":
        name = recording.stored_name
        root = Path(name.split(":", 1)[1] if name.startswith(("wpf:", "wpf-montage:")) else name)
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8-sig"))
        snapshot = manifest.get("HardwareConfiguration", {}).get("channel_configuration_snapshot_json")
    else:
        snapshot = getattr(recording, "import_channel_configuration_snapshot_json", None)
    if snapshot is None:
        return None
    snapshot = json.loads(snapshot) if isinstance(snapshot, str) else snapshot
    if not isinstance(snapshot, dict):
        raise ValueError("ELECTRODE_GEOMETRY_INVALID: 通道快照必须为对象")
    geometry = geometry_from_channel_snapshot(snapshot)
    if geometry is None or not hasattr(recording, "extension"):
        return geometry
    from app.services.recordings.recording_channel_roles import resolve_recording_roles
    roles = resolve_recording_roles(storage_dir, recording)
    eeg_names = {role.name.casefold() for role in roles if role.identity.is_eeg_primary}
    if recording.extension != ".wpf" and recording.import_channel_column_mapping_json:
        from app.services.recordings.imported_analysis_signals import imported_source_channel_labels
        aliases = imported_source_channel_labels(recording)
        eeg_names = {aliases[role.source_column].casefold() for role in roles if role.identity.is_eeg_primary}
    filtered = [row for row in geometry["electrodes"] if row["label"].casefold() in eeg_names]
    if not filtered:
        return None
    return {**geometry, "electrodes": filtered}


def bind_session_geometry(session: "RecordingAccessSession", geometry: dict[str, object] | None) -> "RecordingAccessSession":
    """Separate scientific cache/model identities when source geometry differs."""
    if geometry is not None:
        session.identity = replace(session.identity, signal_view_sha256=hashlib.sha256(
            json.dumps([session.identity.signal_view_sha256, geometry_fingerprint(geometry)]).encode(),
        ).hexdigest())
    return session
