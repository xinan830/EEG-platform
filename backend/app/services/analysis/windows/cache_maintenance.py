"""Reset rebuildable analysis caches while preserving scientific history."""

import logging
from collections.abc import Callable
from pathlib import Path

from app.models.cache_maintenance import CacheCategorySummary, CacheClearResponse, CacheSummaryResponse
from app.persistence.repositories.dynamic_cache import clear_idle_window_records, inspect_cache_counts
from app.services.analysis.windows.cache_disk_cleanup import (
    CacheDiskBusyError,
    CacheDiskUnsafeError,
    clear_inactive_logs,
    clear_temp_exports,
    inspect_inactive_logs,
    inspect_temp_exports,
)
from app.services.analysis.windows.dynamic_window_artifacts import DynamicWindowArtifactStore
from app.services.analysis.windows.on_demand_dynamic import DynamicWindowService


logger = logging.getLogger("brain_platform.cache_maintenance")
DEFAULT_CLEAR_CATEGORIES = ("dynamic_windows", "run_reuse", "memory_caches")
PROTECTED_ITEMS = (
    "原始 EEG 录音文件",
    "人工审核的 ICA 模型与决定",
    "历史分析结果与制品",
    "项目、受试者、事件与报告",
)


class CacheMaintenanceError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code, self.status_code = code, status_code


class CacheMaintenanceService:
    """Called only inside the exclusive HTTP maintenance gate in the local backend."""

    def __init__(
        self,
        windows: DynamicWindowService,
        reuse_artifacts: DynamicWindowArtifactStore,
        clear_preprocessing: Callable[[], None],
        *,
        inspect_memory_caches: Callable[[], tuple[int, int]] | None = None,
        mri_registration_store=None,
        logs_dir: Path | None = None,
        temp_exports_dir: Path | None = None,
        export_gate=None,
    ):
        self.windows = windows
        self.reuse_artifacts = reuse_artifacts
        self.clear_preprocessing = clear_preprocessing
        self._inspect_memory_caches = inspect_memory_caches
        self._mri_registration_store = mri_registration_store
        self._logs_dir = Path(logs_dir) if logs_dir is not None else None
        self._temp_exports_dir = Path(temp_exports_dir) if temp_exports_dir is not None else None
        self._export_gate = export_gate

    def inspect(self) -> CacheSummaryResponse:
        with self.windows._lock:
            runtime_busy = bool(self.windows._pending or self.windows._active_admissions)
            dyn_files, dyn_bytes = self._inspect_dynamic_files()
        counts = inspect_cache_counts(self.windows.repository)
        mem_entries, mem_bytes = self._inspect_memory_caches() if self._inspect_memory_caches else (0, 0)
        mri_files, mri_bytes = (
            self._mri_registration_store.inspect_cache()
            if self._mri_registration_store is not None
            else (0, 0)
        )
        log_files, log_bytes = inspect_inactive_logs(self._logs_dir)
        temp_files, temp_bytes = inspect_temp_exports(self._temp_exports_dir)
        categories = [
            CacheCategorySummary(
                id="dynamic_windows",
                label="动态分析窗口缓存",
                description="按需浏览生成的动态窗口结果文件、断点与索引记录。",
                storage_kind="disk",
                item_count=int(counts["windows"]),
                file_count=dyn_files,
                bytes=dyn_bytes,
                default_selected=True,
                rebuild_cost="medium",
            ),
            CacheCategorySummary(
                id="memory_caches",
                label="后端分析内存缓存",
                description="预处理、有界窗口、滤波检查点、录音元数据与研究响应内存缓存（不含人工 ICA）。",
                storage_kind="memory",
                item_count=mem_entries,
                file_count=0,
                bytes=mem_bytes,
                default_selected=True,
                rebuild_cost="low",
            ),
            CacheCategorySummary(
                id="temp_exports",
                label="临时导出残留文件",
                description="录音导出过程产生的临时目录与中断残留文件。",
                storage_kind="disk",
                item_count=temp_files,
                file_count=temp_files,
                bytes=temp_bytes,
                default_selected=True,
                rebuild_cost="low",
            ),
            CacheCategorySummary(
                id="mri_registration",
                label="个体 MRI 配准缓存",
                description="已缓存的个体 T1 影像显示配准变换文件，清理后需重新计算。",
                storage_kind="disk",
                item_count=mri_files,
                file_count=mri_files,
                bytes=mri_bytes,
                default_selected=False,
                rebuild_cost="high",
            ),
            CacheCategorySummary(
                id="backend_logs",
                label="后端历史运行日志",
                description="滚动归档的后端诊断日志（自动保留当前正在写入的日志）。",
                storage_kind="disk",
                item_count=log_files,
                file_count=log_files,
                bytes=log_bytes,
                default_selected=False,
                rebuild_cost="low",
            ),
            CacheCategorySummary(
                id="run_reuse",
                label="完整分析结果复用索引",
                description="仅重置后续相同参数的自动复用标记，不删除任何历史分析结果。",
                storage_kind="index",
                item_count=int(counts["reusable_runs"]),
                file_count=0,
                bytes=0,
                default_selected=True,
                rebuild_cost="low",
            ),
        ]
        return CacheSummaryResponse(
            categories=categories,
            total_disk_bytes=dyn_bytes + mri_bytes + temp_bytes + log_bytes,
            total_memory_bytes=mem_bytes,
            total_files=dyn_files + mri_files + temp_files + log_files,
            busy=runtime_busy or bool(counts["busy"]),
            protected_items=list(PROTECTED_ITEMS),
        )

    def clear(self, categories: list[str] | None = None) -> CacheClearResponse:
        selected = DEFAULT_CLEAR_CATEGORIES if categories is None else tuple(dict.fromkeys(categories))
        clear_dynamic = "dynamic_windows" in selected
        invalidate_runs = "run_reuse" in selected
        clear_memory = "memory_caches" in selected
        clear_mri = "mri_registration" in selected
        clear_logs = "backend_logs" in selected
        clear_temps = "temp_exports" in selected
        # Recovery and admission share this owner lock; finishing cancelled jobs
        # still count as pending even after their SQLite state becomes terminal.
        with self.windows._lock:
            if self.windows._pending or self.windows._active_admissions:
                raise CacheMaintenanceError("CACHE_BUSY", "算法任务尚未结束，请关闭回放并等待分析完成后重试。")
            files = self._cache_files() if clear_dynamic else []
            if clear_dynamic or invalidate_runs:
                counts = clear_idle_window_records(
                    self.windows.repository,
                    clear_dynamic_windows=clear_dynamic,
                    invalidate_run_reuse=invalidate_runs,
                )
                if counts is None:
                    raise CacheMaintenanceError("CACHE_BUSY", "后台分析仍在排队或计算，请等待完成后重试。")
            else:
                if inspect_cache_counts(self.windows.repository)["busy"]:
                    raise CacheMaintenanceError("CACHE_BUSY", "后台分析仍在排队或计算，请等待完成后重试。")
                counts = [0, 0, 0, 0, 0]

            mem_entries = mem_bytes = 0
            stores = (self.windows._artifact_store, self.reuse_artifacts)
            if clear_memory:
                if self._inspect_memory_caches is not None:
                    mem_entries, mem_bytes = self._inspect_memory_caches()
                for store in stores:
                    store.clear_cache()
                self.clear_preprocessing()

            deleted_files = freed_bytes = 0
            if clear_dynamic:
                if not clear_memory:
                    for store in stores:
                        store.clear_cache()
                try:
                    self.windows.artifacts_dir.mkdir(parents=True, exist_ok=True)
                    for path in files:
                        size = path.stat().st_size
                        path.unlink()
                        deleted_files += 1
                        freed_bytes += size
                except OSError as exc:
                    logger.exception("cache_clear_partial deleted_windows=%d invalidated_runs=%d deleted_files=%d freed_bytes=%d",
                                     counts[2], counts[4], deleted_files, freed_bytes)
                    raise CacheMaintenanceError("CACHE_FILES_REMAIN",
                        "分析结果复用与动态窗口索引已重置，但部分缓存文件未能删除。请关闭占用文件的程序后重试。", 500) from exc
                finally:
                    for store in stores:
                        store.refresh_directory_usage()

            deleted_mri = freed_mri = 0
            if clear_mri and self._mri_registration_store is not None:
                try:
                    deleted_mri, freed_mri = self._mri_registration_store.clear_cache()
                except ValueError as exc:
                    raise CacheMaintenanceError("CACHE_PATH_UNSAFE", str(exc)) from exc
                except OSError as exc:
                    logger.exception("mri_cache_clear_failed")
                    raise CacheMaintenanceError(
                        "CACHE_FILES_REMAIN",
                        "部分 MRI 配准缓存文件未能删除，请关闭占用文件的程序后重试。",
                        500,
                    ) from exc

            deleted_logs = freed_logs = 0
            if clear_logs:
                try:
                    deleted_logs, freed_logs = clear_inactive_logs(self._logs_dir)
                except CacheDiskUnsafeError as exc:
                    raise CacheMaintenanceError("CACHE_PATH_UNSAFE", str(exc)) from exc

            deleted_temps = freed_temps = 0
            if clear_temps:
                try:
                    deleted_temps, freed_temps = clear_temp_exports(self._temp_exports_dir, export_gate=self._export_gate)
                except CacheDiskBusyError as exc:
                    raise CacheMaintenanceError("CACHE_BUSY", str(exc)) from exc
                except CacheDiskUnsafeError as exc:
                    raise CacheMaintenanceError("CACHE_PATH_UNSAFE", str(exc)) from exc

            return CacheClearResponse(
                deleted_subscriptions=counts[0],
                deleted_attempts=counts[1],
                deleted_windows=counts[2],
                deleted_sessions=counts[3],
                deleted_files=deleted_files + deleted_mri + deleted_logs + deleted_temps,
                freed_bytes=freed_bytes + freed_mri + freed_logs + freed_temps,
                invalidated_runs=counts[4],
                cleared_categories=list(selected),
                cleared_memory_entries=mem_entries,
                freed_memory_bytes=mem_bytes,
                deleted_mri_files=deleted_mri,
                freed_mri_bytes=freed_mri,
                deleted_log_files=deleted_logs,
                freed_log_bytes=freed_logs,
                deleted_temp_files=deleted_temps,
                freed_temp_bytes=freed_temps,
            )

    def _inspect_dynamic_files(self) -> tuple[int, int]:
        try:
            files = self._cache_files()
        except CacheMaintenanceError:
            return (0, 0)
        count = 0
        total = 0
        for path in files:
            try:
                total += path.stat().st_size
                count += 1
            except OSError:
                continue
        return (count, total)

    def _cache_files(self) -> list[Path]:
        directory = self.windows.artifacts_dir.absolute()
        if directory.resolve() != directory or any(
            path.is_symlink() or path.is_junction() for path in (directory, *directory.parents)
        ):
            raise CacheMaintenanceError("CACHE_PATH_UNSAFE", "缓存目录包含链接，未执行清理。")
        files = list(directory.iterdir()) if directory.exists() else []
        if any(path.is_symlink() or path.is_junction() or not path.is_file() or
               path.suffix not in {".json", ".npz"} for path in files):
            raise CacheMaintenanceError("CACHE_PATH_UNSAFE", "缓存目录包含不属于动态结果的内容，未执行清理。")
        return files
