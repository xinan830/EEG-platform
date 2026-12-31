using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Acquisition.ViewModels;
using BrainPlatform.Desktop.Modules.Events.Views;
using BrainPlatform.Desktop.Modules.Montages.Views;
using BrainPlatform.Desktop.Shared.Behaviors;
using BrainPlatform.Desktop.Shared.Controls.Analysis.Docking;

namespace BrainPlatform.Desktop.Modules.Acquisition.Views;

public partial class AcquisitionWorkspaceView : UserControl
{
    private LiveAnalysisWorkspaceViewModel? subscribedLiveAnalysis;
    private IDisposable? toolbarSubscription;

    public AcquisitionWorkspaceView()
    {
        InitializeComponent();
        Loaded += (_, _) => { AttachLiveAnalysisEvents(); AttachToolbar(); };
        Unloaded += (_, _) => { DetachLiveAnalysisEvents(); DetachToolbar(); };
        DataContextChanged += (_, _) => { if (IsLoaded) { AttachLiveAnalysisEvents(); AttachToolbar(); } };
    }

    internal void RequestBack() => (Window.GetWindow(this) as EegSessionWindow)?.Close();
    internal void RequestImpedance() => OnImpedanceClick(this, new RoutedEventArgs());
    internal void RequestFinishRecording() => OnFinishRecordingClick(this, new RoutedEventArgs());

    private void AttachToolbar()
    {
        DetachToolbar();
        if (DataContext is not DesktopWorkspaceViewModel workspace)
        {
            AcquisitionToolbar.Controller = null;
            EegSessionPresentation.SetToolbarController(this, null);
            return;
        }
        var (controller, sub) = AcquisitionSessionToolbarFactory.Create(this, workspace);
        toolbarSubscription = sub;
        AcquisitionToolbar.Controller = controller;
        EegSessionPresentation.SetToolbarController(this, controller);
        (Window.GetWindow(this) as EegSessionWindow)?.AttachPagePresentation(this);
    }

    private void DetachToolbar()
    {
        toolbarSubscription?.Dispose();
        toolbarSubscription = null;
    }

    private void OnBackClick(object sender, RoutedEventArgs e) =>
        (Window.GetWindow(this) as EegSessionWindow)?.Close();

    private async void OnImpedanceClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not DesktopWorkspaceViewModel workspace) return;
        try { await workspace.Acquisition.ShowImpedanceAsync(Window.GetWindow(this)); }
        catch (Exception exception) { workspace.Notifications.PublishError(exception.Message); }
    }

    private async void OnFinishRecordingClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not DesktopWorkspaceViewModel workspace)
        {
            return;
        }

        var sessionWindow = Window.GetWindow(this) as EegSessionWindow;
        try
        {
            await workspace.Acquisition.FinishAcquisitionAsync();
            workspace.Projects.RefreshRecordings();
            sessionWindow?.CloseCompletedSession();
        }
        catch (Exception exception)
        {
            workspace.Notifications.PublishError(exception.Message);
        }
    }

    private async void OnPreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (DataContext is not DesktopWorkspaceViewModel workspace || !workspace.Acquisition.LiveMonitor.IsRecording)
        {
            return;
        }

        var definition = EventShortcutInput.Match(
            workspace.Acquisition.EnabledEventDefinitions, ShortcutScope.Acquisition, e, out var shortcut);
        if (definition is null) return;
        e.Handled = true;
        try
        {
            await workspace.Acquisition.TriggerEventFromGridAsync(definition, null, EventSource.KeyboardShortcut, shortcut);
        }
        catch (Exception exception)
        {
            workspace.Notifications.PublishError(exception.Message);
        }
    }

    private void OnOnlineMontageClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not DesktopWorkspaceViewModel workspace) return;
        if (workspace.Acquisition.OnlineMontageSource is not { } source) return;
        var dialog = new TemporaryMontageEditorWindow(source, workspace.Acquisition.TemporaryWaveformMontage,
            Window.GetWindow(this), workspace.ElectrodeLocationClient);
        if (dialog.ShowDialog() != true || dialog.SavedProfile is not { } profile) return;
        try { workspace.Acquisition.SetTemporaryWaveformMontage(profile); }
        catch (Exception exception) { workspace.Notifications.PublishError(exception.Message); }
    }

    private void OnLayoutPresetClick(object sender, RoutedEventArgs e) => DockLayoutPresetMenu.Open(sender);

    private void OnSelectLayoutPresetClick(object sender, RoutedEventArgs e) => DockLayoutPresetMenu.Apply(AcquisitionAnalysisHost, sender);

    private void AttachLiveAnalysisEvents()
    {
        var liveAnalysis = (DataContext as DesktopWorkspaceViewModel)?.Acquisition.LiveAnalysis;
        if (ReferenceEquals(subscribedLiveAnalysis, liveAnalysis)) return;
        DetachLiveAnalysisEvents();
        subscribedLiveAnalysis = liveAnalysis;
        if (subscribedLiveAnalysis is not null)
            subscribedLiveAnalysis.ActivateFloatingSlotRequested += OnActivateFloatingSlotRequested;
    }

    private void DetachLiveAnalysisEvents()
    {
        if (subscribedLiveAnalysis is null) return;
        subscribedLiveAnalysis.ActivateFloatingSlotRequested -= OnActivateFloatingSlotRequested;
        subscribedLiveAnalysis = null;
    }

    private void OnActivateFloatingSlotRequested(object? sender, LiveAnalysisCardViewModel slot) =>
        AcquisitionAnalysisHost.ActivateFloatingPanel(slot);
}
