using System.Text.Json;
using System.Text.Json.Nodes;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private async Task RebindLinkedRunAsync(ReviewAnalysisCardViewModel slot)
    {
        slot.RebindCancellation?.Cancel();
        slot.ClearDispatchFailure();
        var saved = slot.UnlockedPsdRunRequest ?? slot.UnlockedRbpRunRequest ?? slot.UnlockedStftRunRequest;
        var source = saved ?? slot.ActiveRunRequest ?? slot.Coordinator.CurrentSnapshot?.ToRunRequest();
        var link = LinkCoordinator.GetTargetState(slot.AlgorithmId);
        using (LinkCoordinator.BeginProgrammaticSync())
        {
            if (slot.IsStale || link?.LockedWindow is null)
            {
                if (slot.AlgorithmId == "rbp") RbpAnalysis.UnlockWindow();
                if (slot.UnlockedPsdScope is { } scope) PsdAnalysis.SelectedScope = scope;
                slot.UnlockedPsdScope = null;
                slot.UnlockedPsdRunRequest = null;
                slot.UnlockedRbpRunRequest = null;
            }
            if (slot.UnlockedStftRunRequest is { } original && link?.FocusChannel is null)
            {
                if (original.Config.TryGetProperty("channel", out var ch) && ch.GetString() is { } previous &&
                    StftParameters.Channels.Contains(previous, StringComparer.OrdinalIgnoreCase))
                    StftParameters.Channel = previous;
                slot.UnlockedStftRunRequest = null;
            }
        }
        if (slot.IsStale || source is null)
        {
            if (!Preprocessing.AreScientificInputsBlocked)
                await PrepareSlotAsync(slot, analysisLifetime.Token);
            return;
        }

        // A newer link, close or scientific input revision retires this whole
        // operation, including catalogue and full-run loading before binding.
        slot.PreparationCancellation?.Cancel();
        using var request = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token);
        slot.RebindCancellation = request;
        var token = request.Token;
        var revision = slot.ConfigurationRevision;
        using var loading = slot.BeginLoading($"正在计算 {slot.CardHeaderTitle}…");
        try
        {
            await DetachSlotAsync(slot);
            if (token.IsCancellationRequested || slot.IsClosed || revision != slot.ConfigurationRevision ||
                LinkCoordinator.GetTargetState(slot.AlgorithmId) != link) return;
            await AttachPreparedRunAsync(slot, source, token);
            if (!token.IsCancellationRequested) slot.RaiseWindowStateChanged();
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (token.IsCancellationRequested || slot.IsClosed) return;
            slot.ReportDispatchFailure(ex.Message);
            throw;
        }
        finally
        {
            if (ReferenceEquals(slot.RebindCancellation, request)) slot.RebindCancellation = null;
        }
    }

    private Task AttachDefaultRunAsync(ReviewAnalysisCardViewModel slot, AnalysisRunRequest request,
        CancellationToken token) => slot.Coordinator.SupportsFullRunReview
            ? AttachFullRunSlotAsync(slot, request, token)
            : AttachOnDemandSlotAsync(slot, request, token);

    // Reapply the link to the freshly resolved montage and preprocessing, including the
    // request kept for unlink. A saved channel alone does not pin the time axis.
    private Task AttachPreparedRunAsync(ReviewAnalysisCardViewModel slot, AnalysisRunRequest request,
        CancellationToken token)
    {
        var link = LinkCoordinator.GetTargetState(slot.AlgorithmId);
        var window = link?.LockedWindow;
        if (slot.AlgorithmId == "stft" && (window is not null || link?.FocusChannel is not null))
        {
            var original = request;
            if (link?.FocusChannel is not null && slot.UnlockedStftRunRequest is { } previous &&
                previous.Config.TryGetProperty("channel", out var old) && old.GetString() is { } channel &&
                StftParameters.Channels.Contains(channel, StringComparer.OrdinalIgnoreCase))
                original = WithStftInput(request, channel);
            slot.UnlockedStftRunRequest = original;
            if (link?.FocusChannel is { } focus)
            {
                request = WithStftInput(request, focus);
                using (LinkCoordinator.BeginProgrammaticSync()) StftParameters.Channel = focus;
            }
            if (window is null) return AttachDefaultRunAsync(slot, request, token);
        }
        if (window is null || slot.AlgorithmId is not ("psd" or "stft" or "rbp"))
            return AttachDefaultRunAsync(slot, request, token);

        if (slot.AlgorithmId == "psd")
        {
            slot.UnlockedPsdRunRequest = request;
            slot.UnlockedPsdScope ??= PsdAnalysis.SelectedScope;
            using (LinkCoordinator.BeginProgrammaticSync()) PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
        }
        if (slot.AlgorithmId == "rbp")
        {
            slot.UnlockedRbpRunRequest = request;
            RbpAnalysis.LockWindow(window.StartSeconds, window.EndSeconds);
        }
        var linked = slot.AlgorithmId == "rbp"
            ? ReviewRbpLinkedWindowRequest.Create(request, window.StartSeconds, window.EndSeconds)
            : ReviewExactLinkedWindowRequest.Create(request, slot.AlgorithmId, window.StartSeconds, window.EndSeconds);
        return AttachOnDemandSlotAsync(slot, linked, token, window.EndSeconds);
    }

    private AnalysisRunRequest WithStftInput(AnalysisRunRequest source, string channel)
    {
        var selected = StftParameters.Channels.FirstOrDefault(c => string.Equals(c, channel, StringComparison.OrdinalIgnoreCase))
            ?? throw new InvalidOperationException($"联动通道 {channel} 不在当前 STFT 有效通道中。");
        var linked = ReviewExactLinkedWindowRequest.WithStftChannel(source, selected);
        if (analysisRecording is null || ResolveRequiredAnalysisMontage(analysisRecording) is not { } montage)
            return linked;

        var output = montage.Outputs.Single(o => o.Available && string.Equals(o.Id, selected, StringComparison.OrdinalIgnoreCase));
        var config = JsonNode.Parse(linked.Config.GetRawText())!.AsObject();
        config["analysis_montage_outputs"] = JsonSerializer.SerializeToNode(
            new[] { new { role = output.Role, output = output.Id, unit = output.Unit } });
        return linked with { Config = JsonSerializer.SerializeToElement(config) };
    }

    private void OnAnalysisConfigurationChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (loadingAnalysisParameters || LinkCoordinator.IsProgrammaticSyncActive || OpenAnalysisSlots.Count == 0) return;
        if (e.PropertyName is not (nameof(ReviewRbpParameters.Channel) or nameof(ReviewRbpParameters.Channels) or
            nameof(ReviewScalarParameters.Channel) or nameof(ReviewScalarParameters.SecondaryChannel) or
            nameof(ReviewScalarParameters.FrequencyMode) or
            nameof(ReviewStftParameters.Channel) or nameof(ReviewPsdParameters.Channels)))
            return;

        var matchingSlots = OpenAnalysisSlots.Where(slot =>
            ReferenceEquals(slot.Registration?.Configuration, sender) ||
            (slot.IsSpectralInspection && (ReferenceEquals(sender, PsdParameters) || ReferenceEquals(sender, RbpParameters))))
            .ToArray();
        if (e.PropertyName == nameof(ReviewStftParameters.Channel))
        {
            foreach (var slot in matchingSlots.Where(s => s.AlgorithmId is "rbp" or "stft"))
            {
                ReleaseEditedLink(slot, channel: true);
                if (slot.AlgorithmId == "stft") slot.UnlockedStftRunRequest = null;
            }
        }
        if (matchingSlots.Length > 0) InvalidateSlots(matchingSlots);
    }
}
