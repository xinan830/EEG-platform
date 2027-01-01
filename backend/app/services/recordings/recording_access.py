"""Identity-bound, sample-addressed access to completed EEG recordings."""

from __future__ import annotations

from app.services.recordings.recording_identity import _sha256_file as hash_recording
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from threading import Condition
from typing import Any, Callable, Sequence

import numpy as np

from app.models.recording import RecordingSummary
from app.services.recordings.source_column_labels import imported_source_channel_labels
from app.services.recordings.edf_timeline import RecordingTimelineError, validate_record_timeline
from app.scientific.contracts.preprocessing import BadChannelSpec
from app.services.recordings.recording_samples import (
    EdfSampleReader,
    EdfHeaderCache,
    SampleReader,
    WpfRecordingFactsCache,
    WpfSampleReader,
)
from app.services.recordings.sample_access_contract import SampleBlock, UnavailableSampleInterval
from app.services.recordings.wpf_recording import wpf_source_signature


class RecordingAccessError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_CANCELLATION_CHECK_INTERVAL_S = 0.05


class _ThrottledCancellationCheck:
    """Keep fine-grained readers from turning cancellation into a DB loop."""

    def __init__(self, callback: Callable[[], None]) -> None:
        self._callback = callback
        self._last_check: float | None = None

    def __call__(self) -> None:
        now = time.monotonic()
        if self._last_check is None or now - self._last_check >= _CANCELLATION_CHECK_INTERVAL_S:
            self._callback()
            self._last_check = now

    def force(self) -> None:
        self._callback()
        self._last_check = time.monotonic()


@dataclass(frozen=True)
class RecordingSourceIdentity:
    recording_id: str
    source_sha256: str
    import_version: str
    signal_view_sha256: str | None = None


class _FileIdentityCache:
    def __init__(self, capacity: int = 8):
        self._capacity = capacity
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str, bool], tuple[tuple[int, int, int, int], str]] = OrderedDict()
        self._inflight: dict[tuple[str, str, bool], Future[tuple[tuple[int, int, int, int], str]]] = {}

    def validate(
        self, path: Path, expected_sha256: str | None, *, verify_content_hash: bool = True,
    ) -> tuple[tuple[int, int, int, int], str]:
        path = path.resolve()
        key = (str(path), expected_sha256 or "", bool(verify_content_hash))
        signature = _file_signature(path)
        with self._lock:
            cached = self._entries.get(key)
            if cached is not None and cached[0] == signature:
                self._entries.move_to_end(key)
                return cached
            future = self._inflight.get(key)
            owner = future is None
            if owner:
                future = Future()
                self._inflight[key] = future
        if not owner:
            return future.result()
        try:
            if verify_content_hash or expected_sha256 is None:
                source_sha256 = _sha256_file(path)
                if expected_sha256 is not None and source_sha256 != expected_sha256:
                    raise RecordingAccessError(
                        "RECORDING_SOURCE_IDENTITY_MISMATCH",
                        "录音文件内容与已登记的来源身份不一致。",
                    )
            else:
                # The immutable registration hash remains the source identity;
                # bounded reads still fence mutations with the file signature.
                source_sha256 = expected_sha256
            try:
                validate_record_timeline(path)
            except RecordingTimelineError as exc:
                raise RecordingAccessError(exc.code, str(exc)) from exc
            if _file_signature(path) != signature:
                raise RecordingAccessError(
                    "RECORDING_SOURCE_CHANGED_DURING_READ",
                    "读取期间录音文件发生变化，请重新登记后再分析。",
                )
            with self._lock:
                self._entries[key] = (signature, source_sha256)
                self._entries.move_to_end(key)
                while len(self._entries) > self._capacity:
                    self._entries.popitem(last=False)
            validated = (signature, source_sha256)
            future.set_result(validated)
            return validated
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()
            raise
        finally:
            with self._lock:
                self._inflight.pop(key, None)


class RecordingAccessSession:
    def __init__(
        self,
        identity: RecordingSourceIdentity,
        reader: SampleReader,
        sampling_rate_hz: float,
        sample_count: int,
        channel_names: Sequence[str],
        events: Sequence[dict[str, object]],
        validate_source: Callable[[], None],
        *,
        serialize_reads: bool,
        applied_bad_channel_spec: BadChannelSpec | None = None,
    ):
        if not np.isfinite(sampling_rate_hz) or sampling_rate_hz <= 0 or sample_count < 0:
            raise RecordingAccessError("RECORDING_METADATA_INVALID", "录音采样率或样本数无效。")
        folded = [name.casefold() for name in channel_names]
        if not channel_names or len(set(folded)) != len(folded):
            raise RecordingAccessError("RECORDING_CHANNELS_INVALID", "录音通道为空或存在不区分大小写的重名。")
        self.identity = identity
        self.sampling_rate_hz = float(sampling_rate_hz)
        self.sample_count = int(sample_count)
        self.channel_names = tuple(channel_names)
        self.events = tuple(events)
        self.rejected_annotations: tuple[tuple[float, float], ...] = ()
        self.applied_bad_channel_spec = (
            applied_bad_channel_spec.normalized() if applied_bad_channel_spec is not None else BadChannelSpec()
        )
        self._reader = reader
        self._validate_source = validate_source
        self._read_lock = threading.RLock() if serialize_reads else None
        self._state = Condition()
        self._active_reads = 0
        self._closed = False

    def read_samples(
        self,
        start_sample: int,
        end_sample: int,
        channels: Sequence[str] | None = None,
        *,
        check_cancelled: Callable[[], None] | None = None,
    ) -> SampleBlock[RecordingSourceIdentity]:
        if (isinstance(start_sample, bool) or isinstance(end_sample, bool)
                or not isinstance(start_sample, int) or not isinstance(end_sample, int)
                or not 0 <= start_sample <= end_sample <= self.sample_count):
            raise RecordingAccessError("SAMPLE_RANGE_INVALID", "读取范围必须是录音内的半开样本区间。")
        requested = self.channel_names if channels is None else tuple(channels)
        if not requested:
            raise RecordingAccessError("RECORDING_CHANNELS_EMPTY", "读取至少需要一个通道。")
        if any(not isinstance(name, str) for name in requested):
            raise RecordingAccessError("RECORDING_CHANNELS_INVALID", "请求通道名称无效。")
        lookup = {name.casefold(): index for index, name in enumerate(self.channel_names)}
        try:
            indexes = [lookup[name.casefold()] for name in requested]
        except KeyError as exc:
            raise RecordingAccessError("RECORDING_CHANNEL_NOT_FOUND", f"请求通道不存在：{exc.args[0]}") from exc
        if len({name.casefold() for name in requested}) != len(requested):
            raise RecordingAccessError("RECORDING_CHANNELS_DUPLICATED", "请求通道不能重复。")
        actual_names = tuple(self.channel_names[index] for index in indexes)
        with self._state:
            if self._closed:
                raise RecordingAccessError("RECORDING_ACCESS_SESSION_CLOSED", "录音访问会话已关闭。")
            self._active_reads += 1
        try:
            reader_check = None
            if check_cancelled is not None:
                reader_check = _ThrottledCancellationCheck(check_cancelled)
                reader_check.force()
            self._validate_source()
            lock = self._read_lock
            if lock is None:
                values = self._reader.read(start_sample, end_sample, indexes, reader_check)
            else:
                with lock:
                    values = self._reader.read(start_sample, end_sample, indexes, reader_check)
            if check_cancelled is not None:
                reader_check.force()
            self._validate_source()
            source_gaps = self._reader.source_gaps(start_sample, end_sample)
        finally:
            with self._state:
                self._active_reads -= 1
                self._state.notify_all()
        values = np.asarray(values, dtype=np.float64)
        expected_shape = (end_sample - start_sample, len(actual_names))
        if values.shape != expected_shape:
            raise RecordingAccessError("SAMPLE_BLOCK_SHAPE_INVALID", "数据源返回的样本块形状与请求范围不一致。")
        return SampleBlock(
            self.identity,
            start_sample,
            end_sample,
            self.sampling_rate_hz,
            actual_names,
            ("V",) * len(actual_names),
            values,
            _unavailable_intervals(values, actual_names, start_sample, source_gaps),
        )

    def close(self) -> None:
        with self._state:
            if self._closed:
                return
            self._closed = True
            while self._active_reads:
                self._state.wait()
        self._reader.close()

    def __enter__(self) -> RecordingAccessSession:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class RecordingAccessService:
    def __init__(self, storage_dir: Path, wpf_facts: WpfRecordingFactsCache, montage_snapshots: Any,
                 resolve_imported=None, selection_revision=None):
        self._selection_revision = selection_revision
        self._resolve_imported = resolve_imported
        self._storage_dir = Path(storage_dir)
        self._wpf_facts = wpf_facts
        self._montage_snapshots = montage_snapshots
        self._file_identities = _FileIdentityCache()
        self._edf_headers = EdfHeaderCache(_ensure_file_signature)
        self.channel_versions: dict[str, str] = {}

    def open_session(
        self, recording: RecordingSummary, *, analysis_montage_id: str | None = None,
        verify_content_hash: bool = True, bad_channel_spec: Any = None, raw_unprojected: bool = False,
        raw_voltage_channels: bool = False,
        artifact_reference_channels: Sequence[str] = (),
        scientific_channels: bool = True,
    ) -> RecordingAccessSession:
        from app.services.recordings.recording_channel_roles import identity_signature
        role_signature = identity_signature(self._storage_dir, recording)
        from app.services.recordings.recording_geometry import recording_electrode_geometry, bind_session_geometry
        geometry = recording_electrode_geometry(recording, storage_dir=self._storage_dir)
        if raw_voltage_channels and (artifact_reference_channels or (bad_channel_spec and bad_channel_spec.is_active)):
            raise RecordingAccessError("ARTIFACT_REFERENCE_INVALID", "辅助原始读取不能同时应用 EEG 投影策略。")
        raw_unprojected = raw_unprojected or raw_voltage_channels
        if scientific_channels and not raw_voltage_channels:
            from app.services.recordings.recording_channel_roles import attach_recording_identities
            recording = attach_recording_identities(self._storage_dir, recording)
        if not raw_voltage_channels and scientific_channels:
            from app.services.recordings.recording_channel_roles import dedicated_reference_sources
            artifact_reference_channels = dedicated_reference_sources(self._storage_dir, recording, artifact_reference_channels)
        if recording.extension == ".wpf":
            session = self._open_wpf(recording, analysis_montage_id, bad_channel_spec=bad_channel_spec,
                                  raw_unprojected=raw_unprojected, raw_voltage_channels=raw_voltage_channels or scientific_channels,
                                  artifact_reference_channels=artifact_reference_channels)
        else:
            session = self._open_edf(recording, analysis_montage_id, verify_content_hash=verify_content_hash,
                              reuse_header=not scientific_channels and verify_content_hash,
                              bad_channel_spec=bad_channel_spec, raw_unprojected=raw_unprojected,
                              raw_voltage_channels=raw_voltage_channels, artifact_reference_channels=artifact_reference_channels)
        if scientific_channels and not raw_voltage_channels:
            bind_session_geometry(session, geometry)
        from app.services.recordings.recording_channel_roles import bind_session_roles
        return session if raw_voltage_channels or not scientific_channels else bind_session_roles(session, self._storage_dir, recording, role_signature)

    def _open_wpf(
        self, recording: RecordingSummary, montage_id: str | None, *,
        bad_channel_spec: Any = None, raw_unprojected: bool = False,
        raw_voltage_channels: bool = False,
        artifact_reference_channels: Sequence[str] = (),
    ) -> RecordingAccessSession:
        directory_name = recording.stored_name.split(":", 1)[1] if recording.stored_name.startswith(("wpf:", "wpf-montage:")) else recording.stored_name
        root = Path(directory_name).expanduser().resolve()
        facts = self._wpf_facts.get(root, recording.source_sha256)
        reader = WpfSampleReader(facts, voltage_channels=raw_voltage_channels)
        try:
            if any(not name.strip() for name in reader.names):
                from app.services.recordings.bad_channel_reader import BadChannelExcludingSampleReader
                labeled = [i for i, name in enumerate(reader.names) if name.strip()]
                if labeled:
                    reader = BadChannelExcludingSampleReader(reader, labeled)
            signal_view_sha256, channel_names = None, tuple(reader.names)
            from app.services.recordings.recording_geometry import recording_electrode_geometry
            geometry = recording_electrode_geometry(recording, storage_dir=self._storage_dir)
            applied_bad = bad_channel_spec.normalized() if bad_channel_spec is not None else BadChannelSpec()
            if not raw_unprojected and recording.stored_name.startswith("wpf-montage:"):
                from app.services.recordings.acquisition_analysis_signals import AcquisitionMontageSampleReader
                from app.services.recordings.bad_channel_reader import apply_bad_channels_to_montage_reader
                view = self._montage_snapshots.resolve(recording.id, root, montage_id or recording.selected_montage_id)
                from app.services.recordings.recording_reference_sources import isolate_reference_sources
                reader, view, applied_bad = isolate_reference_sources(reader, artifact_reference_channels, view=view, bad_spec=applied_bad)
                reader, view = apply_bad_channels_to_montage_reader(reader, view, applied_bad, electrode_geometry=geometry)
                reader = AcquisitionMontageSampleReader(reader, view)
                channel_names, signal_view_sha256 = reader.names, str(view.provenance.get("snapshot_sha256", "")) or None
            elif artifact_reference_channels:
                from app.services.recordings.recording_reference_sources import isolate_reference_sources
                reader, _, applied_bad = isolate_reference_sources(reader, artifact_reference_channels, bad_spec=applied_bad)
                channel_names = reader.names
            if applied_bad.is_active and (raw_unprojected or not recording.stored_name.startswith("wpf-montage:")):
                from app.services.recordings.bad_channel_reader import apply_bad_channels_to_raw_reader
                reader, channel_names, signal_view_sha256 = apply_bad_channels_to_raw_reader(reader, applied_bad, channel_names=channel_names, electrode_geometry=geometry)
            identity = RecordingSourceIdentity(recording.id, facts.source_sha256, recording.import_version, signal_view_sha256)
            def validate_source() -> None:
                if wpf_source_signature(root) != facts.source_signature:
                    raise RecordingAccessError("RECORDING_SOURCE_CHANGED", "WPF 录音源已变化，访问会话已失效。")
            return RecordingAccessSession(identity, reader, facts.sampling_rate_hz, facts.sample_count,
                channel_names, (), validate_source, serialize_reads=False, applied_bad_channel_spec=applied_bad)
        except BaseException:
            reader.close()
            raise

    def _open_edf(self, recording: RecordingSummary, montage_id: str | None,
                  *, verify_content_hash: bool, reuse_header: bool, bad_channel_spec: Any = None,
                  raw_unprojected: bool = False, raw_voltage_channels: bool = False,
                  artifact_reference_channels: Sequence[str] = ()) -> RecordingAccessSession:
        path = (self._storage_dir / recording.stored_name).resolve()
        if recording.extension not in {".bdf", ".edf"}:
            raise RecordingAccessError("RECORDING_FORMAT_UNSUPPORTED", "不支持此录音格式。")
        signature, source_sha256 = self._file_identities.validate(
            path, recording.source_sha256, verify_content_hash=verify_content_hash,
        )
        raw = self._edf_headers.open(path, recording.extension, signature, source_sha256, reuse_header)
        try:
            sfreq = float(raw.info["sfreq"])
            source_channel_names = tuple(raw.ch_names)
            if (recording.raw_channel_labels and recording.raw_channel_labels != source_channel_names):
                raise RecordingAccessError(
                    "RECORDING_CHANNEL_METADATA_MISMATCH",
                    "EDF/BDF 原始通道标签或顺序与导入时记录的来源身份不一致。",
                )
            channel_names = tuple(recording.channels)
            sample_count = int(raw.n_times)
            events, rejected = EdfSampleReader.annotations(raw)
            reader = EdfSampleReader(raw, recording.import_physical_range_overrides_json)
            from app.services.recordings.recording_geometry import recording_electrode_geometry
            geometry = recording_electrode_geometry(recording, storage_dir=self._storage_dir)
            signal_view_sha256 = None
            active_montage_id = None if raw_unprojected else (montage_id or recording.selected_montage_id)
            from app.services.recordings.recording_channel_roles import identity_signature
            check_roles = bool(active_montage_id and active_montage_id.startswith("input-"))
            roles_signature = identity_signature(self._storage_dir, recording) if check_roles else None
            if raw_unprojected and recording.import_channel_configuration_snapshot_json and recording.import_channel_column_mapping_json:
                channel_names = imported_source_channel_labels(recording)
            elif raw_unprojected and recording.raw_channel_labels:
                channel_names = tuple(recording.raw_channel_labels)
            applied_bad = bad_channel_spec.normalized() if bad_channel_spec is not None else BadChannelSpec()
            if active_montage_id:
                if not recording.import_montage_configuration_snapshot_json and not self._resolve_imported:
                    raise RecordingAccessError("ANALYSIS_MONTAGE_UNSUPPORTED", "该记录没有可验证的导联快照。")
                from app.services.recordings.acquisition_analysis_signals import AcquisitionMontageSampleReader
                from app.services.recordings.bad_channel_reader import apply_bad_channels_to_montage_reader
                from app.services.recordings.imported_analysis_signals import read_imported_acquisition_signal_view
                reader.names = imported_source_channel_labels(recording) if recording.import_channel_column_mapping_json else source_channel_names
                view = (self._resolve_imported or read_imported_acquisition_signal_view)(recording, active_montage_id)
                from app.services.recordings.recording_reference_sources import isolate_reference_sources
                reader, view, applied_bad = isolate_reference_sources(reader, artifact_reference_channels,
                    source_names=source_channel_names, view=view, bad_spec=applied_bad)
                reader, view = apply_bad_channels_to_montage_reader(reader, view, applied_bad, electrode_geometry=geometry)
                reader = AcquisitionMontageSampleReader(reader, view)
                channel_names = reader.names
                signal_view_sha256 = str(view.provenance.get("snapshot_sha256", "")) or None
            elif artifact_reference_channels:
                from app.services.recordings.recording_reference_sources import isolate_reference_sources
                reader.names = channel_names
                reader, _, applied_bad = isolate_reference_sources(reader, artifact_reference_channels,
                    source_names=source_channel_names, bad_spec=applied_bad)
                channel_names = reader.names
            if applied_bad.is_active and not active_montage_id:
                from app.services.recordings.bad_channel_reader import apply_bad_channels_to_raw_reader
                reader, channel_names, signal_view_sha256 = apply_bad_channels_to_raw_reader(
                    reader, applied_bad, channel_names=channel_names, electrode_geometry=geometry,
                    channel_kinds=recording.channel_types if len(recording.channel_types) == len(channel_names) else None,
                )
            if raw_voltage_channels:
                from app.services.recordings.recording_reference_sources import voltage_source_indexes
                from app.services.recordings.bad_channel_reader import BadChannelExcludingSampleReader
                reader = BadChannelExcludingSampleReader(reader, voltage_source_indexes(raw, path))
                channel_names = reader.names
            from app.services.recordings.recording_calibration import calibration_identity
            calibration_sha256 = calibration_identity(recording.import_physical_range_overrides_json)
            if calibration_sha256:
                signal_view_sha256 = f"{signal_view_sha256 or ''}:calibration:{calibration_sha256}"
            identity = RecordingSourceIdentity(recording.id, source_sha256, recording.import_version, signal_view_sha256)
            revision = view.provenance.get("selection_revision") if active_montage_id else None

            def validate_source():
                _ensure_file_signature(path, signature)
                if self.channel_versions.get(recording.id, recording.import_version) != recording.import_version:
                    raise RecordingAccessError("ANALYSIS_MONTAGE_STALE", "通道配置已更新，请重新打开录音。")
                if check_roles and identity_signature(self._storage_dir, recording) != roles_signature:
                    raise RecordingAccessError("ANALYSIS_MONTAGE_STALE", "通道身份已变化，请重新选择导联。")
                if revision is not None and self._selection_revision(recording.id) != revision:
                    raise RecordingAccessError("ANALYSIS_MONTAGE_STALE", "参考确认已变化，请重新选择导联。")

            session = RecordingAccessSession(
                identity, reader, sfreq, sample_count, channel_names, events,
                validate_source, serialize_reads=True, applied_bad_channel_spec=applied_bad,
            )
            session.rejected_annotations = rejected
        except BaseException:
            raw.close()
            raise
        return session


def _file_signature(path: Path) -> tuple[int, int, int, int]:
    try:
        stat = path.stat()
    except OSError as exc:
        raise RecordingAccessError("RECORDING_SOURCE_UNAVAILABLE", "录音文件无法读取。") from exc
    return stat.st_size, stat.st_mtime_ns, getattr(stat, "st_ino", 0), getattr(stat, "st_dev", 0)


def _ensure_file_signature(path: Path, expected: tuple[int, int, int, int]) -> None:
    if _file_signature(path) != expected:
        raise RecordingAccessError("RECORDING_SOURCE_CHANGED", "录音文件已变化，访问会话已失效。")


def _sha256_file(path: Path) -> str:
    try:
        return hash_recording(path)
    except OSError as exc:
        raise RecordingAccessError("RECORDING_SOURCE_UNAVAILABLE", "录音文件无法读取。") from exc


def _unavailable_intervals(
    values: np.ndarray, channels: Sequence[str], start_sample: int, source_gaps: Sequence[range],
) -> tuple[UnavailableSampleInterval, ...]:
    intervals: list[UnavailableSampleInterval] = []
    source_gap_mask = np.zeros(values.shape[0], dtype=bool) if source_gaps else None
    for gap in source_gaps:
        left, right = gap.start - start_sample, gap.stop - start_sample
        if gap.step != 1 or left < 0 or right > len(values) or right <= left:
            raise RecordingAccessError("SOURCE_GAP_RANGE_INVALID", "数据源缺口超出当前样本块范围。")
        source_gap_mask[left:right] = True
        intervals.append(UnavailableSampleInterval(gap.start, gap.stop, "source_gap", tuple(channels)))
    for channel_index, channel in enumerate(channels):
        missing = ~np.isfinite(values[:, channel_index])
        if source_gap_mask is not None:
            missing &= ~source_gap_mask
        edges = np.diff(np.pad(missing, (1, 1)).astype(np.int8))
        starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
        intervals.extend(
            UnavailableSampleInterval(start_sample + int(left), start_sample + int(right), "missing_value", (channel,))
            for left, right in zip(starts, ends)
        )
    return tuple(intervals)
