using System.Net;
using System.Net.Http;
using System.Text;
using BrainPlatform.Desktop.Modules.Settings.Api;
using BrainPlatform.Desktop.Modules.Settings.Services;
using BrainPlatform.Desktop.Modules.Settings.ViewModels;

namespace BrainPlatform.Desktop.Tests.Settings;

public sealed class CacheMaintenanceTests
{
    [Fact]
    public async Task ClearsOnlyFixedReviewRootsAndReportsActualBytes()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(Path.Combine(root, "review-cache", "nested"));
            Directory.CreateDirectory(Path.Combine(root, "review-display-cache"));
            Directory.CreateDirectory(Path.Combine(root, "recordings"));
            await File.WriteAllBytesAsync(Path.Combine(root, "review-cache", "nested", "chunk.bin"), new byte[23]);
            await File.WriteAllBytesAsync(Path.Combine(root, "review-display-cache", "chunk.bin"), new byte[17]);
            var raw = Path.Combine(root, "recordings", "samples.bin");
            await File.WriteAllTextAsync(raw, "original recording");
            var cleaner = new ReviewCacheCleaner(root);
            var cleared = await cleaner.ClearAsync();
            Assert.Equal(new LocalCacheClearResult(2, 40), cleared);
            Assert.Equal("original recording", await File.ReadAllTextAsync(raw));
            Assert.False(Directory.Exists(Path.Combine(root, "review-cache")));
            Assert.Equal(new LocalCacheClearResult(0, 0), await cleaner.ClearAsync());
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task LockedLocalFileDoesNotReportSuccessfulClear()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "review-cache"));
        try
        {
            var path = Path.Combine(root, "review-cache", "chunk.bin");
            await File.WriteAllBytesAsync(path, new byte[10]);
            using var locked = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None);
            await Assert.ThrowsAsync<IOException>(() => new ReviewCacheCleaner(root).ClearAsync());
            Assert.True(File.Exists(path));
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task BusyBackendLeavesLocalFilesUntouched()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "review-cache"));
        try
        {
            var path = Path.Combine(root, "review-cache", "chunk.bin");
            await File.WriteAllTextAsync(path, "cached");
            await using var sessions = new BrainPlatform.Desktop.Modules.Recordings.Access.RecordingSessionManager();
            var service = new CacheMaintenanceService(new BusyClient(), new ReviewCacheCleaner(root), sessions);
            await Assert.ThrowsAsync<InvalidOperationException>(() => service.ClearAsync());
            Assert.Equal("cached", await File.ReadAllTextAsync(path));
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task LinkedDirectoryRefusesBothLocalTreesBeforeDeletingFiles()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "review-cache"));
        Directory.CreateDirectory(Path.Combine(root, "recordings"));
        var linked = Path.Combine(root, "review-display-cache");
        try
        {
            var cached = Path.Combine(root, "review-cache", "chunk.bin");
            var raw = Path.Combine(root, "recordings", "samples.bin");
            await File.WriteAllTextAsync(cached, "cached");
            await File.WriteAllTextAsync(raw, "original recording");
            // A junction exercises the reparse-point guard without symbolic-link privileges.
            var start = new System.Diagnostics.ProcessStartInfo("cmd.exe")
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            foreach (var argument in new[] { "/c", "mklink", "/J", linked, Path.Combine(root, "recordings") })
                start.ArgumentList.Add(argument);
            using var junction = System.Diagnostics.Process.Start(start)!;
            await junction.WaitForExitAsync();
            Assert.True(junction.ExitCode == 0, await junction.StandardError.ReadToEndAsync());
            Assert.True((File.GetAttributes(linked) & FileAttributes.ReparsePoint) != 0);
            await Assert.ThrowsAsync<IOException>(() => new ReviewCacheCleaner(root).ClearAsync());
            Assert.Equal("cached", await File.ReadAllTextAsync(cached));
            Assert.Equal("original recording", await File.ReadAllTextAsync(raw));
        }
        finally
        {
            if (Directory.Exists(linked)) Directory.Delete(linked);
            Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public async Task ViewModelPreventsDuplicateRequestsAndRestoresStateOnFailure()
    {
        var pending = new TaskCompletionSource<CacheClearResult>();
        var calls = 0;
        var viewModel = new CacheMaintenanceViewModel(() => { calls++; return pending.Task; });
        var first = viewModel.ClearAsync();
        Assert.True(viewModel.IsClearing);
        Assert.Equal("正在清理…", viewModel.ButtonText);
        await viewModel.ClearAsync();
        Assert.Equal(1, calls);
        pending.SetException(new InvalidOperationException("后台任务正在运行"));
        await first;
        Assert.False(viewModel.IsClearing);
        Assert.Contains("后台任务正在运行", viewModel.StatusText);
        Assert.DoesNotContain("已清除", viewModel.StatusText);
    }

    [Fact]
    public async Task ViewModelDisplaysWindowCountAndFreedBytes()
    {
        var viewModel = new CacheMaintenanceViewModel(() => Task.FromResult(new CacheClearResult(339, 678, 1024 * 1024, 12)));
        await viewModel.ClearAsync();
        Assert.Contains("339", viewModel.StatusText);
        Assert.Contains("678", viewModel.StatusText);
        Assert.Contains("1.00 MB", viewModel.StatusText);
        Assert.Contains("已重置 12 个完整分析结果的复用", viewModel.StatusText);
        Assert.Contains("历史结果保留", viewModel.StatusText);
        Assert.False(viewModel.IsClearing);
    }

    [Fact]
    public async Task HttpClientUsesConnectedBackendAndTypedCleanupContract()
    {
        using var http = new HttpClient(new Handler(async request =>
        {
            Assert.Equal(HttpMethod.Post, request.Method);
            Assert.Equal("http://localhost:9876/api/maintenance/cache/clear", request.RequestUri!.AbsoluteUri);
            Assert.Equal("{}", await request.Content!.ReadAsStringAsync());
            Assert.True(request.Headers.Contains("X-Request-ID"));
            return Json(HttpStatusCode.OK, """
                {"status":"cleared","deleted_sessions":1,"deleted_windows":2,"deleted_attempts":2,
                 "deleted_subscriptions":3,"deleted_files":4,"freed_bytes":512,"invalidated_runs":5}
                """);
        })) { BaseAddress = new Uri("http://localhost:9876/") };
        var result = await new HttpCacheMaintenanceClient(http).ClearAsync(CancellationToken.None);
        Assert.Equal(2, result.DeletedWindows);
        Assert.Equal(512, result.FreedBytes);
        Assert.Equal(5, result.InvalidatedRuns);
    }

    [Fact]
    public async Task ServiceCombinesBackendAndLocalCountsIncludingInvalidatedRuns()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "review-cache"));
        try
        {
            await File.WriteAllBytesAsync(Path.Combine(root, "review-cache", "chunk.bin"), new byte[23]);
            using var http = new HttpClient(new Handler(_ => Task.FromResult(Json(HttpStatusCode.OK,
                """{"status":"cleared","deleted_sessions":1,"deleted_windows":2,"deleted_attempts":2,"deleted_subscriptions":3,"deleted_files":4,"freed_bytes":512,"invalidated_runs":5}"""))))
                { BaseAddress = new Uri("http://localhost/") };
            await using var sessions = new BrainPlatform.Desktop.Modules.Recordings.Access.RecordingSessionManager();
            var service = new CacheMaintenanceService(new HttpCacheMaintenanceClient(http), new ReviewCacheCleaner(root), sessions);
            Assert.Equal(new CacheClearResult(2, 5, 535, 5), await service.ClearAsync());
            Assert.False(Directory.Exists(Path.Combine(root, "review-cache")));
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task HttpClientRejectsNegativeInvalidationCount()
    {
        using var http = new HttpClient(new Handler(_ => Task.FromResult(Json(HttpStatusCode.OK,
            """{"status":"cleared","deleted_sessions":0,"deleted_windows":0,"deleted_attempts":0,"deleted_subscriptions":0,"deleted_files":0,"freed_bytes":0,"invalidated_runs":-1}"""))))
            { BaseAddress = new Uri("http://localhost/") };
        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            new HttpCacheMaintenanceClient(http).ClearAsync(CancellationToken.None));
    }

    [Fact]
    public async Task HttpClientShowsStructuredBusyMessage()
    {
        using var http = new HttpClient(new Handler(_ => Task.FromResult(Json(HttpStatusCode.Conflict,
            """{"code":"CACHE_BUSY","message":"请等待分析结束","request_id":"server-id"}"""))))
            { BaseAddress = new Uri("http://localhost/") };
        var error = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            new HttpCacheMaintenanceClient(http).ClearAsync(CancellationToken.None));
        Assert.Contains("请等待分析结束", error.Message);
    }

    [Fact]
    public async Task HttpClientRejectsIncompleteSuccessBeforeLocalDeletion()
    {
        using var http = new HttpClient(new Handler(_ => Task.FromResult(Json(HttpStatusCode.OK,
            """{"status":"cleared"}""")))) { BaseAddress = new Uri("http://localhost/") };
        await Assert.ThrowsAsync<System.Text.Json.JsonException>(() =>
            new HttpCacheMaintenanceClient(http).ClearAsync(CancellationToken.None));
    }

    [Fact]
    public async Task InspectAndSelectiveLocalClearOnlyTouchSelectedBucket()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(Path.Combine(root, "review-cache"));
            Directory.CreateDirectory(Path.Combine(root, "review-display-cache"));
            await File.WriteAllBytesAsync(Path.Combine(root, "review-cache", "wave.bin"), new byte[100]);
            await File.WriteAllBytesAsync(Path.Combine(root, "review-display-cache", "disp.bin"), new byte[50]);
            var cleaner = new ReviewCacheCleaner(root);
            var summary = await cleaner.InspectAsync();
            Assert.Equal(1, summary.Waveform.FileCount);
            Assert.Equal(100, summary.Waveform.Bytes);
            Assert.Equal(1, summary.Display.FileCount);
            Assert.Equal(50, summary.Display.Bytes);

            var cleared = await cleaner.ClearAsync(clearWaveform: true, clearDisplay: false);
            Assert.Equal(new LocalCacheClearResult(1, 100), cleared);
            Assert.False(Directory.Exists(Path.Combine(root, "review-cache")));
            Assert.True(File.Exists(Path.Combine(root, "review-display-cache", "disp.bin")));
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task HttpClientInspectsSummaryAndSendsSelectiveCategories()
    {
        using var http = new HttpClient(new Handler(async request =>
        {
            if (request.Method == HttpMethod.Get)
            {
                Assert.Equal("http://localhost:9876/api/maintenance/cache/summary", request.RequestUri!.AbsoluteUri);
                return Json(HttpStatusCode.OK, """
                    {"categories":[
                        {"id":"dynamic_windows","label":"动态窗口","description":"desc","storage_kind":"disk","item_count":2,"file_count":4,"bytes":2048,"default_selected":true,"rebuild_cost":"medium"},
                        {"id":"mri_registration","label":"MRI配准","description":"desc","storage_kind":"disk","item_count":1,"file_count":1,"bytes":1024,"default_selected":false,"rebuild_cost":"high"}
                    ],"total_disk_bytes":3072,"total_memory_bytes":512,"total_files":5,"busy":false,"protected_items":["原始录音"]}
                    """);
            }
            Assert.Equal(HttpMethod.Post, request.Method);
            Assert.Contains("\"memory_caches\"", await request.Content!.ReadAsStringAsync());
            return Json(HttpStatusCode.OK, """
                {"status":"cleared","deleted_sessions":0,"deleted_windows":0,"deleted_attempts":0,
                 "deleted_subscriptions":0,"deleted_files":0,"freed_bytes":0,"invalidated_runs":0,
                 "cleared_categories":["memory_caches"],"cleared_memory_entries":3,"freed_memory_bytes":512}
                """);
        })) { BaseAddress = new Uri("http://localhost:9876/") };
        var client = new HttpCacheMaintenanceClient(http);
        var summary = await client.GetSummaryAsync(CancellationToken.None);
        Assert.Equal(2, summary.Categories.Count);
        Assert.Equal(3072, summary.TotalDiskBytes);
        Assert.Equal(512, summary.TotalMemoryBytes);
        var cleared = await client.ClearAsync(["memory_caches"], CancellationToken.None);
        Assert.Equal(3, cleared.ClearedMemoryEntries);
        Assert.Equal(512, cleared.FreedMemoryBytes);
    }

    [Fact]
    public async Task ServiceLocalOnlySelectionSkipsBackendAndPresetTogglesWork()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "review-cache"));
        try
        {
            await File.WriteAllBytesAsync(Path.Combine(root, "review-cache", "wave.bin"), new byte[64]);
            await using var sessions = new BrainPlatform.Desktop.Modules.Recordings.Access.RecordingSessionManager();
            var stub = new StubClient();
            var service = new CacheMaintenanceService(stub, new ReviewCacheCleaner(root), sessions);
            var vm = new CacheMaintenanceViewModel(service);
            await vm.RefreshAsync();
            Assert.Equal("0 B", vm.TotalMemorySizeText);
            Assert.Equal("64 B", vm.TotalDiskSizeText);
            vm.SelectAll();
            Assert.True(vm.AllCategories.All(c => c.IsSelected));
            vm.SelectRecommended();
            Assert.False(vm.AllCategories.Single(c => c.Id == "mri_registration").IsSelected);
            vm.ClearSelection();
            Assert.False(vm.HasSelection);
            vm.AllCategories.Single(c => c.Id == "local_review_waveform").IsSelected = true;
            await vm.ClearSelectedAsync();
            Assert.Equal(0, stub.ClearCalls);
            Assert.False(Directory.Exists(Path.Combine(root, "review-cache")));
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    [Fact]
    public async Task InspectAndClearGranularCoversLogsWebViewAndTempFiles()
    {
        var root = Path.Combine(Path.GetTempPath(), "brain-cache-clean-tests", Guid.NewGuid().ToString("N"));
        try
        {
            var logsDir = Path.Combine(root, "logs");
            var wvCache = Path.Combine(root, "WebView2", "EBWebView", "Default", "Cache");
            var wvGpu = Path.Combine(root, "WebView2", "EBWebView", "Default", "GPUCache");
            var demoDir = Path.Combine(root, "built-in-demo");
            Directory.CreateDirectory(logsDir);
            Directory.CreateDirectory(wvCache);
            Directory.CreateDirectory(wvGpu);
            Directory.CreateDirectory(demoDir);

            var activeLog = Path.Combine(logsDir, $"desktop-{DateTimeOffset.Now:yyyyMMdd}.log");
            var oldLog = Path.Combine(logsDir, "desktop-20200101.log.1");
            var tmpFile = Path.Combine(root, ".acquisition-settings.json.abc.tmp");
            var demoFile = Path.Combine(demoDir, "demo.bin");
            await File.WriteAllBytesAsync(activeLog, new byte[10]);
            await File.WriteAllBytesAsync(oldLog, new byte[30]);
            await File.WriteAllBytesAsync(tmpFile, new byte[20]);
            await File.WriteAllBytesAsync(Path.Combine(wvCache, "entry.bin"), new byte[40]);
            await File.WriteAllBytesAsync(Path.Combine(wvGpu, "shader.bin"), new byte[50]);
            await File.WriteAllBytesAsync(demoFile, new byte[60]);

            var cleaner = new ReviewCacheCleaner(root);
            var summary = await cleaner.InspectAsync();
            Assert.Equal(1, summary.Logs!.FileCount);
            Assert.Equal(30, summary.Logs.Bytes);
            Assert.Equal(1, summary.TempFiles!.FileCount);
            Assert.Equal(20, summary.TempFiles.Bytes);
            Assert.Equal(2, summary.WebView!.FileCount);
            Assert.Equal(90, summary.WebView.Bytes);

            var cleared = await cleaner.ClearGranularAsync(
                clearWaveform: false, clearDisplay: false, clearWebView: true, clearLogs: true, clearTempFiles: true);
            Assert.Equal(new LocalCacheClearResult(4, 140), cleared);
            Assert.True(File.Exists(activeLog));
            Assert.False(File.Exists(oldLog));
            Assert.False(File.Exists(tmpFile));
            Assert.True(File.Exists(demoFile));

            // ViewModel exposes all 11 categories across 4 groups with conservative defaults.
            await using var sessions = new BrainPlatform.Desktop.Modules.Recordings.Access.RecordingSessionManager();
            var vm = new CacheMaintenanceViewModel(new CacheMaintenanceService(new StubClient(), cleaner, sessions));
            Assert.Equal(11, vm.AllCategories.Count);
            Assert.Equal(4, vm.LocalCategories.Count);
            Assert.Equal(4, vm.BackendCategories.Count);
            Assert.Equal(2, vm.LogCategories.Count);
            Assert.Single(vm.ReuseCategories);
            vm.SelectRecommended();
            Assert.False(vm.AllCategories.Single(c => c.Id == "mri_registration").IsSelected);
            Assert.False(vm.AllCategories.Single(c => c.Id == "local_webview_cache").IsSelected);
            Assert.False(vm.AllCategories.Single(c => c.Id == "local_desktop_logs").IsSelected);
            Assert.False(vm.AllCategories.Single(c => c.Id == "backend_logs").IsSelected);
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    private sealed class StubClient : ICacheMaintenanceClient
    {
        public int ClearCalls { get; private set; }
        public Task<BackendCacheClearResult> ClearAsync(CancellationToken token)
        {
            ClearCalls++;
            return Task.FromResult(new BackendCacheClearResult("cleared", 0, 0, 0, 0, 0, 0, 0));
        }
    }

    private static HttpResponseMessage Json(HttpStatusCode status, string content) => new(status)
        { Content = new StringContent(content, Encoding.UTF8, "application/json") };
    private sealed class Handler(Func<HttpRequestMessage, Task<HttpResponseMessage>> send) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token) => send(request);
    }
    private sealed class BusyClient : ICacheMaintenanceClient
    {
        public Task<BackendCacheClearResult> ClearAsync(CancellationToken token) =>
            throw new InvalidOperationException("CACHE_BUSY");
    }
}
