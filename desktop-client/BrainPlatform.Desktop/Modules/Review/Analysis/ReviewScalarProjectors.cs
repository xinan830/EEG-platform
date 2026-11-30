using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Brainbeat;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Faa;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.ThetaBeta;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

public static class ReviewScalarProjectors
{
    public static IReadOnlyList<ReviewScalarPoint> FromFullRun(string algorithmId, AnalysisRunResponse run)
    {
        ArgumentNullException.ThrowIfNull(run);
        if (!string.Equals(run.Status, "completed", StringComparison.Ordinal))
            throw new InvalidOperationException($"{algorithmId} 全量分析尚未完成（状态：{run.Status}）。");
        if (run.ResultSummary is not { ValueKind: JsonValueKind.Object })
            throw new InvalidOperationException($"{algorithmId} 全量结果缺少可验证的摘要数据。");

        IReadOnlyList<ReviewScalarPoint> points = algorithmId switch
        {
            "faa" => ProjectFaaFullRun(run.ResultSummary),
            "iapf" => ProjectIapfFullRun(run.ResultSummary),
            "theta_beta" => ProjectThetaBetaFullRun(run.ResultSummary),
            "brainbeat" or "brainbeat_individualized" => ProjectBrainbeatFullRun(run),
            _ => throw new NotSupportedException($"算法 {algorithmId} 不支持标量全量趋势投影。"),
        };

        var ordered = points.OrderBy(point => point.TimeSeconds).ToArray();
        for (var i = 1; i < ordered.Length; i++)
        {
            if (ordered[i].EndSeconds <= ordered[i - 1].EndSeconds)
                throw new InvalidOperationException($"{algorithmId} 全量结果窗口时间未严格递增。");
        }
        return ordered;
    }

    private static IReadOnlyList<ReviewScalarPoint> ProjectFaaFullRun(JsonElement? summary)
    {
        var parsed = FaaResultPreview.Parse(summary)
            ?? throw new InvalidOperationException("FAA 全量结果不符合当前科学输出契约。");
        return parsed.DynamicPoints.Select(point => new ReviewScalarPoint(
            point.TimeSeconds, point.StartSeconds, point.EndSeconds,
            point.Value, point.State, point.Quality, point.Failure, null, null)).ToArray();
    }

    private static IReadOnlyList<ReviewScalarPoint> ProjectIapfFullRun(JsonElement? summary)
    {
        var parsed = IapfResultPreview.Parse(summary)
            ?? throw new InvalidOperationException("IAPF 全量结果不符合当前科学输出契约。");
        return parsed.DynamicPoints.Select(point => new ReviewScalarPoint(
            point.TimeSeconds, point.StartSeconds, point.EndSeconds,
            point.ValueHz, point.State, point.Quality, point.Failure, null, null,
            point.Source, point.PeakHz, point.CogHz, point.SplitPeak)).ToArray();
    }

    private static IReadOnlyList<ReviewScalarPoint> ProjectThetaBetaFullRun(JsonElement? summary)
    {
        var parsed = ThetaBetaResultPreview.Parse(summary)
            ?? throw new InvalidOperationException("Theta/Beta 全量结果不符合当前科学输出契约。");
        return parsed.DynamicPoints.Select(point => new ReviewScalarPoint(
            point.TimeSeconds, point.StartSeconds, point.EndSeconds,
            point.Value, point.State, point.Quality, point.Failure, null, null)).ToArray();
    }

    private static IReadOnlyList<ReviewScalarPoint> ProjectBrainbeatFullRun(AnalysisRunResponse run)
    {
        var parsed = BrainbeatResultPreview.Parse(run)
            ?? throw new InvalidOperationException("BrainBeat 全量结果不符合当前科学输出契约。");
        return parsed.Points.Select(point => new ReviewScalarPoint(
            point.TimeSeconds, point.StartSeconds, point.EndSeconds,
            point.Value, point.State, point.Quality, point.Failure, null, null)).ToArray();
    }

    public static IReadOnlyList<ReviewScalarPoint> Faa(DynamicWindowResponse response, string? _, string? __) =>
        FaaResultPreview.FromWindow(response).DynamicPoints.Select(point =>
            Point(response, point.TimeSeconds, point.StartSeconds, point.EndSeconds,
                point.Value, point.State, point.Quality, point.Failure)).ToArray();

    public static IReadOnlyList<ReviewScalarPoint> Iapf(DynamicWindowResponse response, string? channel, string? _) =>
        IapfResultPreview.FromWindow(response, channel ?? "").DynamicPoints.Select(point =>
            Point(response, point.TimeSeconds, point.StartSeconds, point.EndSeconds,
                point.ValueHz, point.State, point.Quality, point.Failure,
                point.Source, point.PeakHz, point.CogHz, point.SplitPeak)).ToArray();

    public static IReadOnlyList<ReviewScalarPoint> ThetaBeta(DynamicWindowResponse response, string? channel, string? _) =>
        ThetaBetaResultPreview.FromWindow(response, channel ?? "").DynamicPoints.Select(point =>
            Point(response, point.TimeSeconds, point.StartSeconds, point.EndSeconds,
                point.Value, point.State, point.Quality, point.Failure)).ToArray();

    public static IReadOnlyList<ReviewScalarPoint> Brainbeat(DynamicWindowResponse response, string? fz, string? pz) =>
        BrainbeatResultPreview.FromWindow(response, $"{fz} / {pz}",
            algorithmId: BrainbeatResultPreview.VariantId(response)).Points.Select(point =>
            Point(response, point.TimeSeconds, point.StartSeconds, point.EndSeconds,
                point.Value, point.State, point.Quality, point.Failure)).ToArray();

    private static ReviewScalarPoint Point(DynamicWindowResponse response, double timeSeconds,
        double startSeconds, double endSeconds, double? value, string state, string quality, string failure,
        string? estimateSource = null, double? peakHz = null, double? cogHz = null, bool splitPeak = false) =>
        new(timeSeconds, startSeconds, endSeconds, value, state, quality, failure,
            response.Result?.Evidence, response.Result?.Provenance, estimateSource, peakHz, cogHz, splitPeak);
}
