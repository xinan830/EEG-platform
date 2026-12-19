using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class RecordingReviewView
{
    private RecordingReviewViewModel? subscribedLinkViewModel;

    private void AttachLinkDialogTrigger(RecordingReviewViewModel? viewModel)
    {
        if (ReferenceEquals(subscribedLinkViewModel, viewModel)) return;
        if (subscribedLinkViewModel is not null)
            subscribedLinkViewModel.LinkDialogRequested -= OnLinkDialogRequested;
        subscribedLinkViewModel = viewModel;
        if (subscribedLinkViewModel is not null)
            subscribedLinkViewModel.LinkDialogRequested += OnLinkDialogRequested;
    }

    private void OnLinkDialogRequested(string sourcePanelId) => OpenAnalysisLinkDialog(sourcePanelId);

    private void OnOpenAnalysisLinkClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null || !ViewModel.IsCrossPanelLinkingEnabled) return;
        var sourceId = ViewModel.OpenAnalysisSlots.FirstOrDefault(s => s.IsFocused)?.SourceAlgorithmId
            ?? ViewModel.OpenAnalysisSlots.FirstOrDefault()?.SourceAlgorithmId;
        if (sourceId is not null)
            OpenAnalysisLinkDialog(sourceId);
    }

    private void OpenAnalysisLinkDialog(string sourcePanelId)
    {
        if (ViewModel is null || !ViewModel.IsCrossPanelLinkingEnabled) return;
        var vm = new AnalysisLinkDialogViewModel(ViewModel, sourcePanelId);
        var dialog = new AnalysisLinkDialog(vm) { Owner = Window.GetWindow(this) };
        dialog.ShowDialog();
    }

    private void OnComparisonMenuClick(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { ContextMenu: { } menu } btn) return;
        menu.PlacementTarget = btn;
        menu.Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom;
        menu.DataContext = DataContext;
        menu.IsOpen = true;
    }

    private void OnFreezeSideAClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null || !ViewModel.IsComparisonWorkbenchEnabled) return;
        try { ViewModel.ComparisonWorkbench.FreezeSideA(ViewModel.CaptureFrozenComparisonSide("基线 A")); }
        catch (InvalidOperationException ex) { MessageBox.Show(ex.Message, "无法固定快照"); }
    }

    private void OnFreezeSideBClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null || !ViewModel.IsComparisonWorkbenchEnabled) return;
        try { ViewModel.ComparisonWorkbench.FreezeSideB(ViewModel.CaptureFrozenComparisonSide("对照 B")); }
        catch (InvalidOperationException ex) { MessageBox.Show(ex.Message, "无法固定快照"); }
    }

    private void OnOpenComparisonWorkbenchClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null || !ViewModel.IsComparisonWorkbenchEnabled) return;
        var win = new ComparisonWorkbenchWindow(ViewModel.ComparisonWorkbench) { Owner = Window.GetWindow(this) };
        win.Show();
    }
}
