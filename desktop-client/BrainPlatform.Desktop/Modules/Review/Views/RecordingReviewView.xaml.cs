using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Win32;
using BrainPlatform.Desktop.Modules.Events.Views;
using BrainPlatform.Desktop.Modules.Review.Diagnostics;
using BrainPlatform.Desktop.Modules.Review.Views.Preprocessing;
using BrainPlatform.Desktop.Modules.Montages.Views;
using BrainPlatform.Desktop.Shared.Behaviors;
using BrainPlatform.Desktop.Shared.Controls.Analysis.Docking;
using BrainPlatform.Desktop.Shared.Controls.Toolbar;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class RecordingReviewView : UserControl
{
    private readonly ReviewPlaybackTickDiagnostics playbackTickDiagnostics = new();
    private ReviewResourceMonitor? resourceMonitor;
    private RecordingReviewViewModel? subscribedPreprocessingViewModel;
    private PreprocessingPipelineDialog? preprocessingDialog;
    private SessionToolbarController? toolbarController;
    private IDisposable? toolbarSubscription;

    public RecordingReviewView()
    {
        InitializeComponent();
        Loaded += OnLoaded;
        Unloaded += OnUnloaded;
        DataContextChanged += OnReviewDataContextChanged;
    }

    public static readonly DependencyProperty IsDataInfoOpenProperty =
        DependencyProperty.Register(
            nameof(IsDataInfoOpen),
            typeof(bool),
            typeof(RecordingReviewView),
            new PropertyMetadata(false));

    public bool IsDataInfoOpen
    {
        get => (bool)GetValue(IsDataInfoOpenProperty);
        set => SetValue(IsDataInfoOpenProperty, value);
    }

    public bool IsPointLineModeEnabled => ReviewWaveformCanvas.IsPointLineModeEnabled;

    private RecordingReviewViewModel? ViewModel => DataContext as RecordingReviewViewModel;

    internal void ToggleDataInfo()
    {
        IsDataInfoOpen = !IsDataInfoOpen;
        if (toolbarController?.FindTool("review.data_info") is { } item) item.IsActive = IsDataInfoOpen;
    }

    internal void ToggleAnnotationTool()
    {
        if (ReviewToolbar.LeadingContent is ReviewAnnotationTool tool) tool.IsOpen = !tool.IsOpen;
    }
    internal void RequestBack() => OnBackClick(this, new RoutedEventArgs());
    internal void RequestExport() => OnExportClick(this, new RoutedEventArgs());
    internal void RequestSeekToEvent() => OnSeekToEventClick(this, new RoutedEventArgs());

    private void OnToggleDataInfoClick(object sender, RoutedEventArgs e) => ToggleDataInfo();

    private void OnCloseDataInfoClick(object sender, RoutedEventArgs e)
    {
        IsDataInfoOpen = false;
    }

    private async void OnPreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (ViewModel is not { } viewModel) return;
        if (e.Key == Key.Escape && viewModel.IsEventPlacementActive)
        {
            viewModel.CancelEventPlacement();
            e.Handled = true;
            return;
        }
        var definition = EventShortcutInput.Match(
            viewModel.EnabledEventDefinitions, ShortcutScope.Review, e, out var shortcut);
        if (definition is null) return;

        e.Handled = true;
        try
        {
            await viewModel.CreateKeyboardEventAsync(definition.Id, shortcut);
        }
        catch (Exception exception)
        {
            viewModel.ReportEventShortcutError(exception);
        }
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        AttachPreprocessingDialogTrigger(ViewModel);
        AttachLinkDialogTrigger(ViewModel);
        AttachToolbar(ViewModel);
        CompositionTarget.Rendering += OnPlaybackRendering;
        if (ReviewPerformanceDiagnostics.Enabled && resourceMonitor is null)
        {
            resourceMonitor = new ReviewResourceMonitor(
                action =>
                {
                    if (Dispatcher.HasShutdownStarted || Dispatcher.HasShutdownFinished) return false;
                    try
                    {
                        Dispatcher.BeginInvoke(DispatcherPriority.Background, action);
                        return true;
                    }
                    catch (InvalidOperationException)
                    {
                        // Shutdown can race the state check; a diagnostic probe must not report a user error.
                        return false;
                    }
                },
                () => ViewModel is { CurrentFrame: { } frame } viewModel
                    ? new ReviewResourceContext(viewModel.ReviewSessionId, frame.RecordingSessionId,
                        viewModel.PositionSeconds, viewModel.IsPlaying)
                    : null);
            resourceMonitor.Start();
        }
    }

    private void OnUnloaded(object sender, RoutedEventArgs e)
    {
        AttachPreprocessingDialogTrigger(null);
        AttachLinkDialogTrigger(null);
        AttachToolbar(null);
        ClosePreprocessingDialog();
        resourceMonitor?.Dispose();
        resourceMonitor = null;
        ViewModel?.EndTimelineDrag();
        CompositionTarget.Rendering -= OnPlaybackRendering;
    }

    private void OnReviewDataContextChanged(object sender, DependencyPropertyChangedEventArgs e)
    {
        if (IsLoaded)
        {
            AttachPreprocessingDialogTrigger(ViewModel);
            AttachLinkDialogTrigger(ViewModel);
            AttachToolbar(ViewModel);
        }
    }

    private void AttachToolbar(RecordingReviewViewModel? viewModel)
    {
        toolbarSubscription?.Dispose();
        toolbarSubscription = null;
        if (viewModel is null)
        {
            toolbarController = null;
            ReviewToolbar.Controller = null;
            EegSessionPresentation.SetToolbarController(this, null);
            return;
        }
        var (controller, subscription) = ReviewSessionToolbarFactory.Create(this, viewModel);
        toolbarController = controller;
        toolbarSubscription = subscription;
        ReviewToolbar.Controller = controller;
        EegSessionPresentation.SetToolbarController(this, controller);
        (Window.GetWindow(this) as BrainPlatform.Desktop.Modules.Acquisition.Views.EegSessionWindow)?.AttachPagePresentation(this);
    }

    private void AttachPreprocessingDialogTrigger(RecordingReviewViewModel? viewModel)
    {
        if (ReferenceEquals(subscribedPreprocessingViewModel, viewModel)) return;
        if (subscribedPreprocessingViewModel is not null)
        {
            subscribedPreprocessingViewModel.OpenPreprocessingRequested -= OnOpenPreprocessingRequested;
            subscribedPreprocessingViewModel.ActivateFloatingSlotRequested -= OnActivateFloatingSlotRequested;
        }
        subscribedPreprocessingViewModel = viewModel;
        if (subscribedPreprocessingViewModel is not null)
        {
            subscribedPreprocessingViewModel.OpenPreprocessingRequested += OnOpenPreprocessingRequested;
            subscribedPreprocessingViewModel.ActivateFloatingSlotRequested += OnActivateFloatingSlotRequested;
        }
    }

    private void OnActivateFloatingSlotRequested(object? sender, BrainPlatform.Desktop.Modules.Review.Analysis.ReviewAnalysisCardViewModel slot) =>
        ReviewAnalysisHost.ActivateFloatingPanel(slot);

    private void OnOpenPreprocessingRequested(object? sender, EventArgs e)
    {
        if (ViewModel is not { } viewModel) return;
        if (preprocessingDialog is { IsLoaded: true })
        {
            if (preprocessingDialog.WindowState == WindowState.Minimized)
                preprocessingDialog.WindowState = WindowState.Normal;
            preprocessingDialog.Activate();
            return;
        }
        preprocessingDialog = new PreprocessingPipelineDialog(viewModel.Preprocessing)
        {
            Owner = Window.GetWindow(this),
        };
        preprocessingDialog.Closed += (_, _) => preprocessingDialog = null;
        preprocessingDialog.Show();
    }

    private void ClosePreprocessingDialog()
    {
        if (preprocessingDialog is { IsLoaded: true } dialog)
            dialog.Close();
        preprocessingDialog = null;
    }

    private void OnPlaybackRendering(object? sender, EventArgs e)
    {
        var started = System.Diagnostics.Stopwatch.GetTimestamp();
        if (ViewModel is not { IsPlaying: true } viewModel)
        {
            playbackTickDiagnostics.Reset();
            return;
        }

        viewModel.TickPlayback();
        playbackTickDiagnostics.Record(viewModel.RecordingId, viewModel.SamplingRateHz,
            viewModel.PlaybackSpeedText, started, System.Diagnostics.Stopwatch.GetTimestamp(),
            viewModel.PositionSeconds);
    }

    private void OnPlayClick(object sender, RoutedEventArgs e)
    {
        ViewModel?.TogglePlayback();
    }

    private async void OnExportClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } viewModel) return;
        if (viewModel.IsSignalExporting) { viewModel.CancelSignalExport(); return; }
        var dialog = new SaveFileDialog
        {
            AddExtension = true,
            Filter = "EDF+ 脑电文件 (*.edf)|*.edf|BDF+ 脑电文件 (*.bdf)|*.bdf",
            FileName = "recording-review",
            OverwritePrompt = true,
            Title = "导出整段录音脑电数据",
        };
        if (dialog.ShowDialog(Window.GetWindow(this)) != true) return;

        var isBdf = dialog.FilterIndex == 2;
        var format = isBdf ? "bdf" : "edf";
        var targetPath = Path.ChangeExtension(dialog.FileName, isBdf ? ".bdf" : ".edf");
        try
        {
            await viewModel.ExportRecordingAsync(targetPath, format);
        }
        catch (Exception exception)
        {
            viewModel.ReportSignalExportError(exception);
        }
    }

    private void OnPlaybackSpeedClick(object sender, RoutedEventArgs e) => ViewModel?.CyclePlaybackSpeed();

    private async void OnWaveformMouseWheel(object sender, MouseWheelEventArgs e)
    {
        if (ViewModel is not { } viewModel || e.Delta == 0) return;
        e.Handled = true;
        await viewModel.SeekRelativeAsync(-(double)e.Delta / Mouse.MouseWheelDeltaForOneLine);
    }

    internal void TogglePointLineMode()
    {
        ReviewWaveformCanvas.IsPointLineModeEnabled = !ReviewWaveformCanvas.IsPointLineModeEnabled;
        if (toolbarController?.FindTool("review.point_line") is { } item)
            item.IsActive = ReviewWaveformCanvas.IsPointLineModeEnabled;
    }

    private void OnPointLineModeClick(object sender, RoutedEventArgs e) => TogglePointLineMode();

    private async void OnNavigateClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is null || sender is not Button { Tag: string tag })
        {
            return;
        }

        if (string.Equals(tag, "page-back", StringComparison.Ordinal))
        {
            await ViewModel.SeekPageAsync(-1);
            return;
        }

        if (string.Equals(tag, "page-forward", StringComparison.Ordinal))
        {
            await ViewModel.SeekPageAsync(1);
            return;
        }

        if (!double.TryParse(tag, System.Globalization.NumberStyles.Float,
                System.Globalization.CultureInfo.InvariantCulture, out var seconds))
        {
            return;
        }

        await ViewModel.SeekRelativeAsync(seconds);
    }

    private void OnTimelinePreviewPositionChanged(object? sender, double positionSeconds)
    {
        ViewModel?.PreviewSeek(positionSeconds);
    }

    private void OnTimelineDragStarted(object? sender, EventArgs e) => ViewModel?.BeginTimelineDrag();

    private void OnTimelineDragCompleted(object? sender, EventArgs e) => ViewModel?.EndTimelineDrag();

    private async void OnTimelinePositionCommitted(object? sender, double positionSeconds)
    {
        if (ViewModel is not null)
        {
            await ViewModel.NavigateFromTrackClickAsync(positionSeconds);
        }
    }

    private async void OnSeekToEventClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel?.SelectedRecordingEvent is { } item)
        {
            await ViewModel.SeekToEventAsync(item);
        }
    }

    private async void OnImportedInputChanged(object sender, SelectionChangedEventArgs e)
    {
        if (ViewModel is not { } vm || sender is not ComboBox { SelectedItem:
            BrainPlatform.Desktop.Modules.Algorithms.Contracts.HistoricalMontageDescriptor item }) return;
        try { await vm.ChooseImportedInputAsync(item); }
        catch (Exception ex) { vm.ReportMontageSelectionError(ex); }
    }

    private async void OnCommonReferenceClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } vm || sender is not CheckBox box) return;
        box.IsEnabled = false;
        try { await vm.ChangeReferenceAsync(box.IsChecked == true); }
        catch (Exception ex) { vm.ReportMontageSelectionError(ex); }
        finally { box.GetBindingExpression(CheckBox.IsCheckedProperty)?.UpdateTarget(); box.IsEnabled = true; }
    }

    private async void OnMontageSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (ViewModel is not { } viewModel || sender is not ComboBox { SelectedItem: MontageProfile profile } ||
            ReferenceEquals(profile, viewModel.CurrentViewingMontage)) return;

        try { await viewModel.SelectViewingMontageAsync(profile); }
        catch (Exception exception) { viewModel.ReportMontageSelectionError(exception); }
    }

    private async void OnOnlineMontageClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } viewModel) return;
        var dialog = new TemporaryMontageEditorWindow(viewModel.OnlineMontageSource,
            viewModel.TemporaryWaveformMontage, Window.GetWindow(this));
        if (dialog.ShowDialog() != true || dialog.SavedProfile is not { } profile) return;
        try { await viewModel.SetTemporaryWaveformMontageAsync(profile); }
        catch (Exception exception) { viewModel.ReportMontageSelectionError(exception); }
    }

    private async void OnClearTemporaryMontageClick(object sender, RoutedEventArgs e)
    {
        if (ViewModel is not { } viewModel) return;
        try { await viewModel.ClearTemporaryWaveformMontageAsync(); }
        catch (Exception exception) { viewModel.ReportMontageSelectionError(exception); }
    }

    private void OnPaperSpeedSelectionChanged(object sender, SelectionChangedEventArgs e) =>
        ApplyScaleSelection(sender, value => ViewModel!.PaperSpeedMillimetersPerSecond = value);

    private void OnTimebaseSelectionChanged(object sender, SelectionChangedEventArgs e) =>
        ApplyScaleSelection(sender, value => ViewModel!.TimebaseSecondsPerScreen = value);

    private void ApplyScaleSelection(object sender, Action<double> apply)
    {
        if (ViewModel is null || sender is not ComboBox { SelectedValue: not null } comboBox)
        {
            return;
        }

        if (double.TryParse(
                comboBox.SelectedValue.ToString(),
                System.Globalization.NumberStyles.Float,
                System.Globalization.CultureInfo.InvariantCulture,
                out var value))
        {
            apply(value);
        }
    }

    private void OnBackClick(object sender, RoutedEventArgs e)
    {
        (Window.GetWindow(this) as EegSessionWindow)?.Close();
    }

    private void OnLayoutPresetClick(object sender, RoutedEventArgs e) => DockLayoutPresetMenu.Open(sender);

    private void OnSelectLayoutPresetClick(object sender, RoutedEventArgs e) => DockLayoutPresetMenu.Apply(ReviewAnalysisHost, sender);
}
