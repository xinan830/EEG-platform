using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewFullRunLoadingTests
{
    [Fact]
    public async Task Pages_preserve_rbp_channels_quality_and_last_window_without_single_window_fallback()
    {
        var source = ReviewFullRunAnalysisTests.BuildRbpStructuredPreview();
        var client = new FakeClient
        {
            Page = (offset, _) => Task.FromResult(Slice(source, offset, 1)),
        };
        var result = await Adapter(client).LoadStructuredPreviewAsync(source.RunId, 100_000, CancellationToken.None);
        Assert.Equal(3, client.PageCalls);
        Assert.Equal(source.Windows.Count, result.Windows.Count);
        Assert.Equal(source.Axes["time_s"].ToString(), result.Axes["time_s"].ToString());
        var model = new RbpReviewAnalysisViewModel();
        model.ApplyFullRun(source.RunId, result, 12);
        Assert.True(model.IsFullRunLoaded);
        Assert.Equal(2, model.ChannelHistories.Count);
        Assert.All(model.ChannelHistories, history => Assert.Equal(3, history.Windows.Count));
        Assert.Contains("2–12 s", model.CurrentWindowRangeText);
    }

    [Fact]
    public async Task Stft_pages_keep_rejected_first_page_and_recover_shared_column_from_later_clean_page()
    {
        var source = ReviewFullRunAnalysisTests.BuildStftStructuredPreview();
        source = source with
        {
            Windows = source.Windows.Select((window, index) => index == 0
                ? JsonSerializer.SerializeToElement(new { start_s = 0d, end_s = 5d, state = "Rejected", quality = "gate_failed" })
                : window).ToArray(),
        };
        var client = new FakeClient { Page = (offset, _) => Task.FromResult(Slice(source, offset, 1)) };
        var result = await Adapter(client).LoadStructuredPreviewAsync(source.RunId, 100_000, CancellationToken.None);
        var model = new StftReviewAnalysisViewModel();
        model.ApplyFullRun(source.RunId, result, 7);
        Assert.True(model.IsFullRunLoaded);
        Assert.Equal(new[] { 2d, 3d, 4d, 5d }, model.Preview!.TimesSeconds);
        Assert.All(model.Preview.PowerDb[0], value => Assert.Null(value));
        Assert.Contains(model.Preview.PowerDb[1], value => value is not null);
        Assert.Contains("2–7 s", model.CurrentWindowRangeText);
    }

    [Theory]
    [InlineData("no_progress")]
    [InlineData("identity")]
    [InlineData("axis")]
    [InlineData("channel")]
    [InlineData("total")]
    public async Task Inconsistent_pages_are_rejected_instead_of_publishing_partial_history(string corruption)
    {
        var source = ReviewFullRunAnalysisTests.BuildStftStructuredPreview();
        var client = new FakeClient
        {
            Page = (offset, _) =>
            {
                var page = Slice(source, offset, 1);
                if (offset == 1) page = corruption switch
                {
                    "no_progress" => page with { NextWindow = offset },
                    "identity" => page with { Preview = page.Preview with { RunId = "other-run" } },
                    "axis" => page with { Preview = page.Preview with
                    {
                        Axes = page.Preview.Axes.ToDictionary(item => item.Key, item => item.Key == "frequency_hz"
                            ? JsonSerializer.SerializeToElement(new[] { 9d, 20d }) : item.Value),
                    } },
                    "channel" => page with { Preview = page.Preview with { ChannelOrder = ["other-channel"] } },
                    _ => page with { TotalWindows = 4 },
                };
                return Task.FromResult(page);
            },
        };
        await Assert.ThrowsAsync<InvalidOperationException>(() =>
            Adapter(client).LoadStructuredPreviewAsync(source.RunId, 100_000, CancellationToken.None));
        Assert.Equal(2, client.PageCalls);
    }

    [Fact]
    public async Task Integrity_error_propagates_without_requesting_a_single_window()
    {
        var error = new AlgorithmApiException(System.Net.HttpStatusCode.Conflict,
            "ARTIFACT_INTEGRITY_FAILED", "结果文件校验失败");
        var client = new FakeClient { Page = (_, _) => Task.FromException<StructuredPreviewPage>(error) };
        var actual = await Assert.ThrowsAsync<AlgorithmApiException>(() =>
            Adapter(client).LoadStructuredPreviewAsync("run", 100_000, CancellationToken.None));
        Assert.Same(error, actual);
        Assert.Equal(1, client.PageCalls);
    }

    [Fact]
    public async Task Thirty_minute_stft_assembles_more_than_one_million_cells_and_displays_final_time_column()
    {
        const int count = 1796;
        var template = ReviewFullRunAnalysisTests.BuildStftStructuredPreview();
        var frequencies = Enumerable.Range(0, 197).Select(index => 1d + index / 4d).ToArray();
        var axes = template.Axes.ToDictionary(item => item.Key, item => item.Value);
        axes["frequency_hz"] = JsonSerializer.SerializeToElement(frequencies);
        var client = new FakeClient
        {
            Page = (offset, _) =>
            {
                var size = Math.Min(128, count - offset);
                var values = Enumerable.Range(offset, size).Select(index =>
                    new[] { frequencies.Select(_ => (double)index).ToArray(), frequencies.Select(_ => index + 1d).ToArray() }).ToArray();
                var matrix = JsonSerializer.SerializeToElement(values);
                var preview = template with
                {
                    Axes = axes, ActualRange = new TimeRange(0, 1800), RequestedRange = new TimeRange(0, 1800),
                    Windows = Enumerable.Range(offset, size).Select(index => JsonSerializer.SerializeToElement(
                        new { start_s = (double)index, end_s = index + 5d, state = "Complete", quality = "clean" })).ToArray(),
                    Arrays = new Dictionary<string, JsonElement> { ["power_db"] = matrix, ["power_linear"] = matrix },
                };
                return Task.FromResult(new StructuredPreviewPage(preview, offset, count, offset + size < count ? offset + size : null));
            },
        };
        var result = await Adapter(client).LoadStructuredPreviewAsync(template.RunId, 100_000, CancellationToken.None);
        Assert.Equal(count, result.Windows.Count);
        Assert.Equal(15, client.PageCalls);
        var model = new StftReviewAnalysisViewModel();
        model.ApplyFullRun(result.RunId, result, 1800);
        Assert.True(model.IsFullRunLoaded);
        Assert.Equal(count + 1, model.Preview!.TimesSeconds.Length);
        Assert.Equal(1798d, model.Preview.TimesSeconds[^1]);
        Assert.Equal(1796d, model.Preview.PowerDb[^1][^1]);
        Assert.Contains("1795–1800 s", model.CurrentWindowRangeText);
    }

    [Fact]
    public async Task Cancelling_one_shared_run_consumer_leaves_other_consumer_running()
    {
        var client = new FakeClient();
        using var cancellation = new CancellationTokenSource();
        var cancelledProgress = new List<string>();
        var first = Adapter(client).EnsureRunAsync(Request, run =>
        {
            cancelledProgress.Add(run.Status);
            cancellation.Cancel();
        }, cancellation.Token);
        var second = Adapter(client).EnsureRunAsync(Request, null, CancellationToken.None);
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => first);
        Assert.Equal("completed", (await second).Status);
        Assert.Equal(new[] { "queued" }, cancelledProgress);
        Assert.Equal(0, client.CancelCalls);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task Cancellation_during_poll_or_initial_request_discards_late_progress(bool duringPoll)
    {
        using var cancellation = new CancellationTokenSource();
        var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var release = new TaskCompletionSource<AnalysisRunResponse>(TaskCreationOptions.RunContinuationsAsynchronously);
        Task<AnalysisRunResponse> Wait(CancellationToken _) { entered.SetResult(); return release.Task; }
        var client = new FakeClient();
        if (duringPoll) client.Poll = Wait; else client.Ensure = Wait;
        var progress = new List<string>();
        var task = Adapter(client).EnsureRunAsync(Request, run => progress.Add(run.Status), cancellation.Token);
        await entered.Task.WaitAsync(TimeSpan.FromSeconds(5));
        cancellation.Cancel();
        release.SetResult(Run("completed"));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => task);
        Assert.Equal(duringPoll ? new[] { "queued" } : [], progress);
        Assert.Equal(0, client.CancelCalls);
    }

    [Fact]
    public async Task Cancellation_after_page_request_discards_late_page_and_stops_pagination()
    {
        using var cancellation = new CancellationTokenSource();
        var source = ReviewFullRunAnalysisTests.BuildRbpStructuredPreview();
        var client = new FakeClient
        {
            Page = (offset, _) => { cancellation.Cancel(); return Task.FromResult(Slice(source, offset, 1)); },
        };
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            Adapter(client).LoadStructuredPreviewAsync(source.RunId, 100_000, cancellation.Token));
        Assert.Equal(1, client.PageCalls);
    }

    private static StructuredPreviewPage Slice(StructuredPreviewResponse source, int offset, int count)
    {
        var end = Math.Min(source.Windows.Count, offset + count);
        JsonElement Rows(JsonElement value) => JsonSerializer.SerializeToElement(value.EnumerateArray().Skip(offset).Take(count));
        return new StructuredPreviewPage(source with
        {
            Windows = source.Windows.Skip(offset).Take(count).ToArray(),
            Arrays = source.Arrays.ToDictionary(item => item.Key, item => Rows(item.Value)),
            Axes = source.Axes.ToDictionary(item => item.Key, item => item.Key == "time_s" ? Rows(item.Value) : item.Value),
        }, offset, source.Windows.Count, end < source.Windows.Count ? end : null);
    }

    private static ReviewFullRunAnalysisAdapter Adapter(FakeClient client) => new(client, "stft", "STFT");
    private static AnalysisRunRequest Request => new("rec-1", "official_algorithm", JsonSerializer.SerializeToElement(new { algorithm_id = "stft" }));
    private static AnalysisRunResponse Run(string status) => new("run", "rec-1", "official_algorithm", status, "v1",
        new TimeRange(0, 10), new TimeRange(0, 10), null, null, null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);

    private sealed class FakeClient : IAlgorithmClient
    {
        public Func<int, CancellationToken, Task<StructuredPreviewPage>>? Page { get; init; }
        public Func<CancellationToken, Task<AnalysisRunResponse>>? Ensure { get; set; }
        public Func<CancellationToken, Task<AnalysisRunResponse>>? Poll { get; set; }
        public int PageCalls { get; private set; }
        public int CancelCalls { get; private set; }
        public Task<StructuredPreviewPage> GetStructuredPreviewPageAsync(string runId, int startWindow, int maxCells, CancellationToken token)
        {
            PageCalls++;
            return Page!(startWindow, token);
        }
        public Task<AnalysisRunResponse> EnsureRunAsync(AnalysisRunRequest request, CancellationToken token) =>
            Ensure?.Invoke(token) ?? Task.FromResult(Run("queued"));
        public Task<AnalysisRunResponse> GetRunAsync(string runId, CancellationToken token) =>
            Poll?.Invoke(token) ?? Task.FromResult(Run("completed"));
        public Task<AnalysisRunResponse> CancelRunAsync(string runId, CancellationToken token)
        {
            CancelCalls++;
            return Task.FromResult(Run("cancelled"));
        }
        public Task<IReadOnlyList<AlgorithmCatalogItem>> ListAlgorithmsAsync(CancellationToken token) => throw new NotSupportedException();
        public Task<AnalysisRunResponse> CreateRunAsync(AnalysisRunRequest request, CancellationToken token) => throw new NotSupportedException();
        public Task<IReadOnlyList<RunArtifact>> ListArtifactsAsync(string runId, CancellationToken token) => throw new NotSupportedException();
        public Task<StructuredPreviewResponse> GetStructuredPreviewAsync(string runId, int maxCells, CancellationToken token) =>
            throw new InvalidOperationException("Full NPZ preview must not be requested.");
        public Task<WindowPreviewResponse> GetWindowPreviewAsync(string runId, long? cursorSample, double? cursorSeconds, CancellationToken token) =>
            throw new InvalidOperationException("Full history must not fall back to a single window.");
    }
}
