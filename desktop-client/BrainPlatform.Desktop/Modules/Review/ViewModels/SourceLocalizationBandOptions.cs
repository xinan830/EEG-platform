using System.Globalization;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SourceLocBandOption(
    string Id,
    string Label,
    string ShortLabel,
    double LowHz,
    double HighHz,
    bool IsCustom = false);

public sealed record SourceDisplaySelection(
    bool IsAvailable,
    string Mode,
    string FrameLabel,
    string ColorbarTitle,
    string ValueLabel,
    string ShortModeLabel,
    string SummaryUnit,
    string? ValuesF32B64,
    string? PeakHemi,
    int? PeakVertexIndex,
    IReadOnlyList<double>? PeakPositionMm,
    double? PeakValue,
    double? SpatialDispersionMm,
    string? UnavailableReason = null);

public static class SourceLocalizationBandOptions
{
    public const int RmsSummaryIndex = -2;
    public const int MeanSummaryIndex = -1;

    public static IReadOnlyList<SourceLocBandOption> Presets { get; } =
    [
        new("broadband", "宽带 1–40 Hz", "宽带 1–40 Hz", 1.0d, 40.0d),
        new("delta", "Delta 1–4 Hz", "Delta 1–4 Hz", 1.0d, 4.0d),
        new("theta", "Theta 4–8 Hz", "Theta 4–8 Hz", 4.0d, 8.0d),
        new("alpha", "Alpha 8–13 Hz", "Alpha 8–13 Hz", 8.0d, 13.0d),
        new("beta", "Beta 13–30 Hz", "Beta 13–30 Hz", 13.0d, 30.0d),
        new("low_gamma", "Low Gamma 30–40 Hz", "Low Gamma", 30.0d, 40.0d),
        new("custom", "自定义频段", "自定义", 8.0d, 13.0d, IsCustom: true),
    ];

    public static bool TryParseCustomBand(
        string? lowText,
        string? highText,
        out double lowHz,
        out double highHz,
        out string error)
    {
        lowHz = 0.0d;
        highHz = 0.0d;
        error = string.Empty;
        if (!double.TryParse(lowText?.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out lowHz) ||
            !double.TryParse(highText?.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out highHz) ||
            !double.IsFinite(lowHz) || !double.IsFinite(highHz))
        {
            error = "请输入有效的起止频率 (Hz)。";
            return false;
        }
        if (lowHz < 0.5d || highHz > 45.0d)
        {
            error = "自定义频段需在 0.5–45.0 Hz 范围内（避免 50 Hz 陷波失真）。";
            return false;
        }
        if (highHz - lowHz < 1.0d)
        {
            error = "高频截止必须比低频截止至少高 1.0 Hz。";
            return false;
        }
        return true;
    }

    public static (string PeakSummary, string CompactPeak) FormatPeakMetrics(
        SourceLocalizationResponse resp,
        SourceDisplaySelection sel,
        int selectedFrameIndex)
    {
        if (!sel.IsAvailable)
            return (sel.UnavailableReason ?? "当前时刻位于坏段/非有限间隙（不可用，无有效峰值）", "间隙帧 (不可用)");
        var posDisp = sel.PeakPositionMm is { Count: 3 } pos
            ? $" · MRI ({pos[0]:F1}, {pos[1]:F1}, {pos[2]:F1}) mm"
            : string.Empty;
        if (selectedFrameIndex >= 0 && selectedFrameIndex < resp.Frames.Count)
        {
            var f = resp.Frames[selectedFrameIndex];
            var tDisp = f.ActualTimeSeconds ?? f.TimeSeconds;
            return ($"单帧峰值 ({tDisp:F3} s)：{sel.PeakHemi?.ToUpperInvariant()} #{sel.PeakVertexIndex} · 分数 {sel.PeakValue ?? 0:F3}{posDisp}",
                    $"{sel.PeakHemi?.ToUpperInvariant()} #{sel.PeakVertexIndex} · {sel.PeakValue ?? 0:F2}");
        }
        return sel.PeakHemi is not null && sel.PeakVertexIndex.HasValue && sel.PeakValue.HasValue
            ? ($"{sel.FrameLabel}峰值：{sel.PeakHemi.ToUpperInvariant()} #{sel.PeakVertexIndex} · 分数 {sel.PeakValue:F3} · 扩散 {sel.SpatialDispersionMm ?? 0:F1} mm",
               $"{sel.PeakHemi.ToUpperInvariant()} #{sel.PeakVertexIndex} · {sel.PeakValue:F2}")
            : ("--", "--");
    }

    public static string FormatBandShort(SourceLocalizationProvenanceDto p) => p.FrequencyBandId switch
    {
        "broadband" => "宽带 1–40 Hz",
        "delta" => "Delta 1–4 Hz",
        "theta" => "Theta 4–8 Hz",
        "alpha" => "Alpha 8–13 Hz",
        "beta" => "Beta 13–30 Hz",
        "low_gamma" => "Low Gamma 30–40 Hz",
        _ => $"{p.LowHz:0.#}–{p.HighHz:0.#} Hz",
    };

    public static SourceDisplaySelection ResolveDisplaySelection(
        SourceLocalizationResponse response,
        int selectedFrameIndex)
    {
        if (selectedFrameIndex == RmsSummaryIndex)
        {
            var b64 = response.SummaryRmsValuesF32B64 ?? response.SummaryValuesF32B64;
            return new SourceDisplaySelection(
                !string.IsNullOrWhiteSpace(b64),
                "rms",
                "RMS 源活动强度",
                "sLORETA RMS\n(无量纲)",
                "sLORETA RMS",
                "RMS",
                "sLORETA RMS (dimensionless standardized score)",
                b64,
                response.RmsPeakHemi ?? response.PeakHemi,
                response.RmsPeakVertexIndex ?? response.PeakVertexIndex,
                response.RmsPeakPositionMm ?? response.PeakPositionMm,
                response.RmsPeakValue ?? response.PeakValue,
                response.RmsSpatialDispersionMm ?? response.SpatialDispersionMm);
        }

        if (selectedFrameIndex == MeanSummaryIndex)
        {
            var b64 = response.SummaryMeanValuesF32B64 ?? response.SummaryValuesF32B64;
            return new SourceDisplaySelection(
                !string.IsNullOrWhiteSpace(b64),
                "mean",
                "平均源活动幅值",
                "sLORETA 均值\n(无量纲)",
                "sLORETA 均值",
                "平均幅值",
                "sLORETA mean amplitude (dimensionless standardized score)",
                b64,
                response.MeanPeakHemi ?? response.PeakHemi,
                response.MeanPeakVertexIndex ?? response.PeakVertexIndex,
                response.MeanPeakPositionMm ?? response.PeakPositionMm,
                response.MeanPeakValue ?? response.PeakValue,
                response.MeanSpatialDispersionMm ?? response.SpatialDispersionMm);
        }

        if (selectedFrameIndex >= 0 && selectedFrameIndex < response.Frames.Count)
        {
            var f = response.Frames[selectedFrameIndex];
            if (!f.Available || string.IsNullOrWhiteSpace(f.ValuesF32B64))
            {
                return new SourceDisplaySelection(
                    false,
                    "frame",
                    $"第 {selectedFrameIndex + 1} 帧 ({f.TimeSeconds:F2}s)",
                    "sLORETA 瞬时\n(无量纲)",
                    "sLORETA 瞬时",
                    "瞬时帧",
                    "sLORETA instantaneous amplitude (dimensionless standardized score)",
                    null,
                    null,
                    null,
                    null,
                    null,
                    null,
                    "该时刻位于坏段、边缘保护区或非有限样本间隙，已保持不可用（无零值填充）。");
            }
            var tDisp = f.ActualTimeSeconds ?? f.TimeSeconds;
            return new SourceDisplaySelection(
                true,
                "frame",
                $"第 {selectedFrameIndex + 1} 帧 ({tDisp:F2}s)",
                "sLORETA 瞬时\n(无量纲)",
                "sLORETA 瞬时",
                "瞬时帧",
                "sLORETA instantaneous amplitude (dimensionless standardized score)",
                f.ValuesF32B64,
                f.PeakHemi,
                f.PeakVertexIndex,
                f.PeakPositionMm,
                f.PeakValue,
                null);
        }

        return ResolveDisplaySelection(response, MeanSummaryIndex);
    }
}
