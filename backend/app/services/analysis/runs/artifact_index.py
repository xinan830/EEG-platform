"""Parse and validate persisted window indexes before opening derived arrays."""

import json
from pathlib import Path


class WindowIndexUnavailable(RuntimeError):
    pass


def read_window_index(index_path: Path, expected_sha: str, *, legacy_limit: int, index_limit: int, chunk_limit: int) -> dict:
    try:
        size = index_path.stat().st_size
        if size > legacy_limit:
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
        if size > index_limit or not _valid_chunk_index(index, chunk_limit):
            raise WindowIndexUnavailable("window index exceeds the resource limit or is malformed")
    else:
        raise WindowIndexUnavailable("window index is stale or incompatible")
    if index.get("artifact_sha256") != expected_sha:
        raise WindowIndexUnavailable("window index is stale or incompatible")
    return index

def index_window_count(index: dict[str, object]) -> int:
    if index.get("format") == "result-window-index-v1":
        windows = index.get("windows")
        if not isinstance(windows, list):
            raise WindowIndexUnavailable("window index rows are malformed")
        return len(windows)
    count = index.get("window_count")
    if type(count) is not int or count < 0:
        raise WindowIndexUnavailable("window index window count is malformed")
    return count

def _valid_chunk_index(index: dict[str, object], chunk_limit: int) -> bool:
    count, chunk_size, chunks = index.get("window_count"), index.get("chunk_size"), index.get("chunks")
    if (type(count) is not int or count <= 0 or type(chunk_size) is not int
            or not 1 <= chunk_size <= chunk_limit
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
