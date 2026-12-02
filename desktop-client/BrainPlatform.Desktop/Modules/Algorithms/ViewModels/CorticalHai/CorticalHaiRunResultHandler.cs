namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

internal sealed class CorticalHaiRunResultHandler : IAlgorithmRunResultHandler
{
    public string AlgorithmId => "cortical_hai";
    public bool UsesDynamicScalarSeries => false;
    public bool SupportsNotch => true;
    public bool SupportsOnDemandWindows => true;

    public AlgorithmRunParameters ParseParameters(AlgorithmRunInputs inputs)
    {
        var sources = CorticalHaiSources.Select(inputs.Channels, inputs.Montage);
        return new(PrimaryChannel: sources[0], NotchHz: AlgorithmRunConfiguration.ParseNotchFrequency(inputs.NotchFrequency));
    }

    public void ApplyConfigFields(IDictionary<string, object?> payload, string channel, string? secondaryChannel) { }

    public void ApplyWindowResult(AlgorithmListViewModel catalog, DynamicWindowResponse response)
    {
        if (response.Result?.Arrays is not { } arrays || response.Range is not { } range) return;
        CorticalHaiProjection.Read(arrays, range.StartSeconds, range.EndSeconds, response.Quality ?? "unavailable",
            CorticalHaiProjection.ReadSources(response.Result.Provenance));
    }

    public Task ApplyAsync(AlgorithmListViewModel catalog, AnalysisRunResponse run, bool dynamic,
        double? preservedDynamicCursorSeconds)
    {
        catalog.SetStructuredPreviewTextForModule("1/f 与 HAI 使用同一共享预处理来源；各通道独立质量门，后枕合并谱使用共同干净时间。");
        if (dynamic && run.ResultSummary is { } summary && summary.TryGetProperty("structured", out var structured) &&
            structured.TryGetProperty("windows", out var windows))
        {
            var rows = windows.EnumerateArray().Select(window => new DynamicWindowRow(
                window.GetProperty("start_s").GetDouble(), window.GetProperty("end_s").GetDouble(),
                window.GetProperty("state").GetString() ?? "Unavailable",
                window.GetProperty("quality").GetString() ?? "unavailable", "")).ToArray();
            catalog.SetDynamicResultWindows(rows, preservedDynamicCursorSeconds ?? rows.FirstOrDefault()?.EndSeconds ?? 0);
        }
        return Task.CompletedTask;
    }
}
