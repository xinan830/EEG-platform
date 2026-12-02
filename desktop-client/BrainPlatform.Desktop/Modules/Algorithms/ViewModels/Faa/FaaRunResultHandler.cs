using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Catalog;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Shared;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Faa;

internal sealed class FaaRunResultHandler : IAlgorithmRunResultHandler
{
    public string AlgorithmId => "faa";
    public bool SupportsNotch => true;
    public bool SupportsOnDemandWindows =>
        OfflineAnalysisAvailability.IsOnDemandEnabled(AlgorithmId, enabledByDefault: true);

    public void ApplyWindowResult(AlgorithmListViewModel catalog, DynamicWindowResponse response) =>
        _ = FaaResultPreview.FromWindow(response);

    public void ApplyConfigFields(IDictionary<string, object?> payload, string channel, string? secondaryChannel) =>
        payload["f4_channel"] = secondaryChannel;

    public AlgorithmRunParameters ParseParameters(AlgorithmRunInputs inputs)
    {
        var (left, right) = FaaSources.Select(inputs.Channels, inputs.Montage);
        if (inputs.SamplingRateHz is not > 100)
            throw new InvalidOperationException("FAA 固定 1–50 Hz 预处理需要高于 100 Hz 的采样率。");
        return new(
            FrequencyBand: new AlgorithmRunConfiguration.FrequencyBand(1d, 50d),
            F4Channel: right,
            PrimaryChannel: left,
            NotchHz: AlgorithmRunConfiguration.ParseNotchFrequency(inputs.NotchFrequency));
    }

    public Task ApplyAsync(AlgorithmListViewModel catalog, AnalysisRunResponse run, bool dynamic,
        double? preservedDynamicCursorSeconds)
    {
        catalog.SetStructuredPreviewTextForModule("额叶 Alpha 不对称性由后端按 F3/F4 成对 Alpha 功率计算；WPF 仅展示后端返回的结果、通道、质量和动态窗口证据。");
        if (dynamic)
        {
            ApplyDynamicWindows(catalog, run);
            if (preservedDynamicCursorSeconds is double cursorSeconds)
                catalog.SeekDynamicPreviewSecondsForModule(cursorSeconds);
        }
        return Task.CompletedTask;
    }

    internal static void ApplyDynamicWindows(AlgorithmListViewModel catalog, AnalysisRunResponse run)
    {
        var preview = FaaResultPreview.Parse(run.ResultSummary);
        var points = preview is { IsDynamic: true } ? preview.DynamicPoints : [];
        var rows = points.Select(point => new DynamicWindowRow(point.StartSeconds, point.EndSeconds,
            AlgorithmResultFormatter.FormatWindowStateForDisplay(point.State),
            AlgorithmResultFormatter.FormatQualityReasonForDisplay(point.Quality), point.Failure));
        catalog.SetDynamicResultWindows(rows, points.FirstOrDefault(point => point.IsComplete)?.EndSeconds ?? 0);
    }
}
