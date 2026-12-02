using System.ComponentModel;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

public sealed class CorticalHaiDetailViewModel : AlgorithmSpecificDetailViewModel
{
    private long revision;
    private string? loadedRunId;
    private CancellationTokenSource? loading;
    public CorticalHaiPresentation Results { get; } = new();

    internal CorticalHaiDetailViewModel(AlgorithmListViewModel catalog) : base(catalog, "cortical_hai")
    {
        catalog.Disposing += Cancel;
        Refresh();
    }

    protected override void OnCatalogPropertyChanged(object? sender, PropertyChangedEventArgs args)
    {
        base.OnCatalogPropertyChanged(sender, args);
        if (args.PropertyName is nameof(AlgorithmListViewModel.LastRun) or nameof(AlgorithmListViewModel.BackgroundFullRun)
            or nameof(AlgorithmListViewModel.SelectedAlgorithm) or nameof(AlgorithmListViewModel.DisplayedAnalysisWindow))
            Refresh();
        else if (args.PropertyName == nameof(AlgorithmListViewModel.DynamicPreviewCursorSeconds))
            Results.SetCursor(Catalog.DynamicPreviewCursorSeconds);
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
        if (run is { Status: "completed", ScientificVersion: "official-cortical-hai-v1" })
        {
            if (loadedRunId != run.RunId) _ = LoadAsync(run.RunId);
            else Results.SetCursor(Catalog.IsDynamicMode ? Catalog.DynamicPreviewCursorSeconds : double.MaxValue);
        }
        else if (Catalog.DisplayedAnalysisWindow is { State: "ready" or "partial", Result.Arrays: not null, Range: not null } window)
        {
            Cancel();
            Results.Apply(CorticalHaiProjection.Read(window.Result.Arrays, window.Range.StartSeconds, window.Range.EndSeconds,
                window.Quality ?? "unavailable", CorticalHaiProjection.ReadSources(window.Result.Provenance)));
        }
        else
        {
            Cancel();
            Results.Clear(run?.Error?.Message ?? "尚无可用结果");
        }
    }

    private async Task LoadAsync(string runId)
    {
        Cancel();
        var expected = revision;
        loadedRunId = runId;
        Results.Clear("正在加载皮质/快慢波结果…");
        var cancellation = loading = new CancellationTokenSource();
        try
        {
            var preview = await Catalog.Client.GetStructuredPreviewAsync(runId, 1_000_000, cancellation.Token);
            if (expected != revision || Catalog.SelectedAlgorithm?.Id != AlgorithmId) return;
            Results.LoadFull(preview, Catalog.IsDynamicMode ? Catalog.DynamicPreviewCursorSeconds : double.MaxValue);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
        catch (Exception exception)
        {
            if (expected != revision) return;
            loadedRunId = null;
            Results.Clear("皮质/快慢波结果加载失败");
            DesktopLog.Warning($"cortical_hai_result_load_failed run={runId} {exception.Message}");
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
