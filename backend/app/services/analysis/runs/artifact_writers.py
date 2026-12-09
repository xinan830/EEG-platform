"""Parallel smart-NPZ and chunked sidecar writers for ArtifactStore."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib, io, os, tempfile, zipfile
from pathlib import Path
from typing import Any

import numpy as np

from app.scientific.primitives import default_scientific_workers


def iter_window_chunks_from_index(
    index: dict[str, object],
    start: int,
    stop: int,
    read_derived: Any,
    iter_legacy: Any,
    window_count: int,
    max_window_chunk_bytes: int,
    *,
    include_keys: set[str] | None = None,
    exclude_keys: set[str] | None = None,
    chunk_exclude_fn: Any = None,
    index_unavailable_exc: type[Exception],
):
    """Yield sliced chunk arrays for v2 chunked sidecars or 1-row chunks for legacy v1."""
    if index["format"] == "result-window-index-v1":
        for pos, row in enumerate(iter_legacy(), start=start):
            ex = chunk_exclude_fn(pos, pos + 1) if chunk_exclude_fn is not None else exclude_keys
            yield pos, pos + 1, {
                k: v[None, ...] for k, v in row.items()
                if (include_keys is None or k in include_keys) and (ex is None or k not in ex)
            }
        return
    chunk_size = int(index["chunk_size"])  # type: ignore[arg-type]
    chunks = index["chunks"]
    for chunk_index in range(start // chunk_size, (stop - 1) // chunk_size + 1):
        chunk = chunks[chunk_index]  # type: ignore[index]
        c_start, c_stop = int(chunk["start_window"]), int(chunk["start_window"]) + int(chunk["window_count"])
        if c_stop > window_count or c_stop <= start or c_start >= stop:
            raise index_unavailable_exc("result window chunk bounds are malformed")
        s0, s1 = max(start, c_start), min(stop, c_stop)
        ex = chunk_exclude_fn(s0, s1) if chunk_exclude_fn is not None else exclude_keys
        arrays = read_derived(
            chunk["path"], chunk["sha256"], max_window_chunk_bytes,
            include_keys=include_keys, exclude_keys=ex,
        )
        yield s0, s1, {name: value[s0 - c_start:s1 - c_start] for name, value in arrays.items()}


def load_filtered_npz(
    path: Path,
    *,
    include_keys: set[str] | None = None,
    exclude_keys: set[str] | None = None,
) -> dict[str, np.ndarray]:
    """Load only requested NPZ members so skipped compressed entries are not inflated."""
    with np.load(path, allow_pickle=False) as loaded:
        return {
            name: np.asarray(loaded[name])
            for name in loaded.files
            if (include_keys is None or name in include_keys)
            and (exclude_keys is None or name not in exclude_keys)
        }


def write_smart_npz(stream: Any, arrays: dict[str, np.ndarray]) -> None:
    """Store numeric arrays uncompressed for speed and compress string/JSON blobs."""
    with zipfile.ZipFile(stream, mode="w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for name, value in arrays.items():
            arr = np.asarray(value)
            if arr.dtype.kind in ("U", "S", "O"):
                buf = io.BytesIO()
                np.save(buf, arr, allow_pickle=False)
                archive.writestr(f"{name}.npy", buf.getvalue(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=1)
            else:
                info = zipfile.ZipInfo(f"{name}.npy")
                info.compress_type = zipfile.ZIP_STORED
                with archive.open(info, "w", force_zip64=True) as member:
                    np.save(member, arr, allow_pickle=False)


def write_derived_npz(path: Path, arrays: dict[str, np.ndarray]) -> str:
    """Write a derived axes/chunk NPZ atomically and return its SHA-256 hex digest."""
    buffer = io.BytesIO()
    write_smart_npz(buffer, arrays)
    payload = buffer.getvalue()
    temp_path = path.with_name(f"{path.name}.{os.getpid()}.{id(payload):x}.tmp")
    try:
        temp_path.write_bytes(payload)
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_canonical_atomic(final_path: Path, arrays: dict[str, np.ndarray]) -> tuple[int, str]:
    """Write canonical smart-NPZ atomically and return (byte_size, sha256)."""
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=final_path.parent, suffix=".tmp", delete=False) as handle:
            temp_path = Path(handle.name)
            write_smart_npz(handle, {name: np.asarray(value) for name, value in arrays.items()})
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, final_path)
        return final_path.stat().st_size, sha256_file(final_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def plan_sidecar_layout(
    arrays: dict[str, np.ndarray],
    window_count: int,
    *,
    max_windows_per_chunk: int,
    target_chunk_bytes: int,
) -> tuple[list[str], list[str], int] | None:
    matrix_names = [
        name for name, value in arrays.items()
        if not name.startswith("axis_")
        if np.asarray(value).ndim >= 1 and np.asarray(value).shape[0] == window_count
    ]
    if not matrix_names:
        return None
    static_names = [name for name in arrays if name not in matrix_names]
    matrix_values = {name: np.asarray(arrays[name]) for name in matrix_names}
    bytes_per_window = max(1, sum(value.nbytes // window_count for value in matrix_values.values()))
    chunk_size = min(max_windows_per_chunk, max(1, target_chunk_bytes // bytes_per_window))
    return matrix_names, static_names, chunk_size


def write_canonical_and_sidecar_payloads(
    store_root: Path,
    final_path: Path,
    sidecar_dir: Path,
    arrays: dict[str, np.ndarray],
    window_count: int,
    *,
    max_windows_per_chunk: int,
    target_chunk_bytes: int,
    max_window_chunk_bytes: int,
    too_large_exc: type[Exception],
) -> tuple[int, str, dict[str, object] | None]:
    """Overlap canonical NPZ write with parallel sidecar axes and chunk writes."""
    layout = plan_sidecar_layout(
        arrays, window_count,
        max_windows_per_chunk=max_windows_per_chunk,
        target_chunk_bytes=target_chunk_bytes,
    )
    if layout is None:
        byte_size, digest = write_canonical_atomic(final_path, arrays)
        return byte_size, digest, None

    matrix_names, static_names, chunk_size = layout
    sidecar_dir.mkdir(parents=True, exist_ok=True)
    static_path = sidecar_dir / "axes.npz"
    static_arrays = {name: np.asarray(arrays[name]) for name in static_names}
    matrix_values = {name: np.asarray(arrays[name]) for name in matrix_names}
    chunk_specs = [
        (chunk_start, min(window_count, chunk_start + chunk_size), sidecar_dir / f"{chunk_start:08d}.npz")
        for chunk_start in range(0, window_count, chunk_size)
    ]

    def _write_one_chunk(spec: tuple[int, int, Path]) -> dict[str, object]:
        chunk_start, chunk_stop, chunk_path = spec
        chunk_sha = write_derived_npz(
            chunk_path,
            {name: value[chunk_start:chunk_stop] for name, value in matrix_values.items()},
        )
        if chunk_path.stat().st_size > max_window_chunk_bytes:
            raise too_large_exc("result window chunk exceeds the resource limit")
        return {
            "start_window": chunk_start,
            "window_count": chunk_stop - chunk_start,
            "path": chunk_path.relative_to(store_root).as_posix(),
            "sha256": chunk_sha,
        }

    workers = min(default_scientific_workers(), 2 + len(chunk_specs))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="artifact-write") as pool:
        canonical_future = pool.submit(write_canonical_atomic, final_path, arrays)
        static_future = pool.submit(write_derived_npz, static_path, static_arrays)
        chunk_futures = [pool.submit(_write_one_chunk, spec) for spec in chunk_specs]
        byte_size, digest = canonical_future.result()
        static_sha = static_future.result()
        chunks = [f.result() for f in chunk_futures]

    index_payload: dict[str, object] = {
        "format": "result-window-index-v2-chunked",
        "artifact_sha256": digest,
        "static_path": static_path.relative_to(store_root).as_posix(),
        "static_sha256": static_sha,
        "matrix_names": matrix_names,
        "window_count": window_count,
        "chunk_size": chunk_size,
        "chunks": chunks,
    }
    return byte_size, digest, index_payload
