using System.Text.Json;
using System.Text.Json.Nodes;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>Builds an exact-window RBP request without changing its scientific inputs.</summary>
internal static class ReviewRbpLinkedWindowRequest
{
    public static AnalysisRunRequest Create(AnalysisRunRequest source, double startSeconds, double endSeconds)
    {
        if (!double.IsFinite(startSeconds) || !double.IsFinite(endSeconds) || startSeconds < 0 || endSeconds <= startSeconds)
            throw new ArgumentOutOfRangeException(nameof(endSeconds), "RBP 联动区间必须是有限、递增的文件绝对秒数。");

        var configuration = JsonNode.Parse(source.Config.GetRawText()) as JsonObject
            ?? throw new InvalidOperationException("RBP 配置快照不是 JSON 对象。");
        if (configuration["algorithm_id"]?.GetValue<string>() != "rbp" ||
            configuration["mode"]?.GetValue<string>() != "dynamic")
            throw new InvalidOperationException("当前 RBP 配置不支持精确动态窗口联动。");

        var durationSeconds = endSeconds - startSeconds;
        configuration["time"] = new JsonObject
        {
            ["start_s"] = startSeconds,
            ["end_s"] = endSeconds,
        };
        configuration["dynamic_window_s"] = durationSeconds;
        if (configuration["refresh_step_s"] is null)
            throw new InvalidOperationException("RBP 配置快照缺少动态刷新步长，无法创建联动请求。");

        return source with { Config = JsonSerializer.SerializeToElement(configuration), IdempotencyKey = null };
    }
}
