from pathlib import Path
import json

import numpy as np

from app.models.run import AnalysisRun, RunStatus
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository
from app.services.analysis.runs.artifacts import ArtifactStore, WindowIndexUnavailable


def _run() -> AnalysisRun:
    now = utc_now()
    return AnalysisRun(
        run_id="windowed-run", recording_id="recording-1", analysis_type="official_algorithm",
        status=RunStatus.QUEUED, scientific_version="test-v1", implementation_version="test",
        config={}, config_sha256="config", cache_key="cache", requested_range={"start_s": 0, "end_s": 8},
        channel_mapping={"channels": ["Fz"]}, reference={}, filters={}, window={}, quality_rules={},
        environment={}, created_at=now, updated_at=now,
    )


def test_windowed_artifact_reads_only_derived_chunk_and_rejects_missing_index(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    store = ArtifactStore(repository, tmp_path / "artifacts")
    artifact = store.write_npz(
        "windowed-run", "official_algorithm",
        {
            "axis_frequency_hz": np.array([1.0, 2.0]),
            "psd": np.array([[1.0, 2.0], [3.0, 4.0]]),
        },
        "V^2/Hz",
        window_ranges=[
            {"start_sample": 0, "end_sample": 4000},
            {"start_sample": 2000, "end_sample": 6000},
        ],
    )

    np.testing.assert_array_equal(store.read_window(artifact, 1)["psd"], [3.0, 4.0])
    np.testing.assert_array_equal(store.read_window_axes(artifact)["axis_frequency_hz"], [1.0, 2.0])
    assert "psd" not in store.read_window_axes(artifact)

    plain = store.write_npz("windowed-run", "official_algorithm", {"psd": np.array([1.0, 2.0])})
    try:
        store.read_window(plain, 0)
    except WindowIndexUnavailable:
        pass
    else:
        raise AssertionError("legacy artifact must not claim bounded window support")

    store.prepare_window_index(plain, [
        {"start_sample": 0, "end_sample": 1},
        {"start_sample": 1, "end_sample": 2},
    ])
    np.testing.assert_array_equal(store.read_window(plain, 1)["psd"], [2.0])


def test_cancelled_windowed_artifact_removes_derived_files(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    repository.update_status("windowed-run", RunStatus.RUNNING)
    store = ArtifactStore(repository, tmp_path / "artifacts")
    artifact = store.write_npz(
        "windowed-run", "official_algorithm", {"psd": np.array([[1.0], [2.0]])},
        window_ranges=[{"start_sample": 0, "end_sample": 1}, {"start_sample": 1, "end_sample": 2}],
    )
    repository.request_cancel("windowed-run")
    repository.update_status("windowed-run", RunStatus.CANCELLED)
    store.discard_cancelled_write(artifact)
    assert not list((tmp_path / "artifacts").rglob("*.npz"))


def test_window_reader_rejects_out_of_range_and_corrupt_chunk(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    store = ArtifactStore(repository, tmp_path / "artifacts")
    artifact = store.write_npz(
        "windowed-run", "official_algorithm", {"psd": np.array([[1.0], [2.0]])},
        window_ranges=[{"start_sample": 0, "end_sample": 1}, {"start_sample": 1, "end_sample": 2}],
    )
    try:
        store.read_window(artifact, 2)
    except IndexError:
        pass
    else:
        raise AssertionError("out-of-range window must fail")

    index = store._read_window_index(artifact)
    chunk_name = index["chunks"][0]["path"] if index["format"].endswith("chunked") else index["windows"][1]["path"]
    chunk = store.root / chunk_name
    chunk.write_bytes(b"corrupt")
    from app.services.analysis.runs.artifacts import ArtifactIntegrityError
    try:
        store.read_window(artifact, 1)
    except ArtifactIntegrityError:
        pass
    else:
        raise AssertionError("corrupt window chunk must fail integrity validation")


def test_window_reader_enforces_chunk_resource_budget(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    store = ArtifactStore(repository, tmp_path / "artifacts")
    artifact = store.write_npz(
        "windowed-run", "official_algorithm", {"psd": np.array([[1.0], [2.0]])},
        window_ranges=[{"start_sample": 0, "end_sample": 1}, {"start_sample": 1, "end_sample": 2}],
    )
    store.MAX_WINDOW_CHUNK_BYTES = 1
    from app.services.analysis.runs.artifacts import WindowIndexUnavailable
    try:
        store.read_window(artifact, 0)
    except WindowIndexUnavailable:
        pass
    else:
        raise AssertionError("window resource budget must be enforced")


def test_window_evidence_is_stored_once_as_utf8_and_remains_readable(tmp_path: Path):
    import zipfile

    from app.services.analysis.window_evidence import decode_window_evidence

    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    store = ArtifactStore(repository, tmp_path / "artifacts")
    evidence = [{"window": index, "note": "脑电质量"} for index in range(3)]
    arrays = {
        "axis_time_s": np.arange(3, dtype=float),
        "rbp": np.arange(3, dtype=float)[:, None],
        "window_evidence_json": np.asarray([
            json.dumps(item, ensure_ascii=False).encode("utf-8") for item in evidence
        ]),
    }
    artifact = store.write_npz("windowed-run", "official_algorithm", arrays, window_ranges=[
        {"start_sample": index, "end_sample": index + 1} for index in range(3)
    ])

    assert "window_evidence_json" in store.read_npz(artifact)
    rows = list(store.iter_windows(artifact, 0, 3))
    assert [decode_window_evidence(row["window_evidence_json"])[0] for row in rows] == evidence
    index = store._read_window_index(artifact)
    with zipfile.ZipFile(store.root / index["chunks"][0]["path"]) as archive:
        info = next(item for item in archive.infolist() if item.filename == "window_evidence_json.npy")
        assert info.compress_type == zipfile.ZIP_DEFLATED


def test_large_window_index_uses_chunked_storage_and_reads_across_chunk_boundary(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    store = ArtifactStore(repository, tmp_path / "artifacts")
    count = 25_100
    windows = [{"start_sample": i * 200, "end_sample": (i + 5) * 200} for i in range(count)]
    values = np.arange(count, dtype=np.float64)
    artifact = store.write_npz(
        "windowed-run", "official_algorithm",
        {"psd": values[:, None], "axis_time_s": values}, window_ranges=windows,
    )
    index_path = store._window_index_path(artifact)
    index = store._read_window_index(artifact)
    assert index["format"] == "result-window-index-v2-chunked"
    assert index_path.stat().st_size < store.MAX_INDEX_BYTES
    assert len(index["chunks"]) <= 50

    rows = list(store.iter_windows(artifact, 508, 518))
    np.testing.assert_array_equal([row["psd"][0] for row in rows], values[508:518])
    np.testing.assert_array_equal(store.read_window(artifact, 512)["psd"], [512.0])
    np.testing.assert_array_equal(store.read_window_axes(artifact)["axis_time_s"], values)


def test_legacy_index_larger_than_former_limit_remains_readable(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    repository.create(_run())
    store = ArtifactStore(repository, tmp_path / "artifacts")
    artifact = store.write_npz("windowed-run", "official_algorithm", {"psd": np.array([1.0])})
    index_path = store._window_index_path(artifact)
    payload = {"format": "result-window-index-v1", "artifact_sha256": artifact.sha256,
               "windows": [{"window_index": 0, "path": "unused.npz", "sha256": "0" * 64}],
               "padding": " " * (store.MAX_INDEX_BYTES + 1)}
    index_path.write_text(json.dumps(payload), encoding="utf-8")

    assert index_path.stat().st_size > store.MAX_INDEX_BYTES
    assert store._index_window_count(store._read_window_index(artifact)) == 1
