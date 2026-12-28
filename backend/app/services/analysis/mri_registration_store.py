"""File-backed cache store for validated MRI display registration transforms."""

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from app.models.mri_registration import MappingResult

logger = logging.getLogger("brain_platform.mri_registration.store")


class MriRegistrationStore:
    """Persist only verified registration transforms using same-disk atomic replace."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = Path(cache_dir)

    def read(self, key: str, *, expected_digest: str, expected_version: str) -> MappingResult | None:
        path = self._cache_dir / f"{key}.json"
        try:
            cached = MappingResult.model_validate_json(path.read_bytes())
            if cached.digest == expected_digest and cached.version == expected_version:
                return cached
        except (OSError, ValidationError):
            return None
        return None

    def write(self, key: str, result: MappingResult, *, publish=lambda action: action()) -> bool:
        path = self._cache_dir / f"{key}.json"
        temp = path.with_suffix("." + uuid4().hex)
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            temp.write_text(result.model_dump_json(), encoding="utf-8")
            publish(lambda: temp.replace(path))
            return True
        except OSError as exc:
            logger.warning(
                "mri_registration_cache_write_failed key_prefix=%s reason=%s",
                key[:12],
                type(exc).__name__,
            )
            return False
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    def _validate_cache_dir(self) -> list[Path]:
        directory = self._cache_dir.absolute()
        if directory.resolve() != directory or any(
            path.is_symlink() or path.is_junction() for path in (directory, *directory.parents)
        ):
            raise ValueError("MRI 配准缓存目录包含链接，未执行操作。")
        if not directory.exists():
            return []
        files: list[Path] = []
        for entry in directory.iterdir():
            if entry.is_symlink() or entry.is_junction():
                raise ValueError("MRI 配准缓存目录包含链接，未执行操作。")
            if entry.is_file() and entry.suffix == ".json":
                files.append(entry)
        return files

    def inspect_cache(self) -> tuple[int, int]:
        """Return (file_count, total_bytes) for cached MRI registration transforms."""
        try:
            files = self._validate_cache_dir()
        except (OSError, ValueError):
            return (0, 0)
        total_bytes = 0
        count = 0
        for path in files:
            try:
                total_bytes += path.stat().st_size
                count += 1
            except OSError:
                continue
        return (count, total_bytes)

    def clear_cache(self) -> tuple[int, int]:
        """Delete only validated *.json transform files and return (deleted_files, freed_bytes)."""
        files = self._validate_cache_dir()
        deleted = 0
        freed = 0
        for path in files:
            size = path.stat().st_size
            path.unlink()
            deleted += 1
            freed += size
        return (deleted, freed)
