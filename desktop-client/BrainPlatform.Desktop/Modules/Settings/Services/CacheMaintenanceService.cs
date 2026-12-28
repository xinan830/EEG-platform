using System.IO;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Recordings.Access;
using BrainPlatform.Desktop.Modules.Review.Cache;

namespace BrainPlatform.Desktop.Modules.Settings.Services;

/// <summary>Coordinates the backend reset and local derived files under recording-access exclusion.</summary>
public sealed class CacheMaintenanceService(
    ICacheMaintenanceClient backend, ReviewCacheCleaner local, RecordingSessionManager recordings)
{
    private static readonly string[] DefaultProtectedItems =
    [
        "原始 EEG 录音文件",
        "人工审核的 ICA 模型与决定",
        "历史分析结果与制品",
        "项目、受试者、事件与报告",
    ];

    public async Task<CacheInventorySnapshot> InspectAsync(CancellationToken cancellationToken = default)
    {
        var localSummary = await local.InspectAsync().ConfigureAwait(false);
        BackendCacheSummary? backendSummary = null;
        string? backendWarning = null;
        try
        {
            backendSummary = await backend.GetSummaryAsync(cancellationToken).ConfigureAwait(false);
        }
        catch (Exception exception) when (exception is not OperationCanceledException)
        {
            DesktopLog.Error("cache_summary_failed", exception);
            backendWarning = $"暂时无法获取后端缓存统计：{exception.Message}";
        }

        var webView = localSummary.WebView ?? new LocalCacheBucketSummary("local_webview_cache", 0, 0);
        var logs = localSummary.Logs ?? new LocalCacheBucketSummary("local_desktop_logs", 0, 0);
        var temps = localSummary.TempFiles ?? new LocalCacheBucketSummary("local_temp_files", 0, 0);

        var categories = new List<CacheCategorySnapshot>(11)
        {
            new("local_review_waveform", "local", "本地回放波形缓存",
                "复阅时生成的本地波形分块文件，清理后重新打开自动生成。",
                "disk", localSummary.Waveform.FileCount, localSummary.Waveform.FileCount,
                localSummary.Waveform.Bytes, true, "low"),
            new("local_review_display", "local", "本地显示渲染缓存",
                "复阅视图的滤波与显示中间缓存，不影响原始信号。",
                "disk", localSummary.Display.FileCount, localSummary.Display.FileCount,
                localSummary.Display.Bytes, true, "low"),
            new("local_temp_files", "local", "配置写入残留临时文件",
                "桌面端设置保存中断后遗留的 *.tmp 临时文件。",
                "disk", temps.FileCount, temps.FileCount, temps.Bytes, true, "low"),
            new("local_webview_cache", "local", "WebView2 渲染缓存",
                "3D 脑图谱与 MRI 视口的浏览器静态/着色器缓存，运行中占用的文件将自动跳过。",
                "disk", webView.FileCount, webView.FileCount, webView.Bytes, false, "low"),
        };

        var backendById = backendSummary?.Categories.ToDictionary(c => c.Id, StringComparer.OrdinalIgnoreCase)
            ?? new Dictionary<string, BackendCacheCategorySummary>(StringComparer.OrdinalIgnoreCase);

        categories.Add(BuildBackendSnapshot(backendById, "dynamic_windows", "backend",
            "动态分析窗口缓存", "按需浏览生成的动态窗口结果文件、断点与索引记录。", "disk", true, "medium"));
        categories.Add(BuildBackendSnapshot(backendById, "memory_caches", "backend",
            "后端分析内存缓存", "预处理、有界窗口、滤波检查点、录音元数据与研究响应内存缓存（不含人工 ICA）。", "memory", true, "low"));
        categories.Add(BuildBackendSnapshot(backendById, "temp_exports", "backend",
            "临时导出残留文件", "录音导出过程产生的临时目录与中断残留文件。", "disk", true, "low"));
        categories.Add(BuildBackendSnapshot(backendById, "mri_registration", "backend",
            "个体 MRI 配准缓存", "已缓存的个体 T1 影像显示配准变换文件，清理后需重新计算。", "disk", false, "high"));
        categories.Add(new("local_desktop_logs", "logs", "桌面端历史运行日志",
            "历史滚动归档的桌面端诊断日志（自动保留当日活动日志）。",
            "disk", logs.FileCount, logs.FileCount, logs.Bytes, false, "low"));
        categories.Add(BuildBackendSnapshot(backendById, "backend_logs", "logs",
            "后端历史运行日志", "滚动归档的后端诊断日志（自动保留当前正在写入的日志）。", "disk", false, "low"));
        categories.Add(BuildBackendSnapshot(backendById, "run_reuse", "reuse",
            "完整分析结果复用索引", "仅重置后续相同参数的自动复用标记，不删除任何历史分析结果。", "index", true, "low"));

        var totalDiskBytes = localSummary.Waveform.Bytes + localSummary.Display.Bytes +
            webView.Bytes + logs.Bytes + temps.Bytes + (backendSummary?.TotalDiskBytes ?? 0);
        var totalDiskFiles = localSummary.Waveform.FileCount + localSummary.Display.FileCount +
            webView.FileCount + logs.FileCount + temps.FileCount + (backendSummary?.TotalFiles ?? 0);
        var totalMemoryBytes = backendSummary?.TotalMemoryBytes ?? 0;
        var protectedItems = backendSummary is { ProtectedItems.Count: > 0 }
            ? backendSummary.ProtectedItems
            : DefaultProtectedItems;

        return new CacheInventorySnapshot(
            categories, totalDiskBytes, totalMemoryBytes, totalDiskFiles,
            backendSummary?.Busy ?? false, protectedItems,
            BackendUnavailable: backendSummary is null,
            BackendWarning: backendWarning);
    }

    public Task<CacheClearResult> ClearAsync(CancellationToken cancellationToken = default) =>
        ClearAsync(CacheClearSelection.Default, useLegacyBackendPayload: true, cancellationToken);

    public Task<CacheClearResult> ClearAsync(CacheClearSelection selection, CancellationToken cancellationToken = default) =>
        ClearAsync(selection, useLegacyBackendPayload: false, cancellationToken);

    private Task<CacheClearResult> ClearAsync(
        CacheClearSelection selection, bool useLegacyBackendPayload, CancellationToken cancellationToken)
    {
        if (!selection.HasAnySelection)
            return Task.FromResult(new CacheClearResult(0, 0, 0, 0));

        return recordings.RunMaintenanceAsync(async () =>
        {
            BackendCacheClearResult? backendResult = null;
            if (useLegacyBackendPayload)
            {
                backendResult = await backend.ClearAsync(cancellationToken).ConfigureAwait(false);
            }
            else if (selection.HasBackendSelection)
            {
                backendResult = await backend.ClearAsync(selection.ToBackendCategoryIds(), cancellationToken).ConfigureAwait(false);
            }

            var localResult = new LocalCacheClearResult(0, 0);
            if (selection.HasLocalSelection)
            {
                try
                {
                    localResult = await local.ClearGranularAsync(
                        selection.LocalReviewWaveform,
                        selection.LocalReviewDisplay,
                        selection.LocalWebViewCache,
                        selection.LocalDesktopLogs,
                        selection.LocalTempFiles).ConfigureAwait(false);
                }
                catch (Exception exception) when (exception is IOException or UnauthorizedAccessException)
                {
                    throw new IOException("后端所选缓存已处理，本地回放缓存未清完；请关闭占用文件的程序后重试。", exception);
                }
            }

            var total = new CacheClearResult(
                backendResult?.DeletedWindows ?? 0,
                (backendResult?.DeletedFiles ?? 0) + localResult.DeletedFiles,
                (backendResult?.FreedBytes ?? 0) + localResult.FreedBytes,
                backendResult?.InvalidatedRuns ?? 0)
            {
                ClearedMemoryEntries = backendResult?.ClearedMemoryEntries ?? 0,
                FreedMemoryBytes = backendResult?.FreedMemoryBytes ?? 0,
                DeletedMriFiles = backendResult?.DeletedMriFiles ?? 0,
                FreedMriBytes = backendResult?.FreedMriBytes ?? 0,
            };
            DesktopLog.Info($"cache_cleared deleted_windows={total.DeletedWindows} deleted_files={total.DeletedFiles} freed_bytes={total.FreedBytes} invalidated_runs={total.InvalidatedRuns} mem_entries={total.ClearedMemoryEntries} mri_files={total.DeletedMriFiles}");
            return total;
        }, cancellationToken);
    }

    private static CacheCategorySnapshot BuildBackendSnapshot(
        Dictionary<string, BackendCacheCategorySummary> map,
        string id,
        string group,
        string fallbackLabel,
        string fallbackDescription,
        string fallbackStorageKind,
        bool fallbackDefaultSelected,
        string fallbackCost)
    {
        if (map.TryGetValue(id, out var item))
            return new CacheCategorySnapshot(
                item.Id, group, item.Label, item.Description, item.StorageKind,
                item.ItemCount, item.FileCount, item.Bytes, item.DefaultSelected, item.RebuildCost);
        return new CacheCategorySnapshot(
            id, group, fallbackLabel, fallbackDescription, fallbackStorageKind,
            0, 0, 0, fallbackDefaultSelected, fallbackCost);
    }
}
