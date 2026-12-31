using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Psd;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Stft;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewFullRunAnalysisTests
{
    [Fact]
    public async Task Full_run_adapter_polls_until_completed_and_reports_progress()
    {
        var client = new FullRunFakeClient { PollsBeforeComplete = 2 };
        var adapter = new ReviewFullRunAnalysisAdapter(client, "stft", "STFT");
        var statuses = new List<string>();

        var run = await adapter.EnsureRunAsync(
            new AnalysisRunRequest("rec-1", "official_algorithm", JsonSerializer.SerializeToElement(new { algorithm_id = "stft" })),
            progress => statuses.Add($"{progress.Status}:{progress.ProgressCompleted}/{progress.ProgressTotal}"),
            CancellationToken.None);

        Assert.Equal("completed", run.Status);
        Assert.Equal(["queued:0/10", "running:5/10", "completed:10/10"], statuses);
        Assert.True(adapter.SupportsFullRunReview);
    }

    [Fact]
    public void Stft_full_run_merges_windows_onto_continuous_time_axis_and_tracks_cursor()
    {
        var structured = BuildStftStructuredPreview();
        var model = new StftReviewAnalysisViewModel();

        model.ApplyFullRun("run-stft-1", structured, cursorSeconds: 6.0);

        Assert.True(model.HasResult);
        Assert.True(model.IsFullRunLoaded);
        Assert.False(model.RetainHistory);
        Assert.Equal([2d, 3d, 4d, 5d], model.Preview!.TimesSeconds);
        Assert.Equal([10d, 20d], model.Preview.FrequenciesHz);
        Assert.Equal(5d, model.Preview.PowerDb[0][0]);
        Assert.Equal(8d, model.Preview.PowerDb[3][1]);
        Assert.Contains("全段 0–7 s", model.CurrentWindowRangeText);
        Assert.Contains("当前窗 1–6 s", model.CurrentWindowRangeText);

        model.UpdateCursor(7.0);
        Assert.Contains("当前窗 2–7 s", model.CurrentWindowRangeText);
    }

    [Fact]
    public void Rbp_full_run_populates_all_channels_and_updates_cursor_without_rebuilding_histories()
    {
        var structured = BuildRbpStructuredPreview();
        var model = new RbpReviewAnalysisViewModel();

        model.ApplyFullRun("run-rbp-1", structured, cursorSeconds: 10.0);

        Assert.True(model.HasResult);
        Assert.True(model.IsFullRunLoaded);
        Assert.Equal(0d, model.FullRunVisibleStartSeconds);
        Assert.Equal(2, model.ChannelHistories.Count);
        Assert.All(model.ChannelHistories, history => Assert.Equal([10d, 11d, 12d], history.Windows.Select(w => w.EndSeconds)));
        Assert.Contains("全段 0–12 s", model.CurrentWindowRangeText);
        Assert.Contains("当前窗 0–10 s", model.CurrentWindowRangeText);

        var historiesRef = model.ChannelHistories;
        model.UpdateCursor(12.0);
        Assert.Same(historiesRef, model.ChannelHistories);
        Assert.Contains("当前窗 2–12 s", model.CurrentWindowRangeText);
    }

    [Fact]
    public void Psd_full_run_defaults_to_window_all_band_topomap_and_switches_between_summary_and_window()
    {
        var model = new PsdReviewAnalysisViewModel();
        Assert.Equal("脑电地形图", model.SelectedView);
        Assert.True(model.IsTopomapSelected);
        Assert.Equal(PsdReviewAnalysisViewModel.ScopeWindow, model.SelectedScope);
        Assert.True(model.IsWindowScopeSelected);
        Assert.Equal(string.Empty, model.SelectedTopomapBandId);
        Assert.True(model.IsAllTopomapBandsSelected);

        var summary = new PsdRunSummaryResponse(
            "run-psd-1", "rec-1", "available", "clean", "mean_over_valid_dynamic_windows",
            TotalWindows: 10, ValidWindows: 9,
            ValidWindowsByChannel: new Dictionary<string, int> { ["F3"] = 9, ["O1"] = 9 },
            ChannelOrder: ["F3", "O1"],
            RequestedRange: new TimeRange(0, 19),
            ActualRange: new TimeRange(0, 19),
            Axes: new Dictionary<string, JsonElement> { ["frequency_hz"] = JsonSerializer.SerializeToElement(new[] { 1d, 10d, 20d }) },
            AxisUnits: new Dictionary<string, string> { ["frequency_hz"] = "Hz" },
            Arrays: new Dictionary<string, JsonElement>
            {
                ["psd"] = JsonSerializer.SerializeToElement(new[] { new[] { 1e-12, 4e-12, 2e-12 }, new[] { 2e-12, 8e-12, 3e-12 } }),
                ["band_share"] = JsonSerializer.SerializeToElement(new[] { new[] { 0.1, 0.2, 0.4, 0.2, 0.1 }, new[] { 0.1, 0.1, 0.5, 0.2, 0.1 } }),
            },
            ArrayUnits: new Dictionary<string, string> { ["psd"] = "V^2/Hz", ["band_share"] = "ratio" },
            Evidence: null, ScientificVersion: "official-psd-v1", ImplementationVersion: "build-1");

        model.SelectedView = "频谱";
        model.SelectedScope = PsdReviewAnalysisViewModel.ScopeSummary;
        model.ApplyFullRunSummary(summary);

        Assert.True(model.IsFullRunSummaryLoaded);
        Assert.True(model.IsSummaryScopeSelected);
        Assert.Equal("F3", model.SelectedChannel);
        Assert.Equal([1d, 4d, 2d], model.Points.Cast<PsdPreviewPoint>().Select(point => point.Value));
        Assert.Contains("全段汇总 0–19 s（9/10 有效窗）", model.CurrentRangeText);

        model.SelectedChannel = "O1";
        model.RefreshDisplayedSpectrum();
        Assert.Equal([2d, 8d, 3d], model.Points.Cast<PsdPreviewPoint>().Select(point => point.Value));

        var window = new WindowPreviewResponse(
            "run-psd-1", "rec-1", 2500, 10.0, "available", [],
            new WindowPreviewWindow("window-0", 0, 0, 2500, "Complete", "valid", []),
            false, null, null,
            new Dictionary<string, JsonElement> { ["axis_frequency_hz"] = JsonSerializer.SerializeToElement(new[] { 1d, 10d, 20d }) },
            new Dictionary<string, JsonElement> { ["frequency_hz"] = JsonSerializer.SerializeToElement(new { array_key = "axis_frequency_hz", unit = "Hz" }) },
            new Dictionary<string, JsonElement> { ["psd"] = JsonSerializer.SerializeToElement(new[] { new[] { 3e-12, 6e-12, 9e-12 }, new[] { 5e-12, 7e-12, 11e-12 } }) },
            new Dictionary<string, JsonElement> { ["psd"] = JsonSerializer.SerializeToElement(new { unit = "V^2/Hz" }) },
            "official-psd-v1", "build-1",
            WindowStartSeconds: 0d, WindowEndSeconds: 10d, ChannelOrder: ["F3", "O1"]);

        // Applying a window while summary scope is active must not overwrite the summary spectrum.
        model.Apply(window);
        Assert.Equal([2d, 8d, 3d], model.Points.Cast<PsdPreviewPoint>().Select(point => point.Value));

        // Switching to window scope immediately displays the sliced window spectrum for O1.
        model.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
        Assert.Equal([5d, 7d, 11d], model.Points.Cast<PsdPreviewPoint>().Select(point => point.Value));
        Assert.Equal("0–10 s", model.CurrentRangeText);
    }

    [Fact]
    public async Task Psd_adapter_routes_run_window_and_summary_topomap_requests()
    {
        var client = new FullRunFakeClient();
        var adapter = new PsdReviewAnalysisAdapter(client);
        var window = new WindowPreviewResponse(
            "run-psd-1", "rec-1", 2500, 10.0, "available", [],
            new WindowPreviewWindow("w0", 0, 0, 2500, "Complete", "valid", []),
            false, null, null, null, null, null, null, "v1", "b1");

        await adapter.LoadTopomapAsync(window, CancellationToken.None, ["psd.band-mean-density.alpha"]);
        Assert.Equal(("run-psd-1", 2500L), client.LastRunTopomap);

        await adapter.LoadSummaryTopomapAsync("run-psd-1", CancellationToken.None, ["psd.band-mean-density.alpha"]);
        Assert.Equal("run-psd-1", client.LastSummaryTopomapRunId);
    }

    internal static StructuredPreviewResponse BuildStftStructuredPreview() => new(
        "run-stft-1",
        new RunArtifact("a1", "run-stft-1", "official_algorithm", "a.npz", "application/x-npz", 10, "sha", "dB",
            new Dictionary<string, int[]>(), DateTimeOffset.UtcNow),
        JsonSerializer.SerializeToElement(new { kind = "time_frequency" }),
        ["O1"],
        new TimeRange(0, 7),
        new TimeRange(0, 7),
        new Dictionary<string, JsonElement>
        {
            ["time_center_s"] = JsonSerializer.SerializeToElement(new[] { 2d, 3d }),
            ["frequency_hz"] = JsonSerializer.SerializeToElement(new[] { 10d, 20d }),
        },
        new Dictionary<string, JsonElement>
        {
            ["time_center_s"] = JsonSerializer.SerializeToElement(new { unit = "s" }),
            ["frequency_hz"] = JsonSerializer.SerializeToElement(new { unit = "Hz" }),
        },
        new Dictionary<string, JsonElement>
        {
            ["power_db"] = JsonSerializer.SerializeToElement(new[]
            {
                new[] { new double?[] { 5d, 6d }, new double?[] { 6d, 7d } },
                new[] { new double?[] { 6d, 7d }, new double?[] { 7d, 8d } },
                new[] { new double?[] { 7d, 8d }, new double?[] { 8d, 8d } },
            }),
        },
        new Dictionary<string, JsonElement>
        {
            ["power_db"] = JsonSerializer.SerializeToElement(new { unit = "dB re 1 uV^2/Hz" }),
        },
        [
            JsonSerializer.SerializeToElement(new { start_s = 0d, end_s = 5d, state = "Complete", quality = "clean" }),
            JsonSerializer.SerializeToElement(new { start_s = 1d, end_s = 6d, state = "Complete", quality = "clean" }),
            JsonSerializer.SerializeToElement(new { start_s = 2d, end_s = 7d, state = "Complete", quality = "clean" }),
        ],
        new Dictionary<string, int> { ["Complete"] = 3 },
        JsonSerializer.SerializeToElement(new { status = "clean" }),
        "spectrogram-v3-bounded", "build-1");

    internal static StructuredPreviewResponse BuildRbpStructuredPreview() => new(
        "run-rbp-1",
        new RunArtifact("a2", "run-rbp-1", "official_algorithm", "a.npz", "application/x-npz", 10, "sha", "ratio",
            new Dictionary<string, int[]>(), DateTimeOffset.UtcNow),
        JsonSerializer.SerializeToElement(new { kind = "algorithm_group" }),
        ["F3", "O1"],
        new TimeRange(0, 12),
        new TimeRange(0, 12),
        new Dictionary<string, JsonElement>
        {
            ["time_s"] = JsonSerializer.SerializeToElement(new[] { 10d, 11d, 12d }),
            ["channel_index"] = JsonSerializer.SerializeToElement(new[] { 0d, 1d }),
        },
        new Dictionary<string, JsonElement>(),
        new Dictionary<string, JsonElement>
        {
            ["delta"] = JsonSerializer.SerializeToElement(new[] { new[] { 0.2, 0.1 }, new[] { 0.2, 0.1 }, new[] { 0.2, 0.1 } }),
            ["theta"] = JsonSerializer.SerializeToElement(new[] { new[] { 0.2, 0.2 }, new[] { 0.2, 0.2 }, new[] { 0.2, 0.2 } }),
            ["alpha"] = JsonSerializer.SerializeToElement(new[] { new[] { 0.3, 0.4 }, new[] { 0.3, 0.4 }, new[] { 0.3, 0.4 } }),
            ["beta"] = JsonSerializer.SerializeToElement(new[] { new[] { 0.2, 0.2 }, new[] { 0.2, 0.2 }, new[] { 0.2, 0.2 } }),
            ["gamma"] = JsonSerializer.SerializeToElement(new[] { new[] { 0.1, 0.1 }, new[] { 0.1, 0.1 }, new[] { 0.1, 0.1 } }),
        },
        new Dictionary<string, JsonElement>(),
        [
            JsonSerializer.SerializeToElement(new { start_s = 0d, end_s = 10d, state = "Complete", quality = "clean" }),
            JsonSerializer.SerializeToElement(new { start_s = 1d, end_s = 11d, state = "Complete", quality = "clean" }),
            JsonSerializer.SerializeToElement(new { start_s = 2d, end_s = 12d, state = "Complete", quality = "clean" }),
        ],
        new Dictionary<string, int> { ["Complete"] = 3 },
        JsonSerializer.SerializeToElement(new { status = "clean" }),
        "official-rbp-v4", "build-1");

    private sealed class FullRunFakeClient : IAlgorithmClient
    {
        private int polls;
        public int PollsBeforeComplete { get; init; }
        public (string RunId, long CursorSample)? LastRunTopomap { get; private set; }
        public string? LastSummaryTopomapRunId { get; private set; }

        public Task<IReadOnlyList<AlgorithmCatalogItem>> ListAlgorithmsAsync(CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<AlgorithmCatalogItem>>([]);

        public Task<AnalysisRunResponse> CreateRunAsync(AnalysisRunRequest request, CancellationToken cancellationToken) =>
            EnsureRunAsync(request, cancellationToken);

        public Task<AnalysisRunResponse> EnsureRunAsync(AnalysisRunRequest request, CancellationToken cancellationToken) =>
            Task.FromResult(MakeRun(PollsBeforeComplete == 0 ? "completed" : "queued", 0, 10));

        public Task<AnalysisRunResponse> GetRunAsync(string runId, CancellationToken cancellationToken)
        {
            polls++;
            return Task.FromResult(polls < PollsBeforeComplete
                ? MakeRun("running", 5, 10)
                : MakeRun("completed", 10, 10));
        }

        public Task<IReadOnlyList<RunArtifact>> ListArtifactsAsync(string runId, CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<RunArtifact>>([]);

        public Task<StructuredPreviewResponse> GetStructuredPreviewAsync(string runId, int maxCells, CancellationToken cancellationToken) =>
            throw new NotSupportedException();

        public Task<TopomapResponse> GetRunTopomapAsync(string runId, long cursorSample,
            CancellationToken cancellationToken, IReadOnlyList<string> fieldIds)
        {
            LastRunTopomap = (runId, cursorSample);
            return Task.FromResult(new TopomapResponse(runId, "rec-1", 0, 10, "ready", "v1", "b1",
                "montage_position_snapshot", "mri", "m", [], null, null));
        }

        public Task<TopomapResponse> GetRunSummaryTopomapAsync(string runId,
            CancellationToken cancellationToken, IReadOnlyList<string> fieldIds)
        {
            LastSummaryTopomapRunId = runId;
            return Task.FromResult(new TopomapResponse(runId, "rec-1", 0, 19, "ready", "v1", "b1",
                "montage_position_snapshot", "mri", "m", [], null, null));
        }

        private static AnalysisRunResponse MakeRun(string status, int completed, int total) => new(
            "run-1", "rec-1", "official_algorithm", status, "v1",
            new TimeRange(0, 10), new TimeRange(0, 10), null, null, null,
            DateTimeOffset.UtcNow, DateTimeOffset.UtcNow, completed, total);
    }
}
