using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.Views.Shared;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewScalarFullRunTests
{
    [Fact]
    public void Iapf_full_run_projects_all_points_and_cursor_tracks_active_window_across_display_modes()
    {
        var run = BuildScalarRun("iapf", "Hz", "O1",
        [
            new
            {
                result_contract_version = "dynamic-analysis-frame-v6",
                time_s = 20.0, window_start_s = 0.0, window_end_s = 20.0,
                analysis_state = "Complete",
                output = new { id = "iapf", value = 10.2, unit = "Hz" },
                quality = new { status = "clean", reasons = Array.Empty<string>() },
                official = new
                {
                    algorithm_id = "iapf",
                    iapf_evidence = new { source = "peak", peak_hz = 10.2, cog_hz = 10.0, model_r2 = 0.92, split_peak = false },
                },
            },
            new
            {
                result_contract_version = "dynamic-analysis-frame-v6",
                time_s = 22.0, window_start_s = 2.0, window_end_s = 22.0,
                analysis_state = "Complete",
                output = new { id = "iapf", value = 9.8, unit = "Hz" },
                quality = new { status = "clean", reasons = Array.Empty<string>() },
                official = new
                {
                    algorithm_id = "iapf",
                    iapf_evidence = new { source = "cog", peak_hz = 11.9, cog_hz = 9.8, model_r2 = 0.85, split_peak = true },
                },
            },
        ], endSeconds: 22.0);

        var model = new ReviewScalarAnalysisViewModel("Hz", ReviewScalarProjectors.Iapf, "iapf");
        model.ApplyFullRun(run, cursorSeconds: 10.0);

        Assert.True(model.IsFullRunLoaded);
        Assert.Equal(0d, model.FullRunStartSeconds);
        Assert.Equal(22d, model.FullRunEndSeconds);
        Assert.Equal(2, model.Points.Count);
        Assert.Contains("全段 0–22 s", model.CurrentWindowRangeText);
        Assert.Contains("尚未到达首窗", model.CurrentWindowRangeText);
        Assert.Equal("--", model.LatestValueText);

        model.UpdateCursor(20.0);
        Assert.Contains("当前窗 0–20 s", model.CurrentWindowRangeText);
        Assert.Equal("COG 10 Hz", model.LatestValueText);

        model.UpdateCursor(22.0);
        Assert.Contains("当前窗 2–22 s", model.CurrentWindowRangeText);
        Assert.Equal("COG 9.8 Hz", model.LatestValueText);
        Assert.True(model.Points[1].SplitPeak);

        model.IapfDisplayMode = ScalarTrendChartStyle.IapfDisplayModePeak;
        Assert.Contains("双峰", model.DetailText);
    }

    [Theory]
    [InlineData("faa", "dimensionless", "F3 / F4", 0.25, 0.45)]
    [InlineData("theta_beta", "dimensionless", "Fz", 1.8, 2.1)]
    [InlineData("brainbeat", "ratio", "Fz / Pz", 0.62, 0.74)]
    [InlineData("brainbeat_individualized", "ratio", "Fz / Pz", 0.58, 0.69)]
    public void Scalar_algorithms_project_full_run_series_and_update_cursor_without_recomputing(
        string algorithmId, string unit, string channel, double firstValue, double secondValue)
    {
        var run = BuildScalarRun(algorithmId, unit, channel,
        [
            new
            {
                result_contract_version = "dynamic-analysis-frame-v6",
                time_s = 20.0, window_start_s = 0.0, window_end_s = 20.0,
                analysis_state = "Complete",
                output = new { id = algorithmId, value = firstValue, unit },
                quality = new { status = "clean", reasons = Array.Empty<string>() },
                official = new { algorithm_id = algorithmId },
            },
            new
            {
                result_contract_version = "dynamic-analysis-frame-v6",
                time_s = 21.0, window_start_s = 1.0, window_end_s = 21.0,
                analysis_state = "Complete",
                output = new { id = algorithmId, value = secondValue, unit },
                quality = new { status = "clean", reasons = Array.Empty<string>() },
                official = new { algorithm_id = algorithmId },
            },
        ], endSeconds: 21.0);

        var model = new ReviewScalarAnalysisViewModel(unit, ReviewScalarProjectors.Faa, algorithmId);
        model.ApplyFullRun(run, cursorSeconds: 20.0);

        Assert.True(model.IsFullRunLoaded);
        Assert.Equal(2, model.Points.Count);
        Assert.Equal(firstValue, model.Points[0].Value);
        Assert.Contains("当前窗 0–20 s", model.CurrentWindowRangeText);
        Assert.Contains(firstValue.ToString("0.##"), model.LatestValueText);

        model.UpdateCursor(21.0);
        Assert.Contains("当前窗 1–21 s", model.CurrentWindowRangeText);
        Assert.Contains(secondValue.ToString("0.##"), model.LatestValueText);
    }

    [Fact]
    public async Task Paged_loader_reports_incremental_progress_for_every_completed_page()
    {
        var reported = new List<(int Loaded, int Total)>();
        var progress = new SyncProgress<(int Loaded, int Total)>(item => reported.Add(item));
        var client = new PagedProgressClient();

        var assembled = await ReviewFullRunResultLoader.LoadAsync(client, "run-page-1", 100_000, CancellationToken.None, progress);

        Assert.Equal(3, assembled.Windows.Count);
        Assert.Equal([(2, 3), (3, 3)], reported);
    }

    private static AnalysisRunResponse BuildScalarRun(string algorithmId, string unit, string channel,
        object[] series, double endSeconds)
    {
        var summary = JsonSerializer.SerializeToElement(new
        {
            result_contract_version = "official-algorithm-result-v1",
            metric = new
            {
                result_contract_version = "dynamic-analysis-frame-v6",
                mode = "dynamic",
                channel,
                actual_range = new { start_s = 0.0, end_s = endSeconds },
                output = new { id = algorithmId, value = (double?)null, unit },
                official = new { algorithm_id = algorithmId },
                series,
            },
        });
        return new AnalysisRunResponse(
            $"run-{algorithmId}", "rec-1", "official_algorithm", "completed", "official-v1",
            new TimeRange(0, endSeconds), new TimeRange(0, endSeconds),
            summary, null, null, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow, series.Length, series.Length);
    }

    private sealed class SyncProgress<T>(Action<T> onReport) : IProgress<T>
    {
        public void Report(T value) => onReport(value);
    }

    private sealed class PagedProgressClient : IAlgorithmClient
    {
        private readonly RunArtifact artifact = new("art-1", "run-page-1", "official_algorithm", "a.npz",
            "application/x-npz", 10, "sha-1", "ratio", new Dictionary<string, int[]>(), DateTimeOffset.UtcNow);

        public Task<IReadOnlyList<AlgorithmCatalogItem>> ListAlgorithmsAsync(CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<AlgorithmCatalogItem>>([]);
        public Task<AnalysisRunResponse> CreateRunAsync(AnalysisRunRequest request, CancellationToken cancellationToken) =>
            throw new NotSupportedException();
        public Task<AnalysisRunResponse> GetRunAsync(string runId, CancellationToken cancellationToken) =>
            throw new NotSupportedException();
        public Task<IReadOnlyList<RunArtifact>> ListArtifactsAsync(string runId, CancellationToken cancellationToken) =>
            Task.FromResult<IReadOnlyList<RunArtifact>>([]);
        public Task<StructuredPreviewResponse> GetStructuredPreviewAsync(string runId, int maxCells, CancellationToken cancellationToken) =>
            throw new NotSupportedException();

        public Task<StructuredPreviewPage> GetStructuredPreviewPageAsync(string runId, int startWindow, int maxCells,
            CancellationToken cancellationToken)
        {
            var isFirst = startWindow == 0;
            var times = isFirst ? new[] { 10d, 11d } : new[] { 12d };
            var rows = isFirst ? new[] { new[] { 0.2 }, new[] { 0.3 } } : new[] { new[] { 0.4 } };
            var windows = isFirst
                ? new[]
                {
                    JsonSerializer.SerializeToElement(new { start_s = 0d, end_s = 10d, state = "Complete", quality = "clean" }),
                    JsonSerializer.SerializeToElement(new { start_s = 1d, end_s = 11d, state = "Complete", quality = "clean" }),
                }
                : new[]
                {
                    JsonSerializer.SerializeToElement(new { start_s = 2d, end_s = 12d, state = "Complete", quality = "clean" }),
                };
            var preview = new StructuredPreviewResponse(
                runId, artifact, JsonSerializer.SerializeToElement(new { kind = "algorithm_group" }),
                ["F3"], new TimeRange(0, 12), new TimeRange(0, 12),
                new Dictionary<string, JsonElement>
                {
                    ["time_s"] = JsonSerializer.SerializeToElement(times),
                    ["channel_index"] = JsonSerializer.SerializeToElement(new[] { 0d }),
                },
                new Dictionary<string, JsonElement>(),
                new Dictionary<string, JsonElement> { ["alpha"] = JsonSerializer.SerializeToElement(rows) },
                new Dictionary<string, JsonElement>(),
                windows, new Dictionary<string, int> { ["Complete"] = 3 },
                JsonSerializer.SerializeToElement(new { status = "clean" }),
                "official-rbp-v4", "build-1");
            return Task.FromResult(new StructuredPreviewPage(preview, startWindow, 3, isFirst ? 2 : null));
        }
    }
}
