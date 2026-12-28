"""Current Settings cache-maintenance HTTP contract; no caller-supplied paths."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


CacheCategoryId = Literal[
    "dynamic_windows",
    "run_reuse",
    "memory_caches",
    "mri_registration",
    "backend_logs",
    "temp_exports",
]


class CacheClearRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categories: list[CacheCategoryId] | None = Field(default=None, min_length=1)


class CacheClearResponse(BaseModel):
    status: Literal["cleared"] = "cleared"
    deleted_sessions: int = Field(default=0, ge=0)
    deleted_windows: int = Field(default=0, ge=0)
    deleted_attempts: int = Field(default=0, ge=0)
    deleted_subscriptions: int = Field(default=0, ge=0)
    deleted_files: int = Field(default=0, ge=0)
    freed_bytes: int = Field(default=0, ge=0)
    invalidated_runs: int = Field(default=0, ge=0)
    cleared_categories: list[str] = Field(default_factory=list)
    cleared_memory_entries: int = Field(default=0, ge=0)
    freed_memory_bytes: int = Field(default=0, ge=0)
    deleted_mri_files: int = Field(default=0, ge=0)
    freed_mri_bytes: int = Field(default=0, ge=0)
    deleted_log_files: int = Field(default=0, ge=0)
    freed_log_bytes: int = Field(default=0, ge=0)
    deleted_temp_files: int = Field(default=0, ge=0)
    freed_temp_bytes: int = Field(default=0, ge=0)


class CacheCategorySummary(BaseModel):
    id: CacheCategoryId
    label: str
    description: str
    storage_kind: Literal["disk", "memory", "index"]
    item_count: int = Field(default=0, ge=0)
    file_count: int = Field(default=0, ge=0)
    bytes: int = Field(default=0, ge=0)
    default_selected: bool = True
    rebuild_cost: Literal["low", "medium", "high"] = "low"


class CacheSummaryResponse(BaseModel):
    categories: list[CacheCategorySummary]
    total_disk_bytes: int = Field(default=0, ge=0)
    total_memory_bytes: int = Field(default=0, ge=0)
    total_files: int = Field(default=0, ge=0)
    busy: bool = False
    protected_items: list[str] = Field(default_factory=list)
