"""Revisioned edits for imported signals, without republishing the recording."""

import json
from dataclasses import replace

from app.persistence.repositories.recording import RecordingRepository
from app.services.recordings.recording_import import EdfBdfImportService, RecordingImportError


def _conflict():
    return RecordingImportError("CHANNEL_REVISION_CONFLICT", "通道设置已变化，请重新打开设置。", 409)


def editable_recording(service, recording_id):
    repo = RecordingRepository(service.database_path)
    revision = repo.channel_revision(recording_id)
    try:
        recording = service.require_recording(recording_id)
    except KeyError as exc:
        raise RecordingImportError("RECORDING_NOT_FOUND", "录音不存在。", 404) from exc
    snapshot = json.loads(recording.import_channel_configuration_snapshot_json or "{}")
    if (recording.extension not in {".edf", ".bdf"} or recording.channel_identities
            or recording.import_acquisition_montage_snapshot_json or recording.import_montage_configuration_snapshot_json
            or recording.import_montage_catalogue_snapshot_json
            or set(snapshot) - {"Channels", "PhysiologicalIdentities", "ImportReview", "SignalStructures",
                                "ImportReferenceDeclaration", "ConversionProvenance"}
            or ("Channels" in snapshot and "ImportReview" not in snapshot)):
        raise RecordingImportError("CHANNEL_SETTINGS_READ_ONLY", "这条录音含独立的采集或身份配置，不能覆盖原始快照。", 409)
    return recording, snapshot, revision


def update_channels(service, recording_id, revision, source_hash, rows, declare_shared):
    current, old, actual = editable_recording(service, recording_id)
    if revision != actual or source_hash != current.source_sha256:
        raise _conflict()
    configuration = json.dumps({"ImportSignalRows": rows, "DeclareSharedReference": declare_shared},
                               ensure_ascii=False, separators=(",", ":"))
    rebound = EdfBdfImportService(service).rebind_channels(current, configuration)
    if (rebound.raw_channel_labels != current.raw_channel_labels or rebound.channel_units != current.channel_units
            or rebound.sfreq != current.sfreq or rebound.duration_s != current.duration_s):
        raise RecordingImportError("CHANNEL_SOURCE_MISMATCH", "通道顺序、单位或时间轴不一致，已取消保存。", 409)
    new = json.loads(rebound.import_channel_configuration_snapshot_json)
    if new == old:
        return {"revision": revision, "changed": False, "scientific_change": False}
    scientific = any(old.get(key) != new.get(key) for key in set(old) | set(new) if key != "ImportReview")
    version = (f"{current.import_version.split('+channels.')[0]}+channels.{revision + 1}"
               if scientific else current.import_version)
    if not service.save_channel_revision(replace(rebound, import_version=version), revision, scientific):
        raise _conflict()
    return {"revision": revision + 1, "changed": True, "scientific_change": scientific}
