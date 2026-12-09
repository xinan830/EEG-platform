using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>
/// Review adapter that computes the full recording once via /api/runs/ensure
/// (reusing persisted backend caches) and slices saved windows without recomputing EEG.
/// Retains on-demand capabilities for paired spectral inspection panels.
/// </summary>
public class ReviewFullRunAnalysisAdapter : ReviewWindowAnalysisAdapter
{
    private static readonly TimeSpan PollInterval = TimeSpan.FromMilliseconds(150);
    private readonly IAlgorithmClient client;

    public ReviewFullRunAnalysisAdapter(IAlgorithmClient client, string algorithmId, string displayName,
        bool? enableOnDemand = null)
        : base(client, algorithmId, displayName, enableOnDemand)
    {
        this.client = client ?? throw new ArgumentNullException(nameof(client));
    }

    public override bool SupportsFullRunReview => true;

    public override async Task<AnalysisRunResponse> EnsureRunAsync(
        AnalysisRunRequest request,
        Action<AnalysisRunResponse>? onStatusChanged,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(request);
        cancellationToken.ThrowIfCancellationRequested();
        var run = await client.EnsureRunAsync(request, cancellationToken);
        cancellationToken.ThrowIfCancellationRequested();
        onStatusChanged?.Invoke(run);

        while (run.Status is "queued" or "running")
        {
            // Ensure may return a shared Run; closing this consumer only stops its own wait.
            await Task.Delay(PollInterval, cancellationToken);
            cancellationToken.ThrowIfCancellationRequested();
            run = await client.GetRunAsync(run.RunId, cancellationToken);
            cancellationToken.ThrowIfCancellationRequested();
            onStatusChanged?.Invoke(run);
        }

        if (!string.Equals(run.Status, "completed", StringComparison.Ordinal))
        {
            var reason = run.Error?.Message;
            var message = string.IsNullOrWhiteSpace(reason)
                ? $"{DisplayName} 全量分析未完成（状态：{run.Status}）。"
                : $"{DisplayName} 全量分析失败：{reason}";
            throw new InvalidOperationException(message);
        }

        cancellationToken.ThrowIfCancellationRequested();
        return run;
    }

    public override async Task<WindowPreviewResponse> LoadAsync(
        string recordingId,
        string runId,
        long cursorSample,
        CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(recordingId)) throw new ArgumentException("记录 ID 不能为空。", nameof(recordingId));
        if (string.IsNullOrWhiteSpace(runId)) throw new ArgumentException("Run ID 不能为空。", nameof(runId));
        if (cursorSample < 0) throw new ArgumentOutOfRangeException(nameof(cursorSample));
        var preview = await client.GetWindowPreviewAsync(runId, cursorSample, null, cancellationToken);
        if (!string.Equals(preview.RecordingId, recordingId, StringComparison.Ordinal))
            throw new InvalidOperationException("全量分析窗口结果与当前回溯记录不匹配，已拒绝绑定。");
        return preview;
    }

    public override Task<StructuredPreviewResponse> LoadStructuredPreviewAsync(
        string runId, int maxCells, CancellationToken cancellationToken) =>
        ReviewFullRunResultLoader.LoadAsync(client, runId, maxCells, cancellationToken, null,
            FullRunEvidenceMode(AlgorithmId), FullRunArrayKeys(AlgorithmId));

    public override Task<StructuredPreviewResponse> LoadStructuredPreviewAsync(
        string runId, int maxCells, CancellationToken cancellationToken,
        IProgress<(int LoadedWindows, int TotalWindows)>? progress) =>
        ReviewFullRunResultLoader.LoadAsync(client, runId, maxCells, cancellationToken, progress,
            FullRunEvidenceMode(AlgorithmId), FullRunArrayKeys(AlgorithmId));

    private static string? FullRunEvidenceMode(string algorithmId) => algorithmId switch
    {
        "rbp" => "compact",
        "stft" => "none",
        _ => null,
    };

    private static string? FullRunArrayKeys(string algorithmId) => algorithmId == "stft" ? "power_db" : null;

    public override Task<PsdRunSummaryResponse> LoadPsdSummaryAsync(
        string runId, CancellationToken cancellationToken) =>
        client.GetPsdSummaryAsync(runId, cancellationToken);

}
