using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Stft;

public sealed class StftPreview
{
    private StftPreview(double[] times, double[] frequencies, double?[][] powerDb, double minimumDb, double maximumDb, TimeRange requestedRange)
    {
        TimesSeconds = times;
        FrequenciesHz = frequencies;
        PowerDb = powerDb;
        MinimumDb = minimumDb;
        MaximumDb = maximumDb;
        RequestedRange = requestedRange;
    }

    public double[] TimesSeconds { get; }
    public double[] FrequenciesHz { get; }
    public double?[][] PowerDb { get; }
    public double MinimumDb { get; }
    public double MaximumDb { get; }
    public TimeRange RequestedRange { get; }
    public string PowerUnit => "dB re 1 uV^2/Hz";

    public static StftPreview Append(StftPreview existing, StftPreview incoming)
    {
        if (existing.FrequenciesHz.Length != incoming.FrequenciesHz.Length ||
            existing.FrequenciesHz.Zip(incoming.FrequenciesHz)
                .Any(pair => Math.Abs(pair.First - pair.Second) > 1e-9))
            throw new InvalidOperationException("STFT 追加窗口的频率轴与历史不一致。");

        var columns = existing.TimesSeconds
            .Select((time, index) => (time, row: existing.PowerDb[index]))
            .Concat(incoming.TimesSeconds.Select((time, index) => (time, row: incoming.PowerDb[index])))
            .GroupBy(item => Math.Round(item.time, 9))
            .Select(group => group.First())
            .OrderBy(item => item.time)
            .ToArray();
        return BuildPreview(columns.Select(item => item.time).ToArray(), existing.FrequenciesHz,
            columns.Select(item => item.row).ToArray(),
            new TimeRange(
                Math.Min(existing.RequestedRange.StartSeconds, incoming.RequestedRange.StartSeconds),
                Math.Max(existing.RequestedRange.EndSeconds, incoming.RequestedRange.EndSeconds)));
    }

    public static StftPreview Parse(StructuredPreviewResponse preview) => ParseCore(preview, null);

    public static StftPreview ParseDynamic(StructuredPreviewResponse preview, int windowIndex) =>
        ParseCore(preview, windowIndex);

    /// <summary>
    /// Merges all windows of a dynamic STFT full Run onto one continuous absolute-time heatmap.
    /// Rejected or unavailable windows remain explicit null gaps rather than fabricated power values.
    /// </summary>
    public static StftPreview ParseDynamicFull(StructuredPreviewResponse preview)
    {
        if (preview.Output is not { } output || output.ValueKind != JsonValueKind.Object ||
            !output.TryGetProperty("kind", out var kind) || kind.GetString() != "time_frequency" ||
            preview.ChannelOrder.Count != 1)
            throw new InvalidOperationException("STFT 全量结果不是单通道时频结果。");
        if (preview.Windows.Count == 0)
            throw new InvalidOperationException("STFT 全量结果没有可用动态窗口。");

        RequireUnit(preview.AxisMetadata, "time_center_s", "s");
        RequireUnit(preview.AxisMetadata, "frequency_hz", "Hz");
        RequireUnit(preview.ArrayMetadata, "power_db", "dB re 1 uV^2/Hz");
        var innerTimes = ReadAxis(preview.Axes, "time_center_s");
        var frequencies = ReadAxis(preview.Axes, "frequency_hz");
        if (!preview.Arrays.TryGetValue("power_db", out var matrix) || matrix.ValueKind != JsonValueKind.Array ||
            matrix.GetArrayLength() != preview.Windows.Count)
            throw new InvalidOperationException("STFT 动态矩阵的窗口维度不一致。");

        var columnsByKey = new Dictionary<double, (double Time, double?[] Row, bool HasFinite)>();
        var rangeStart = double.PositiveInfinity;
        var rangeEnd = double.NegativeInfinity;

        for (var windowIndex = 0; windowIndex < preview.Windows.Count; windowIndex++)
        {
            var window = preview.Windows[windowIndex];
            if (window.ValueKind != JsonValueKind.Object ||
                !window.TryGetProperty("start_s", out var startEl) || !startEl.TryGetDouble(out var startSeconds) ||
                !window.TryGetProperty("end_s", out var endEl) || !endEl.TryGetDouble(out var endSeconds))
                continue;
            if (!double.IsFinite(startSeconds) || !double.IsFinite(endSeconds) || endSeconds <= startSeconds)
                continue;
            rangeStart = Math.Min(rangeStart, startSeconds);
            rangeEnd = Math.Max(rangeEnd, endSeconds);

            var windowMatrix = matrix[windowIndex];
            if (windowMatrix.ValueKind != JsonValueKind.Array || windowMatrix.GetArrayLength() != innerTimes.Length)
                throw new InvalidOperationException("STFT 窗口功率矩阵的时间维度与后端时间轴不一致。");

            var state = Text(window, "state");
            var windowUsable = state is "Complete" or "Partial";
            var windowDuration = endSeconds - startSeconds;

            for (var timeIndex = 0; timeIndex < innerTimes.Length; timeIndex++)
            {
                var relTime = innerTimes[timeIndex];
                if (relTime > windowDuration + 1e-6) continue;
                var absTime = startSeconds + relTime;
                var key = Math.Round(absTime, 9);
                var rowEl = windowMatrix[timeIndex];
                if (rowEl.ValueKind != JsonValueKind.Array || rowEl.GetArrayLength() != frequencies.Length)
                    throw new InvalidOperationException("STFT 功率矩阵的频率维度与后端频率轴不一致。");

                var row = new double?[frequencies.Length];
                var hasFinite = false;
                if (windowUsable)
                {
                    var freqIndex = 0;
                    foreach (var cell in rowEl.EnumerateArray())
                    {
                        if (cell.ValueKind == JsonValueKind.Number && cell.TryGetDouble(out var value) && double.IsFinite(value))
                        {
                            row[freqIndex] = value;
                            hasFinite = true;
                        }
                        else if (cell.ValueKind != JsonValueKind.Null)
                            throw new InvalidOperationException("STFT 功率矩阵包含非数值单元。");
                        freqIndex++;
                    }
                }

                if (!columnsByKey.TryGetValue(key, out var existing) || (!existing.HasFinite && hasFinite))
                    columnsByKey[key] = (absTime, row, hasFinite);
            }
        }

        if (columnsByKey.Count == 0)
            throw new InvalidOperationException("STFT 全量结果没有可显示的时间列。");

        var ordered = columnsByKey.Values.OrderBy(item => item.Time).ToArray();
        var fullRange = preview.ActualRange ?? preview.RequestedRange ??
            (double.IsFinite(rangeStart) && double.IsFinite(rangeEnd) && rangeEnd > rangeStart
                ? new TimeRange(rangeStart, rangeEnd)
                : new TimeRange(ordered[0].Time, ordered[^1].Time));
        return BuildPreview(
            ordered.Select(item => item.Time).ToArray(),
            frequencies,
            ordered.Select(item => item.Row).ToArray(),
            fullRange);
    }

    public static StftPreview FromWindow(DynamicWindowResponse response)
    {
        if (response.State != "ready" || response.Result is not { } result ||
            result.State != "ready" || result.OutputKind != "time_frequency" || result.Quality != "clean" || response.Quality != "clean" ||
            result.Axes is null || result.AxisUnits is null || result.Arrays is null || result.ArrayUnits is null ||
            response.Range is not { } range)
            throw new InvalidOperationException("STFT 按需窗口不是可显示的时频结果。");
        return ParseWindowData(result.Axes, result.Arrays, result.AxisUnits, result.ArrayUnits,
            result.Provenance, range.StartSeconds, range.EndSeconds);
    }

    public static StftPreview FromReviewWindow(WindowPreviewResponse response)
    {
        if (response.Status != "available" || response.Window is not { WindowState: "ready", QualityStatus: "clean" } ||
            response.Output is not { ValueKind: JsonValueKind.Object } output || Text(output, "kind") != "time_frequency" ||
            response.Quality is not { ValueKind: JsonValueKind.Object } quality ||
            Text(quality, "status") != "clean" || Text(quality, "state") != "ready" ||
            response.Axes is null || response.Arrays is null || response.AxisMetadata is null || response.ArrayMetadata is null ||
            response.WindowStartSeconds is not { } start || response.WindowEndSeconds is not { } end)
            throw new InvalidOperationException("STFT 回溯窗口不是可显示的时频结果。");
        return ParseWindowData(response.Axes, response.Arrays,
            response.AxisMetadata.ToDictionary(item => item.Key, item => Text(item.Value, "unit")),
            response.ArrayMetadata.ToDictionary(item => item.Key, item => Text(item.Value, "unit")),
            response.Provenance, start, end);
    }

    private static StftPreview ParseWindowData(IReadOnlyDictionary<string, JsonElement> axes,
        IReadOnlyDictionary<string, JsonElement> arrays, IReadOnlyDictionary<string, string> axisUnits,
        IReadOnlyDictionary<string, string> arrayUnits, JsonElement? provenanceValue, double start, double end)
    {
        if (axes.Count != 2 || arrays.Count != 2 || axisUnits.Count != 2 || arrayUnits.Count != 2 ||
            axisUnits.GetValueOrDefault("time_center_s") != "s" ||
            axisUnits.GetValueOrDefault("frequency_hz") != "Hz" ||
            arrayUnits.GetValueOrDefault("power_linear") != "V^2/Hz" ||
            arrayUnits.GetValueOrDefault("power_db") != "dB re 1 uV^2/Hz")
            throw new InvalidOperationException("STFT 按需窗口的轴或功率单位不符合展示契约。");
        if (!axes.TryGetValue("time_center_s", out var timesAxis) ||
            !axes.TryGetValue("frequency_hz", out var frequencyAxis) ||
            !arrays.TryGetValue("power_linear", out var linearMatrix) ||
            !arrays.TryGetValue("power_db", out var matrix) ||
            linearMatrix.ValueKind != JsonValueKind.Array || matrix.ValueKind != JsonValueKind.Array)
            throw new InvalidOperationException("STFT 按需窗口缺少时频轴或功率矩阵。");
        if (provenanceValue is not { ValueKind: JsonValueKind.Object } provenance ||
            Text(provenance, "preprocessing_scope") != "bounded_window_with_finite_context" ||
            Text(provenance, "inner_time_axis") != "relative_window_time_center_s" ||
            Text(provenance, "analysis_state") is not ("Partial" or "Complete"))
            throw new InvalidOperationException("STFT 按需窗口缺少有限上下文预处理或时间轴 provenance。");
        var times = ReadAxis(new Dictionary<string, JsonElement> { ["time_center_s"] = timesAxis }, "time_center_s");
        var frequencies = ReadAxis(new Dictionary<string, JsonElement> { ["frequency_hz"] = frequencyAxis }, "frequency_hz");
        if (!double.IsFinite(start) || !double.IsFinite(end) || start < 0 || end <= start)
            throw new InvalidOperationException("STFT 按需窗口范围无效。");
        if (matrix.GetArrayLength() != times.Length)
            throw new InvalidOperationException("STFT 按需窗口矩阵的时间维度不一致。");
        ValidateMatrix(linearMatrix, times.Length, frequencies.Length, "STFT 线性功率矩阵");
        var windowDuration = end - start;
        if (times.Any(time => time < 0 || time > windowDuration))
            throw new InvalidOperationException("STFT 按需窗口的内层时间轴超出窗口范围。");
        var absoluteTimes = times.Select(time => time + start).ToArray();
        return BuildPreview(absoluteTimes, frequencies, matrix, new TimeRange(start, end));
    }

    private static StftPreview ParseCore(StructuredPreviewResponse preview, int? windowIndex)
    {
        if (preview.Output is not { } output || output.ValueKind != JsonValueKind.Object ||
            !output.TryGetProperty("kind", out var kind) || kind.GetString() != "time_frequency" ||
            preview.ChannelOrder.Count != 1)
            throw new InvalidOperationException("STFT 预览不是单通道时频结果。");

        if (windowIndex is null && preview.Windows.Count != 0)
            throw new InvalidOperationException("STFT 静态预览包含动态窗口。");
        if (windowIndex is int index && (index < 0 || index >= preview.Windows.Count))
            throw new InvalidOperationException("STFT 动态窗口索引超出范围。");

        RequireUnit(preview.AxisMetadata, "time_center_s", "s");
        RequireUnit(preview.AxisMetadata, "frequency_hz", "Hz");
        RequireUnit(preview.ArrayMetadata, "power_db", "dB re 1 uV^2/Hz");
        var times = ReadAxis(preview.Axes, "time_center_s");
        var frequencies = ReadAxis(preview.Axes, "frequency_hz");
        if (!preview.Arrays.TryGetValue("power_db", out var matrix) || matrix.ValueKind != JsonValueKind.Array)
            throw new InvalidOperationException("STFT 缺少功率矩阵。");
        TimeRange requestedRange;
        if (windowIndex is int selectedIndex)
        {
            if (matrix.GetArrayLength() != preview.Windows.Count ||
                matrix[selectedIndex].ValueKind != JsonValueKind.Array)
                throw new InvalidOperationException("STFT 动态矩阵的窗口维度不一致。");
            var window = preview.Windows[selectedIndex];
            if (window.ValueKind != JsonValueKind.Object ||
                !window.TryGetProperty("state", out var state) || state.GetString() != "Complete" ||
                !window.TryGetProperty("start_s", out var start) || !start.TryGetDouble(out var startSeconds) ||
                !window.TryGetProperty("end_s", out var end) || !end.TryGetDouble(out var endSeconds))
                throw new InvalidOperationException("STFT 当前动态窗口没有完整结果。");
            matrix = matrix[selectedIndex];
            times = times.Select(time => time + startSeconds).ToArray();
            requestedRange = new TimeRange(startSeconds, endSeconds);
        }
        else
            requestedRange = preview.RequestedRange ?? throw new InvalidOperationException("STFT 缺少请求分析范围。");
        if (
            matrix.GetArrayLength() != times.Length)
            throw new InvalidOperationException("STFT 功率矩阵的时间维度与后端时间轴不一致。");

        return BuildPreview(times, frequencies, matrix, requestedRange);
    }

    internal static StftPreview FromLiveSpectrum(JsonElement payload, TimeRange range, int samplingRateHz)
    {
        var axes = new Dictionary<string, JsonElement>
        {
            ["time_s"] = payload.GetProperty("times_s"),
            ["frequency_hz"] = payload.GetProperty("frequencies_hz"),
        };
        var times = ReadAxis(axes, "time_s");
        var frequencies = ReadAxis(axes, "frequency_hz");
        var matrix = payload.GetProperty("values");
        if (times[0] < range.StartSeconds || times[^1] >= range.EndSeconds || frequencies[0] < 0 ||
            frequencies[^1] > samplingRateHz / 2d || matrix.GetArrayLength() != times.Length)
            throw new InvalidOperationException("实时 STFT 轴超出窗口、奈奎斯特频率或矩阵边界。");
        return BuildPreview(times, frequencies, matrix, range);
    }

    private static StftPreview BuildPreview(double[] times, double[] frequencies, JsonElement matrix, TimeRange requestedRange)
    {
        var rows = new double?[times.Length][];
        var minimum = double.PositiveInfinity;
        var maximum = double.NegativeInfinity;
        var timeIndex = 0;
        foreach (var row in matrix.EnumerateArray())
        {
            if (row.ValueKind != JsonValueKind.Array || row.GetArrayLength() != frequencies.Length)
                throw new InvalidOperationException("STFT 功率矩阵的频率维度与后端频率轴不一致。");
            rows[timeIndex] = new double?[frequencies.Length];
            var frequencyIndex = 0;
            foreach (var cell in row.EnumerateArray())
            {
                if (cell.ValueKind == JsonValueKind.Number && cell.TryGetDouble(out var value) && double.IsFinite(value))
                {
                    rows[timeIndex][frequencyIndex] = value;
                    minimum = Math.Min(minimum, value);
                    maximum = Math.Max(maximum, value);
                }
                else if (cell.ValueKind != JsonValueKind.Null)
                    throw new InvalidOperationException("STFT 功率矩阵包含非数值单元。");
                frequencyIndex++;
            }
            timeIndex++;
        }
        if (!double.IsFinite(minimum))
            throw new InvalidOperationException("STFT 范围内没有可显示的有效功率单元。");
        return new StftPreview(times, frequencies, rows, minimum, maximum, requestedRange);
    }

    private static StftPreview BuildPreview(double[] times, double[] frequencies, double?[][] rows, TimeRange requestedRange)
    {
        var finite = rows.SelectMany(row => row).Where(value => value is double number && double.IsFinite(number)).Select(value => value!.Value).ToArray();
        if (finite.Length == 0) throw new InvalidOperationException("STFT 历史没有可显示的有效功率单元。");
        return new StftPreview(times, frequencies, rows, finite.Min(), finite.Max(), requestedRange);
    }

    private static string Text(JsonElement value, string name) =>
        value.ValueKind == JsonValueKind.Object && value.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.String
            ? item.GetString() ?? "" : "";

    private static void ValidateMatrix(JsonElement matrix, int timeCount, int frequencyCount, string label)
    {
        if (matrix.GetArrayLength() != timeCount)
            throw new InvalidOperationException($"{label}的时间维度不一致。");
        foreach (var row in matrix.EnumerateArray())
        {
            if (row.ValueKind != JsonValueKind.Array || row.GetArrayLength() != frequencyCount ||
                row.EnumerateArray().Any(cell => cell.ValueKind != JsonValueKind.Number ||
                    !cell.TryGetDouble(out var value) || !double.IsFinite(value)))
                throw new InvalidOperationException($"{label}包含无效数值或 shape。");
        }
    }

    private static double[] ReadAxis(IReadOnlyDictionary<string, JsonElement> axes, string key)
    {
        if (!axes.TryGetValue(key, out var axis) || axis.ValueKind != JsonValueKind.Array || axis.GetArrayLength() == 0)
            throw new InvalidOperationException($"STFT 缺少 {key} 轴。");
        var values = axis.EnumerateArray().Select(value =>
            value.ValueKind == JsonValueKind.Number && value.TryGetDouble(out var number) && double.IsFinite(number)
                ? number : throw new InvalidOperationException($"STFT {key} 轴包含无效坐标。")).ToArray();
        if (values.Zip(values.Skip(1)).Any(pair => pair.First >= pair.Second))
            throw new InvalidOperationException($"STFT {key} 轴未严格递增。");
        if (values.Length > 2)
        {
            var step = values[1] - values[0];
            if (values.Zip(values.Skip(1)).Any(pair => Math.Abs((pair.Second - pair.First) - step) > Math.Max(1e-6, step * 1e-5)))
                throw new InvalidOperationException($"STFT {key} 轴不等间距，无法按等宽格子展示。");
        }
        return values;
    }

    private static void RequireUnit(IReadOnlyDictionary<string, JsonElement> metadata, string key, string unit)
    {
        if (!metadata.TryGetValue(key, out var item) || item.ValueKind != JsonValueKind.Object ||
            !item.TryGetProperty("unit", out var declared) || declared.GetString() != unit)
            throw new InvalidOperationException($"STFT {key} 单位与显示契约不符。");
    }
}
