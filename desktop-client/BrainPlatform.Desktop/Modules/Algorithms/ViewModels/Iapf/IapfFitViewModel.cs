using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;

/// <summary>One panel owns its request generation and the current saved diagnostic.</summary>
public sealed class IapfFitViewModel : ObservableObject, IDisposable
{
    private CancellationTokenSource? cancellation;
    private long generation;
    private bool disposed;
    private string? requestKey;
    private IapfFitResponse? result;
    private string statusText = "尚无拟合诊断。";

    public IapfFitResponse? Result { get => result; private set => SetProperty(ref result, value); }
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string RoiBadgeText => Result?.Metadata is { RoiLabel: { Length: > 0 } label }
        ? $"后枕 ROI：{label}"
        : "后枕 ROI（Pz + Oz / 虚拟Oz）";
    public string DiagnosticText => Result?.Metadata is { } m
        ? $"{(string.IsNullOrWhiteSpace(m.RoiLabel) ? m.Channel : m.RoiLabel)} · {FormatNumber(m.ActualRange?.StartSeconds)}–{FormatNumber(m.ActualRange?.EndSeconds, " s")} · " +
          $"采用：{(m.AdoptedSource == "peak" ? "Gaussian 峰值" : m.AdoptedSource == "cog" ? "CoG 回退（非检出峰）" : "不可用")}" +
          $"{(m.AdoptedValueHz is double adopted && double.IsFinite(adopted) ? $" {adopted:0.###} Hz" : "")}\n" +
          $"R²={FormatNumber(m.ModelR2)} · MAE={FormatNumber(m.ModelMaeLog10, " log10")} · offset={FormatNumber(m.AperiodicOffsetLog10)} · exponent={FormatNumber(m.AperiodicExponent)}\n" +
          $"Peak={FormatNumber(m.PeakHz, " Hz")} · height={FormatNumber(m.PeakHeightLog10, " log10")} · sigma={FormatNumber(m.PeakSigmaHz, " Hz")} · CoG={FormatNumber(m.CogHz, " Hz")} · 差值={FormatNumber(m.CogMinusPeakHz, " Hz")}\n" +
          $"Alpha 残差占比={FormatNumber(m.AlphaResidualRatio)} · 峰诊断={m.PeakQuality} · specparam {m.SpecparamVersion ?? "--"}"
        : "";

    private static string FormatNumber(double? value, string suffix = "") =>
        value is double number && double.IsFinite(number) ? $"{number:0.###}{suffix}" : "--";

    public async Task LoadAsync(IAlgorithmClient client, AnalysisRunResponse run, double? cursorSeconds,
        string channel, double? windowEndSeconds)
    {
        if (disposed) return;
        var key = $"{run.RunId}|{run.RecordingId}|{channel}|{windowEndSeconds:R}|{(cursorSeconds is null ? "static" : "dynamic")}";
        if (requestKey == key) return;
        Clear("正在读取当前窗拟合…");
        requestKey = key;
        var revision = generation;
        var owner = cancellation = new CancellationTokenSource();
        try
        {
            var response = await client.GetIapfFitAsync(run.RunId, cursorSeconds, owner.Token);
            if (owner.IsCancellationRequested || generation != revision) return;
            if (response.Schema != "iapf-fit-v1" || response.RunId != run.RunId ||
                response.RecordingId != run.RecordingId || response.ScientificVersion != run.ScientificVersion ||
                run.ResultSummary is not { } summary ||
                !summary.TryGetProperty("implementation_identity", out var implementation) ||
                response.ImplementationIdentity != implementation.GetString() ||
                cursorSeconds is not null && windowEndSeconds is null && response.Metadata is not null ||
                (response.Metadata is { } metadata && (metadata.Channel != channel ||
                 windowEndSeconds is double end && (metadata.ActualRange is null || Math.Abs(metadata.ActualRange.EndSeconds - end) > 1e-5))))
                throw new InvalidOperationException("拟合诊断身份与当前窗口不一致。");
            ValidateCurves(response);
            Result = response;
            StatusText = response.Status == "not_reached" ? "尚未到达首个完整窗口。"
                : response.Status != "available" ? $"拟合不可用：{response.Reason}"
                : response.Metadata?.FitReason is { } reason ? $"拟合未采用：{reason}" : "拟合质量通过；R² 是拟合优度，不是准确率。";
        }
        catch (OperationCanceledException) when (owner.IsCancellationRequested) { }
        catch (Exception exception)
        {
            if (generation != revision || owner.IsCancellationRequested) return;
            Result = null;
            StatusText = $"拟合诊断不可用：{exception.Message}";
            requestKey = null;
        }
        finally
        {
            if (ReferenceEquals(cancellation, owner)) cancellation = null;
            owner.Dispose();
            if (generation == revision)
            {
                RaisePropertyChanged(nameof(DiagnosticText));
                RaisePropertyChanged(nameof(RoiBadgeText));
            }
        }
    }

    private static void ValidateCurves(IapfFitResponse response)
    {
        if (response.Status is not ("available" or "unavailable" or "not_reached") ||
            response.Axes is null || response.Arrays is null || response.AxisUnits is null || response.ArrayUnits is null ||
            response.Status == "available" && response.Metadata is null)
            throw new InvalidOperationException("拟合诊断状态或元数据缺失。");
        var expectedUnits = new Dictionary<string, string>
        {
            ["observed_frequency_hz"] = "Hz", ["fit_frequency_hz"] = "Hz",
            ["psd_v2_per_hz"] = "V^2/Hz", ["observed_log10_psd"] = "log10(V^2/Hz)",
            ["aperiodic_fit_log10"] = "log10(V^2/Hz)", ["model_fit_log10"] = "log10(V^2/Hz)",
            ["flattened_log10_psd"] = "log10(P/background)",
        };
        if (!response.Axes.Keys.ToHashSet().SetEquals(response.AxisUnits.Keys) ||
            !response.Arrays.Keys.ToHashSet().SetEquals(response.ArrayUnits.Keys) ||
            response.AxisUnits.Concat(response.ArrayUnits).Any(pair =>
                !expectedUnits.TryGetValue(pair.Key, out var unit) || unit != pair.Value) ||
            response.Axes.Values.Concat(response.Arrays.Values).Any(values => values is null))
            throw new InvalidOperationException("拟合曲线声明或单位不匹配。");
        if (response.Axes.Values.Concat(response.Arrays.Values).Sum(x => x.Length) > 2048 ||
            response.Axes.Values.Concat(response.Arrays.Values).SelectMany(x => x).Any(x => !double.IsFinite(x)))
            throw new InvalidOperationException("拟合曲线超出数量限制或含非有限值。");
        foreach (var axis in response.Axes.Values)
            if (axis.Zip(axis.Skip(1)).Any(pair => pair.Second <= pair.First))
                throw new InvalidOperationException("拟合频率轴必须严格递增。");
        var fitted = new[] { "model_fit_log10", "aperiodic_fit_log10", "flattened_log10_psd" };
        if (fitted.Any(response.Arrays.ContainsKey) && !fitted.All(response.Arrays.ContainsKey) ||
            response.Axes.ContainsKey("observed_frequency_hz") &&
            (!response.Arrays.ContainsKey("psd_v2_per_hz") || !response.Arrays.ContainsKey("observed_log10_psd")))
            throw new InvalidOperationException("拟合曲线组不完整。");
        if (response.Status != "available" && (response.Arrays.Count != 0 || response.Axes.Count != 0))
            throw new InvalidOperationException("不可用窗口不能携带曲线。");
        foreach (var (name, values) in response.Arrays)
        {
            var axis = name is "psd_v2_per_hz" or "observed_log10_psd"
                ? "observed_frequency_hz" : "fit_frequency_hz";
            if (!response.Axes.TryGetValue(axis, out var frequencies) || frequencies.Length != values.Length)
                throw new InvalidOperationException("拟合曲线与频率轴不匹配。");
        }
    }

    public void Clear(string message = "尚无当前窗拟合诊断。")
    {
        generation++;
        cancellation?.Cancel();
        cancellation = null;
        requestKey = null;
        Result = null;
        StatusText = message;
        RaisePropertyChanged(nameof(DiagnosticText));
        RaisePropertyChanged(nameof(RoiBadgeText));
    }

    public void ApplyWindow(DynamicWindowResponse? window, string channel)
    {
        if (disposed) return;
        var key = window is null ? null : $"window:{window.WindowId}|{channel}";
        if (key is not null && requestKey == key) return;
        Clear();
        if (window?.Result?.Evidence is not { ValueKind: JsonValueKind.Object } evidence ||
            !evidence.TryGetProperty("extensions", out var extensions) ||
            !extensions.TryGetProperty("iapf_fit", out var payload)) return;
        try
        {
            var metadata = payload.GetProperty("metadata").Deserialize<IapfFitMetadata>()
                ?? throw new InvalidOperationException("拟合元数据缺失。");
            if (window.Range is null || metadata.Channel != channel ||
                metadata.ActualRange is null ||
                Math.Abs(metadata.ActualRange.StartSeconds - window.Range.StartSeconds) > 1e-5 ||
                Math.Abs(metadata.ActualRange.EndSeconds - window.Range.EndSeconds) > 1e-5)
                throw new InvalidOperationException("按需拟合与当前通道或窗口不一致。");
            var response = new IapfFitResponse("iapf-fit-v1", window.WindowId, "", "", "", "available", null,
                metadata, payload.GetProperty("axes").Deserialize<Dictionary<string, double[]>>()!,
                payload.GetProperty("axis_units").Deserialize<Dictionary<string, string>>()!,
                payload.GetProperty("arrays").Deserialize<Dictionary<string, double[]>>()!,
                payload.GetProperty("array_units").Deserialize<Dictionary<string, string>>()!, null);
            ValidateCurves(response);
            Result = response;
            requestKey = key;
            StatusText = metadata.FitReason is { } reason ? $"拟合未采用：{reason}" : "按需窗口已保存拟合；R² 是拟合优度，不是准确率。";
            RaisePropertyChanged(nameof(DiagnosticText));
            RaisePropertyChanged(nameof(RoiBadgeText));
        }
        catch (Exception exception) when (exception is JsonException or InvalidOperationException or KeyNotFoundException)
        {
            StatusText = $"按需拟合诊断不可用：{exception.Message}";
        }
    }

    public void Dispose()
    {
        disposed = true;
        Clear();
    }
}
