using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

internal static class ReviewInputNotice
{
    internal static string? FromCode(string? code, string? detail = null)
    {
        var hint = code switch
        {
            "STFT_WINDOW_QUALITY_GATE_FAILED" or "REJECTED_ARTIFACT_INTERVAL" or "QUALITY_GATE_FAILED"
                => "质量拒算 · 请检查坏段标记或选择其他干净区间。",
            "SOURCE_LOCALIZATION_CHANNELS_INSUFFICIENT" or "INSUFFICIENT_CORTICAL_CHANNELS"
                => "电极不足 · 请检查当前参考和有效皮层通道。",
            "SOURCE_LOCALIZATION_REFERENCE_INVALID" or "SOURCE_LOCALIZATION_REFERENCE_CONFLICT"
                or "MICROSTATES_REQUIRES_COMMON_REFERENCE" or "NETWORK_REQUIRES_COMMON_REFERENCE"
                or "INVALID_SELECTED_MONTAGE_REFERENCE"
                or "MICROSTATES_REFERENCE_UNAVAILABLE" or "required_role_unavailable" or "montage_snapshot_unavailable"
                => "导联不可用 · 请检查电极角色和参考配置。",
            _ => null
        };
        return hint == null ? null : $"{hint} {detail}（{code}）";
    }

    internal static string? ForTopomap(TopomapResponse? map)
    {
        if (map == null || map.Status == "ready") return null;
        if (map.Fields.Any(field => field.Points.Any(point =>
                point.Reason == "bipolar_or_derived_output_has_no_spatial_rule")))
            return "地形图不可用 · 当前导联无法验证共同参考或电极位置，请检查导联配置。";
        var failure = map.Failure ?? map.Fields.FirstOrDefault(f => f.Failure != null)?.Failure;
        if (failure is { ValueKind: JsonValueKind.Object } detail &&
            detail.TryGetProperty("message", out var message) && message.ValueKind == JsonValueKind.String)
            return $"地形图不可用 · {message.GetString()}";
        return "地形图不可用 · 请检查当前区间的有效电极和质量标记。";
    }

    internal static string? ForWindow(WindowPreviewResponse? result)
    {
        if (result == null) return null;
        if (result.Status == "available")
            return (result.DynamicResponse?.Result?.Quality ?? result.Window?.QualityStatus) == "partial"
                ? "部分可用 · 当前区间仅使用通过质量检查的数据，未切换时间窗。" : null;
        var failure = result.DynamicResponse?.Failure;
        var code = failure?.Code ?? result.ReasonCodes?.FirstOrDefault() ?? result.Window?.ReasonCodes?.FirstOrDefault();
        return FromCode(code, failure?.Message) ?? (result.Status == "rejected"
            ? "质量拒算 · 请检查当前区间的质量标记。" + (code == null ? "" : $"（{code}）") : null);
    }
}
