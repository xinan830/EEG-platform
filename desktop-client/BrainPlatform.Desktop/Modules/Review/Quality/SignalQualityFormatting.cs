using System.Globalization;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Quality;

internal static class SignalQualityFormatting
{
    public static string TranslateReason(string? code) => code switch
    {
        "LOWPASS_TRUNCATES_LINE_BAND" => "低通截断(<54Hz)",
        "SAMPLING_RATE_TOO_LOW" => "采样率不足",
        "INSUFFICIENT_SAMPLES" => "样本不足",
        "NON_POSITIVE_POWER" => "功率无效",
        "NO_PROCESSED_COMPARISON" => "无处理对照",
        "LOWPASS_TRUNCATES_BAND" => "低通截断频段",
        "INSUFFICIENT_CHANNELS" => "通道数不足",
        "FLAT_SIGNAL" => "信号平直",
        "EMPTY_SELECTION" => "选区为空",
        { Length: > 0 } other => other,
        _ => "—",
    };

    public static string TranslateFlag(string flag) => flag switch
    {
        "missing_samples" => "样本缺失",
        "flatline" => "信号平直",
        "rejected_segment" => "坏段拒收",
        "ptp_anomaly" => "幅值偏大 (>150 µV)",
        "line_noise_50hz" => "50 Hz 工频偏高",
        _ => flag,
    };

    public static string ResolveCellColor(SignalQualityWindowCellDto w)
    {
        if (w.MissingRatio > 0 || w.Flatline) return "#DC2626";
        if (w.Flags.Contains("rejected_segment")) return "#EA580C";
        if (w.Flags.Contains("line_noise_50hz") || w.Flags.Contains("ptp_anomaly")) return "#F59E0B";
        return "#10B981";
    }

    public static string ResolveLineNoiseBrushHex(double? db)
    {
        if (db is not double v || !double.IsFinite(v)) return "#64748B";
        if (v > 12.0) return "#DC2626";
        if (v > 6.0) return "#D97706";
        return "#059669";
    }

    public static string ResolveDeltaBrushHex(double? deltaDb)
    {
        if (deltaDb is not double v || !double.IsFinite(v)) return "#64748B";
        if (v < -1.0) return "#059669";
        if (v > 1.0) return "#DC2626";
        return "#475569";
    }

    public static string FormatPtpComparison(double? rawUv, double? procUv)
    {
        if (rawUv is double r && double.IsFinite(r) && procUv is double p && double.IsFinite(p))
            return string.Create(CultureInfo.InvariantCulture, $"{r:F0} → {p:F0} µV");
        if (rawUv is double onlyRaw && double.IsFinite(onlyRaw))
            return string.Create(CultureInfo.InvariantCulture, $"{onlyRaw:F0} µV");
        return "—";
    }

    public static string BuildChannelNote(SignalQualityChannelSummaryDto ch)
    {
        var parts = new List<string>();
        foreach (var (label, hint) in new[] { ("肌电", ch.Emg), ("眼电", ch.Eog), ("桥接", ch.Bridging) })
        {
            if (hint?.Flagged == true) parts.Add($"疑似{label}");
            else if (hint?.UnavailableReason is { Length: > 0 } reason) parts.Add($"{label}不可评估：{TranslateReason(reason)}");
        }
        if (ch.Eog?.Note?.Contains("缺少独立 EOG") == true) parts.Add("无独立EOG");
        if (ch.IsExcludedAfterPreprocessing) parts.Add("处理后已排除");
        if (ch.IsInterpolated) parts.Add("已插值");
        if (ch.RejectedDurationS > 0) parts.Add(string.Create(CultureInfo.InvariantCulture, $"拒收 {ch.RejectedDurationS:F2}s"));
        if (ch.MissingSamples > 0) parts.Add($"缺失 {ch.MissingSamples} 点");
        if (ch.FlatlineRatio is > 0) parts.Add(string.Create(CultureInfo.InvariantCulture, $"平直 {ch.FlatlineRatio * 100:F1}%"));
        return parts.Count > 0 ? string.Join(" · ", parts) : "正常";
    }

    public static (string BgHex, string FgHex) ResolveStatusBadgeColors(SignalQualityChannelSummaryDto ch)
    {
        if (ch.IsExcludedAfterPreprocessing || ch.MissingSamples > 0 || ch.FlatlineRatio is > 0)
            return ("#FEF2F2", "#B91C1C");
        if (ch.Emg?.Flagged == true || ch.Eog?.Flagged == true || ch.Bridging?.Flagged == true || ch.RejectedDurationS > 0 || ch.IsInterpolated)
            return ("#FFFBEB", "#B45309");
        if (ch.Emg?.UnavailableReason is { Length: > 0 } || ch.Eog?.UnavailableReason is { Length: > 0 } || ch.Bridging?.UnavailableReason is { Length: > 0 })
            return ("#F1F5F9", "#475569");
        return ("#ECFDF5", "#047857");
    }

    public static string BuildChannelDetailTooltip(SignalQualityChannelSummaryDto ch, string note)
    {
        var rawLine = ch.RawLineNoiseDb is double rDb ? $"{rDb:F2} dB" : TranslateReason(ch.RawLineNoiseReason);
        var procLine = ch.ProcessedLineNoiseDb is double pDb ? $"{pDb:F2} dB" : TranslateReason(ch.ProcessedLineNoiseReason);
        var delta = ch.LineNoiseDeltaDb is double dDb ? $"{dDb:+0.00;-0.00;0.00} dB" : "—";
        var lineHint = ch.ProcessedLineNoiseReason == "LOWPASS_TRUNCATES_LINE_BAND"
            ? "\n说明：当前处理后低通 < 54 Hz，截断了 50 Hz 工频旁带（52–54 Hz），无法直接对比处理后工频；可切换到 70 Hz 重新评估。"
            : string.Empty;
        return string.Create(
            CultureInfo.InvariantCulture,
            $"{ch.Channel}（{ch.Role}）\n原始覆盖：{ch.RawCoverageRatio * 100.0:F1}% | 有效覆盖：{ch.EffectiveCoverageRatio * 100.0:F1}% | 有效时长：{ch.EffectiveDurationS:F2} s\n共同有效样本：{ch.CommonValidSamples}\n峰峰值：{FormatPtpComparison(ch.RawMaxPtpUv, ch.ProcessedMaxPtpUv)}\n50 Hz 工频：原始 {rawLine} | 处理后 {procLine} | 变化 {delta}\n提示：{note}{lineHint}");
    }

    public static string BuildCellTooltip(string channel, SignalQualityWindowCellDto w)
    {
        var status = w.Flags.Count > 0 ? string.Join("、", w.Flags.Select(TranslateFlag)) : "正常";
        var line = w.RawLineNoiseDb is double lDb ? $"{lDb:F2} dB" : TranslateReason(w.RawLineNoiseReason);
        return string.Create(
            CultureInfo.InvariantCulture,
            $"{channel}  [{w.StartS:F2}, {w.EndS:F2}) s\n状态：{status}\n峰峰值：{FormatPtpComparison(w.RawPtpUv, w.ProcessedPtpUv)}\n原始 50 Hz 工频：{line}\n覆盖率：{w.CoverageRatio * 100.0:F1}% | 缺失：{w.MissingRatio * 100.0:F1}%\n点击定位到原始波形绝对时间");
    }

    public static double? ComputeMedian(IReadOnlyList<double> values)
    {
        if (values.Count == 0) return null;
        var sorted = values.Where(double.IsFinite).OrderBy(v => v).ToArray();
        if (sorted.Length == 0) return null;
        var mid = sorted.Length / 2;
        return sorted.Length % 2 == 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) * 0.5;
    }
}
