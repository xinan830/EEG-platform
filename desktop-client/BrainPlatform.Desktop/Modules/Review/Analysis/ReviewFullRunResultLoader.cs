using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>Loads saved windows in bounded requests and publishes only a complete, consistent result.</summary>
internal static class ReviewFullRunResultLoader
{
    public static async Task<StructuredPreviewResponse> LoadAsync(IAlgorithmClient client, string runId,
        int maxCells, CancellationToken cancellationToken,
        IProgress<(int LoadedWindows, int TotalWindows)>? progress = null,
        string? evidenceMode = null, string? arrayKeys = null)
    {
        StructuredPreviewResponse? first = null;
        var arrays = new Dictionary<string, List<JsonElement>>();
        var windows = new List<JsonElement>();
        var times = new List<JsonElement>();
        var total = 0;
        var offset = 0;
        do
        {
            cancellationToken.ThrowIfCancellationRequested();
            var page = await client.GetStructuredPreviewPageAsync(
                runId, offset, maxCells, evidenceMode, arrayKeys, cancellationToken);
            cancellationToken.ThrowIfCancellationRequested();
            var preview = page.Preview;
            var end = checked(offset + preview.Windows.Count);
            if (preview.RunId != runId || preview.Artifact.RunId != runId ||
                page.StartWindow != offset || preview.Windows.Count == 0 ||
                page.TotalWindows < end || page.NextWindow != (end < page.TotalWindows ? end : (int?)null))
                throw new InvalidOperationException("全量结果分页范围不连续或不完整。");
            if (first is null)
            {
                first = preview;
                total = page.TotalWindows;
                foreach (var key in preview.Arrays.Keys) arrays.Add(key, []);
                if (arrays.Count == 0) throw new InvalidOperationException("全量结果分页缺少数值矩阵。");
            }
            else if (page.TotalWindows != total || preview.Artifact.ArtifactId != first.Artifact.ArtifactId ||
                preview.Artifact.Sha256 != first.Artifact.Sha256 ||
                preview.ScientificVersion != first.ScientificVersion ||
                preview.ImplementationVersion != first.ImplementationVersion ||
                !preview.ChannelOrder.SequenceEqual(first.ChannelOrder) ||
                !SameJson(preview.Output, first.Output) ||
                preview.RequestedRange != first.RequestedRange || preview.ActualRange != first.ActualRange ||
                !SameDictionary(preview.AxisMetadata, first.AxisMetadata) ||
                !SameDictionary(preview.ArrayMetadata, first.ArrayMetadata))
                throw new InvalidOperationException("全量结果分页的身份、版本或通道契约发生变化。");

            if (!preview.Arrays.Keys.Order().SequenceEqual(arrays.Keys.Order()) ||
                !preview.Axes.Keys.Order().SequenceEqual(first.Axes.Keys.Order()))
                throw new InvalidOperationException("全量结果分页的轴或矩阵集合不一致。");
            foreach (var (key, axis) in preview.Axes)
            {
                if (key == "time_s")
                {
                    RequireRows(axis, preview.Windows.Count);
                    times.AddRange(axis.EnumerateArray());
                }
                else if (!SameJson(axis, first.Axes[key]))
                    throw new InvalidOperationException("全量结果分页的频率或通道轴不一致。");
            }
            foreach (var (key, matrix) in preview.Arrays)
            {
                RequireRows(matrix, preview.Windows.Count);
                arrays[key].AddRange(matrix.EnumerateArray());
            }
            foreach (var window in preview.Windows)
            {
                if (!window.TryGetProperty("end_s", out var endValue) || !endValue.TryGetDouble(out var seconds) ||
                    !double.IsFinite(seconds) || windows.Count > 0 &&
                    seconds <= windows[^1].GetProperty("end_s").GetDouble())
                    throw new InvalidOperationException("全量结果窗口时间未严格递增。");
                windows.Add(window);
            }
            offset = end;
            progress?.Report((offset, total));
        } while (offset < total);

        cancellationToken.ThrowIfCancellationRequested();
        // shortcut: full-history charts retain the assembled result; use viewport paging for multi-hour dense displays.
        var axes = first!.Axes.ToDictionary(item => item.Key, item => item.Value);
        if (axes.ContainsKey("time_s")) axes["time_s"] = JsonSerializer.SerializeToElement(times);
        return first with
        {
            Axes = axes, Windows = windows,
            Arrays = arrays.ToDictionary(item => item.Key, item => JsonSerializer.SerializeToElement(item.Value)),
        };
    }

    private static void RequireRows(JsonElement value, int count)
    {
        if (value.ValueKind != JsonValueKind.Array || value.GetArrayLength() != count)
            throw new InvalidOperationException("全量结果分页矩阵与窗口数量不一致。");
    }

    private static bool SameJson(JsonElement? left, JsonElement? right) =>
        left?.GetRawText() == right?.GetRawText();

    private static bool SameDictionary(IReadOnlyDictionary<string, JsonElement> left,
        IReadOnlyDictionary<string, JsonElement> right) => left.Count == right.Count &&
        left.All(item => right.TryGetValue(item.Key, out var value) && SameJson(item.Value, value));
}
