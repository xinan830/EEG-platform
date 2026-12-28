using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Settings.Services;

public sealed record BackendCacheClearResult(
    [property: JsonPropertyName("status"), JsonRequired] string Status,
    [property: JsonPropertyName("deleted_sessions"), JsonRequired] int DeletedSessions,
    [property: JsonPropertyName("deleted_windows"), JsonRequired] int DeletedWindows,
    [property: JsonPropertyName("deleted_attempts"), JsonRequired] int DeletedAttempts,
    [property: JsonPropertyName("deleted_subscriptions"), JsonRequired] int DeletedSubscriptions,
    [property: JsonPropertyName("deleted_files"), JsonRequired] int DeletedFiles,
    [property: JsonPropertyName("freed_bytes"), JsonRequired] long FreedBytes,
    [property: JsonPropertyName("invalidated_runs"), JsonRequired] int InvalidatedRuns)
{
    [JsonPropertyName("cleared_categories")]
    public IReadOnlyList<string> ClearedCategories { get; init; } = [];

    [JsonPropertyName("cleared_memory_entries")]
    public int ClearedMemoryEntries { get; init; }

    [JsonPropertyName("freed_memory_bytes")]
    public long FreedMemoryBytes { get; init; }

    [JsonPropertyName("deleted_mri_files")]
    public int DeletedMriFiles { get; init; }

    [JsonPropertyName("freed_mri_bytes")]
    public long FreedMriBytes { get; init; }

    [JsonPropertyName("deleted_log_files")]
    public int DeletedLogFiles { get; init; }

    [JsonPropertyName("freed_log_bytes")]
    public long FreedLogBytes { get; init; }

    [JsonPropertyName("deleted_temp_files")]
    public int DeletedTempFiles { get; init; }

    [JsonPropertyName("freed_temp_bytes")]
    public long FreedTempBytes { get; init; }
}

public sealed record BackendCacheCategorySummary(
    [property: JsonPropertyName("id"), JsonRequired] string Id,
    [property: JsonPropertyName("label"), JsonRequired] string Label,
    [property: JsonPropertyName("description"), JsonRequired] string Description,
    [property: JsonPropertyName("storage_kind"), JsonRequired] string StorageKind,
    [property: JsonPropertyName("item_count")] int ItemCount,
    [property: JsonPropertyName("file_count")] int FileCount,
    [property: JsonPropertyName("bytes")] long Bytes,
    [property: JsonPropertyName("default_selected")] bool DefaultSelected = true,
    [property: JsonPropertyName("rebuild_cost")] string RebuildCost = "low");

public sealed record BackendCacheSummary(
    [property: JsonPropertyName("categories"), JsonRequired] IReadOnlyList<BackendCacheCategorySummary> Categories,
    [property: JsonPropertyName("total_disk_bytes")] long TotalDiskBytes,
    [property: JsonPropertyName("total_memory_bytes")] long TotalMemoryBytes,
    [property: JsonPropertyName("total_files")] int TotalFiles,
    [property: JsonPropertyName("busy")] bool Busy,
    [property: JsonPropertyName("protected_items")] IReadOnlyList<string> ProtectedItems);

public sealed record CacheClearSelection(
    bool LocalReviewWaveform = true,
    bool LocalReviewDisplay = true,
    bool LocalTempFiles = true,
    bool LocalWebViewCache = false,
    bool DynamicWindows = true,
    bool MemoryCaches = true,
    bool TempExports = true,
    bool MriRegistration = false,
    bool LocalDesktopLogs = false,
    bool BackendLogs = false,
    bool RunReuse = true)
{
    public bool HasLocalSelection => LocalReviewWaveform || LocalReviewDisplay || LocalTempFiles || LocalWebViewCache || LocalDesktopLogs;
    public bool HasBackendSelection => DynamicWindows || MemoryCaches || TempExports || MriRegistration || BackendLogs || RunReuse;
    public bool HasAnySelection => HasLocalSelection || HasBackendSelection;

    public IReadOnlyList<string> ToBackendCategoryIds()
    {
        var ids = new List<string>(6);
        if (DynamicWindows) ids.Add("dynamic_windows");
        if (MemoryCaches) ids.Add("memory_caches");
        if (TempExports) ids.Add("temp_exports");
        if (MriRegistration) ids.Add("mri_registration");
        if (BackendLogs) ids.Add("backend_logs");
        if (RunReuse) ids.Add("run_reuse");
        return ids;
    }

    public static CacheClearSelection Default { get; } = new();
}

public sealed record CacheCategorySnapshot(
    string Id,
    string Group,
    string Label,
    string Description,
    string StorageKind,
    int ItemCount,
    int FileCount,
    long Bytes,
    bool DefaultSelected,
    string RebuildCost);

public sealed record CacheInventorySnapshot(
    IReadOnlyList<CacheCategorySnapshot> Categories,
    long TotalDiskBytes,
    long TotalMemoryBytes,
    int TotalDiskFiles,
    bool BackendBusy,
    IReadOnlyList<string> ProtectedItems,
    bool BackendUnavailable = false,
    string? BackendWarning = null);

public sealed record CacheClearResult(int DeletedWindows, int DeletedFiles, long FreedBytes, int InvalidatedRuns)
{
    public int ClearedMemoryEntries { get; init; }
    public long FreedMemoryBytes { get; init; }
    public int DeletedMriFiles { get; init; }
    public long FreedMriBytes { get; init; }
}

public interface ICacheMaintenanceClient
{
    Task<BackendCacheClearResult> ClearAsync(CancellationToken cancellationToken);

    Task<BackendCacheClearResult> ClearAsync(IReadOnlyList<string>? categories, CancellationToken cancellationToken) =>
        ClearAsync(cancellationToken);

    Task<BackendCacheSummary> GetSummaryAsync(CancellationToken cancellationToken) =>
        Task.FromResult(new BackendCacheSummary([], 0, 0, 0, false, []));
}
