using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    public ReviewPsdParameters PsdParameters { get; } = new();
    public PsdReviewAnalysisViewModel PsdAnalysis { get; } = new();
    public ICommand OpenPsdAnalysisCommand { get; private set; } = null!;

    private void InitializePsdAnalysis()
    {
        OpenPsdAnalysisCommand = new AsyncRelayCommand(() => OpenAnalysisAsync("psd"), ReportCommandError);
        PsdAnalysis.PropertyChanged += OnPsdPresentationChanged;
    }

    private void OnPsdPresentationChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive || GetOpenSlot("psd") is not { } psdSlot) return;
        if (e.PropertyName == nameof(PsdReviewAnalysisViewModel.SelectedChannel))
        {
            if (PsdAnalysis.IsUpdatingChannels) return;
            ReleaseEditedLink(psdSlot, channel: true);
            PsdAnalysis.RefreshDisplayedSpectrum();
        }
        if (e.PropertyName == nameof(PsdReviewAnalysisViewModel.SelectedTopomapBandId))
            ReleaseEditedLink(psdSlot);
        if (e.PropertyName == nameof(PsdReviewAnalysisViewModel.SelectedScope))
        {
            if (HasLockedWindow("psd") && !PsdAnalysis.IsWindowScopeSelected)
            {
                PsdAnalysis.SelectedScope = PsdReviewAnalysisViewModel.ScopeWindow;
                return;
            }
            if (PsdAnalysis.IsWindowScopeSelected && psdSlot.Binding is not null &&
                (psdSlot.CurrentWindow is null || psdSlot.Binding.RunId is not null))
                _ = psdSlot.Binding.LoadAtSecondsAsync(PositionSeconds);
            if (PsdAnalysis.IsTopomapSelected)
                psdSlot.PendingTopomap = RefreshPsdTopomapAsync(psdSlot);
        }
        if (e.PropertyName is nameof(PsdReviewAnalysisViewModel.SelectedView) or
            nameof(PsdReviewAnalysisViewModel.SelectedTopomapBandId))
        {
            if (PsdAnalysis.IsTopomapSelected)
            {
                if (PsdAnalysis.IsWindowScopeSelected && psdSlot.CurrentWindow is null && psdSlot.Binding?.RunId is not null)
                    _ = psdSlot.Binding.LoadAtSecondsAsync(PositionSeconds);
                else
                    psdSlot.PendingTopomap = RefreshPsdTopomapAsync(psdSlot);
            }
            else CancelTopomapRequest(psdSlot);
        }
        if (e.PropertyName == nameof(PsdReviewAnalysisViewModel.SelectedChannel) ||
            (!PsdAnalysis.IsTopomapSelected && e.PropertyName == nameof(PsdReviewAnalysisViewModel.SelectedTopomapBandId)))
            _ = NotifyLinkSourceChangedAsync("psd");
        if (e.PropertyName == nameof(PsdReviewAnalysisViewModel.SelectedScope) &&
            PsdAnalysis.IsSummaryScopeSelected && !PsdAnalysis.IsTopomapSelected)
            _ = NotifyLinkSourceChangedAsync("psd");
    }
}
