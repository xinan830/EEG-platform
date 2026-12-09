"""Confined, atomic storage for immutable numerical run artifacts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json, os, tempfile, zipfile
from pathlib import Path
from uuid import uuid4

import numpy as np

from app.core.config import ARTIFACTS_DIR
from app.models.run import RunArtifact
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository
from app.scientific.primitives import default_scientific_workers
from app.services.analysis.runs.artifact_writers import (
    iter_window_chunks_from_index,
    load_filtered_npz,
    sha256_file,
    write_canonical_and_sidecar_payloads,
    write_canonical_atomic,
    write_derived_npz,
    write_smart_npz,
)


class ArtifactIntegrityError(RuntimeError):
    pass


class WindowIndexUnavailable(RuntimeError):
    pass


class ArtifactStore:
    MAX_WINDOW_CHUNK_BYTES = 64 * 1024 * 1024
    MAX_AXIS_BYTES = 16 * 1024 * 1024
    MAX_INDEX_BYTES = 4 * 1024 * 1024
    MAX_LEGACY_INDEX_BYTES = 256 * 1024 * 1024
    MAX_WINDOWS_PER_CHUNK = 512
    TARGET_WINDOW_CHUNK_BYTES = 32 * 1024 * 1024

    def __init__(self, repository: RunRepository, root: Path = ARTIFACTS_DIR):
        self.repository = repository
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def write_npz(
        self,
        run_id: str,
        kind: str,
        arrays: dict[str, np.ndarray],
        unit: str | None = None,
        window_ranges: list[dict[str, object]] | None = None,
    ) -> RunArtifact:
        if not arrays:
            raise ValueError("artifact requires at least one array")
        artifact_id = uuid4().hex
        run_dir = (self.root / run_id).resolve()
        self._require_confined(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        final_path = run_dir / f"{artifact_id}.npz"
        sidecar_dir = run_dir / f"{artifact_id}.windows"
        artifact_added = False
        try:
            if window_ranges:
                byte_size, digest, index_payload = write_canonical_and_sidecar_payloads(
                    self.root, final_path, sidecar_dir, arrays, len(window_ranges),
                    max_windows_per_chunk=self.MAX_WINDOWS_PER_CHUNK,
                    target_chunk_bytes=self.TARGET_WINDOW_CHUNK_BYTES,
                    max_window_chunk_bytes=self.MAX_WINDOW_CHUNK_BYTES,
                    too_large_exc=WindowIndexUnavailable,
                )
            else:
                byte_size, digest = write_canonical_atomic(final_path, arrays)
                index_payload = None
            relative = final_path.relative_to(self.root).as_posix()
            artifact = RunArtifact(
                artifact_id=artifact_id,
                run_id=run_id,
                kind=kind,
                relative_path=relative,
                media_type="application/x-npz",
                byte_size=byte_size,
                sha256=digest,
                unit=unit,
                shape={
                    name: [] if name == "window_evidence_json" else list(np.asarray(value).shape)
                    for name, value in arrays.items() if not name.startswith("__")
                },
                created_at=utc_now(),
            )
            self.repository.add_artifact(artifact)
            artifact_added = True
            if index_payload is not None:
                self._write_index_file(artifact, index_payload)
            return artifact
        except Exception:
            final_path.unlink(missing_ok=True)
            if sidecar_dir.is_dir():
                for child in sidecar_dir.iterdir():
                    child.unlink(missing_ok=True)
                sidecar_dir.rmdir()
            final_path.with_suffix(final_path.suffix + ".windows.json").unlink(missing_ok=True)
            if artifact_added:
                self.repository.remove_artifact(artifact_id, run_id)
            raise

    def read_npz(self, artifact: RunArtifact) -> dict[str, np.ndarray]:
        path = (self.root / artifact.relative_path).resolve()
        self._require_confined(path)
        if not path.is_file() or self._sha256_file(path) != artifact.sha256:
            raise ArtifactIntegrityError("artifact SHA-256 verification failed")
        with np.load(path, allow_pickle=False) as loaded:
            return {name: np.asarray(loaded[name]) for name in loaded.files}

    def verify(self, artifact: RunArtifact) -> None:
        """Verify the immutable artifact without loading numerical arrays."""
        path = (self.root / artifact.relative_path).resolve()
        self._require_confined(path)
        if not path.is_file() or self._sha256_file(path) != artifact.sha256:
            raise ArtifactIntegrityError("artifact SHA-256 verification failed")

    def read_window(self, artifact: RunArtifact, window_index: int) -> dict[str, np.ndarray]:
        """Read one derived window without loading the canonical NPZ matrix."""
        index = self._read_window_index(artifact)
        try:
            count = self._index_window_count(index)
            if type(window_index) is not int or not 0 <= window_index < count:
                raise IndexError("result window index is outside the artifact")
            if index["format"] == "result-window-index-v1":
                entry = index["windows"][window_index]
                if entry["window_index"] != window_index:
                    raise WindowIndexUnavailable("result window row identity does not match")
                return self._read_derived_npz(entry["path"], entry["sha256"], self.MAX_WINDOW_CHUNK_BYTES)
            chunk_size = int(index["chunk_size"])
            chunk = index["chunks"][window_index // chunk_size]
            chunk_start = int(chunk["start_window"])
            chunk_count = int(chunk["window_count"])
            if not chunk_start <= window_index < chunk_start + chunk_count:
                raise WindowIndexUnavailable("result window chunk identity does not match")
            arrays = self._read_derived_npz(chunk["path"], chunk["sha256"], self.MAX_WINDOW_CHUNK_BYTES)
            offset = window_index - chunk_start
            return {name: value[offset] for name, value in arrays.items()}
        except (KeyError, TypeError) as exc:
            raise WindowIndexUnavailable("window index is malformed") from exc

    def read_window_axes(self, artifact: RunArtifact, *, include_keys: set[str] | None = None) -> dict[str, np.ndarray]:
        """Verify the same sidecar identity even when axes are read independently."""
        index = self._read_window_index(artifact)
        try:
            return self._read_derived_npz(index["static_path"], index["static_sha256"], self.MAX_AXIS_BYTES, include_keys=include_keys)
        except WindowIndexUnavailable:
            axes = self._compact_legacy_axes_if_eligible(artifact, index)
            return axes if include_keys is None else {k: v for k, v in axes.items() if k in include_keys}
        except (KeyError, TypeError) as exc:
            raise WindowIndexUnavailable("window axis index is malformed") from exc

    def _compact_legacy_axes_if_eligible(self, artifact: RunArtifact, index: dict[str, object]) -> dict[str, np.ndarray]:
        """Auto-compact verified legacy uncompressed axes.npz sidecars exceeding MAX_AXIS_BYTES."""
        relative_path, expected_sha = index.get("static_path"), index.get("static_sha256")
        if not isinstance(relative_path, str) or not isinstance(expected_sha, str):
            raise WindowIndexUnavailable("window axis index is malformed")
        path = (self.root / relative_path).resolve()
        self._require_confined(path)
        if not path.is_file():
            raise WindowIndexUnavailable("derived result is missing or unreadable")
        if not (self.MAX_AXIS_BYTES < path.stat().st_size <= 256 * 1024 * 1024):
            raise WindowIndexUnavailable("derived result exceeds the resource limit")
        if self._sha256_file(path) != expected_sha:
            raise ArtifactIntegrityError("derived result integrity verification failed")
        with zipfile.ZipFile(path) as archive:
            if not any(i.filename == "window_evidence_json.npy" and i.compress_type == zipfile.ZIP_STORED for i in archive.infolist()):
                raise WindowIndexUnavailable("derived result exceeds the resource limit")
        arrays = load_filtered_npz(path)
        temp_axes = path.with_name(f"{path.name}.{uuid4().hex}.tmp.npz")
        try:
            with temp_axes.open("wb") as handle:
                self._write_smart_npz(handle, arrays)
                handle.flush()
            if temp_axes.stat().st_size > self.MAX_AXIS_BYTES:
                raise WindowIndexUnavailable("derived result exceeds the resource limit")
            index["static_sha256"] = self._sha256_file(temp_axes)
            os.replace(temp_axes, path)
        finally:
            temp_axes.unlink(missing_ok=True)
        index_path = self._window_index_path(artifact)
        temp_index = index_path.with_name(f"{index_path.name}.{uuid4().hex}.tmp")
        try:
            temp_index.write_text(json.dumps(index, ensure_ascii=True, sort_keys=True), encoding="utf-8")
            os.replace(temp_index, index_path)
        finally:
            temp_index.unlink(missing_ok=True)
        return arrays

    def iter_windows(self, artifact: RunArtifact, start: int, stop: int):
        """Read a bounded sequence using one verified sidecar index."""
        index = self._read_window_index(artifact)
        try:
            count = self._index_window_count(index)
            if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= count:
                raise WindowIndexUnavailable("result page bounds do not match the window index")
            if index["format"] == "result-window-index-v1":
                for position in range(start, stop):
                    entry = index["windows"][position]
                    if entry["window_index"] != position:
                        raise WindowIndexUnavailable("result window row identity does not match")
                    yield self._read_derived_npz(entry["path"], entry["sha256"], self.MAX_WINDOW_CHUNK_BYTES)
                return
            chunk_size = int(index["chunk_size"])
            chunks = index["chunks"]
            first_chunk, last_chunk = start // chunk_size, (stop - 1) // chunk_size
            for chunk_index in range(first_chunk, last_chunk + 1):
                chunk = chunks[chunk_index]
                chunk_start = int(chunk["start_window"])
                chunk_stop = chunk_start + int(chunk["window_count"])
                if chunk_stop > count or chunk_stop <= start or chunk_start >= stop:
                    raise WindowIndexUnavailable("result window chunk bounds are malformed")
                arrays = self._read_derived_npz(chunk["path"], chunk["sha256"], self.MAX_WINDOW_CHUNK_BYTES)
                for position in range(max(start, chunk_start), min(stop, chunk_stop)):
                    offset = position - chunk_start
                    yield {name: value[offset] for name, value in arrays.items()}
        except (KeyError, TypeError) as exc:
            raise WindowIndexUnavailable("window index is malformed") from exc

    def iter_window_chunks(
        self, artifact: RunArtifact, start: int, stop: int, *,
        include_keys: set[str] | None = None, exclude_keys: set[str] | None = None, chunk_exclude_fn: Any = None,
    ):
        """Yield sliced chunk arrays directly for v2 chunked sidecars (or 1-row chunks for v1)."""
        index = self._read_window_index(artifact)
        count = self._index_window_count(index)
        if type(start) is not int or type(stop) is not int or not 0 <= start < stop <= count:
            raise WindowIndexUnavailable("result page bounds do not match the window index")
        return iter_window_chunks_from_index(
            index, start, stop, self._read_derived_npz, lambda: self.iter_windows(artifact, start, stop),
            count, self.MAX_WINDOW_CHUNK_BYTES, include_keys=include_keys, exclude_keys=exclude_keys,
            chunk_exclude_fn=chunk_exclude_fn, index_unavailable_exc=WindowIndexUnavailable,
        )

    def _read_window_index(self, artifact: RunArtifact) -> dict[str, object]:
        index_path = self._window_index_path(artifact)
        try:
            size = index_path.stat().st_size
            if size > self.MAX_LEGACY_INDEX_BYTES:
                raise WindowIndexUnavailable("window index exceeds the resource limit")
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise WindowIndexUnavailable("window index is missing, unreadable or incomplete") from exc
        if not isinstance(index, dict):
            raise WindowIndexUnavailable("window index is malformed")
        index_format = index.get("format")
        if index_format == "result-window-index-v1":
            if not isinstance(index.get("windows"), list):
                raise WindowIndexUnavailable("window index is malformed")
        elif index_format == "result-window-index-v2-chunked":
            if size > self.MAX_INDEX_BYTES or not self._valid_chunk_index(index):
                raise WindowIndexUnavailable("window index exceeds the resource limit or is malformed")
        else:
            raise WindowIndexUnavailable("window index is stale or incompatible")
        if index.get("artifact_sha256") != artifact.sha256:
            raise WindowIndexUnavailable("window index is stale or incompatible")
        return index

    @staticmethod
    def _index_window_count(index: dict[str, object]) -> int:
        if index.get("format") == "result-window-index-v1":
            windows = index.get("windows")
            if not isinstance(windows, list):
                raise WindowIndexUnavailable("window index rows are malformed")
            return len(windows)
        count = index.get("window_count")
        if type(count) is not int or count < 0:
            raise WindowIndexUnavailable("window index window count is malformed")
        return count

    @staticmethod
    def _valid_chunk_index(index: dict[str, object]) -> bool:
        count, chunk_size, chunks = index.get("window_count"), index.get("chunk_size"), index.get("chunks")
        if (type(count) is not int or count <= 0 or type(chunk_size) is not int
                or not 1 <= chunk_size <= ArtifactStore.MAX_WINDOWS_PER_CHUNK
                or not isinstance(chunks, list) or not chunks):
            return False
        expected_start = 0
        for chunk in chunks:
            if not isinstance(chunk, dict):
                return False
            start, rows, path, digest = (chunk.get("start_window"), chunk.get("window_count"),
                                         chunk.get("path"), chunk.get("sha256"))
            if (type(start) is not int or type(rows) is not int or start != expected_start
                    or rows <= 0 or rows > chunk_size or not isinstance(path, str)
                    or not isinstance(digest, str) or len(digest) != 64):
                return False
            expected_start += rows
        return expected_start == count

    def _read_derived_npz(self, relative_path: str, sha256: str, max_bytes: int, *, include_keys: set[str] | None = None, exclude_keys: set[str] | None = None) -> dict[str, np.ndarray]:
        path = (self.root / relative_path).resolve()
        self._require_confined(path)
        try:
            if path.stat().st_size > max_bytes:
                raise WindowIndexUnavailable("derived result exceeds the resource limit")
            if self._sha256_file(path) != sha256:
                raise ArtifactIntegrityError("derived result integrity verification failed")
            return load_filtered_npz(path, include_keys=include_keys, exclude_keys=exclude_keys)
        except OSError as exc:
            raise WindowIndexUnavailable("derived result is missing or unreadable") from exc
        except (ValueError, EOFError, zipfile.BadZipFile) as exc:
            raise ArtifactIntegrityError("derived result is not a readable NPZ") from exc

    def prepare_window_index(
        self,
        artifact: RunArtifact,
        window_ranges: list[dict[str, object]],
    ) -> None:
        """Build a disposable index for a legacy artifact in a bounded job.

        The preparation may read the canonical artifact once. It is never called
        by the cursor request path, and the immutable artifact is not replaced.
        """
        arrays = self.read_npz(artifact)
        self._write_window_index(artifact, arrays, window_ranges)

    def _write_window_index(
        self,
        artifact: RunArtifact,
        arrays: dict[str, np.ndarray],
        window_ranges: list[dict[str, object]],
    ) -> None:
        window_count = len(window_ranges)
        matrix_names = [name for name, value in arrays.items()
                        if not name.startswith("axis_")
                        if np.asarray(value).ndim >= 1 and np.asarray(value).shape[0] == window_count]
        if not matrix_names:
            return
        static_names = [name for name in arrays if name not in matrix_names]
        artifact_dir = (self.root / artifact.relative_path).resolve().parent
        sidecar_dir = artifact_dir / f"{artifact.artifact_id}.windows"
        sidecar_dir.mkdir(parents=True, exist_ok=True)
        static_path = sidecar_dir / "axes.npz"
        static_sha = self._write_derived_npz(static_path, {name: np.asarray(arrays[name]) for name in static_names})
        matrix_values = {name: np.asarray(arrays[name]) for name in matrix_names}
        bytes_per_window = max(1, sum(value.nbytes // window_count for value in matrix_values.values()))
        chunk_size = min(self.MAX_WINDOWS_PER_CHUNK, max(1, self.TARGET_WINDOW_CHUNK_BYTES // bytes_per_window))
        chunk_specs = [
            (chunk_start, min(window_count, chunk_start + chunk_size), sidecar_dir / f"{chunk_start:08d}.npz")
            for chunk_start in range(0, window_count, chunk_size)
        ]

        def _write_one_chunk(spec: tuple[int, int, Path]) -> dict[str, object]:
            chunk_start, chunk_stop, chunk_path = spec
            chunk_sha = self._write_derived_npz(
                chunk_path,
                {name: value[chunk_start:chunk_stop] for name, value in matrix_values.items()},
            )
            if chunk_path.stat().st_size > self.MAX_WINDOW_CHUNK_BYTES:
                raise WindowIndexUnavailable("result window chunk exceeds the resource limit")
            return {
                "start_window": chunk_start,
                "window_count": chunk_stop - chunk_start,
                "path": chunk_path.relative_to(self.root).as_posix(),
                "sha256": chunk_sha,
            }

        if len(chunk_specs) >= 2:
            workers = min(default_scientific_workers(), len(chunk_specs))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="artifact-chunk") as pool:
                chunks = list(pool.map(_write_one_chunk, chunk_specs))
        else:
            chunks = [_write_one_chunk(spec) for spec in chunk_specs]
        index = {
            "format": "result-window-index-v2-chunked",
            "artifact_sha256": artifact.sha256,
            "static_path": static_path.relative_to(self.root).as_posix(),
            "static_sha256": static_sha,
            "matrix_names": matrix_names,
            "window_count": window_count,
            "chunk_size": chunk_size,
            "chunks": chunks,
        }
        self._write_index_file(artifact, index)

    def _write_index_file(self, artifact: RunArtifact, index: dict[str, object]) -> None:
        index_path = self._window_index_path(artifact)
        temp_path = index_path.with_name(f"{index_path.name}.{uuid4().hex}.tmp")
        try:
            temp_path.write_text(json.dumps(index, ensure_ascii=True, separators=(",", ":"), sort_keys=True), encoding="utf-8")
            if temp_path.stat().st_size > self.MAX_INDEX_BYTES:
                raise WindowIndexUnavailable("result window index exceeds the resource limit")
            os.replace(temp_path, index_path)
        finally:
            temp_path.unlink(missing_ok=True)

    @staticmethod
    def _write_smart_npz(stream: Any, arrays: dict[str, np.ndarray]) -> None:
        write_smart_npz(stream, arrays)

    @staticmethod
    def _write_derived_npz(path: Path, arrays: dict[str, np.ndarray]) -> str:
        return write_derived_npz(path, arrays)

    @staticmethod
    def _atomic_npz(path: Path, arrays: dict[str, np.ndarray], *, compress: bool = True, fsync: bool = True) -> None:
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
                temp_path = Path(handle.name)
                if compress:
                    np.savez_compressed(handle, **arrays)
                else:
                    np.savez(handle, **arrays)
                handle.flush()
                if fsync:
                    os.fsync(handle.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _window_index_path(self, artifact: RunArtifact) -> Path:
        path = (self.root / artifact.relative_path).resolve()
        self._require_confined(path)
        return path.with_suffix(path.suffix + ".windows.json")

    def discard_cancelled_write(self, artifact: RunArtifact) -> None:
        """Remove only a new, unpublished artifact from a cancelled execution."""
        run = self.repository.get(artifact.run_id)
        if run is None or run.status.value != "cancelled":
            raise ValueError("only cancelled execution writes can be discarded")
        path = (self.root / artifact.relative_path).resolve()
        self._require_confined(path)
        path.unlink(missing_ok=True)
        sidecar_dir = path.parent / f"{artifact.artifact_id}.windows"
        if sidecar_dir.is_dir():
            for child in sidecar_dir.iterdir():
                child.unlink(missing_ok=True)
            sidecar_dir.rmdir()
        self._window_index_path(artifact).unlink(missing_ok=True)
        self.repository.remove_artifact(artifact.artifact_id, artifact.run_id)

    def _require_confined(self, path: Path) -> None:
        if path != self.root and self.root not in path.parents:
            raise ValueError("artifact path escapes configured root")

    @staticmethod
    def _sha256_file(path: Path) -> str:
        return sha256_file(path)
