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
        openQualityWindow?.Close();
        openComparisonWindow?.Close();
        if (subscribedLinkViewModel is not null)
            {
                subscribedLinkViewModel.LinkDialogRequested -= OnLinkDialogRequested;
                subscribedLinkViewModel.SessionRangeRequested -= OpenRange;
                subscribedLinkViewModel.SpikeNet2Analysis.SourceRequested -= OpenIedSource;
            }
        subscribedLinkViewModel = viewModel;
        if (subscribedLinkViewModel is not null)
            {
                subscribedLinkViewModel.LinkDialogRequested += OnLinkDialogRequested;
                subscribedLinkViewModel.SessionRangeRequested += OpenRange;
                subscribedLinkViewModel.SpikeNet2Analysis.SourceRequested += OpenIedSource;
            }
    }

    private void OnLinkDialogRequested(string sourcePanelId) => OpenAnalysisLinkDialog(sourcePanelId);

    private ComparisonWorkbenchWindow? openComparisonWindow;
    private SignalQualityCenterWindow? openQualityWindow;

    private void OnOpenAnalysisLinkClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null || !ViewModel.IsCrossPanelLinkingEnabled) return;
        OpenAnalysisLinkDialog(null);
    }

    private void OpenIedSource(double start, double end) => OpenAnalysisLinkDialog("source_localization", start, end);

    private void OpenRange(double start, double end) => OpenAnalysisLinkDialog(null, start, end);

    private async void OpenAnalysisLinkDialog(string? sourcePanelId, double? start = null, double? end = null)
    {
        if (ViewModel is not { IsCrossPanelLinkingEnabled: true } vm) return;
        try
        {
            await vm.PrepareSessionAsync();
            if (ViewModel != vm || !IsLoaded) return;
            new ReviewSessionEditor(vm, sourcePanelId, start, end) { Owner = Window.GetWindow(this) }.ShowDialog();
        }
        catch (OperationCanceledException) { }
        catch (Exception error) { MessageBox.Show(error.Message, "联动分析"); }
    }

    private async void StepSession(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { Session: { } s } vm) return;
        var width = s.Window.DurationSeconds;
        var direction = ((Button)sender).Tag as string == "1" ? 1 : -1;
        var start = Math.Clamp(s.Window.StartSeconds + direction * width, 0, Math.Max(0, vm.DurationSeconds - width));
        try { await vm.ApplySessionAsync(start, Math.Min(vm.DurationSeconds, start + width), s.Follow, s.Members, s.Band); }
        catch (Exception error) { MessageBox.Show(error.Message, "联动分析"); }
    }

    private async void EndSession(object sender, RoutedEventArgs e)
    {
        try { if (ViewModel is { } vm) await vm.EndSessionAsync(); }
        catch (Exception error) { MessageBox.Show(error.Message, "解除联动"); }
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
        if (openComparisonWindow is { IsLoaded: true })
        {
            openComparisonWindow.Activate();
            return;
        }
        openComparisonWindow = new ComparisonWorkbenchWindow(ViewModel.ComparisonWorkbench) { Owner = Window.GetWindow(this) };
        openComparisonWindow.Closed += (_, _) => openComparisonWindow = null;
        openComparisonWindow.Show();
    }

    private async void OnOpenSignalQualityCenterClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { IsSignalQualityCenterEnabled: true } owner) return;
        if (openQualityWindow is { IsLoaded: true })
        {
            openQualityWindow.Activate();
            return;
        }
        SignalQualityCenterViewModel vm;
        try { vm = await owner.CreateSignalQualityCenterViewModelAsync(); }
        catch (OperationCanceledException) { return; }
        catch (Exception ex)
        {
            if (ReferenceEquals(owner, ViewModel)) MessageBox.Show(ex.Message, "信号质量中心");
            return;
        }
        if (!IsLoaded || !ReferenceEquals(owner, ViewModel) || openQualityWindow is not null)
        {
            vm.Dispose();
            return;
        }
        void Check(object? _, EventArgs args) => vm.CheckInputs();
        void MontageChanged(object? _, System.ComponentModel.PropertyChangedEventArgs args)
        {
            if (args.PropertyName == nameof(owner.CurrentViewingMontage)) vm.CheckInputs();
        }
        vm.SeekRequested += seconds => { if (ReferenceEquals(owner, ViewModel)) _ = owner.SeekAsync(seconds); };
        openQualityWindow = new SignalQualityCenterWindow(vm) { Owner = Window.GetWindow(this) };
        openQualityWindow.ReviewRequested += () => OnOpenPreprocessingRequested(this, EventArgs.Empty);
        openQualityWindow.LinkRequested += OpenRange;
        owner.Preprocessing.ConfigurationChanged += Check;
        owner.PropertyChanged += MontageChanged;
        openQualityWindow.Closed += (_, _) =>
        {
            owner.Preprocessing.ConfigurationChanged -= Check;
            owner.PropertyChanged -= MontageChanged;
            vm.Dispose();
            openQualityWindow = null;
        };
        openQualityWindow.Show();
    }

    private async void OnApplyDefaultSyncWorkbenchClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } vm) return;
        await vm.ApplyDefaultSyncWorkbenchAsync();
        if (vm.SyncLayoutWarning is { } message) MessageBox.Show(message, "同步工作台");
    }

    private void OnSaveSyncWorkbenchLayoutClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null) return;
        var (saved, error) = ViewModel.SaveCurrentSyncLayout("已保存四联同步布局");
        MessageBox.Show(saved ? "已保存同步工作台布局（不含路径、身份、ICA 决策或结果）。" : $"保存失败：{error}", "同步工作台");
    }

    private async void OnRestoreSyncWorkbenchLayoutClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null) return;
        var res = await ViewModel.RestoreSavedSyncLayoutAsync();
        if (res.FallbackToIndependentPanels && !string.IsNullOrWhiteSpace(res.WarningMessage))
            MessageBox.Show(res.WarningMessage, "同步工作台");
        else if (ViewModel.SyncLayoutWarning is { } message) MessageBox.Show(message, "同步工作台");
    }

    private async void OnResetSyncWorkbenchClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null) return;
        await ViewModel.ResetToIndependentPanelsAsync();
    }
}
