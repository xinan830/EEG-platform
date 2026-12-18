using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;

public partial class SourceCortexWebViewControl
{
    private IndividualSourceSession? IndividualSession =>
        DataContext is ReviewAnalysisCardViewModel card && !card.SourceLocalizationAnalysis.IsStale
            ? card.SourceLocalizationAnalysis.Individual : null;

    private CancellationTokenSource? individualCancellation;
    private string? individualId;

    private void CancelIndividual() => individualCancellation?.Cancel();

    private void HandleIndividual(string type, JsonElement message)
    {
        var id = message.GetProperty("id").GetString();
        if (!Guid.TryParse(id, out _)) return;
        if (type == "cancelIndividual")
        {
            if (individualId == id) CancelIndividual();
            return;
        }
        var digest = message.GetProperty("digest").GetString();
        var snapshot = message.GetProperty("snapshot").GetString();
        if (digest is not { Length: 64 } || !Guid.TryParse(snapshot, out _)) return;
        _ = RunIndividualAsync(id!, digest, snapshot,
            type == "registerMri" ? message.GetProperty("grid").Clone() : null);
    }

    private async Task RunIndividualAsync(string id, string digest, string snapshot, JsonElement? grid)
    {
        CancelIndividual();
        using var owner = new CancellationTokenSource();
        individualCancellation = owner;
        individualId = id;
        string? error = null;
        object? result = null;
        try
        {
            var session = IndividualSession ?? throw new InvalidOperationException("分析输入已失效，请刷新。");
            result = grid is { } input ? await session.RegisterAsync(snapshot, input, owner.Token)
                : await session.RunAsync(snapshot, digest, Response, owner.Token);
        }
        catch (OperationCanceledException) { error = "已取消个体重算。"; }
        catch (AlgorithmApiException ex) { error = ex.Message; }
        catch (InvalidOperationException ex) { error = ex.Message; }
        catch (Exception) { error = grid.HasValue ? "配准失败，请检查本机服务与 T1 影像。" : "个体模型求解失败，请检查服务与模型。"; }
        finally
        {
            if (ReferenceEquals(individualCancellation, owner)) individualCancellation = null;
        }
        if (!IsLoaded || owner.IsCancellationRequested || individualId != id) return;
        if (IndividualSession?.Snapshot != snapshot) result = null;
        try
        {
            if (WebView.CoreWebView2?.Source == ViewerUrl)
                WebView.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(
                    new { type = "individualResult", id, snapshot, result, error }));
        }
        catch (InvalidOperationException) when (!IsLoaded) { }
    }
}
