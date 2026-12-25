using System.Text.Json;
using System.Text.Json.Nodes;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>One absolute interval; the original playback schedule stays on the unlocked request.</summary>
internal static class ReviewExactLinkedWindowRequest
{
    public static AnalysisRunRequest Create(
        AnalysisRunRequest source,
        string algorithmId,
        double startSeconds,
        double endSeconds,
        string? focusChannel = null)
    {
        if (!double.IsFinite(startSeconds) || !double.IsFinite(endSeconds) ||
            startSeconds < 0 || endSeconds <= startSeconds)
            throw new ArgumentOutOfRangeException(nameof(endSeconds), "联动区间必须是有限、递增的文件绝对秒数。");

        var configuration = JsonNode.Parse(source.Config.GetRawText()) as JsonObject
            ?? throw new InvalidOperationException("分析配置快照不是 JSON 对象。");
        if (algorithmId is not ("rbp" or "psd" or "stft") ||
            configuration["algorithm_id"]?.GetValue<string>() != algorithmId ||
            configuration["mode"]?.GetValue<string>() != "dynamic")
            throw new InvalidOperationException($"当前 {algorithmId.ToUpperInvariant()} 配置不支持按需联动窗口。");
        if (ReviewWindowResolver.DurationError(algorithmId, endSeconds - startSeconds) is { } error)
            throw new ArgumentOutOfRangeException(nameof(endSeconds), error);

        configuration["mode"] = "exact";
        configuration["time"] = new JsonObject
        {
            ["start_s"] = startSeconds,
            ["end_s"] = endSeconds,
        };
        foreach (var field in new[] { "dynamic_window_s", "window_s", "refresh_step_s", "step_s" })
            configuration.Remove(field);
        if (!string.IsNullOrWhiteSpace(focusChannel))
        {
            if (algorithmId == "stft") configuration["channel"] = focusChannel;
            else if (configuration["channels"] is JsonArray channels &&
                     !channels.Any(item => string.Equals(item?.GetValue<string>(), focusChannel, StringComparison.OrdinalIgnoreCase)))
                throw new InvalidOperationException($"联动通道 {focusChannel} 不在原分析通道集合中。");
        }

        return source with { Config = JsonSerializer.SerializeToElement(configuration), IdempotencyKey = null };
    }

    public static AnalysisRunRequest WithStftChannel(AnalysisRunRequest source, string focusChannel)
    {
        var configuration = JsonNode.Parse(source.Config.GetRawText()) as JsonObject
            ?? throw new InvalidOperationException("STFT 配置快照不是 JSON 对象。");
        if (configuration["algorithm_id"]?.GetValue<string>() != "stft" ||
            configuration["mode"]?.GetValue<string>() != "dynamic")
            throw new InvalidOperationException("当前 STFT 配置不支持通道联动。");
        configuration["channel"] = string.IsNullOrWhiteSpace(focusChannel)
            ? throw new ArgumentException("STFT 联动通道不能为空。", nameof(focusChannel))
            : focusChannel;
        return source with { Config = JsonSerializer.SerializeToElement(configuration), IdempotencyKey = null };
    }
}
