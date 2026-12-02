using System.ComponentModel;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;

public sealed class IndividualizedMetricDetailViewModel : AlgorithmSpecificDetailViewModel
{
    private long revision;
    private string? loadedRunId;
    private CancellationTokenSource? loading;
    public IndividualizedMetricPresentation Results { get; }

    internal IndividualizedMetricDetailViewModel(AlgorithmListViewModel catalog, string id) : base(catalog, id)
    {
        Results = new(id);
        catalog.Disposing += Cancel;
        Refresh();
    }

    protected override void OnCatalogPropertyChanged(object? sender, PropertyChangedEventArgs args)
    {
        base.OnCatalogPropertyChanged(sender, args);
        if (args.PropertyName is nameof(AlgorithmListViewModel.LastRun) or nameof(AlgorithmListViewModel.BackgroundFullRun)
            or nameof(AlgorithmListViewModel.SelectedAlgorithm) or nameof(AlgorithmListViewModel.DisplayedAnalysisWindow)) Refresh();
        else if (args.PropertyName == nameof(AlgorithmListViewModel.DynamicPreviewCursorSeconds)) Results.SetCursor(Catalog.DynamicPreviewCursorSeconds);
    }

    private void Refresh()
    {
        if (Catalog.SelectedAlgorithm?.Id != AlgorithmId)
        {
            Cancel();
            Results.Clear();
            return;
        }
        var run = CompletedBackgroundFullRun ?? Catalog.LastRun;
        if (run is { Status: "completed" } && run.ScientificVersion == IndividualizedMetricProjection.Version(AlgorithmId))
        {
            if (loadedRunId != run.RunId) _ = LoadAsync(run.RunId);
            else Results.SetCursor(Catalog.IsDynamicMode ? Catalog.DynamicPreviewCursorSeconds : double.MaxValue);
        }
        else if (Catalog.DisplayedAnalysisWindow is { Result.Arrays: not null, Range: not null } window &&
                 window.Result.Provenance is { } provenance && provenance.ValueKind == System.Text.Json.JsonValueKind.Object)
        {
            Cancel();
            Results.Apply(IndividualizedMetricProjection.Read(AlgorithmId, window.Result.Arrays,
                window.Range.StartSeconds, window.Range.EndSeconds, window.Quality ?? "unavailable",
                CorticalHai.CorticalHaiProjection.ReadSources(provenance), provenance));
        }
        else
        {
            Cancel();
            Results.Clear(run?.Error?.Message ?? "等待结果");
        }
    }

    private async Task LoadAsync(string runId)
    {
        Cancel();
        var expected = revision;
        loadedRunId = runId;
        Results.Clear("正在加载全段结果…");
        var cancellation = loading = new CancellationTokenSource();
        try
        {
            var response = await Catalog.Client.GetStructuredPreviewAsync(runId, 1_000_000, cancellation.Token);
            if (expected != revision || Catalog.SelectedAlgorithm?.Id != AlgorithmId) return;
            Results.LoadFull(response, Catalog.IsDynamicMode ? Catalog.DynamicPreviewCursorSeconds : double.MaxValue);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
        catch (Exception exception)
        {
            if (expected != revision) return;
            loadedRunId = null;
            Results.Clear("结果加载失败");
            DesktopLog.Warning($"individualized_result_load_failed algorithm={AlgorithmId} run={runId} {exception.Message}");
        }
    }

    private void Cancel()
    {
        revision++;
        loading?.Cancel();
        loading?.Dispose();
        loading = null;
        loadedRunId = null;
    }
}
