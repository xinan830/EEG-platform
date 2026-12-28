using System.IO;

namespace BrainPlatform.Desktop.Modules.Review.Cache;

public sealed record LocalCacheClearResult(int DeletedFiles, long FreedBytes);

public sealed record LocalCacheBucketSummary(string Id, int FileCount, long Bytes);

public sealed record LocalCacheSummary(
    LocalCacheBucketSummary Waveform,
    LocalCacheBucketSummary Display,
    LocalCacheBucketSummary? WebView = null,
    LocalCacheBucketSummary? Logs = null,
    LocalCacheBucketSummary? TempFiles = null);

/// <summary>Deletes only this user's rebuildable review files, with no open review owners.</summary>
public sealed class ReviewCacheCleaner(string? applicationDataRoot = null)
{
    private static readonly string[] WebViewCacheFolders =
    [
        "Cache",
        "Code Cache",
        "GPUCache",
        "DawnGraphiteCache",
        "DawnWebGPUCache",
        "GraphiteDawnCache",
        "GrShaderCache",
        "ShaderCache",
    ];

    private readonly string root = applicationDataRoot ?? Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BrainPlatform");

    public Task<LocalCacheSummary> InspectAsync() => Task.Run(() =>
    {
        var waveform = InspectRoot("local_review_waveform", Path.Combine(root, "review-cache"));
        var display = InspectRoot("local_review_display", Path.Combine(root, "review-display-cache"));
        var webView = InspectFiles("local_webview_cache", CollectWebViewCacheFiles());
        var logs = InspectFiles("local_desktop_logs", CollectInactiveLogFiles());
        var tempFiles = InspectFiles("local_temp_files", CollectTempFiles());
        return new LocalCacheSummary(waveform, display, webView, logs, tempFiles);
    });

    public Task<LocalCacheClearResult> ClearAsync() => ClearAsync(clearWaveform: true, clearDisplay: true);

    public Task<LocalCacheClearResult> ClearAsync(bool clearWaveform, bool clearDisplay) =>
        ClearGranularAsync(clearWaveform, clearDisplay, clearWebView: false, clearLogs: false, clearTempFiles: false);

    public Task<LocalCacheClearResult> ClearGranularAsync(
        bool clearWaveform, bool clearDisplay, bool clearWebView, bool clearLogs, bool clearTempFiles) => Task.Run(() =>
    {
        var count = 0;
        long bytes = 0;

        // Strictly preserve existing link/lock failure semantics for review waveform & display trees.
        var selectedStrict = new List<string>(2);
        if (clearWaveform) selectedStrict.Add(Path.Combine(root, "review-cache"));
        if (clearDisplay) selectedStrict.Add(Path.Combine(root, "review-display-cache"));
        if (selectedStrict.Count > 0)
        {
            var files = new List<FileInfo>();
            foreach (var directory in selectedStrict)
            {
                for (var parent = new DirectoryInfo(directory); parent is not null; parent = parent.Parent)
                    RejectLink(parent);
                if (Directory.Exists(directory)) CollectFiles(new DirectoryInfo(directory), files);
            }
            foreach (var file in files)
            {
                var size = file.Length;
                file.Delete();
                count++;
                bytes += size;
            }
            foreach (var directory in selectedStrict)
                if (Directory.Exists(directory)) Directory.Delete(directory, recursive: true);
        }

        // Best-effort safe cleanup for optional cache files that may be held by an open view or logger.
        if (clearWebView) DeleteBestEffort(CollectWebViewCacheFiles(), ref count, ref bytes);
        if (clearLogs) DeleteBestEffort(CollectInactiveLogFiles(), ref count, ref bytes);
        if (clearTempFiles) DeleteBestEffort(CollectTempFiles(), ref count, ref bytes);

        return new LocalCacheClearResult(count, bytes);
    });

    private List<FileInfo> CollectWebViewCacheFiles()
    {
        var files = new List<FileInfo>();
        var webViewRoot = Path.Combine(root, "WebView2", "EBWebView");
        if (!Directory.Exists(webViewRoot)) return files;
        try
        {
            foreach (var parent in new[] { webViewRoot, Path.Combine(webViewRoot, "Default") })
            {
                if (!Directory.Exists(parent)) continue;
                for (var dir = new DirectoryInfo(parent); dir is not null; dir = dir.Parent)
                    RejectLink(dir);
                foreach (var folderName in WebViewCacheFolders)
                {
                    var target = Path.Combine(parent, folderName);
                    if (Directory.Exists(target)) CollectFiles(new DirectoryInfo(target), files);
                }
            }
        }
        catch (IOException) { return []; }
        return files;
    }

    private List<FileInfo> CollectInactiveLogFiles()
    {
        var files = new List<FileInfo>();
        var logDir = Path.Combine(root, "logs");
        if (!Directory.Exists(logDir)) return files;
        var activeName = $"desktop-{DateTimeOffset.Now:yyyyMMdd}.log";
        try
        {
            for (var dir = new DirectoryInfo(logDir); dir is not null; dir = dir.Parent)
                RejectLink(dir);
            foreach (var entry in new DirectoryInfo(logDir).EnumerateFileSystemInfos())
            {
                RejectLink(entry);
                if (entry is not FileInfo file) continue;
                if (!file.Name.StartsWith("desktop-", StringComparison.OrdinalIgnoreCase)) continue;
                if (!file.Name.Contains(".log", StringComparison.OrdinalIgnoreCase)) continue;
                if (string.Equals(file.Name, activeName, StringComparison.OrdinalIgnoreCase)) continue;
                files.Add(file);
            }
        }
        catch (IOException) { return []; }
        return files;
    }

    private List<FileInfo> CollectTempFiles()
    {
        var files = new List<FileInfo>();
        if (!Directory.Exists(root)) return files;
        try
        {
            for (var dir = new DirectoryInfo(root); dir is not null; dir = dir.Parent)
                RejectLink(dir);
            foreach (var entry in new DirectoryInfo(root).EnumerateFileSystemInfos())
            {
                RejectLink(entry);
                if (entry is FileInfo file && file.Name.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase))
                    files.Add(file);
            }
        }
        catch (IOException) { return []; }
        return files;
    }

    private static LocalCacheBucketSummary InspectFiles(string id, List<FileInfo> files)
    {
        long bytes = 0;
        var count = 0;
        foreach (var file in files)
        {
            try
            {
                bytes += file.Length;
                count++;
            }
            catch (IOException) { }
        }
        return new LocalCacheBucketSummary(id, count, bytes);
    }

    private static void DeleteBestEffort(List<FileInfo> files, ref int count, ref long bytes)
    {
        foreach (var file in files)
        {
            try
            {
                var size = file.Length;
                file.Delete();
                count++;
                bytes += size;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // Skip files currently locked by an active WebView2 or logging handle.
            }
        }
    }

    private static LocalCacheBucketSummary InspectRoot(string id, string directory)
    {
        var files = new List<FileInfo>();
        try
        {
            for (var parent = new DirectoryInfo(directory); parent is not null; parent = parent.Parent)
                RejectLink(parent);
            if (Directory.Exists(directory)) CollectFiles(new DirectoryInfo(directory), files);
        }
        catch (IOException)
        {
            return new LocalCacheBucketSummary(id, 0, 0);
        }
        long bytes = 0;
        foreach (var file in files) bytes += file.Length;
        return new LocalCacheBucketSummary(id, files.Count, bytes);
    }

    private static void CollectFiles(DirectoryInfo directory, List<FileInfo> files)
    {
        RejectLink(directory);
        foreach (var entry in directory.EnumerateFileSystemInfos())
        {
            RejectLink(entry);
            if (entry is DirectoryInfo child) CollectFiles(child, files);
            else if (entry is FileInfo file) files.Add(file);
        }
    }

    private static void RejectLink(FileSystemInfo entry)
    {
        if (entry.LinkTarget is not null || (entry.Exists && (entry.Attributes & FileAttributes.ReparsePoint) != 0))
            throw new IOException("回放缓存目录包含链接，未执行本地清理。");
    }
}
