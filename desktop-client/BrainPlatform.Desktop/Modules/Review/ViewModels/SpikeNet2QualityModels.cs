using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SpikeNet2WindowScoreRow(
    int WindowIndex,
    double StartSeconds,
    double EndSeconds,
    double CenterSeconds,
    string StartText,
    string EndText,
    string ScoreText,
    string SuppressedText,
    string StatusText,
    bool IsValid,
    int SuppressedCount,
    SpikeNet2WindowScoreDto SourceWindow);

public sealed record SpikeNet2InputQualityRow(
    string LeadName,
    string StatusText,
    bool IsSuppressed,
    string ReasonText);

internal static class SpikeNet2QualityModels
{
    private const int TotalMontageLeads = 37;

    public static IReadOnlyList<SpikeNet2WindowScoreRow> BuildWindowScoreRows(
        IReadOnlyList<SpikeNet2WindowScoreDto> scores)
    {
        if (scores.Count == 0) return [];
        var rows = new SpikeNet2WindowScoreRow[scores.Count];
        for (var i = 0; i < scores.Count; i++)
        {
            var w = scores[i];
            var scoreText = w.IsValid && w.Score.HasValue
                ? (w.Score.Value < 0.01 ? $"{w.Score.Value:F6}" : $"{w.Score.Value:F4}")
                : "—";
            rows[i] = new SpikeNet2WindowScoreRow(
                w.WindowIndex,
                w.StartSeconds,
                w.EndSeconds,
                0.5 * (w.StartSeconds + w.EndSeconds),
                FormatSeconds(w.StartSeconds),
                FormatSeconds(w.EndSeconds),
                scoreText,
                $"{w.SuppressedChannelCount}/{TotalMontageLeads}",
                w.IsValid ? "有效" : TranslateInvalidReason(w.InvalidReason),
                w.IsValid,
                w.SuppressedChannelCount,
                w);
        }
        return rows;
    }

    public static (IReadOnlyList<SpikeNet2InputQualityRow> Rows, int SuppressedLeadCount, string ScopeText)
        BuildInputQuality(IReadOnlyList<SpikeNet2WindowScoreDto> scores, SpikeNet2WindowScoreDto? focusedWindow)
    {
        if (scores.Count == 0)
            return ([], 0, "暂无逐窗输入质量数据");

        if (focusedWindow is not null || scores.Count == 1)
        {
            var win = focusedWindow ?? scores[0];
            return BuildSingleWindowQuality(win);
        }

        return BuildAggregateQuality(scores);
    }

    private static (IReadOnlyList<SpikeNet2InputQualityRow>, int, string) BuildSingleWindowQuality(
        SpikeNet2WindowScoreDto win)
    {
        var scope = $"窗口 {FormatSeconds(win.StartSeconds)}–{FormatSeconds(win.EndSeconds)} · 37 导组合输入";
        var rows = new List<SpikeNet2InputQualityRow>();
        var details = win.SuppressedChannels;

        if (details is { Count: > 0 })
        {
            foreach (var item in details)
                rows.Add(new SpikeNet2InputQualityRow(FormatLeadName(item.Channel), "已抑制", true, TranslateSuppressionReason(item.Reason)));

            var validCount = Math.Max(0, TotalMontageLeads - details.Count);
            if (validCount > 0)
                rows.Add(new SpikeNet2InputQualityRow($"其余 {validCount} 导", "有效", false, "正常参与计算"));

            return (rows, details.Count, scope);
        }

        if (win.SuppressedChannelCount > 0)
        {
            rows.Add(new SpikeNet2InputQualityRow(
                $"历史缓存抑制 {win.SuppressedChannelCount}/{TotalMontageLeads} 导",
                "已抑制",
                true,
                "重新扫描可查看具体导联与原因"));
            var validCount = Math.Max(0, TotalMontageLeads - win.SuppressedChannelCount);
            if (validCount > 0)
                rows.Add(new SpikeNet2InputQualityRow($"其余 {validCount} 导", "有效", false, "正常参与计算"));
            return (rows, win.SuppressedChannelCount, scope);
        }

        rows.Add(new SpikeNet2InputQualityRow($"全部 {TotalMontageLeads} 导", "有效", false, "正常参与计算"));
        return (rows, 0, scope);
    }

    private static (IReadOnlyList<SpikeNet2InputQualityRow>, int, string) BuildAggregateQuality(
        IReadOnlyList<SpikeNet2WindowScoreDto> scores)
    {
        var total = scores.Count;
        var scope = $"全段汇总 · 共 {total} 窗（点击逐窗评分行可查看单窗明细）";
        var stats = new Dictionary<string, (int Low, int High)>(StringComparer.OrdinalIgnoreCase);
        var legacySuppressedWins = 0;

        foreach (var win in scores)
        {
            if (win.SuppressedChannels is { Count: > 0 } list)
            {
                foreach (var item in list)
                {
                    var key = FormatLeadName(item.Channel);
                    stats.TryGetValue(key, out var cur);
                    if (string.Equals(item.Reason, "above_max_uv", StringComparison.OrdinalIgnoreCase))
                        stats[key] = (cur.Low, cur.High + 1);
                    else
                        stats[key] = (cur.Low + 1, cur.High);
                }
            }
            else if (win.SuppressedChannelCount > 0)
            {
                legacySuppressedWins++;
            }
        }

        var rows = new List<SpikeNet2InputQualityRow>();
        foreach (var kv in stats.OrderByDescending(pair => pair.Value.Low + pair.Value.High).ThenBy(pair => pair.Key, StringComparer.Ordinal))
        {
            var count = kv.Value.Low + kv.Value.High;
            var reason = (kv.Value.Low, kv.Value.High) switch
            {
                (0, > 0) => $"幅度超限 (>2000 µV) · {count}/{total} 窗",
                (> 0, 0) => $"低幅平直 (<20 µV) · {count}/{total} 窗",
                _ => $"超限 {kv.Value.High} / 低幅 {kv.Value.Low} 窗",
            };
            rows.Add(new SpikeNet2InputQualityRow(kv.Key, "已抑制", true, reason));
        }

        if (stats.Count == 0 && legacySuppressedWins > 0)
        {
            rows.Add(new SpikeNet2InputQualityRow(
                $"共 {legacySuppressedWins}/{total} 窗存在抑制",
                "已抑制",
                true,
                "历史缓存未记录导联明细，重新扫描后可查看"));
            return (rows, legacySuppressedWins, scope);
        }

        var remaining = Math.Max(0, TotalMontageLeads - stats.Count);
        if (remaining > 0)
        {
            var validLabel = stats.Count == 0 ? $"全部 {TotalMontageLeads} 导" : $"其余 {remaining} 导";
            rows.Add(new SpikeNet2InputQualityRow(validLabel, "有效", false, "全部窗口正常参与计算"));
        }

        return (rows, stats.Count, scope);
    }

    private static string FormatSeconds(double s) => $"{s:0.00} s";

    private static string FormatLeadName(string name) =>
        name.EndsWith("-avg", StringComparison.OrdinalIgnoreCase) ? name[..^4] + "-AVG" : name;

    private static string TranslateSuppressionReason(string reason) => reason switch
    {
        "above_max_uv" => "幅度超限 (>2000 µV)",
        "below_min_uv" => "低幅平直 (<20 µV)",
        _ => "幅度超限",
    };

    private static string TranslateInvalidReason(string? reason) => reason switch
    {
        "gap_or_unavailable" => "缺口/不可用",
        "quality_rejected" => "质量排除",
        "non_finite_input" => "非有限值",
        "filter_edge_invalid" => "边缘保护",
        "all_channels_suppressed" => "全部抑制",
        "non_finite_normalized" => "归一化异常",
        null or "" => "无效",
        _ => reason,
    };
}
