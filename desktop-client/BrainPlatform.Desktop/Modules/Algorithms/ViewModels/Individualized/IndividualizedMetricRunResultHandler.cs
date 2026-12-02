namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;

internal sealed class IndividualizedMetricRunResultHandler(string id) : IAlgorithmRunResultHandler
{
    public string AlgorithmId => id;
    public bool UsesDynamicScalarSeries => false;
    public bool SupportsNotch => true;
    public bool SupportsOnDemandWindows => true;
    public AlgorithmRunParameters ParseParameters(AlgorithmRunInputs inputs)
    {
        var sources = CorticalHai.CorticalHaiSources.Select(inputs.Channels, inputs.Montage);
        return new(PrimaryChannel: sources[0], NotchHz: AlgorithmRunConfiguration.ParseNotchFrequency(inputs.NotchFrequency));
    }
    public void ApplyConfigFields(IDictionary<string, object?> payload, string channel, string? secondaryChannel) { }
    public void ApplyWindowResult(AlgorithmListViewModel catalog, DynamicWindowResponse response) { }
    public Task ApplyAsync(AlgorithmListViewModel catalog, AnalysisRunResponse run, bool dynamic, double? preservedDynamicCursorSeconds)
    {
        catalog.SetStructuredPreviewTextForModule("采用后端锁定 IAPF 与顺序状态；先验、预热和无效窗口不显示为测量值。");
        if (dynamic && run.ResultSummary is { } summary && summary.TryGetProperty("structured", out var structured) &&
            structured.TryGetProperty("windows", out var windows))
        {
            var rows = windows.EnumerateArray().Select(window => new DynamicWindowRow(
                window.GetProperty("start_s").GetDouble(), window.GetProperty("end_s").GetDouble(),
                window.GetProperty("state").GetString() ?? "Unavailable", window.GetProperty("quality").GetString() ?? "unavailable", "")).ToArray();
            catalog.SetDynamicResultWindows(rows, preservedDynamicCursorSeconds ?? rows.FirstOrDefault()?.EndSeconds ?? 0);
        }
        return Task.CompletedTask;
    }
}
