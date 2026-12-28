import numpy as np
import pytest

from app.services.recordings import recording_access as recording_access_module
from app.services.recordings.recording_access import (
    RecordingAccessError,
    RecordingAccessSession,
    RecordingSourceIdentity,
)


class _Reader:
    def __init__(self, values):
        self.values = values
        self.closed = False

    def read(self, start, end, channels=None, check_cancelled=None):
        if check_cancelled is not None:
            check_cancelled()
        return self.values[start:end, channels]

    def source_gaps(self, start, stop):
        return ()

    def close(self):
        self.closed = True


def _session(values, validate_source=lambda: None):
    reader = _Reader(values)
    session = RecordingAccessSession(
        RecordingSourceIdentity("recording-1", "sha256", "import-v1"),
        reader,
        250.0,
        len(values),
        ("F3", "F4"),
        (),
        validate_source,
        serialize_reads=False,
    )
    return session, reader


def test_access_session_preserves_half_open_range_channel_order_and_gaps():
    values = np.array([[1.0, 2.0], [np.nan, 3.0], [4.0, 5.0]])
    session, _ = _session(values)

    block = session.read_samples(1, 3, ("F4", "F3"))

    assert (block.start_sample, block.end_sample) == (1, 3)
    assert block.channel_names == ("F4", "F3")
    assert block.sampling_rate_hz == 250.0
    np.testing.assert_array_equal(block.values_v[:, 0], [3.0, 5.0])
    assert np.isnan(block.values_v[0, 1])
    assert [(gap.start_sample, gap.end_sample, gap.reason, gap.channels) for gap in block.unavailable_intervals] == [
        (1, 2, "missing_value", ("F3",)),
    ]
    assert block.channel_units == ("V", "V")


def test_access_session_throttles_reader_cancellation_checks(monkeypatch):
    monkeypatch.setattr(recording_access_module.time, "monotonic", lambda: 0.0)
    values = np.ones((1000, 2))
    calls = 0

    class _ChattyReader(_Reader):
        def read(self, start, end, channels=None, check_cancelled=None):
            if check_cancelled is not None:
                for _ in range(1000):
                    check_cancelled()
            return super().read(start, end, channels, None)

    reader = _ChattyReader(values)
    session = RecordingAccessSession(
        RecordingSourceIdentity("recording-1", "sha256", "import-v1"),
        reader,
        250.0,
        len(values),
        ("F3", "F4"),
        (),
        lambda: None,
        serialize_reads=False,
    )

    def check_cancelled():
        nonlocal calls
        calls += 1

    block = session.read_samples(0, 1000, check_cancelled=check_cancelled)

    assert block.values_v.shape == (1000, 2)
    assert calls == 2


def test_access_session_rejects_changed_source_and_closes_reader():
    changed = False

    def validate_source():
        if changed:
            raise RecordingAccessError("RECORDING_SOURCE_CHANGED", "changed")

    session, reader = _session(np.ones((2, 2)), validate_source)
    changed = True
    with pytest.raises(RecordingAccessError, match="changed"):
        session.read_samples(0, 1)

    session.close()
    assert reader.closed
    with pytest.raises(RecordingAccessError, match="已关闭"):
        session.read_samples(0, 1)


def test_access_session_rejects_out_of_range_and_unknown_channels():
    session, _ = _session(np.ones((2, 2)))

    with pytest.raises(RecordingAccessError, match="半开样本区间"):
        session.read_samples(0, 3)
    with pytest.raises(RecordingAccessError, match="通道不存在"):
        session.read_samples(0, 1, ("Cz",))


def _write_native(root, microvolts, *, invalid_index=None):
    import json
    import struct

    rows = [
        dict(StreamIndex=1, Label="F4", Kind="Reference", Unit="V"),
        dict(StreamIndex=0 if invalid_index is None else invalid_index, Label="F3", Kind="Reference", Unit="V"),
        dict(StreamIndex=2, Label="Counter", Kind="SampleCounter", Unit="count"),
    ]
    info = dict(SessionId="test", RecordingStartUtc="2026-01-01T00:00:00Z", SamplingRateHz=200, Channels=rows)
    (root / "manifest.json").write_text(json.dumps(info), "utf-8")
    (root / "recording-summary.json").write_text('{"status":"completed"}', "utf-8")
    with (root / "samples-000001.bin").open("wb") as out:
        out.write(struct.pack("<qiiq", 0, len(microvolts), 3, 0))
        np.column_stack([microvolts * 1e-6, np.arange(len(microvolts))]).astype("<f8").tofile(out)


@pytest.mark.parametrize("kind", ["memory", "edf", "bdf", "wpf"])
def test_voltage_block_parity_with_noninteger_time_and_reverse_columns(tmp_path, kind):
    import pyedflib
    from app.services.recordings.recording_samples import (
        ArraySampleReader, EdfSampleReader, WpfSampleReader, open_edf_bdf_header,
    )

    t = np.arange(200)
    uv = np.column_stack([t % 31, -(t % 47)]).astype(float)
    labels = ["F3", "F4"]
    if kind == "memory":
        reader = ArraySampleReader(uv * 1e-6, 200, labels)
    elif kind == "wpf":
        _write_native(tmp_path, uv)
        reader = WpfSampleReader(tmp_path)
    else:
        path = tmp_path / ("test." + kind)
        fmt = pyedflib.FILETYPE_BDFPLUS if kind == "bdf" else pyedflib.FILETYPE_EDFPLUS
        limit = 2 ** (23 if kind == "bdf" else 15)
        with pyedflib.EdfWriter(str(path), 2, fmt) as writer:
            writer.setSignalHeaders([
                dict(label=label, dimension="uV", sample_frequency=200, physical_min=-limit,
                     physical_max=limit-1, digital_min=-limit, digital_max=limit-1, transducer="", prefilter="")
                for label in labels
            ])
            writer.writeSamples([col.astype(np.int32) for col in uv.T], digital=True)
        reader = EdfSampleReader(open_edf_bdf_header(path))
    with RecordingAccessSession(RecordingSourceIdentity("id", "source", "1"), reader, reader.sfreq,
                                reader.sample_count, reader.names, (), lambda: None, serialize_reads=True) as session:
        # [0.085, 0.835) seconds in the original sampling clock.
        block = session.read_samples(17, 167, ["f4", "F3"])
        assert block.channel_names == ("F4", "F3")
        assert block.channel_units == ("V", "V")
        assert block.values_v.dtype == np.float64
        np.testing.assert_allclose(block.values_v, uv[17:167, ::-1] * 1e-6, rtol=0, atol=1e-18)


@pytest.mark.parametrize("index", [-1, 1, 3, 0.5, False])
def test_native_column_outside_permutation_is_rejected(tmp_path, index):
    from app.services.recordings.wpf_recording import WpfRecordingError, inspect_wpf_recording

    _write_native(tmp_path, np.zeros((10, 2)), invalid_index=index)
    with pytest.raises(WpfRecordingError):
        inspect_wpf_recording(tmp_path)


def test_access_session_never_publishes_short_reads_or_cancelled_blocks():
    session, reader = _session(np.ones((20, 2)))
    with session:
        reader.values = reader.values[:3]
        with pytest.raises(RecordingAccessError) as error:
            session.read_samples(0, 10)
        assert error.value.code == "SAMPLE_BLOCK_SHAPE_INVALID"

        def cancel():
            raise InterruptedError

        with pytest.raises(InterruptedError):
            session.read_samples(0, 2, check_cancelled=cancel)
    assert reader.closed


def test_missing_value_and_source_gap_parity_memory_and_wpf(tmp_path):
    import json
    import struct
    from app.services.recordings.recording_samples import ArraySampleReader, WpfSampleReader

    t = np.arange(200)
    uv = np.column_stack([t % 31, -(t % 47)]).astype(float)
    uv[25:28, 0] = np.nan

    # Memory missing_value parity on reversed columns [17, 167) at 200 Hz.
    mem_reader = ArraySampleReader(uv * 1e-6, 200, ["F3", "F4"])
    with RecordingAccessSession(RecordingSourceIdentity("m", "s", "1"), mem_reader, 200.0, 200,
                                ("F3", "F4"), (), lambda: None, serialize_reads=True) as session:
        block = session.read_samples(17, 167, ["F4", "F3"])
        assert block.channel_names == ("F4", "F3")
        assert np.isnan(block.values_v[8:11, 1]).all()
        assert np.isfinite(block.values_v[:, 0]).all()
        assert [(g.start_sample, g.end_sample, g.reason, g.channels) for g in block.unavailable_intervals] == [
            (25, 28, "missing_value", ("F3",)),
        ]

    # WPF missing_value + discontinuous counter source_gap parity.
    rows = [
        dict(StreamIndex=1, Label="F4", Kind="Reference", Unit="V"),
        dict(StreamIndex=0, Label="F3", Kind="Reference", Unit="V"),
        dict(StreamIndex=2, Label="Counter", Kind="SampleCounter", Unit="count"),
    ]
    info = dict(SessionId="gap-test", RecordingStartUtc="2026-01-01T00:00:00Z", SamplingRateHz=200, Channels=rows)
    (tmp_path / "manifest.json").write_text(json.dumps(info), "utf-8")
    (tmp_path / "recording-summary.json").write_text('{"status":"completed"}', "utf-8")
    with (tmp_path / "samples-000001.bin").open("wb") as out:
        part1 = np.column_stack([uv[:50] * 1e-6, np.arange(50)]).astype("<f8")
        out.write(struct.pack("<qiiq", 0, 50, 3, 0))
        part1.tofile(out)
        # Skip counters [50, 60) to create a 10-sample source_gap.
        part2 = np.column_stack([uv[60:] * 1e-6, np.arange(60, 200)]).astype("<f8")
        out.write(struct.pack("<qiiq", 60, 140, 3, 0))
        part2.tofile(out)

    wpf_reader = WpfSampleReader(tmp_path)
    with RecordingAccessSession(RecordingSourceIdentity("w", "s", "1"), wpf_reader, 200.0, 200,
                                wpf_reader.names, (), lambda: None, serialize_reads=True) as session:
        block = session.read_samples(17, 167, ["F4", "F3"])
        assert block.channel_names == ("F4", "F3")
        assert np.isnan(block.values_v[33:43]).all()
        reasons = [(g.start_sample, g.end_sample, g.reason, g.channels) for g in block.unavailable_intervals]
        assert (50, 60, "source_gap", ("F4", "F3")) in reasons
        assert (25, 28, "missing_value", ("F3",)) in reasons


def test_open_wpf_closes_reader_on_failure_and_source_mutation_invalidates(tmp_path, monkeypatch):
    from app.models.recording import RecordingSummary
    from app.services.recordings import recording_access as ra_mod
    from app.services.recordings.recording_samples import WpfRecordingFactsCache
    from app.services.recordings.wpf_recording import inspect_wpf_recording

    _write_native(tmp_path, np.ones((20, 2)))
    facts = inspect_wpf_recording(tmp_path)
    rec = RecordingSummary(
        id="wpf-1", original_name="n", stored_name=f"wpf-montage:{tmp_path}",
        extension=".wpf", created_at="2026-01-01T00:00:00Z", sfreq=200.0,
        duration_s=0.1, channels=("F3", "F4"), source_sha256=facts.source_sha256,
        file_size_bytes=0, raw_channel_labels=("F3", "F4"), canonical_channel_labels=("F3", "F4"),
        channel_types=("eeg", "eeg"), channel_units=("V", "V"), import_version="v1",
    )
    closed_flag = {"closed": False}

    class _BoomSnapshots:
        def resolve(self, *args, **kwargs):
            raise RuntimeError("snapshot boom")

    orig_cls = ra_mod.WpfSampleReader

    class _TrackedReader(orig_cls):
        def close(self):
            closed_flag["closed"] = True
            super().close()

    monkeypatch.setattr(ra_mod, "WpfSampleReader", _TrackedReader)
    cache = WpfRecordingFactsCache()
    cache.remember(facts)
    access = ra_mod.RecordingAccessService(tmp_path, cache, _BoomSnapshots())
    with pytest.raises(RuntimeError, match="snapshot boom"):
        access._open_wpf(rec, "missing-montage")
    assert closed_flag["closed"] is True

    # Source mutation check on open session.
    manifest = tmp_path / "manifest.json"
    sig_before = ra_mod._file_signature(manifest)
    manifest.write_text(manifest.read_text("utf-8") + " ", "utf-8")
    with pytest.raises(RecordingAccessError) as exc:
        ra_mod._ensure_file_signature(manifest, sig_before)
    assert exc.value.code == "RECORDING_SOURCE_CHANGED"
    manifest.unlink()
    with pytest.raises(RecordingAccessError) as exc_missing:
        ra_mod._ensure_file_signature(manifest, sig_before)
    assert exc_missing.value.code == "RECORDING_SOURCE_UNAVAILABLE"
