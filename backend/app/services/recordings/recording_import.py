"""Bounded EDF/BDF staging and atomic publication into the recording catalog."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from collections.abc import AsyncIterable, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.models.recording import RecordingSummary
from app.persistence import connect_database
from app.persistence.repositories.recording import RecordingRepository
from app.services.recordings.recording_identity import RECORDING_IMPORT_VERSION, canonical_channel_label
from app.services.recordings.recording_import_bindings import _bind_channel_configuration, _bind_export_channel_identity
from app.services.recordings.recording_import_errors import RecordingImportError
from app.services.recordings.recording_samples import read_edf_bdf_metadata
from app.services.recordings.recordings import RecordingService
from app.services.workspace.research_subjects import SubjectBindingError, resolve_subject, validate_recording_age

CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class StagedRecordingImport:
    path: Path
    original_name: str
    extension: str
    sha256: str
    byte_length: int


@dataclass(frozen=True)
class ImportedProjectRecording:
    recording: RecordingSummary
    session_id: str
    subject_id: str | None
    project_id: str


class EdfBdfImportService:
    def __init__(self, recordings: RecordingService):
        self.recordings = recordings
        self.storage_dir = recordings.storage_dir
        self.database_path = recordings.database_path

    async def stage_upload(
        self,
        filename: str,
        chunks: AsyncIterable[bytes],
        check_cancelled: Callable[[], Awaitable[None]],
    ) -> StagedRecordingImport:
        original_name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        extension = Path(original_name).suffix.lower()
        if extension not in {".edf", ".bdf"}:
            raise RecordingImportError("RECORDING_IMPORT_FORMAT_UNSUPPORTED", "仅支持 EDF 或 BDF 文件。")
        stage_path = self.storage_dir / f".import-{uuid4().hex}.part{extension}"
        digest = hashlib.sha256()
        byte_length = 0
        try:
            with stage_path.open("xb") as target:
                async for chunk in chunks:
                    await check_cancelled()
                    if not isinstance(chunk, bytes):
                        raise RecordingImportError("RECORDING_IMPORT_CHUNK_INVALID", "上传数据块格式无效。")
                    if chunk:
                        target.write(chunk)
                        digest.update(chunk)
                        byte_length += len(chunk)
                await check_cancelled()
                target.flush()
                os.fsync(target.fileno())
            if byte_length == 0:
                raise RecordingImportError("RECORDING_IMPORT_EMPTY", "录制文件不能为空。")
            return StagedRecordingImport(stage_path, original_name, extension, digest.hexdigest(), byte_length)
        except BaseException:
            stage_path.unlink(missing_ok=True)
            raise

    def publish_standalone(
        self,
        staged: StagedRecordingImport,
        check_cancelled: Callable[[], None] = lambda: None,
        channel_configuration_snapshot_json: str | None = None,
        export_channel_identity_json: str | None = None,
        physical_range_overrides_json: str | None = None,
    ) -> RecordingSummary:
        metadata = self._inspect(staged.path, channel_configuration_snapshot_json,
                                 export_channel_identity_json, staged.sha256, physical_range_overrides_json)
        check_cancelled()
        recording_id, stored_name, created_at = uuid4().hex, f"{uuid4().hex}{staged.extension}", _utc_now()
        recording = self._imported_summary(recording_id, stored_name, staged, created_at, metadata)
        destination = self.storage_dir / stored_name
        os.replace(staged.path, destination)
        try:
            with connect_database(self.database_path, foreign_keys=True) as connection:
                RecordingRepository.insert_with_metadata(connection, recording)
                check_cancelled()
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return self.recordings.require_recording(recording_id)

    def publish_project(
        self,
        staged: StagedRecordingImport,
        project_id: str,
        *,
        subject_id: str | None = None,
        new_subject_local_code: str | None = None,
        new_subject_name: str | None = None,
        new_subject_sex: str | None = None,
        age_at_recording_years: int | None = None,
        channel_configuration_snapshot_json: str | None = None,
        export_channel_identity_json: str | None = None,
        physical_range_overrides_json: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> ImportedProjectRecording:
        metadata = self._inspect(staged.path, channel_configuration_snapshot_json,
                                 export_channel_identity_json, staged.sha256, physical_range_overrides_json)
        check_cancelled()
        recording_id, stored_name, created_at, session_id = uuid4().hex, f"{uuid4().hex}{staged.extension}", _utc_now(), uuid4().hex
        recording = self._imported_summary(recording_id, stored_name, staged, created_at, metadata)
        destination = self.storage_dir / stored_name
        os.replace(staged.path, destination)
        subject_code = new_subject_local_code.strip() if new_subject_local_code is not None else None
        try:
            with connect_database(self.database_path, foreign_keys=True) as connection:
                validate_recording_age(age_at_recording_years)
                if connection.execute("SELECT 1 FROM projects WHERE project_id = ?", (project_id,)).fetchone() is None:
                    raise RecordingImportError("PROJECT_NOT_FOUND", "目标项目不存在。", 404)
                subject_id = resolve_subject(connection, project_id, created_at, subject_id=subject_id,
                                             code=subject_code, name=new_subject_name, sex=new_subject_sex)
                RecordingRepository.insert_with_metadata(connection, recording)
                connection.execute("INSERT INTO sessions(session_id, project_id, subject_id, recording_id, condition_id, label, created_at, age_at_recording_years) VALUES (?, ?, ?, ?, NULL, '', ?, ?)",
                                   (session_id, project_id, subject_id, recording_id, created_at, age_at_recording_years))
                connection.execute("UPDATE projects SET updated_at = ? WHERE project_id = ?", (created_at, project_id))
                check_cancelled()
        except SubjectBindingError as exc:
            destination.unlink(missing_ok=True)
            raise RecordingImportError(exc.code, str(exc), exc.status_code) from exc
        except sqlite3.IntegrityError as exc:
            destination.unlink(missing_ok=True)
            raise RecordingImportError("SUBJECT_CODE_CONFLICT", "受试者编号已在当前项目中使用。", 409) from exc
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return ImportedProjectRecording(self.recordings.require_recording(recording_id), session_id, subject_id, project_id)

    def _inspect(self, path: Path, channel_configuration_snapshot_json: str | None = None,
                 export_channel_identity_json: str | None = None, source_sha256: str | None = None,
                 physical_range_overrides_json: str | None = None):
        try:
            # Bound snapshots describe hardware columns, not the roles of their physiological signals.
            sfreq, duration_s, channels, channel_types, channel_units = read_edf_bdf_metadata(
                path, resolve_type_prefixes=channel_configuration_snapshot_json is None and export_channel_identity_json is None,
            )
        except Exception as exc:
            raise RecordingImportError("RECORDING_IMPORT_INVALID", "无法读取 BDF/EDF 脑电文件。") from exc
        from app.services.recordings.recording_calibration import CalibrationValidationError, inspect_edf_bdf_ranges
        try:
            range_channels, flagged_ranges, calibration_json = inspect_edf_bdf_ranges(path, physical_range_overrides_json)
        except CalibrationValidationError as exc:
            code = "RECORDING_CALIBRATION_REQUIRED" if str(exc) == "override_required" else "RECORDING_CALIBRATION_INVALID"
            raise RecordingImportError(
                code,
                "EDF/BDF 通道物理量程异常，请确认并填写正确的物理最小值和最大值。" if code.endswith("REQUIRED") else "通道物理量程校准参数无效。",
                409 if code.endswith("REQUIRED") else 422,
                {"channels": exc.channels, "flagged_channels": exc.flagged},
            ) from exc
        raw_channels = channels
        if (not math.isfinite(sfreq) or sfreq <= 0 or not math.isfinite(duration_s) or duration_s <= 0
                or not channels or len(channels) != len(channel_types) or len(channels) != len(channel_units)
                or any(not name for name in channels)):
            raise RecordingImportError("RECORDING_CHANNEL_METADATA_INVALID", "EDF/BDF 通道顺序或元数据无效。")
        acquisition_snapshot = montage_snapshot = montage_catalogue = None
        if export_channel_identity_json is not None:
            try:
                entries = json.loads(export_channel_identity_json)["channels"]
                if len(entries) != len(channels):
                    raise ValueError
                from app.services.recordings.physiological_channel_identity import parse_physiological_identity
                for column, entry in enumerate(entries):
                    if str(entry.get("kind", "")).casefold() not in {"1", "2", "reference", "bipolar"}:
                        ident = parse_physiological_identity(entry.get("physiological_identity"), channel_name=channels[column], allow_legacy_eog=True, default_if_none=parse_physiological_identity("unconfirmed"))
                        channel_types[column] = "eog" if ident.primary_type == "dedicated_eog" else ident.primary_type if ident.primary_type in {"ecg", "emg"} else "misc"
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise RecordingImportError("RECORDING_EXPORT_METADATA_INVALID", "导出通道身份或数量无效。") from exc
            (snapshot, column_mapping, acquisition_snapshot, montage_snapshot,
             montage_catalogue) = _bind_export_channel_identity(
                export_channel_identity_json, source_sha256, channels, channel_types
            )
        else:
            snapshot, column_mapping = _bind_channel_configuration(
                channel_configuration_snapshot_json, channels, channel_types
            )
        display_channels = list(raw_channels)
        if snapshot is not None:
            from app.services.recordings.recording_channel_roles import validated_import_identities
            try:
                validated_import_identities(json.loads(snapshot), raw_channels, channel_units)
            except ValueError as exc:
                raise RecordingImportError("CHANNEL_IDENTITY_INVALID", str(exc)) from exc
            from app.scientific.electrode_geometry import geometry_from_channel_snapshot
            try:
                geometry_from_channel_snapshot(json.loads(snapshot))
            except ValueError as exc:
                raise RecordingImportError("ELECTRODE_GEOMETRY_INVALID", str(exc)) from exc
        if snapshot is not None and column_mapping is not None:
            configured = json.loads(snapshot)["Channels"]
            configured_by_index = {item["NativeChannelIndex"]: item["ElectrodeLabel"].strip() for item in configured}
            for item in json.loads(column_mapping):
                configured_label = configured_by_index[item["native_channel_index"]]
                if configured_label:
                    display_channels[item["source_column"]] = configured_label
        canonical = [canonical_channel_label(name) for name in display_channels]
        if any(not name for name in canonical) or len(set(name.casefold() for name in canonical)) != len(canonical):
            raise RecordingImportError("RECORDING_CHANNEL_METADATA_INVALID", "EDF/BDF 通道映射产生了重复或无效标签。")
        if montage_snapshot is not None:
            from types import SimpleNamespace
            from app.services.recordings.imported_analysis_signals import read_imported_acquisition_signal_view
            candidate = SimpleNamespace(
                import_channel_configuration_snapshot_json=snapshot,
                import_channel_column_mapping_json=column_mapping,
                import_acquisition_montage_snapshot_json=acquisition_snapshot,
                import_montage_configuration_snapshot_json=montage_snapshot,
                import_montage_catalogue_snapshot_json=montage_catalogue,
                raw_channel_labels=tuple(raw_channels), channels=tuple(display_channels),
                channel_types=tuple(channel_types),
            )
            try:
                read_imported_acquisition_signal_view(candidate)
                profiles = json.loads(montage_catalogue) if montage_catalogue else []
                for profile in profiles:
                    read_imported_acquisition_signal_view(candidate, str(profile["Id"]))
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                raise RecordingImportError("RECORDING_EXPORT_MONTAGE_INVALID", "导出身份信息中的导联快照无法通过通道映射验证。") from exc
        return (sfreq, duration_s, display_channels, raw_channels, channel_types, channel_units,
                canonical, snapshot, column_mapping, acquisition_snapshot, montage_snapshot, montage_catalogue,
                calibration_json)

    @staticmethod
    def _imported_summary(recording_id: str, stored_name: str, staged: StagedRecordingImport,
                          created_at: str, metadata: tuple) -> RecordingSummary:
        (sfreq, duration_s, channels, raw_channels, channel_types, channel_units, canonical,
         snapshot, mapping, acquisition_snapshot, montage_snapshot, montage_catalogue, calibration_json) = metadata
        return RecordingSummary(
            id=recording_id, original_name=staged.original_name, stored_name=stored_name,
            extension=staged.extension, created_at=created_at, sfreq=sfreq, duration_s=duration_s,
            channels=tuple(channels), source_sha256=staged.sha256, file_size_bytes=staged.byte_length,
            raw_channel_labels=tuple(raw_channels), canonical_channel_labels=tuple(canonical),
            channel_types=tuple(channel_types), channel_units=tuple(channel_units),
            import_version=RECORDING_IMPORT_VERSION,
            import_channel_configuration_snapshot_json=snapshot,
            import_channel_column_mapping_json=mapping,
            import_acquisition_montage_snapshot_json=acquisition_snapshot,
            import_montage_configuration_snapshot_json=montage_snapshot,
            import_montage_catalogue_snapshot_json=montage_catalogue,
            import_physical_range_overrides_json=calibration_json,
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
