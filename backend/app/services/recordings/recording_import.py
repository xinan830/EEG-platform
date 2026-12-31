"""Bounded EDF/BDF staging and atomic publication into the recording catalog."""

from __future__ import annotations

import json
import math
import os
from collections.abc import AsyncIterable, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.models.recording import RecordingSummary
from app.persistence.database import PersistenceError
from app.persistence.repositories.recording import RecordingRepository
from app.services.recordings.recording_identity import RECORDING_IMPORT_VERSION, canonical_channel_label
from app.services.recordings.recording_import_bindings import _bind_channel_configuration, _bind_export_channel_identity
from app.services.recordings.recording_import_errors import RecordingImportError, publication_error
from app.services.recordings.edf_timeline import RecordingTimelineError
from app.services.recordings.recording_samples import edf_bdf_metadata, open_edf_bdf_header
from app.services.recordings.recordings import RecordingService
from app.services.recordings.recording_upload_staging import stage_blocks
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
        digest, byte_length = await stage_blocks(stage_path, chunks, check_cancelled)
        return StagedRecordingImport(stage_path, original_name, extension, digest, byte_length)

    def publish_standalone(
        self,
        staged: StagedRecordingImport,
        check_cancelled: Callable[[], None] = lambda: None,
        channel_configuration_snapshot_json: str | None = None,
        export_channel_identity_json: str | None = None,
        physical_range_overrides_json: str | None = None,
        conversion_provenance_json: str | None = None,
    ) -> RecordingSummary:
        metadata = self._inspect(staged.path, channel_configuration_snapshot_json,
                                 export_channel_identity_json, staged.sha256, physical_range_overrides_json,
                                 conversion_provenance_json)
        check_cancelled()
        recording_id, stored_name, created_at = uuid4().hex, f"{uuid4().hex}{staged.extension}", _utc_now()
        recording = self._imported_summary(recording_id, stored_name, staged, created_at, metadata)
        destination = self.storage_dir / stored_name
        os.replace(staged.path, destination)
        try:
            RecordingRepository(self.database_path).publish_standalone(recording, check_cancelled)
        except PersistenceError as exc:
            destination.unlink(missing_ok=True)
            raise publication_error(exc) from exc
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
        conversion_provenance_json: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> ImportedProjectRecording:
        metadata = self._inspect(staged.path, channel_configuration_snapshot_json,
                                 export_channel_identity_json, staged.sha256, physical_range_overrides_json,
                                 conversion_provenance_json)
        check_cancelled()
        recording_id, stored_name, created_at, session_id = uuid4().hex, f"{uuid4().hex}{staged.extension}", _utc_now(), uuid4().hex
        recording = self._imported_summary(recording_id, stored_name, staged, created_at, metadata)
        destination = self.storage_dir / stored_name
        os.replace(staged.path, destination)
        subject_code = new_subject_local_code.strip() if new_subject_local_code is not None else None

        def _validate_and_resolve(connection, project_exists: bool) -> str | None:
            validate_recording_age(age_at_recording_years)
            if not project_exists:
                raise RecordingImportError("PROJECT_NOT_FOUND", "目标项目不存在。", 404)
            return resolve_subject(connection, project_id, created_at, subject_id=subject_id,
                                   code=subject_code, name=new_subject_name, sex=new_subject_sex)

        try:
            subject_id = RecordingRepository(self.database_path).publish_project(
                recording, project_id, session_id, created_at, age_at_recording_years,
                _validate_and_resolve, check_cancelled,
            )
        except SubjectBindingError as exc:
            destination.unlink(missing_ok=True)
            raise RecordingImportError(exc.code, str(exc), exc.status_code) from exc
        except PersistenceError as exc:
            destination.unlink(missing_ok=True)
            raise publication_error(exc) from exc
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return ImportedProjectRecording(self.recordings.require_recording(recording_id), session_id, subject_id, project_id)

    def rebind_channels(self, recording: RecordingSummary, configuration: str) -> RecordingSummary:
        """Validate against the stored source using the same rules as initial publication."""
        from app.services.recordings.recording_identity import _sha256_file
        path = self.storage_dir / recording.stored_name
        if not path.is_file() or _sha256_file(path) != recording.source_sha256:
            raise RecordingImportError("SOURCE_CHANGED", "录音文件缺失或已变化，无法修改通道。", 409)
        staged = StagedRecordingImport(path, recording.original_name, recording.extension,
                                       recording.source_sha256, recording.file_size_bytes)
        provenance = json.loads(recording.import_channel_configuration_snapshot_json or "{}").get("ConversionProvenance")
        metadata = self._inspect(path, configuration, source_sha256=recording.source_sha256,
                                 physical_range_overrides_json=recording.import_physical_range_overrides_json,
                                 conversion_provenance_json=json.dumps(provenance) if provenance else None)
        return self._imported_summary(recording.id, recording.stored_name, staged, recording.created_at, metadata)

    def _inspect(self, path: Path, channel_configuration_snapshot_json: str | None = None,
                 export_channel_identity_json: str | None = None, source_sha256: str | None = None,
                 physical_range_overrides_json: str | None = None,
                 conversion_provenance_json: str | None = None):
        from app.services.recordings.recording_calibration import CalibrationValidationError, inspect_edf_bdf_ranges
        try:
            with open_edf_bdf_header(path) as raw:
                sfreq, duration_s, channels, channel_types, channel_units = edf_bdf_metadata(
                    raw, resolve_type_prefixes=channel_configuration_snapshot_json is None and export_channel_identity_json is None,
                )
                calibration_json = inspect_edf_bdf_ranges(raw, physical_range_overrides_json)
        except RecordingTimelineError as exc:
            raise RecordingImportError(exc.code, str(exc)) from exc
        except CalibrationValidationError as exc:
            code = "RECORDING_CALIBRATION_REQUIRED" if str(exc) == "override_required" else "RECORDING_CALIBRATION_INVALID"
            raise RecordingImportError(
                code,
                "EDF/BDF 通道物理量程异常，请确认并填写正确的物理最小值和最大值。" if code.endswith("REQUIRED") else "通道物理量程校准参数无效。",
                409 if code.endswith("REQUIRED") else 422,
                {"channels": exc.channels, "flagged_channels": exc.flagged},
            ) from exc
        except Exception as exc:
            raise RecordingImportError("RECORDING_IMPORT_INVALID", "无法读取 BDF/EDF 脑电文件。") from exc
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
                channel_configuration_snapshot_json, channels, channel_types, channel_units, source_sha256
            )
        if conversion_provenance_json:
            from app.services.recordings.recording_import_bindings import merge_conversion_provenance
            snapshot = merge_conversion_provenance(snapshot, conversion_provenance_json)
        display_channels = list(raw_channels)
        if snapshot is not None and json.loads(snapshot).get("Channels") is not None:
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
            from app.services.recordings.source_column_labels import mapped_source_labels
            display_channels = list(mapped_source_labels(
                raw_channels, channel_types, json.loads(snapshot), json.loads(column_mapping),
            ))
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
